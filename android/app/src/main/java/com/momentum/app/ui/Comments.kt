package com.momentum.app.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.animate
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.Velocity
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.momentum.app.AppViewModel
import com.momentum.app.data.CommentItem
import com.momentum.app.data.Post
import com.momentum.app.data.PostResponse
import com.momentum.app.secondsSince
import kotlinx.coroutines.launch
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlin.math.hypot
import kotlin.math.roundToInt

/*
 * The feed like Instagram's (= web/src/comments.ts + screens/Comments.tsx): a tap on a post opens nothing, a double tap
 * on its picture likes it, the comment icon opens the post's comments as a sheet from the bottom over the dimmed feed -
 * the comments in threads, at the bottom my own picture, the field and "send". Drag down / tap the dim part / back closes
 * it, its top dragged up (or typing) makes it the whole height. An overlay in the main screen, not a Dialog (Android 15+
 * cuts a full-screen Dialog's bottom off). It hides no medium completely, so it isn't a CoverLayer: a feed video behind
 * it goes on (like Instagram).
 */

/** The pure parts (tested in CommentsTest.kt, the same cases as web/tests/unit/comments.test.ts). */
object CommentLogic {
    /** A top-level comment with its replies (threads are one level deep, server/posts.py). */
    data class Thread(val top: CommentItem, val replies: List<CommentItem>)

    /** The comments as threads, in the server's order; a reply whose comment is gone isn't shown. */
    fun threads(list: List<CommentItem>): List<Thread> {
        val replies = list.filter { it.parentId != null }.groupBy { it.parentId }
        return list.filter { it.parentId == null }.map { Thread(it, replies[it.id].orEmpty()) }
    }

    /** Two taps within this time (and close together) are a double tap. */
    const val DOUBLE_TAP_MS = 300L
    const val DOUBLE_TAP_NEAR = 40f

    data class Tap(val at: Long, val x: Float, val y: Float)

    /** Is the tap [now] the second one of a double tap after [last]? ([near] in the same unit as x / y) */
    fun isDoubleTap(last: Tap?, now: Tap, near: Float = DOUBLE_TAP_NEAR) =
        last != null && now.at - last.at < DOUBLE_TAP_MS && hypot(now.x - last.x, now.y - last.y) < near

    /** The sheet's height while it isn't dragged up: about three quarters of the screen, like Instagram's. */
    const val SHEET_FRACTION = .72f

    enum class Move { Close, Expand, Collapse, Stay }

    /** Where the sheet goes when a drag ends: [dy] dp moved (down > 0) on a sheet [height] dp high, the last speed in
     *  dp/ms (down > 0). Up: the whole height; down: back to its size from the whole height, else away. */
    fun sheetMove(dy: Float, height: Float, perMs: Float, expanded: Boolean): Move {
        if (dy < 0) return if (!expanded && (dy < -60 || perMs < -.6f)) Move.Expand else Move.Stay
        if (dy > height * .25f || (dy > 24 && perMs > .6f)) return if (expanded && dy < height * .45f) Move.Collapse else Move.Close
        return Move.Stay
    }

    /** An activity about a comment (comment, reply, liked comment, mention in a comment) opens the post with its comments. */
    fun opensComments(comment: String?) = comment != null
}

/** The open comment sheet: the post, who wants to hear about changes (the card's numbers), and where it was opened -
 *  going anywhere else (a profile from the sheet, the tab bar) closes it. Drawn by [CommentSheetHost]. */
object CommentSheets {
    internal class Open(val postId: Int, val onPost: ((Post) -> Unit)?, val where: Any?, val n: Int)
    internal var open by mutableStateOf<Open?>(null)
    /** the main screen's place right now (its pages / opened screens), set by MainScreen */
    internal var where: Any? = null
    private var count = 0
    fun open(postId: Int, onPost: ((Post) -> Unit)? = null) { open = Open(postId, onPost, where, ++count) }
}

/** In the main screen above the tabs and the opened screens; [where]: the main screen's place right now. */
@Composable
fun CommentSheetHost(vm: AppViewModel, where: Any) {
    val o = CommentSheets.open ?: return
    if (o.where != where) {
        LaunchedEffect(o) { if (CommentSheets.open === o) CommentSheets.open = null }
        return
    }
    key(o.n) { CommentSheet(vm, o.postId, o.onPost) { if (CommentSheets.open === o) CommentSheets.open = null } }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CommentSheet(vm: AppViewModel, postId: Int, onPost: ((Post) -> Unit)?, onClose: () -> Unit) {
    val S = LocalStrings.current
    val nav = LocalNav.current
    val scope = rememberCoroutineScope()
    val density = LocalDensity.current
    var post by remember { mutableStateOf<Post?>(null) }
    var failed by remember { mutableStateOf(false) }
    var comment by remember { mutableStateOf("") }
    var likersPath by remember { mutableStateOf<String?>(null) }
    var selected by remember { mutableStateOf<Int?>(null) }      // long-pressed comment: delete / report
    var replyTo by remember { mutableStateOf<CommentItem?>(null) }  // the comment being answered
    val expanded = remember { mutableStateListOf<Int>() }           // threads with their replies shown
    var sharing by remember { mutableStateOf(false) }
    var full by remember { mutableStateOf(false) }                  // dragged up / typing: the whole height
    val focus = remember { FocusRequester() }
    val list = rememberLazyListState()
    // (the card under it gets the fresh numbers too)
    fun changed(p: Post) { post = p; onPost?.invoke(p) }
    suspend fun reload() { vm.req<PostResponse>("GET", "/posts/$postId")?.post?.let { changed(it) } ?: run { failed = true } }
    LaunchedEffect(postId) { reload() }

    // slides in; away when closed
    val shown = remember { Animatable(0f) }
    var closing by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { shown.animateTo(1f, tween(250, easing = FastOutSlowInEasing)) }
    fun close() {
        if (closing) return
        closing = true
        scope.launch { shown.animateTo(0f, tween(200)); onClose() }
    }
    BackHandler { close() }
    // typing (the keyboard is up): the whole height, like Instagram
    val ime = WindowInsets.isImeVisible
    LaunchedEffect(ime) { if (ime) full = true }

    var boxH by remember { mutableIntStateOf(0) }                   // the space it may take (below the status bar), px
    val height = remember { Animatable(0f) }
    val target = if (full) boxH.toFloat() else boxH * CommentLogic.SHEET_FRACTION
    LaunchedEffect(target) { if (height.value == 0f) height.snapTo(target) else height.animateTo(target, tween(200)) }
    var drag by remember { mutableFloatStateOf(0f) }               // px, down > 0 (up: only its top, it grows)
    val sheetH = if (drag < 0) (height.value - drag).coerceAtMost(boxH.toFloat()) else height.value
    fun settle(perSec: Float) {
        val dp = density.density
        when (CommentLogic.sheetMove(drag / dp, sheetH / dp, perSec / 1000f / dp, full)) {
            CommentLogic.Move.Close -> close()
            CommentLogic.Move.Expand -> { if (drag < 0) scope.launch { height.snapTo(sheetH) }; drag = 0f; full = true }
            CommentLogic.Move.Collapse -> { scope.launch { height.snapTo((height.value - drag).coerceAtLeast(0f)) }; drag = 0f; full = false }
            CommentLogic.Move.Stay -> scope.launch { animate(drag, 0f, animationSpec = tween(200)) { v, _ -> drag = v } }
        }
    }
    // the list at its top pulled further down: the sheet comes along
    val pull = remember {
        object : NestedScrollConnection {
            override fun onPreScroll(available: Offset, source: NestedScrollSource): Offset {
                if (drag > 0 && available.y < 0) {
                    val used = maxOf(available.y, -drag)
                    drag += used
                    return Offset(0f, used)
                }
                return Offset.Zero
            }
            override fun onPostScroll(consumed: Offset, available: Offset, source: NestedScrollSource): Offset {
                if (available.y > 0 && source == NestedScrollSource.UserInput) { drag += available.y; return Offset(0f, available.y) }
                return Offset.Zero
            }
            override suspend fun onPreFling(available: Velocity): Velocity {
                if (drag <= 0f) return Velocity.Zero
                settle(available.y)
                return available
            }
        }
    }

    Box(Modifier.fillMaxSize()) {
        // the dimmed feed: a tap closes
        Box(Modifier.fillMaxSize()
            .graphicsLayer { alpha = shown.value * (1f - (drag.coerceAtLeast(0f) / sheetH.coerceAtLeast(1f))).coerceIn(0f, 1f) }
            .background(Color(0x8C000000))
            .clickable(remember { MutableInteractionSource() }, indication = null) { close() })
        Box(Modifier.fillMaxSize().statusBarsPadding().onSizeChanged { boxH = it.height }) {
            Column(
                Modifier
                    .align(Alignment.BottomCenter)
                    .fillMaxWidth()
                    .height(with(density) { sheetH.toDp() })
                    .offset { IntOffset(0, (drag.coerceAtLeast(0f) + (1f - shown.value) * sheetH).roundToInt()) }
                    .clip(RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp))
                    .background(Px.Sheet)
                    .clickable(remember { MutableInteractionSource() }, indication = null) { selected = null },
            ) {
                // its top: the handle, the title, share - drag it up / down
                Column(
                    Modifier.fillMaxWidth().draggable(
                        rememberDraggableState { d -> drag = if (full) (drag + d).coerceAtLeast(0f) else drag + d },
                        Orientation.Vertical, onDragStopped = { v -> settle(v) },
                    ),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Box(Modifier.padding(top = 10.dp, bottom = 8.dp).size(40.dp, 4.dp).clip(RoundedCornerShape(2.dp)).background(Color(0x33FFFFFF)))
                    Row(Modifier.fillMaxWidth().padding(start = 6.dp, end = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                        Spacer(Modifier.width(44.dp))
                        Text(S.comments, style = T.title.copy(fontSize = 17.sp), textAlign = TextAlign.Center, modifier = Modifier.weight(1f))
                        IconBtn("ui_share", alpha = .85f) { sharing = true }
                    }
                    Box(Modifier.fillMaxWidth().height(1.dp).background(Px.Line))
                }
                val p = post
                LazyColumn(Modifier.weight(1f).fillMaxWidth().nestedScroll(pull), state = list,
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(top = 6.dp, bottom = 12.dp)) {
                    if (p == null) {
                        if (failed || !vm.online) item { OfflineState() }
                    } else if (p.commentList.isEmpty()) {
                        item { EmptyHint(S.noComments, S.noCommentsSub, icon = "ui_comment") }
                    } else CommentLogic.threads(p.commentList).forEach { (top, replies) ->
                        // threads: top-level comments, their replies (folded until opened) below them
                        val row: @Composable (CommentItem) -> Unit = { c ->
                            CommentRow(vm, c, selected == c.id,
                                onSelect = { selected = it }, onLikers = { likersPath = "/comments/${c.id}/likes" },
                                onPost = { changed(it) }, onBlocked = { scope.launch { reload() } },
                                onReply = {
                                    replyTo = c
                                    val me = vm.state?.user?.username
                                    if (c.user.username != me && !comment.contains("@${c.user.username}")) comment = "@${c.user.username} " + comment
                                    runCatching { focus.requestFocus() }
                                })
                        }
                        item(key = top.id) { row(top) }
                        if (replies.isNotEmpty()) {
                            val open = top.id in expanded
                            if (open) items(replies, key = { it.id }) { row(it) }
                            item(key = "t${top.id}") {
                                Text(if (open) S.hideReplies else S.viewReplies(replies.size),
                                    style = T.small.copy(fontSize = 12.sp),
                                    modifier = Modifier.padding(start = 58.dp, top = 2.dp, bottom = 8.dp)
                                        .clickable { if (open) expanded.remove(top.id) else expanded.add(top.id) })
                            }
                        }
                    }
                }
                // at the bottom (above the keyboard): my picture, the field, send
                Column(Modifier.fillMaxWidth().background(Px.Sheet).windowInsetsPadding(WindowInsets.navigationBars.union(WindowInsets.ime))) {
                    Box(Modifier.fillMaxWidth().height(1.dp).background(Px.Line))
                    MentionSuggestions(vm, comment, Modifier.padding(horizontal = 12.dp, vertical = 4.dp)) { comment = it }
                    replyTo?.let { r ->
                        Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text(S.replyTo(r.user.displayName), style = T.small.copy(fontSize = 12.sp, color = Px.Yellow), modifier = Modifier.weight(1f))
                            IconBtn("ui_close", alpha = .6f) { replyTo = null }
                        }
                    }
                    // the owner turned comments off: nobody writes (the ones there stay readable)
                    if (post?.commentsOff == true) Text(S.commentsAreOff, style = T.small, textAlign = androidx.compose.ui.text.style.TextAlign.Center,
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp))
                    else Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                        vm.state?.user?.let { Avatar(it, 36.dp) }
                        Spacer(Modifier.width(10.dp))
                        val send = {
                            val text = comment.trim()
                            val parent = replyTo
                            if (text.isNotEmpty()) scope.launch {
                                vm.req<PostResponse>("POST", "/posts/$postId/comments", buildJsonObject {
                                    put("text", text)
                                    parent?.let { put("parent_id", it.id) }
                                })?.let {
                                    changed(it.post)
                                    comment = ""
                                    replyTo = null
                                    // show the thread the reply landed in; a new comment of mine: at the end of the list
                                    if (parent != null) (parent.parentId ?: parent.id).let { t -> if (t !in expanded) expanded.add(t) }
                                    else list.animateScrollToItem(maxOf(0, list.layoutInfo.totalItemsCount - 1))
                                }
                            }
                        }
                        Box(Modifier.weight(1f)) {
                            PxTextField(comment, { comment = it }, Modifier.focusRequester(focus), userContent = true, emoji = true,
                                placeholder = S.addComment, imeAction = androidx.compose.ui.text.input.ImeAction.Send, onDone = { send() })
                        }
                        IconBtn("ui_send", alpha = if (comment.isBlank()) .3f else 1f) { send() }
                    }
                }
            }
        }
    }
    likersPath?.let { LikersSheet(vm, it) { likersPath = null } }
    if (sharing) SharePicker(vm, buildJsonObject { put("kind", "post"); put("id", postId) }) { sharing = false }
}

/** One comment: avatar, "name · time" above the text, "reply" below it, the like heart with its count on the right.
 *  Replies are indented and get a smaller avatar. A long press: report (someone else's) / delete (mine, on my post). */
@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
private fun CommentRow(
    vm: AppViewModel, c: CommentItem, isSelected: Boolean,
    onSelect: (Int?) -> Unit, onLikers: () -> Unit, onPost: (Post) -> Unit, onBlocked: () -> Unit, onReply: () -> Unit,
) {
    val S = LocalStrings.current
    val nav = LocalNav.current
    val view = androidx.compose.ui.platform.LocalView.current
    val scope = rememberCoroutineScope()
    val reply = c.parentId != null
    var reporting by remember { mutableStateOf(false) }
    Row(
        Modifier.fillMaxWidth()
            .background(if (isSelected) Px.Faint else Color.Transparent)
            .combinedClickable(
                interactionSource = remember { MutableInteractionSource() },
                indication = null,
                onClick = { onSelect(null) },
                onLongClick = {
                    if (c.canDelete || !c.user.isMe) {
                        view.performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS)
                        onSelect(c.id)
                    }
                },
            )
            .padding(start = if (reply) 58.dp else 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp),
    ) {
        Box(Modifier.clickable { nav.push(Route.UserProfile(c.user.username)) }) {
            Avatar(c.user.displayName, c.user.avatar, if (reply) 24.dp else 34.dp)
        }
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(c.user.displayName, style = T.small.copy(fontSize = 13.sp, color = Px.Text, fontWeight = FontWeight.SemiBold),
                    maxLines = 1, modifier = Modifier.weight(1f, fill = false).clickable { nav.push(Route.UserProfile(c.user.username)) })
                secondsSince(c.at)?.let { Text("  · " + S.timeAgo(it), style = T.small.copy(fontSize = 12.sp), maxLines = 1) }
            }
            MentionText(null, c.text)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(S.reply, style = T.small.copy(fontSize = 12.sp, fontWeight = FontWeight.SemiBold),
                    modifier = Modifier.clickable { onReply() }.padding(vertical = 2.dp))
                // after a long press on the comment: report (someone else's)
                if (!c.user.isMe && isSelected) {
                    Spacer(Modifier.width(14.dp))
                    Text(S.reportAction, style = T.small.copy(fontSize = 12.sp, color = Px.Orange, fontWeight = FontWeight.SemiBold),
                        modifier = Modifier.clickable { onSelect(null); reporting = true }.padding(vertical = 2.dp))
                }
            }
        }
        // after a long press: delete (mine / on my post)
        if (c.canDelete && isSelected) IconBtn("ui_close", alpha = .8f) {
            onSelect(null)
            scope.launch { vm.req<PostResponse>("DELETE", "/comments/${c.id}")?.let { onPost(it.post) } }
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            LikeHeart(c.liked, 16.dp, onShowLikers = onLikers, onToggle = {
                scope.launch {
                    vm.req<PostResponse>(if (c.liked) "DELETE" else "POST", "/comments/${c.id}/like")?.let { onPost(it.post) }
                }
            })
            if (c.likes > 0) Text("${c.likes}", style = T.small.copy(fontSize = 11.sp), modifier = Modifier.offset(y = (-6).dp).clickable { onLikers() })
        }
    }
    // blocking the writer afterwards: their comments disappear (reload)
    if (reporting) ContentReportSheet(vm, ReportTarget("comment", c.id), onBlocked = { onBlocked() }) { reporting = false }
}
