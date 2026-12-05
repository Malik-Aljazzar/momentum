package com.momentum.app.ui

import androidx.annotation.OptIn
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView

/*
 * Videos and post sounds behave like on Instagram:
 *  - one sound switch for everything: turned on once (tap, or the phone's volume-up key), every
 *    following video / sound plays with sound until it's turned off again
 *  - only one plays at a time: the most visible one on the screen that is on top (a screen opened
 *    above the feed, e.g. a post's own screen, pauses the feed; the comment sheet doesn't)
 *  - nothing plays while the app is in the background or the screen is off
 *  - the position carries over (feed -> a post's screen shows the same moment); scrolled away and back, a
 *    video starts over
 *  - audio focus: another app's sound pauses ours, unplugging headphones mutes
 */
object Videos {
    var soundOn by mutableStateOf(false)
    /** visible fraction of each medium that may play (on the top screen) */
    internal val candidates = mutableStateMapOf<Any, Float>()
    internal val positions = HashMap<String, Long>()

    internal fun winner(): Any? = candidates.filter { it.value >= .5f }.maxByOrNull { it.value }?.key
}

/** False for screens covered by another one (their media must not play). */
val LocalOnTop = compositionLocalOf { true }

/**
 * Full-screen layers over the screens (story, big view of photos / videos): only media on the topmost one may
 * play, and there only the most visible one - so exactly one sound plays, the one of what is shown
 * (reports #38, #42: a feed post's sound went on under a story / the big view of the same post).
 */
object MediaCovers {
    internal val open = androidx.compose.runtime.mutableStateListOf<Any>()
    fun isTop(cover: Any?) = if (cover == null) open.isEmpty() else open.lastOrNull() === cover
}

/** The layer this content lies on (null: the screens). */
val LocalCover = compositionLocalOf<Any?> { null }

/** Puts [content] on its own layer above everything before it. */
@Composable
fun CoverLayer(content: @Composable () -> Unit) {
    val key = remember { Any() }
    androidx.compose.runtime.DisposableEffect(key) {
        MediaCovers.open.add(key)
        onDispose { MediaCovers.open.remove(key) }
    }
    androidx.compose.runtime.CompositionLocalProvider(LocalCover provides key) { content() }
}

/**
 * Videos like on Instagram (server/hls.py): a post / story video has an adaptive stream ([source]: an HLS ladder in
 * HEVC), ExoPlayer picks the rendition that fits the connection (one bandwidth meter for all players). A stream that
 * fails (no HEVC decoder, ...) falls back to the MP4, and every video plays its MP4 until the app starts again - one
 * failed try, not one per video (= ui/video.tsx). A video that isn't playing loads only its first seconds
 * ([PREFETCH_MS]); what was loaded stays in a disk cache (scrolled back, feed -> big view: not loaded again).
 */
@OptIn(UnstableApi::class)
object VideoStreams {
    const val PREFETCH_MS = 3_000L
    private const val CACHE_BYTES = 200L * 1024 * 1024
    @Volatile private var off = false
    private var cache: androidx.media3.datasource.cache.SimpleCache? = null

    /** What a player plays: the stream while streams work here, else the file. */
    fun source(url: String, hls: String?): String = if (hls != null && !off) hls else url

    /** A stream failed: the files from now on. */
    fun failed() { off = true }

    internal fun reset() { off = false }               // tests

    /** A player that isn't playing has loaded enough once it holds its first seconds. */
    fun prefetched(playWhenReady: Boolean, bufferedUs: Long) = !playWhenReady && bufferedUs >= PREFETCH_MS * 1000

    @Synchronized
    internal fun cache(context: android.content.Context) = cache ?: androidx.media3.datasource.cache.SimpleCache(
        java.io.File(context.cacheDir, "video_cache"),
        androidx.media3.datasource.cache.LeastRecentlyUsedCacheEvictor(CACHE_BYTES),
        androidx.media3.database.StandaloneDatabaseProvider(context.applicationContext)).also { cache = it }
}

/** DefaultLoadControl (shorter buffers: starts after 1 s), but a player that isn't playing stops after its first seconds. */
@OptIn(UnstableApi::class)
private class PrefetchLoadControl(
    private val inner: androidx.media3.exoplayer.DefaultLoadControl = androidx.media3.exoplayer.DefaultLoadControl.Builder()
        .setBufferDurationsMs(15_000, 30_000, 1_000, 2_000).build(),
) : androidx.media3.exoplayer.LoadControl {
    override fun onPrepared(playerId: androidx.media3.exoplayer.analytics.PlayerId) = inner.onPrepared(playerId)
    override fun onTracksSelected(parameters: androidx.media3.exoplayer.LoadControl.Parameters,
                                  trackGroups: androidx.media3.exoplayer.source.TrackGroupArray,
                                  trackSelections: Array<out androidx.media3.exoplayer.trackselection.ExoTrackSelection?>) =
        inner.onTracksSelected(parameters, trackGroups, trackSelections)
    override fun onStopped(playerId: androidx.media3.exoplayer.analytics.PlayerId) = inner.onStopped(playerId)
    override fun onReleased(playerId: androidx.media3.exoplayer.analytics.PlayerId) = inner.onReleased(playerId)
    override fun getAllocator(): androidx.media3.exoplayer.upstream.Allocator = inner.allocator
    override fun getBackBufferDurationUs(playerId: androidx.media3.exoplayer.analytics.PlayerId) = inner.getBackBufferDurationUs(playerId)
    override fun retainBackBufferFromKeyframe(playerId: androidx.media3.exoplayer.analytics.PlayerId) = inner.retainBackBufferFromKeyframe(playerId)
    override fun shouldContinueLoading(parameters: androidx.media3.exoplayer.LoadControl.Parameters) =
        !VideoStreams.prefetched(parameters.playWhenReady, parameters.bufferedDurationUs) && inner.shouldContinueLoading(parameters)
    override fun shouldStartPlayback(parameters: androidx.media3.exoplayer.LoadControl.Parameters) = inner.shouldStartPlayback(parameters)
}

@OptIn(UnstableApi::class)
private fun mediaItem(src: String) = if (src.substringBefore('?').endsWith(".m3u8"))
    MediaItem.Builder().setUri(src).setMimeType(androidx.media3.common.MimeTypes.APPLICATION_M3U8).build()
else MediaItem.fromUri(src)

@OptIn(UnstableApi::class)
private fun player(context: android.content.Context, url: String, hls: String? = null): ExoPlayer {
    val upstream = androidx.media3.datasource.DefaultDataSource.Factory(context)
    // what comes from the server is cached; local files (a preview while posting) aren't
    val data = if (url.startsWith("http")) androidx.media3.datasource.cache.CacheDataSource.Factory()
        .setCache(VideoStreams.cache(context)).setUpstreamDataSourceFactory(upstream)
        .setFlags(androidx.media3.datasource.cache.CacheDataSource.FLAG_IGNORE_CACHE_ON_ERROR) else upstream
    return ExoPlayer.Builder(context)
        .setMediaSourceFactory(androidx.media3.exoplayer.source.DefaultMediaSourceFactory(data))
        .setLoadControl(PrefetchLoadControl())
        .build().apply { setUp(url, hls) }
}

@OptIn(UnstableApi::class)
private fun ExoPlayer.setUp(url: String, hls: String?) {
    var src = VideoStreams.source(url, hls)
    setMediaItem(mediaItem(src))
    if (hls != null && src == hls) addListener(object : Player.Listener {
        override fun onPlayerError(error: androidx.media3.common.PlaybackException) {
            if (src != hls) return
            VideoStreams.failed()                            // the stream doesn't play here: the file (playWhenReady stays)
            src = url
            setMediaItem(mediaItem(url))
            prepare()
        }
    })
    repeatMode = Player.REPEAT_MODE_ONE
    setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA)
        .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE).build(), /* handleAudioFocus = */ true)
    setHandleAudioBecomingNoisy(true)
    volume = 0f
    Videos.positions[url]?.let { seekTo(it) }
    prepare()
}

/**
 * Where a medium stands in "only the most visible medium plays": [active] = it plays; [held] = it may not
 * play now (covered by another screen / layer, in the background, not its turn) - see rememberTrack;
 * [measure] measures how much of it is visible.
 */
private class Focus(val active: Boolean, val held: Boolean, val measure: Modifier)

@Composable
private fun mediaFocus(playing: Boolean): Focus {
    val onTop = LocalOnTop.current
    val key = remember { Any() }
    var resumed by remember { mutableStateOf(true) }
    var visible by remember { mutableFloatStateOf(0f) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, e ->
            if (e == Lifecycle.Event.ON_PAUSE) resumed = false           // background / screen off
            if (e == Lifecycle.Event.ON_RESUME) resumed = true
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer); Videos.candidates.remove(key) }
    }
    val eligible = playing && onTop && resumed && MediaCovers.isTop(LocalCover.current)
    LaunchedEffect(eligible, visible) {
        if (eligible && visible > 0f) Videos.candidates[key] = visible else Videos.candidates.remove(key)
    }
    val view = LocalView.current
    val measure = Modifier.onGloballyPositioned { c ->
        val b = c.boundsInWindow()
        val full = c.size.width.toFloat() * c.size.height
        val screenH = view.rootView.height.toFloat()
        val shown = (minOf(b.bottom, screenH) - maxOf(b.top, 0f)).coerceAtLeast(0f) * b.width
        visible = if (full > 0) (shown / full).coerceIn(0f, 1f) else 0f
    }
    return Focus(eligible && Videos.winner() == key, !eligible, measure)
}

/**
 * Plays [url] (looping) while [active]; volume follows the sound switch. Stopped while [held] (covered,
 * in the background, not its turn), it goes on at that moment next time - also in another player of the
 * same url (feed -> a post's screen / big view and back). Gone from view (scrolled away, another medium more
 * visible), it starts over, like on Instagram. [hls]: the adaptive stream, played instead of [url] where it works
 * ([url] stays the key for the position).
 */
@Composable
private fun rememberTrack(url: String?, active: Boolean, held: Boolean, audible: Boolean, hls: String? = null): ExoPlayer? {
    val context = LocalContext.current
    val p = remember(url, hls) { url?.let { player(context, it, hls) } } ?: return null
    val was = remember(p) { booleanArrayOf(false) }                     // it was playing
    val now by androidx.compose.runtime.rememberUpdatedState(active || held)
    DisposableEffect(p) {
        // closed while playing (a post's screen -> feed): the feed goes on at this moment; gone before the effect
        // below saw it stop (a fast scroll): from the start
        onDispose { if (was[0]) Videos.positions[url!!] = if (now) p.currentPosition else 0L; p.release() }
    }
    LaunchedEffect(active) {
        if (active) Videos.positions[url!!]?.let { if (kotlin.math.abs(it - p.currentPosition) > 300) p.seekTo(it) }
        else if (was[0]) Videos.positions[url!!] = if (held) p.currentPosition else 0L
        was[0] = active
        p.playWhenReady = active
    }
    LaunchedEffect(active, audible, Videos.soundOn) { p.volume = if (active && audible && Videos.soundOn) 1f else 0f }
    return p
}

@OptIn(UnstableApi::class)
@Composable
fun VideoPlayer(url: String, thumb: String?, playing: Boolean, modifier: Modifier = Modifier.fillMaxSize(),
                /** the post's own sound: plays instead of the video's sound */
                soundUrl: String? = null,
                /** a preview (making a post, report #65): always muted, taps go to what's around it */
                preview: Boolean = false,
                /** the video's adaptive stream (server/hls.py), [url] is the fallback */
                hls: String? = null,
                /** only the sign in the corner switches the sound (the feed, like Instagram), else a tap anywhere on it */
                soundButton: Boolean = false) {
    var firstFrame by remember { mutableStateOf(false) }
    var failed by remember(url, hls) { mutableStateOf(false) }
    val focus = mediaFocus(playing)
    val active = focus.active
    val video = rememberTrack(url, active, focus.held, audible = soundUrl == null && !preview, hls = hls)!!
    rememberTrack(soundUrl, active, focus.held, audible = true)
    DisposableEffect(video) {
        // a stream's first error only switches to the file (setUp); an error of the file: it can't play here
        var spare = if (hls != null && VideoStreams.source(url, hls) == hls) 1 else 0
        val listener = object : Player.Listener {
            override fun onRenderedFirstFrame() { firstFrame = true }
            override fun onPlayerError(error: androidx.media3.common.PlaybackException) {
                if (spare > 0) spare-- else failed = true
            }
        }
        video.addListener(listener)
        onDispose { video.removeListener(listener) }
    }
    Box(modifier.clipToBounds().then(focus.measure).then(if (preview || soundButton) Modifier else Modifier.clickable { Videos.soundOn = !Videos.soundOn })) {
        AndroidView({
            (android.view.LayoutInflater.from(it).inflate(com.momentum.app.R.layout.video_player, null) as PlayerView)
                .also { v -> v.player = video }
        }, Modifier.fillMaxSize())
        if (!firstFrame && thumb != null) RemoteImage(thumb, Modifier.fillMaxSize())
        if (failed) VideoFailed()
        if (!preview) SoundBadge(Modifier.align(Alignment.BottomEnd), soundButton)
    }
}

/** A video this phone can't play (report #70): said in words (= VideoFailed in web/src/ui/video.tsx). */
@Composable
private fun VideoFailed() {
    androidx.compose.foundation.layout.Column(
        Modifier.fillMaxSize().background(Color(0x99000000)).padding(24.dp),
        verticalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(10.dp, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        PixelIcon("ui_video", 32.dp, alpha = .8f)
        Text(LocalStrings.current.videoUnplayable, style = T.small.copy(color = Px.Text),
            textAlign = androidx.compose.ui.text.style.TextAlign.Center)
    }
}

/**
 * A post's sound over photos or text: plays while this area is the most visible medium. [content]
 * is the area itself (a tap toggles the sound; [soundButton]: only the sign in the corner, as VideoPlayer).
 */
@Composable
fun SoundArea(url: String, modifier: Modifier = Modifier, soundButton: Boolean = false, content: @Composable () -> Unit) {
    val focus = mediaFocus(playing = true)
    rememberTrack(url, focus.active, focus.held, audible = true)
    Box(modifier.then(focus.measure).then(if (soundButton) Modifier else Modifier.clickable { Videos.soundOn = !Videos.soundOn })) {
        content()
        SoundBadge(Modifier.align(Alignment.BottomEnd), soundButton)
    }
}

/** The sound switch's sign in the corner; [button]: it switches the sound itself, taking taps in a bigger place than it
 *  looks. */
@Composable
private fun SoundBadge(modifier: Modifier, button: Boolean = false) {
    Box(modifier.then(if (button) Modifier.clickable(remember { androidx.compose.foundation.interaction.MutableInteractionSource() },
        indication = null) { Videos.soundOn = !Videos.soundOn } else Modifier).padding(10.dp)) {
        Box(Modifier.clip(RoundedCornerShape(10.dp)).background(Color(0x66000000)).padding(5.dp)) {
            PixelIcon(if (Videos.soundOn) "note" else "ui_muted", 14.dp, alpha = .9f)
        }
    }
}

/** "♪ title" under a post with a sound. */
@Composable
fun SoundLabel(title: String, modifier: Modifier = Modifier) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        PixelIcon("note", 14.dp, alpha = .8f)
        Spacer(Modifier.width(6.dp))
        Text(title.ifBlank { LocalStrings.current.originalSound }, style = T.small.copy(fontSize = 12.sp, color = Px.Text),
            maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}
