# Momentum – notes for agents

Read this first. It's the shared memory between agent sessions: what the product is, how the
repo works, the rules we keep, and how to ship. **Update it when you learn something future
agents need** (keep it short; facts that are in the code or in git don't belong here).

Talk to the user in **German**. Code, comments and commit-style texts are English.

## What it is

A habit-momentum app with a retro pixel-art look. Accelerators (rules that raise the momentum
when tapped) and decelerators (lower it), a daily decay, an adaptive daily limit, vehicles as
milestones, and an Instagram-like social layer (feed, posts with photos/videos, chats, groups,
group rules, challenges, leaderboards). Bilingual DE/EN, dark pixel style
(fonts Silkscreen + Pixelify Sans, sprites from `pixelart/`).

## Clients: Android app + iOS PWA, always in parity

| | Android | iOS (and any browser) |
|---|---|---|
| Where | `android/` (Kotlin, Jetpack Compose) | `web/` (PWA: Vite + TypeScript + Preact) |
| Served | Google Play (`com.scriptum_zeta.momentum`) | `/app/` (install via Safari → "Zum Home-Bildschirm") |
| Tests | `server/tests` + emulator check | `web/` unit tests (Vitest) + e2e (Playwright, WebKit/iPhone) |

**Parity rule:** every user-facing feature or fix lands in **both** clients in the same
change, with tests on both sides, and both are deployed together by `deploy/deploy.sh`.
Platform-only things are listed here and nowhere else:

- Android only: in-app updates from Play (`data/PlayUpdate.kt`: offer + "restart" bar; must-update = play-release.yml
  input `mandatory`, priority 5 -> `UpdateScreen`), home-screen widgets (also the to-do extension's; `widget/KeepWork.kt` keeps one dormant WorkManager job - without unfinished work WorkManager toggles a receiver, Android re-updates every widget, their jobs toggle it back: an endless loop, so never `cancelAllWork()`), CameraX in-app camera, Media3 on-device video
  compression, WorkManager background checks, volume-key sound toggle; calls: the phone's ringtone, full-screen
  CallStyle ringing over the lock screen (FCM), the speaker switch, screen off at the ear, CallService (background).
- PWA calls: 8-bit tones from Web Audio (`calltones.ts`), no speaker switch, rings only while open (else a Web Push).
- The **admin app** (`android/admin`, own APK at `/admin.apk`, no PWA): reports, statistics,
  storage + its limit. Not part of the parity rule.
- PWA substitutes: camera/gallery via the system file picker; images shrunk in a canvas before
  upload, videos uploaded as they are (the server re-encodes them); voice via MediaRecorder;
  notifications only for the installed PWA (iOS ≥ 16.4) – real-time needs Web Push (open topic).
- Texts: `web/src/strings/strings.gen.ts` is generated from `Strings.kt` (`npm run strings`);
  never edit it by hand – change `Strings.kt`, hand-written exceptions live in `manual.ts`.

## Repo map

```
server/        Quart API (async SQLAlchemy, SQLite), MinIO blobs, ffmpeg via imageio-ffmpeg
  app.py         app factory, auth, rules, settings, version gate (426), state endpoints
  service.py     momentum state, triggers, undo, vehicles (VEHICLES), challenge credit
  momentum.py    pure rule math; milestone ladder (LADDER, milestone(), vehicle_index())
  limits.py      adaptive daily limit (rate doubles > .75, halves < .25; 1000..12800; start 1000)
  community.py   subscriptions/copies of rules (chain_copy, remove_copies…), group rules, bulk endpoints
  challenges.py  group challenges, rewards → credit
  chat.py        DMs/groups, mentions, mute, replies, group search/ranking, encryption switch + members' keys
  calls.py       voice/video calls: live calls in memory, websocket /api/calls/ws (ringing + WebRTC signals), TURN logins
  e2e.py         end-to-end encryption: keys/backup endpoints, envelope checks, encrypted media uploads
  social.py      users, follows, notifications, leaderboards
  posts.py       feed, posts, comments, sound, text overlays, pagination (page_args)
  media.py       images → 1080 px WebP + 480 px thumb, video ≤ 720p, audio clips
  overlay.py     text on photos/videos burned in at posting (font server/fonts/pixelify_bold.ttf)
  deezer.py      song search + 30 s previews for post sounds (proxied: no CORS, links expire)
  places.py      place search for a post's location (OpenStreetMap via Photon)
  linkpreview.py chat link previews: fetches a page's title / description / picture safely (SSRF-guarded)
  extensions.py  extensions: catalog (cards with covers), download / on-off, their tabs, their data in their own format (shipped_extensions/)
  tablayout.py   the player's tabs (Settings.tabs): bar places, groups, hidden tabs; the tab icon library (tab_*)
  stories.py     stories (24 h, seen marks), highlights, archive
  series.py      the own momentum per day over a week / month / year (GET /api/momentum/series; Android's history widget, widget/HistoryWidget.kt)
  moderation.py  content filter for post / story / profile pictures (local ONNX model from nsfw_model.py)
  triggers.py    profile rules tapped with a post's slide / a story (≤5 per slide, ×1..10)
  db.py          models + migrations (_add_missing_columns, _migrate_data with config flags)
  admin.py       `python -m server.admin …` (reports, report-done, report-status, grant, step, rate, recompute)
  adminapi.py    /api/admin/* for the admin app (accounts with `User.admin`)
  storage.py     storage by category, the storage limit (MeteredStore wraps the blob store; 507 when full)
  security.py    login lockout (LoginFailure), client IP behind nginx (X-Real-IP), TOTP for admin logins
  tests/         pytest, in-memory blobs; must stay green
android/       app (ui/*.kt screens, AppViewModel, data/, widget/); strings in ui/Strings.kt (DE+EN)
               admin/ = the admin app (Compose, own module; `gradlew :admin:assembleDebug`)
web/           the PWA (see web/README.md)
pixelart/      generate.py → pixelart/out (sprites, icons, banners); both clients use these
deploy/        deploy.sh, Dockerfile, compose, nginx config copies
docs/SPEC.md   the original (German) product spec
```

## Product rules that are easy to break

- Momentum is whole numbers: accelerators round up, decelerators/decay round down.
- Extension momentum (2026-12-20, permission "momentum", `POST /api/extensions/<id>/gain`, `service.gain`): an event of kind
  "acc" WITHOUT a rule plus `Event.ext_id` - so the limit (`limits.LIMITED`), the decay's day gains, the limit's average and
  the history's undo count it like a tap, and old apps show it as one; the history carries `via` (the extension's name:
  "durch To-do", `viaExtension`). Don't give it a kind of its own (every kind-keyed place would need it, old apps too).
- Milestones double: `milestone_step` (default 1000) × 0,1,2,4…512,1000,2000 → 13 vehicles,
  hyperspace at 4,000,000 (`momentum.LADDER`, sent to clients as `vehicle.milestones`,
  `reached_at`, `next_at`, `hyperspace_at` – clients must not compute thresholds themselves).
- Daily limit = adaptive rate; only "Wettbewerb" (daily limit on) players count. Limit off =
  free score, ranked value paused.
- Subscribed rules are read-only linked copies; they disappear when the root is deleted or
  made private (a group's own private rule keeps member subscriptions). Linked idle chains
  share visibility. A subscription's `public` in the state = "shown in my profile".
- Challenges only use group rules; their subscriptions are locked while participating.
- Nobody has the same rule twice: rules are the same when their links lead to the same origin
  (`community.origin_of`); a second way (person / group) is refused or reused. Real copies are own rules.
- "Hyperraum/Hyperspace" as a standalone word gets the animated gradient (never in usernames); tapping it
  opens the lore screen. "Ultra-Hyperspace" shines golden only for viewers with hyperspace; its banner
  (`ultrahyperspace`, 16M = `momentum.ultra_at`, `user.ultra`) is secret: not listed until unlocked.
- Every list is virtual / infinite-scrolled with server pagination.
- Blocks (`db.Block`): either direction hides everything - go through `social.is_blocked` / `block_ids`
  (used by `community.can_view`, `connected`, search, comments, DMs) when adding new social features.
- Rule times: `reset_days` / `idle_days` are 0..365 in `reset_unit` / `idle_unit` ("d" or "h").
- Time zones (2026-12-14): `Settings.timezone` follows the phone (the apps send `X-Time-Zone`, `timezone_auto`) until the
  player picks one by hand; it sets the decay, the rules' days, the history, chat times. Berlin days for everyone: the daily
  limit (owner's call: it restarts for all at 0:00 Berlin; `limit.resets_at`, shown in the player's time - `limitReset` in
  `web/src/chattime.ts` = `ui/ChatTime.kt`), "today" rankings, challenges, the report bonus, the post cap, the Nine.
- Bottom sheets never reach the top edge (report #82): `sheetMaxHeight()` / `SHEET_MAX` in ui/Community.kt = `.sheet`
  max-height in web/src/ui/theme.css - a new ModalBottomSheet caps its content with it.
- Tabs are the player's own (since 2026-11-18 d; `server/tablayout.py`, `web/src/tablayout.ts` = `data/TabLayout.kt`,
  Settings -> Tabs = `TabsEditor.tsx` / `ui/TabsEditor.kt`): up to 5 places in the bar, each a tab or a group (page
  `group:<id>`, a tab menu at the top like the profile's: names / icons / both, never cut off - it slides; `TabGroup.tsx`
  = `ui/Tabs.kt`), unplaced tabs are hidden, the profile always stays (the settings live there). Pages: one per place,
  the election's right before the profile's (`pagesWith`). Go to a tab with `nav.showTab` / `showTab` (it finds its group;
  false = hidden: just push the screen). Extension tabs are `ext:<extension>:<tab>` from the manifest's `tabs` (icons
  only from the white `tab_*` library, `pixelart/tab_icons.py`, `meta.tab_icons`); switching one on does NOT place its
  tabs (they wait in "hidden"; the catalog card points there). Android apps <= 916548 still read API 1's `tab`.
- No home tab (since 2026-11-18): the own profile is the main page and the start tab. It carries what the home tab had: the notes (`MyNotes`: confirm address,
  notifications off, election), today's numbers on the competition card, the WHOLE history in its history section
  (undoable; state's latest 30 + `GET /api/events?before=<id>`) - `web/src/screens/Me.tsx` = `ui/Me.kt`. The
  competition card swipes through all vehicles (not reached = black silhouette + "ab X Momentum"; profile `milestones`
  / `banners`), the decay card in the rules tab has the thunder cloud (missed days). Settings are a menu of pages one
  level deep (`{r: "settings", page}` = `Route.Settings(page)`), each page with fields has its own save button.
- Videos keep at most 60 s (`media.VIDEO_MAX_SECONDS`, x264 preset medium; report #69, was 30 s); Android's camera
  and compression stop at 60 s too. Raw uploads up to 200 MB (`MAX_CONTENT_LENGTH` = nginx `client_max_body_size`).
- Video streams like Instagram (`server/hls.py`): the upload's H.264 MP4 (`Media.key`, max 1.5 Mbit/s, 30 fps) plays at
  once; then a background job (real server only, niced ffmpeg, ~3.4x the video's length on the 2 cores) makes post /
  story videos an HEVC HLS ladder (720/480/360p, one fMP4 per rung addressed by byte ranges, `Media.hls_key` /
  `hls_files`) -> `media_json` `hls`. Clients play `hls` where possible; one failed stream switches every video to its
  `url` until the app restarts (Android's Chrome says it plays HLS but fails on these HEVC streams) - `videoSrc` /
  `streamFailed` in ui/video.tsx = `VideoStreams` in ui/Video.kt; every new `<video>` / VideoPlayer of a post / story
  must pass it. Android: a player that isn't playing buffers only 3 s (`PrefetchLoadControl`), 200 MB
  disk cache. Deleting media must go through `posts.delete_media_blobs` (it drops the stream files too); a replaced
  `Media.key` needs `hls.forget`. Tests / e2e server: `hls.encode_all` (`POST /api/test/streams`).
- Stories can be shared into chats (share kind `story`): every reader must be allowed to see the story
  (`stories.story_visible`: author's privacy, blocks, 24 h or a highlight). Answers / quick reactions are DMs
  with the story attached (`/api/stories/<id>/reply`, needs `connected`).
- Typing / recording indicator: `chat.set_typing` (in memory, ~6 s), clients ping
  `/api/conversations/<id>/typing` every 3 s while typing / recording; shown in the chat and the chat list.
- Photo stories run 5/10/15/30 s (`Story.duration`), video stories as long as the video; a story's sound part is
  that long but at most 30 s (`storySoundMs`; it loops), a post's sound part 5-30 s, both picked with a range bar
  (`clampRange` in `web/.../Feed.tsx` = `PostScreens.kt`).
- Rules in the feed: a personal rule that becomes public gets a post (kind "rule", `Post.rule_id`), a change
  moves it up again (`Post.bumped_at`, the feed's order), private / deleted removes it - call
  `posts.sync_rule_posts` (with the ids that were public before) after every change of a player's rules.
  Rule posts stay out of the profile grid and post count.
- Rankings `?period=today` ("24h" = old apps, same meaning): by the sum of `Event.delta` since 0:00 Berlin
  (`social.deltas_24h`), rows get `delta`; label "Heute"; Android also has ranking widgets for it
  (GroupDeltaWidget, FriendsDeltaWidget).
- The feed is like Instagram's (since 2026-12-05): a tap on a post (photo, video, rule tile) opens nothing - no big view,
  no detail screen; a double tap on its media likes (never unlikes; `isDoubleTap` in `web/src/comments.ts` = `CommentLogic`
  in `ui/Comments.kt`; a tap a button takes - sound, trigger pills, the cover's "show", "Regel ansehen" - doesn't count);
  the sound switches only with its corner button (`soundButton` on VideoPlayer / SoundArea; elsewhere a tap on the player
  still does). The comment icon / "view all comments" open a bottom sheet (`openComments` / `CommentHost` in
  `web/src/screens/Comments.tsx` = `CommentSheets` / `CommentSheetHost` in `ui/Comments.kt`: an overlay in the main
  screen, not a Dialog; 72 % high, the whole height dragged up or while typing; my avatar in the input row; navigating
  anywhere closes it). Not a cover layer: a feed video behind it plays on. The `post` route (profile grid, activity,
  shared posts) shows the same card; `comments` opens its sheet at once (activity about a comment, push
  `?open=post:<id>:comments`).
- Posts stay editable by their owner (since 2026-12-07, `PUT /api/posts/<id>`: text, a post's place / tags, `comments_off`,
  `pinned` - at most `posts.MAX_PINNED`, first on the profile's first page only; rule posts can't be edited). Menu:
  `PostCard` in screens/Feed.tsx = ui/Feed.kt, the edit sheet `EditPostSheet` (Feed.tsx = PostScreens.kt). Deleting a
  post / story asks once more. The composer asks before throwing a draft away (`guardLeave` / `nav.leave` in nav.ts =
  `BackHandler` in ui/Compose.kt); a story composer shares up to 10 at once (one `POST /stories` each, the sound part
  uploaded per story); the pixel filter (`PIXEL_LEVELS` + `pixelate` in ui/media.tsx = data/ImageShrink.kt) uploads a
  PNG as it is (`asIs`). Story viewer: pull down closes, sideways = next / previous person.
- Exactly one medium plays: the most visible one on the topmost layer. Full-screen layers over the screens
  (story, big view) register as covers (`CoverLayer` / `useCoverLayer` in ui/Video.kt, ui/video.tsx); a new
  full-screen viewer must do that too, or its media plays together with the feed's (reports #38, #42).
  Scrolled out of view (or beaten by a more visible one) a medium starts over next time, like Instagram; only held
  (covered, background, `playing` false) it goes on at that moment, also in another player of the same url
  (`useTrack` / `rememberTrack`; e2e `video.spec.ts`).
- Chat photos and videos: after 14 days (`chat.CHAT_IMAGE_DAYS`) an hourly job keeps only the 480 px thumb / a video's still (`Media.archived`); messages carry `expires_at` / `archived`, clients show the countdown. A single one is a 240 px square, cut to fit (owner's call 2026-11-05, undoing report #68: `CHAT_MEDIA` in `web/src/chatphoto.ts` = `CHAT_MEDIA_DP` in ui/Chat.kt); videos never join a photo collage. Chat videos: plain chats through `/api/media` (the server re-encodes); encrypted ones are shrunk on the phone to 720p / 2 Mbit/s / 60 s (`web/src/chatvideo.ts` with mediabunny, lazily loaded, needs WebCodecs = `data/ChatVideo.kt` with Media3), else sent as they are up to `e2e.MAX_VIDEO`; Android apps older than `clients.CHAT_VIDEO_APP` get the still as a photo (`chat.chat_media_json`). Playwright's WebKit on Windows plays no `blob:` video - encrypted video e2e runs in Chromium. Messages show their time and day separators in the player's time zone (`web/src/chattime.ts` = `ui/ChatTime.kt`).
- iOS Safari once drew a card's animated banner canvas over everything on it (frame, badge, numbers): momentum cards use `.banner-card` (own compositing layers). The PWA blocks the browser's long-press menu (main.tsx).
- The limit info shows where tomorrow's rate is heading (`limits.status`: today_average, next_cap).
- A day's first server state with a limit other than the day before's (`limit.prev_cap`) shows a sheet "higher / lower"
  (`web/src/limitnews.ts` = `data/LimitNews.kt`, stored `limit_seen_day`; competitors only, not on a fresh install, not
  for a provisional limit). It waits for the what's-new sheet: popups that both want the screen come one after the other.
- The limit's average counts only competing players who tapped an acc/dec themselves that day (not automatic
  idle taps, not the decay, not undone taps) - `limits.average_growth`; but a counted player's growth includes their
  automatic taps (`net_by_user`, owner's call 2026-11-05); `UserActivity` is admin statistics only.
- Limit used up: an accelerator with an active automatic (idle_days + idle_rule, not paused) can still be tapped by
  hand - +0, it only restarts the idle time (`service.guards_idle` = `logic.ts guardsIdle` = `AppViewModel.guardsIdle`).
- Tap effects (`web/src/tapfx.ts` = `ui/TapFx.kt`, `LimitBar` in screens/Rules.tsx = TapFx.kt): the daily-limit bar fills
  live in quarter-segment steps; it shakes (CSS `.limit-shake` = `TapFx.SHAKE`) and ticks only for a real tap (`limitTap` =
  `vm.limitKick`, set by the tap; full / refused = the hard orange shake) - server values, undos, coming back just settle.
  PWA vibrations go through `haptic()` (the haptics setting); reduced motion = no shake, a quicker fill.
- New kinds of chat lines (`Message.kind`) or activity (`Notification.kind`) would show wrongly in Android apps that
  don't know them yet (an Android release only comes on request): list them in `server/clients.py` with the
  versionCode from which Android shows them; older apps don't get them (the PWA always does).
- Group chats show member lines (`member_join/_add/_remove/_leave`, `Message.target_id`, `chat.member_line`);
  texts in `web/src/lines.ts` = `ui/Lines.kt`. Admins remove members (`DELETE /conversations/<id>/members/<username>`).
- Subscribing to a person's rule / following their decay (also a group doing it) notifies the owner (`sub_rule`,
  `sub_decay`, `Notification.rule_id` / `group_id`, `social.notify_once`); a group's own rules don't.
- Links in user text are tappable (`web/src/links.ts` = `ui/Links.kt`, used by MentionText).
- Chat link previews (`server/linkpreview.py`, clients `web/src/linkpreview.tsx` = `ui/LinkPreview.kt`): the sender's app
  asks `GET /api/link-preview?url=` while typing (the server fetches: public addresses only, pinned IP, redirects
  re-checked; cached in memory) and sends the preview along - plain chats `Message.link` (checked by `clean_link`),
  encrypted ones inside the envelope body (`"l"`). Readers fetch nothing; clients show it only for a link in the text
  (`shownLink`), the host from that link. The e2e server fakes previews for example.com (`testserver.test_link_preview`).
- iOS PWA: photos from the front camera via the file input come unmirrored - `pickFiles` mirrors them like the preview
  (EXIF lens "front camera"), = Android's camera. Sounds are always uploaded as audio (a picked video otherwise
  becomes a video and the story / post refuses it).
- Filing a report gives 1 % of today's limit (`service.report_bonus`, event kind "report", no rule): counts
  against the limit (`limits.LIMITED`), shows in the own history, never in the profile.
- Android: avoid full-screen Compose `Dialog`s with controls at the bottom - on Android 15+ their window
  starts below the status bar but lays out full height, so the bottom gets cut off (reports #31/#34/#35).
  Use an overlay layer in the screen instead.
- Vehicle sheets have 8 frames of 64x32 (`generate.py FRAMES`, 80 ms each: `web/src/gfx/vehicles.ts` = `ui/VehicleFx.kt`
  FRAMES / FRAME_MS; widgets use frame 0; the landing page `server/landing.html` animates them in CSS - `steps(8)`,
  checked by `test_api.py`). Effects around the sprite (dust, exhaust, headlights at night, contrails,
  afterburner, engine trails, glint) live in those two files (`VEHICLE_FX`, art-pixel coordinates); `vehicleSpeed`
  scrolls the banner / scene (`drawBanner(..., speed)` = `BannerBackground(speed)`), `bannerNight` switches the
  lights on. Banner extras (rays, fog, heat, water, bolt, lava, aurora, disc, galaxy, traffic) are the `EXTRAS`
  table in both; a new banner gets its line there too. The PWA draws the vehicle on its own canvas (`VehicleSprite`,
  `PAD` around it), Android draws past the sprite's bounds (the card clips).
- One of the Nine (`server/nine.py`): nine titles, one holder each - eight counted from the data (tables cached
  10 s, ties to the older account), the Larper elected (`Election` / `ElectionVote`; opens on the 1st and whenever
  vacant, closes after its day once 10 voted; `nine.ensure` runs lazily from state / nine requests). `User.posts_total`
  counts posts + stories forever (the Clown), `posts_today` caps them at 100 a day. Profiles carry `titles`, the
  state's user `election`. Clients: `web/src/screens/Nine.tsx` = `ui/Nine.kt` (hand-drawn 8-bit critters, 20x20, 8 frames
  of 120 ms, `nine_<key>/sheet.png` from `pixelart/nine.py`: flat colours, shade on the right edge, no outlines;
  title screens on hidden banners `nine_<key>`, the rankings' "The Nine" tab, the card on the own profile; the election is an
  extra bottom tab with the animated Larper only while it runs: `nav.tabsNow()` = `Tab.Election`); texts `nineName/nineLore/nineHow/nineUnit` in Strings.kt. A new title = KEYS + a creature + texts +
  a theme + `NINE_COLORS` on both sides. Hermes (most implemented reports) replaced the old King of Reporters badge.
  The title screen closes with a pinned X or a tap on the free space (taps in its cards don't).
- Content filter (`server/moderation.py`, model pinned in `nsfw_model.py`, baked into the Docker image; locally
  `python server/nsfw_model.py` -> `.cache/models/`): every /api/media photo / video gets `Media.nsfw` (video: a frame
  every 2 s). Posts / stories refuse >= `BLOCK` (422), `FLAG`..`BLOCK` get a pixel cover (`cover_key`, made when attached)
  -> `media_json` `sensitive` + `cover`, `thumb` = cover; clients cover it until tapped (`SensitiveCover` in
  `screens/media.tsx` = `ui/Sensitive.kt`; a new full-size media view must use it). Profile / group pictures refuse
  from `FLAG`. Admin app tab "Prüfen" (`/api/admin/flagged`: ok / keep / remove). Chats and texts aren't filtered.
  Tests: off unless `create_app(moderator=...)`; `ColorModel` (cyan = refused, magenta = covered) in tests + e2e server.
  Android apps older than `clients.MODERATION_APP` (897_050; the APK 897_163 of 2026-11-04 has it) get only the cover.
- Content reports ("Melden", Google Play's UGC policy; `server/contentreports.py`, model `ContentReport`): others' posts,
  comments, stories, chat messages, profiles, groups (`ContentReportSheet` in `web/src/screens/ContentReport.tsx` =
  `ui/ContentReport.kt`; admin app tab "Meldungen" `admin/ContentReports.kt`). Not bug reports: no `report_bonus`, never to
  GitHub. Only what the reporter may see, one open report per reporter + target, `MAX_PER_DAY`. The snapshot (text +
  small-picture copies under `reports/content/`, admin-only) survives deletion; encrypted messages: the reporter's app
  sends the opened text (`plain_text`) and the opened photo as an upload (`media_ids`). Admin "remove" goes through
  `delete_posts` / `delete_comments` / `delete_stories` / `chat.delete_messages`; handled reports go after `KEEP_DAYS`
  (archive loop). New kinds of user content need a target there and a "Melden" entry in both apps.
- Pixel look everywhere: no rounded Material checkboxes/arrows – draw controls on a pixel grid
  (Android: `ui/PixelControls.kt`).
- Rule names on the rule cards stay on one line and slide when too long (`SlidingText` in ui/components.tsx =
  ui/Components.kt) - never wrap (owner's call, report #73, undoing 2026-11-29's two lines).
- Emojis are always pixel art: `pixelart/emoji.py` turns Twemoji into 18×18 sprites and builds two fonts
  (`res/font/pixel_emoji.ttf` = CBDT for Android, `pixelart/out/emoji/pixel_emoji.woff2` = COLRv0 for the PWA) plus
  `out/emoji/emoji.json` (picker data) and `sheet.png` (server: `server/emoji.py` burns emojis into overlays). Android:
  `Fonts` (Theme.kt) chains the app fonts with the emoji font (API 29+; `MomentumApplication`), EmojiCompat's auto-start
  is removed in the manifest. PWA: `"Pixel Emoji"` is the last family of every font stack in theme.css - keep it there in
  new `font-family` declarations. Exception: the "system font" setting shows the phone's own emojis (`.user-text.system`,
  `Fonts.system`, also in the picker). `generate.py` empties `pixelart/out/` - rerun `emoji.py` (or `git checkout
  pixelart/out/emoji`) after it; after changing the pixelizing delete `pixelart/cache/sprites.pickle`. A rule icon may be one emoji (`emoji.is_emoji`, clients: `isEmojiIcon` → PixelIcon draws
  text). Picker: `ui/Emoji.kt` = `web/src/ui/emoji.tsx`, `emoji = true` / `emoji` on PxTextField. Rerun the generator
  after an emoji version bump (downloads into `pixelart/cache/`, not deployed).
- Errors explain themselves: unexpected exceptions answer JSON 500 with `error` + `detail` (type and message,
  cleaned by `app.public_detail`: never SQL statements / data, paths, hosts, keys, tokens, addresses); MinIO full /
  disk reserve = 507, media store down = 503. Clients show the server's `error`; without JSON (nginx 502/503/504
  while the app restarts) they word the status (`serverDown` / `serverError`, `ApiError.fromServer` = `ApiException.fromServer`).
- Server tests: `server/tests/conftest.py` sets `MOMENTUM_START_RATE` high (the daily limit doesn't bite; limit
  tests write their own DailyCap) and turns the APK version gate off (no dependence on a local release build).
- All texts in DE and EN.
- **Changelog:** every user-facing change gets a line in `CHANGELOG.md` (root; DE + EN, same points, newest
  first, `## <date>` headings - a second release on the same day gets a suffix like `2026-11-02 b`). Both
  apps bundle the file (PWA: `web/src/changelog.ts` imports it; Android: `syncChangelog` in build.gradle.kts
  -> assets, `data/Changelog.kt`) and show the versions added since the one they ran before as a sheet on the
  main screen (`whatsNew` signal / `vm.whatsNew`; stored key `changelog_seen`); the settings open the whole list.
  Don't rename old headings: an unknown stored version shows nothing. Tests on both sides check that every
  version has as many DE as EN lines.

## Public repo and issues

The project is a **public** git repo: https://github.com/Malik-Aljazzar/momentum (`main`). Never commit
secrets (`.gitignore` lists them: `secrets/`, keystore / local.properties, `.env`); generated files
(`web/public/sprites|fonts`, `strings.gen.ts`, `precache.gen.json`, pixel-art previews, builds) stay out.
Commit messages in English. Push after every deployed change.

Reports -> issues (`server/github.py`): one issue per report, labels `bug` / `feature`, `android` / `pwa`,
`status: new|todo|done` (done = closed, back to todo = reopened), the body carries the text, the owner's note
("Task") and platform / app version / device - never the reporter's name or the screenshots. A loop every
minute sends what changed (`Report.issue_number`, `Report.issue_sync` = hash of the last sent content), one
way: the server is the truth, changes on GitHub are overwritten. Config `GITHUB_REPO` + `GITHUB_TOKEN` in the
server's `.env` (empty = off); `python -m server.admin issues` runs a round by hand; the admin API's reports
carry `issue` (the URL).

## Develop

```
docker compose up -d                       # MinIO (start Docker Desktop first)
.venv/Scripts/python -m server             # API on :8000 (prints LAN address)
.venv/Scripts/python -m pytest server/tests -q
cd android && ./gradlew.bat :app:assembleDebug
cd web && npm install && npm run dev       # PWA dev server, proxies /api to :8000
cd web && npm test && npm run e2e          # Vitest + Playwright (starts its own test server)
```

- e2e runs against the built `web/dist` – `npm run build` first. Two sessions at once: give the
  second one `E2E_PORT=8775` and `--output <scratchpad dir>` (else they share port 8765 and wipe
  each other's `test-results/`).
- Playwright mutes only headless Chromium (`--mute-audio`): headless WebKit on Windows plays a video's sound into the
  owner's headset (a 440 Hz test clip sounded like a dial tone). Test media with a sound track uses silence
  (`anullsrc`), never a tone. (WebKit on Windows has no `AudioContext` and plays no WAV, so those stay silent anyway.)

- Android SDK: `%LOCALAPPDATA%\Android\Sdk`, AVD `momentum` (headless:
  `emulator -avd momentum -no-window -no-audio -gpu swiftshader_indirect`). Verify UI changes in
  the emulator with `adb exec-out screencap -p` screenshots (1080×2400).
- **Before every deploy with Android UI changes:** install the debug APK in the emulator and tap
  through all five tabs (`adb shell input tap <x> 2238` for x = 108, 324, 540, 756, 972), then
  `adb logcat -d -b crash`. Compiling isn't enough: e.g. `BoxWithConstraints`/`LazyColumn`
  (SubcomposeLayout) inside a `height(IntrinsicSize.Min)` row crashes at runtime (happened once).
- PWA visual check: `npx playwright test tour` writes screenshots of every main screen to
  `web/test-results/tour/` (WebKit, iPhone 13) – compare them with the emulator.
- PWA in real Android Chrome: `python -m server.testserver 8785`, `adb reverse tcp:8785 tcp:8785`, open
  `http://localhost:8785/app/` in the emulator's Chrome; inspect it with Playwright `connectOverCDP` after
  `adb forward tcp:9222 localabstract:chrome_devtools_remote`. UI tests should check sizes, not only "loaded"
  (feed photos once loaded fine but sat in a 0 px box).
- Large edits: small Python patch scripts in the session scratchpad that assert each
  `old` snippet exists, then replace (avoid bash heredocs containing quotes – write the script
  with the Write tool).
- The project is **not** a git repo: there's no undo. Look before deleting or overwriting.

## Ship

**Android releases only when the user explicitly says so** - since 2026-11-29 only as a Play AAB ("Play Store" below).
`bash deploy/deploy.sh` deploys server + PWA: builds the PWA, uploads to `sz-dev-environments:/opt/momentum`,
`docker compose up -d --build`. Run all tests first. Website APKs older than the farewell build get HTTP 426 (background
GETs exempt; "Play Store" below).
CI/CD: GitHub Actions `ci.yml` (tests on push/PR) and `play-release.yml` (manual: signed bundle -> Play track,
notes from the newest CHANGELOG section); secrets and the Play service account: `docs/ci.md`.

- `deploy.sh` unpacks over the host's tree: files deleted in the repo STAY on the host (`/opt/momentum/server/...`) -
  remove them there by hand and `docker compose up -d --build app` (happened with the retired journal extension).
- Host details: system nginx with TLS (certbot webroot), app on 127.0.0.1:8095, SQLite in
  volume `momentum_app-data` (/data/momentum.db), MinIO internal. Ports registry: /opt/USED_PORTS.md.
- The host's disk (38 GB, shared with other projects) ran full on 2026-11-15 from old untagged images (antami CI
  pulls + our `--build`s): `/etc/cron.d/docker-prune` now prunes untagged images + week-old build cache at 04:30
  (journal tag `docker-prune`). Several rebuilds in one day (app + the promo worker's 2.5 GB image) outrun it: on
  2026-12-06 the build cache filled the disk and every upload got 507 for ~10 min - after a row of deploys run
  `docker builder prune -f` (the promo worker's deploy does it itself). `/etc/docker/daemon.json` sets log limits (50m × 3) but dockerd hasn't been
  restarted since (May 2026), so container logs are still unlimited (antami / kortex backends: GBs).
- Data migrations: add a config-flag step to `db._migrate_data`; test it on a copy of the
  production DB when it rewrites data.
- SQLite runs in WAL mode (`db._sqlite_wal`): a copy of the DB needs `momentum.db-wal` too (or
  `sqlite3 momentum.db ".backup copy.db"`). Requests run to their end when the client hangs up
  (`app.App.handle_request`): cancelled mid-query, a connection once kept SQLite locked for everyone.

## Play Store and Google sign-in

- Play build: `cd android && ./gradlew.bat :app:bundleRelease -Pplay -PmomentumServer=https://momentum.mal-zeta.de`
  -> `app/build/outputs/bundle/release/app-release.aab`, signed with the upload key (`secrets/momentum-upload.jks`,
  passwords in `android/keystore.properties` - both never in a repo / never uploaded; losing them = Play support
  ticket). Own package `com.scriptum_zeta.momentum` (com.momentum.app was taken on Play; Play Console app created
  2026-11-29); the website APK keeps `com.momentum.app` on the debug key, both can be installed side by side.
  Owner's call 2026-11-29: Android goes out **only via Play**. The Play app is public since 2026-12-04
  (https://play.google.com/store/apps/details?id=com.scriptum_zeta.momentum); the welcome page has no APK anymore.
  Website APK farewell (2026-12-10, owner's call: block them completely, send them to Play): buildType `farewell`
  (`gradlew :app:assembleFarewell -PmomentumServer=https://momentum.mal-zeta.de`; debug key like the old website APKs, so
  it installs over them) shows only `ui/Farewell.kt` (Play button + the recovery key, no pushes / calls / background
  checks). Uploaded by hand as `/opt/momentum/apk/app-release.apk` + its `output-metadata.json` (versionCode 948820):
  older website APKs get 426 and their update screen downloads it from `/app.apk` (`app.latest_app`, meta `update_url`).
  Once no website APK calls anymore, remove `/app.apk`, the gate and the `./apk` volume.
  Play's reviewers log in as `playreview` (user 17, `momentum+playreview@scriptum-zeta.com`, confirmed, daily limit
  off; password only in the Play Console "Anmeldedaten") - keep that account working. Firebase: release builds (= Play) read
  `app/src/release/google-services.json` (new project `momentum-4759c` in the company's Google account, only the Play
  package - a release build without `-Pplay` fails there, on purpose); debug builds still read
  `app/google-services.json` (old `momentum-df519`, wrong account, also what installed website APKs use) until
  `com.momentum.app` is added to the new project. `BuildConfig.PLAY`: sends `X-App-Channel: play` (the server's APK version gate skips it), the update
  screen opens the Play page. targetSdk 36 (Play's minimum since 08/2026), AGP 8.10.
- Legal pages `/legal` (`/privacy`, `/terms`, `/delete-account`, `/delete-data` redirect to its anchors), `server/legal.html`
  (`#delete-data` lists the apps' real in-app deletion paths for Play's data safety form - keep it true); the
  operator block comes from `MOMENTUM_OPERATOR` in the server's `.env` (`
` = new line). Linked in both apps' settings
  and under the login button (accepting the terms).
- Sign in with Google (`server/google.py`): a Google account is identified by `User.google_sub`; its address is
  `User.google_email`, shown only, never a login - `User.email` stays the password accounts' login. A Google account's
  FIRST sign-in links it to the password account with the same address if that one confirmed it and Google says
  `email_verified` (owner's call 2026-11-30, `account_for`); else it's a new player (unconfirmed = separate accounts). Google-only accounts have `password_hash == ""` (no password login, no
  password section). Android: Credential Manager -> `POST /api/auth/google`; PWA: redirect flow
  `/api/auth/google/start` -> callback -> `/app/#token=…` (no popup: breaks in the iOS home-screen app). Config:
  `GOOGLE_CLIENT_ID` (web client; also Android's serverClientId) and `GOOGLE_CLIENT_SECRET` in `.env`; empty = no buttons.
  Android needs an Android OAuth client (package + SHA-1) in the same Cloud project `momentum-4759c` for the key that
  REALLY signs the installed app: Play's APKs carry `2C:BC:82:40:AC:96:A9:C4:1C:04:B9:CF:98:67:9E:54:0F:82:5D:28`, not
  the console's top "App-Signaturschlüssel" `F5:86:4F…` (key upgrade 2026-11-29) - check with `adb shell pm path` +
  `apksigner verify --print-certs`. A missing one shows only in logcat (`Auth.Api.Credentials`:
  `UNREGISTERED_ON_API_CONSOLE` -> `[16] Account reauth failed`), and Credential Manager reports it as a *cancel*.

## User reports

Users file bug reports / feature requests in the app. Status: **new → todo → done**, set by the owner
in the admin app.

- **Only implement `todo` reports**, then mark them done. Their `note` holds the owner's (reworded) task.
- **`new` reports are off limits** unless the user explicitly says so for that report in the chat; then
  reword it into a clear task (`note`), set it to `todo` and implement it.

```
ssh sz-dev-environments "cd /opt/momentum && docker compose exec -T app python -m server.admin reports"        # todo (new|done|all)
ssh sz-dev-environments "cd /opt/momentum && docker compose exec -T app python -m server.admin report-done <id>"
ssh sz-dev-environments "cd /opt/momentum && docker compose exec -T app python -m server.admin report-status <id> todo"
```

Screenshots are linked as `https://momentum.mal-zeta.de/media/…` – download and look at them.
Fix in both clients, deploy, then mark done.

## Admin app and storage limit

`android/admin` talks to `/api/admin/*`; access needs `User.admin` (`python -m server.admin grant <username>`,
which prints the authenticator key once; `totp-reset` makes a new one, `revoke` ends admin access).
Navigation (2026-12-09): home screen of pixel-art tiles (`admin/Home.kt`, scenes drawn on a grid) instead of a tab bar; `Screen.Home` -> `Screen.Tab(i)` -> details, back walks that stack (`LocalHomeBack` gives a tab's `Header` its back arrow).
The stats' "users" tile opens every player, newest account first (`/api/admin/users`, `admin/Users.kt`). Accounts that sign in
with Google minutes after a Play release and never choose a name are most likely Google's test devices (2026-12-10/11).
Update gate (2026-12-08): the admin app sends `X-Admin-Version` (its versionCode); older than the `output-metadata.json`
next to the served `/admin.apk` (deploy.sh --admin uploads both) = every `/api/admin/*` call answers 426 and the app
shows only its update screen (`UpdateGate` / `UpdateScreen` in `admin/Update.kt`; app.py `require_current_admin_app`).

Sessions (`AuthToken.scope`): "app" = game, ends after 180 days unused; "admin" = only `/api/admin/*`,
from `/api/admin/login` (password + TOTP code, each code works once), ends after 30 days. Neither works
for the other - don't let admin routes accept game tokens. Logins lock after failures (5 per account+IP,
20 per IP, 50 per account in 15 min -> 429). Report screenshots live under `reports/` (not served by
`/media`, only via `/api/admin/blob/<key>`); everything else in `/media` is public with unguessable keys.
Ship it with `bash deploy/deploy.sh --admin` (served at `/admin.apk`, not linked). The storage limit
(config `storage_limit`, default = whole disk) caps DB file + all blobs: puts past it and any POST/PUT/PATCH
while full get HTTP 507 (auth and admin routes exempt, DELETE always works). New blob uploads must go
through `app.blobs` (the MeteredStore) so they're counted; new media kinds need a category in
`storage._media_categories` and a label in `admin/Ui.kt`.

## Push notifications

`server/push.py`: a loop sends new messages / activity every ~3 s. PWA: Web Push (VAPID keys made
by the server, stored in the config table as PEM – pywebpush needs it as a `Vapid` object, a
PEM string makes every round crash) with the text in the user's language (`TEXTS`, keep in
sync with Strings.kt). Android: FCM data message = wake-up, the app runs `checkUpdates` itself
(`data/Push.kt`); WorkManager polling stays as fallback. Firebase projects: see "Play Store" above;
`android/app/google-services.json` and `android/app/src/release/google-services.json` are not in the repo (ignored since 2026-11-05: GitHub's secret scanning
flagged its API key, the history was rewritten without it); the build needs it - it stays in the main tree, copy it
into worktrees (like `local.properties`), a fresh clone gets it from the Firebase console. One service account key per
Firebase project, on the server `/data/firebase-admin*.json` (data volume, survives deploys; `firebase-admin.json` = old
momentum-df519, `firebase-admin-play.json` = momentum-4759c; locally `secrets/firebase-admin-play.json`): `FcmSenders`
tries each project for a token (SENDER_ID_MISMATCH = "foreign") and remembers which took it; drop the old key when
the website APKs are gone. Without any key the log says "Android keeps polling". Devices are bound to their login session (logout = no pushes).
Read notifications disappear: tags `chat:<id>` / `activity` (Android) and `chat-<id>` / `note-<id>`
(PWA) are cleared when the chat / activity list is opened; Android also clears what
`/api/updates` no longer lists in `unread_chats` / `unread_notifications` (read on another device).
Notifications off (but on in the app's settings): a card on the own profile (`notifyHint` in `web/src/push.ts` =
`data/Notifier.kt`: ask / denied / install (iPhone outside the home-screen app) / Android: the calls' channel off),
"not now" = 7 days (`notify_hint_until`). The e2e iPhone isn't the home-screen app: the card shows there ("install").

## E-mail: confirming the address, new password, lock (`server/mail.py`)

Sent with Microsoft Graph as the app (client credentials) from `MAIL_FROM` (momentum@scriptum-zeta.com, a shared
mailbox); the Entra app may only send as that mailbox (Exchange "RBAC for Applications": role `Application Mail.Send`
with a management scope - no Mail.Send permission in Entra). Config `MAIL_TENANT_ID`, `MAIL_CLIENT_ID`,
`MAIL_CLIENT_SECRET`, `MAIL_FROM` in the server's `.env` (empty = everything below is off);
`python -m server.admin mail-test <address>` sends a test mail. Codes: 6 digits, only their hash stored, 30 min,
5 tries, a new one per address after 60 s, 6 an hour.

- Confirming is required: new accounts at once (the confirm screen comes before the username), accounts from before
  mails were on get 14 days once (`start_deadlines`, config flag `email_confirm_since`), the apps remind them on the
  own profile. Locked meanwhile: only `app.CONFIRM_FREE`; Android apps older than `clients.CONFIRM_APP` aren't locked
  (they can't show the screen). Google-only accounts are exempt. State: `user.email_confirm` ({due, required} or null).
- New password only to a confirmed address; reset ends every session. 5 wrong passwords in a row (`LOCK_AFTER`) lock a
  confirmed account: logins answer 423 + mail the reset code, the apps open "new password". Unconfirmed / mails off:
  only security.py's 15-minute lockout. `security.clear_failures` clears only the first key of its list.
- Tests: `create_app(mail=...)` (default from env = off in tests); the e2e server keeps codes (`/api/test/mail`) and
  `newUser` confirms like a player. The test server runs with Quart's reloader: editing server code restarts it with
  an empty database.

## End-to-end encrypted chats

Scheme in `server/e2e.py` (docstring); the same code three times: `web/src/e2ecrypto.ts`, `android/.../data/E2E.kt`,
`server/tests/e2e_crypto.py` (reference + test vector). Change one -> change all, regenerate the vector
(`python -m server.tests.e2e_crypto > web/tests/unit/e2e-vector.json`, copy to `android/app/src/test/resources/`);
`test_e2e.py`, `web/tests/unit/e2e.test.ts` and `E2ETest.kt` (`gradlew :app:testDebugUnitTest`) all open it.

- P-256 key per user; the private key never reaches the server, only its backup encrypted with the recovery key
  (52 chars, shown once / in the settings). Made automatically on the first start (`startE2E` / `E2EStore.start`);
  another device is "locked" until the recovery key is typed in. Keys stay on the device on logout.
- `Conversation.e2e` (default on; direct: both switch it, groups: admins) -> plain text / plain media are refused (409);
  the switch writes a chat line (`Message.kind` e2e_on/e2e_off, not unread, no push).
- The server can't read: text (`Message.e2e` envelope, `text` empty), mentions come as `mentions` (usernames) from the
  sender, photos / voice are encrypted by the apps (`/api/media/encrypted`, `/api/media/<id>/thumb`; the server doesn't
  shrink them). Shares, reactions, who/when stay metadata.
- Pushes carry the encrypted preview (`pv`); the PWA's service worker opens it (`src/swpush.ts`, bundled into sw.js by
  `scripts/sw-plugin.ts`), Android opens it in `Notifier` (`E2EStore.previewText`).
- Tests: `create_app(e2e_default=False)` is the default for tests and the e2e server (plain chats); encrypted tests
  switch it on (`PUT /conversations/<id>/e2e`). Safety codes + key-change warnings = trust on first use per device.
- A message must fit the chat as it is now: every member with a key gets a wrapped key, and `GET /conversations/<id>/keys`
  gives `hash`, which the apps send back as `e2e.kh` - stale, a member missing or a reader gone -> 409 (`e2e.StaleKeys`),
  the apps reload the keys and send again (also photos / voice, if the chat's encryption still matches). `eph` must be a
  point on the curve (server `valid_public_key`, Android `E2E.publicKey`). The offline chat caches keep encrypted messages
  as they came (`closeMessage`), never the opened text / media keys.

## Calls (`server/calls.py`, clients: `web/src/calls.ts` + `screens/Call.tsx`, `data/Calls.kt` + `ui/Call.kt`)

WebRTC mesh (every phone to every other, `MAX_JOINED` = 8); the server only rings and passes offers / answers / ICE
over the socket `/api/calls/ws` (first message `{token, device}`; device = random id per app start, the one that
answered gets the signals). Start / accept / decline / leave are REST. Who offers: the later `seq` to the earlier one.
Every connection has an audio and a video line from the start (camera on/off = replaceTrack, no new offer).

- A call ends when < 2 are in and nobody rings (a group waits `RING_SECONDS` for members it didn't ring - muted groups
  don't ring, they see the "join" bar: `conversation.call`); then a chat line `Message.kind "call"` + `Message.call_id`
  (`call_lines`: duration / reason per viewer; texts `lines.ts callLine` = `Lines.kt`). Android apps older than
  `clients.CALLS_APP` don't get those lines - raise it to the versionCode of the first APK that has calls.
- Live calls are in memory (one hypercorn worker); a restart ends them (`close_leftovers`). Sockets gone `LOST_SECONDS`
  = left. Blocks: no calls in a blocked direct chat. Busy = in / ringing in another call.
- Pushes go out at once (`push_call`, `app.push_senders`): FCM `call` (Android rings itself; its notification is
  `FLAG_INSISTENT` = ringtone + vibration loop) / `call_end` (`missed` 0/1: stop ringing / "missed call"); Web Push only
  for ringing and missed (iOS shows every push). A web push is one short sound / buzz on an iPhone (no vibration API, no
  custom sound, no CallKit), so `sweep` sends the ringing again every `RING_AGAIN` s (`round`; the service worker shows
  each round as a new notification `call-<id>-<round>` and closes the earlier ones) - not to a session whose screen
  shows the ringing (the PWA's socket `ringing` every second while visible, `SEEN_SECONDS`).
- TURN: coturn in `deploy/docker-compose.yml` (host network, 3478 + 49160-49200/udp), `TURN_HOST` / `TURN_SECRET` /
  `TURN_IP` in the server's `.env` (deploy.sh adds them once); without them only a public STUN (direct paths only).
  nginx needs the websocket location (`deploy/nginx-momentum.conf`).
- Tests: `test_calls.py` (sockets via the Quart test client), e2e `tests/e2e/calls.spec.ts` runs in Chromium (project
  `calls-chromium`: fake camera / microphone, two pages really talk). Android: emulator + the PWA in Playwright against
  the test server works (10.0.2.2); FCM can be faked with `adb root` + `am broadcast -a com.google.android.c2dm.intent.RECEIVE
  -n com.momentum.app/com.google.firebase.iid.FirebaseInstanceIdReceiver --es type call --es call <id> ...`.

## Extensions (`server/extensions.py`, clients `web/src/extensions.ts` + `screens/Extensions.tsx` = `data/Extensions.kt` + `ui/Extensions.kt`)

Optional parts players download in Settings -> Extensions and switch on. API 1: tabs of their own (up to
`MAX_EXT_TABS`, placed by the player like any tab; the page learns which one it is from the context's `tab`) and data
in its own format (collections of JSON documents per player, checked against the manifest's JSON-schema
subset; 16 KB / doc, 2 MB / extension, `max_docs`). An extension = `server/shipped_extensions/<id>/manifest.json` +
one self-contained `index.html` (synced into the `extensions` table at start; author docs: that folder's README.md;
today only `todo`: a to-do list, one-off and recurring tasks with their own momentum (`momentum`, gain.add) that also tap the player's rules - it replaced the `daylist` on
2026-12-19 (nobody had it), the `journal` went on 2026-11-18; a shipped one gone from the folder is hidden by
`sync_shipped`). The catalog (2026-12-20, owner's call: like apps, after the first design's pixel weather widgets) is a
grid of square tiles, 2 per row, on the extension's `tile` (a square PNG, 64 px; else its cover cropped) with the name top
left and tabs / size / version at the bottom; a tap opens the extension's screen (route `extension` / `Route.Extension`:
cover, permissions, tabs, download / on-off / remove, and with manifest `settings: true` its settings screen = its page
embedded once more with the context's `tab` "settings" - no tab may be called that). Pictures: manifest `cover` / `tile` =
PNGs next to it, <= 256 KB, `Extension.cover` / `.tile`, public `GET /api/extensions/<id>/cover|tile.png?v=<hash>`; drawn
by `pixelart/ext_covers.py`, which also embeds a page's own copy of its cover between `/* cover:start */ ... /* cover:end */`
- pages have no network (`ExtensionTile` / `ExtensionScreen` in screens/Extensions.tsx = ui/Extensions.kt). The to-do page keeps its rules in `<script id="todo-logic">`; Android's
to-do widget (`widget/TodoWidget.kt`: reads / writes the extension's data itself, ticks tasks off with op ids - a repeated
trigger answers its `event_id` too) has the same `TodoLogic`; both checked with `web/tests/unit/todo-vector.json` (copy
in android/app/src/test/resources/) - change one, change both. Manifest `permissions` ("rules": the bridge's
`rules.list` / `rules.tap` / `rules.undo`; "momentum": `gain.add` / `gain.undo` - both enforced by the hosts and the server,
shown on the extension's screen); `rules.tap` / `gain.add` go straight to the server (answer `event_id`, op ids), never
into the offline queue. `pickIcon` (no permission) opens the rules' icon
choice over the page (`IconChoices` / `IconPickSheet` in screens/Editors.tsx = ui/Editors.kt); apps without it answer 400.
Android keeps an extension tab's pager page pinned (`LocalPinnableContainer`: the pager disposes pages out of view - every
visit rebuilt the WebView and reloaded everything, "laggy") and a mostly vertical drag on its WebView holds the pager
(`requestDisallowInterceptTouchEvent` + `TabSwipe`; slanted thumbs barely scrolled) - never keep WebViews outside the
composition and re-attach them: they stay black. `lockSwipe` (no permission) holds the tab pager while the page edits (only while its tab is on screen: `swipeHolds` in
nav.ts = `TabSwipe` in ui/Nav.kt; the PWA's pager frees its overflow before a glide - WebKit). Both apps show the page sandboxed: PWA iframe `sandbox="allow-scripts"` (opaque origin:
no token / storage), Android WebView without navigation; `compose()` puts base.css, the bridge `sdk.js`, a CSP without
any network and `<base href="__ORIGIN__/">` in front - the app replaces `__ORIGIN__` with its server (fonts need CORS:
`/app/fonts/`, `/sprites/` send `Access-Control-Allow-Origin: *`). Bridge messages are JSON text
`{momentum: 1, id, method, params}` (context, toast, data.get/put/delete/list) answered by the app with its own token;
events `show` / `hide`. The state's `extensions` lists the downloaded ones (tabs = enabled with a `tab`). The table
already has `author_id` / `status` for community extensions (upload + review not built yet). A change to the bridge =
sdk.js + both hosts + both bridge tests (`web/tests/unit/extensions.test.ts`, Android's).
**On for players again since 2026-12-19 (owner's call; off 2026-11-29 .. 12-19):** `MOMENTUM_EXTENSIONS=1` in the server's
`.env` (deploy/docker-compose.yml passes it on). Off (`extensions.enabled()` false) = empty catalog / state `extensions`, no `ext:` tabs in the layouts sent out,
other extension routes 404, meta `extensions` false -> both apps' settings page says "coming soon" (tests:
`create_app(extensions_on=True)`; e2e: `POST /api/test/extensions {on}` - the test servers' default is off).

## Groups

Admins (`ConversationMember.admin`, `chat.is_admin`) change everything (rules, challenges,
members, settings); there's always one (last one leaves -> longest member). `Conversation.anarchy`
= everyone is admin. Group rules show the group (name, picture), not their creator.
A group chat's top bar has only the call buttons: its name opens the overview (`TopBar` `onTitle`), where the mute
switch sits under the banner (since 2026-12-05; `chatHeadButtons` in screens/Chat.tsx = ui/Chat.kt). Direct chats
keep the bell + chat info up there.

## Promo posts (`server/promo.py`, admin app `admin/Promo.kt`)

Posts for the app's own Instagram / TikTok: 1 a day, planned 2 days ahead (the factory, below), each queues a revision; the promo worker (Claude Code + Remotion in its own container
`/opt/momentum-promo` on the server, joined to `momentum_default`; its code, prompts and assets are NOT in this repo -
owner's call 2026-12-06) polls `/api/promo-worker/*` with `PROMO_WORKER_TOKEN` (refused through nginx: X-Real-IP).
The worker makes up to `max` posts at once (it sends `max` / `take` with every poll; since 2026-12-15 Opus makes and the 3
Opus reviewers look when the maker asks; renders take turns via a file lock). Since worker 3
(2026-12-08) it resumes an interrupted job in its folder and Claude session instead of starting over; since worker 4
(same day) it makes two posts at once (`PROMO_PARALLEL`, its 2 GB had OOM-killed two before): each Claude process
starts only with room in the container, a render waits for room (`tools/heavy.py`), one guard stops only the
youngest post (requeue + resume) when memory runs short. It reviews in one message with the images (no tools),
fixes only blockers, and delivers a post still not clean after 3 fix rounds with the open points (`PromoRevision.review` {open, minor, rounds},
report #75) instead of failing it; every `/next` answer says `paused` (a running job stops at its next step).
A failed revision tries again by itself (`promo.AUTO_RETRIES` = 2, 20 min apart, the job's `last_error` tells the
worker why) - owner's call 2026-12-08: it must never just stop unseen. The admin app polls `/api/admin/alerts`
(`adminapi.collect_alerts`: promo ready / failed for good / worker silent, new reports, content reports, covered
pictures, storage >= 85 % or the disk near its reserve) every 15 min with WorkManager (`admin/Alerts.kt`, no FCM for
the admin package) and shows each alert once; a new kind of admin event = a block in `collect_alerts`.
A posted post deleted by hand on the platforms is marked "deleted" (`/deleted`, status leaves every list; the APIs can't delete). The admin app's post screen is tabbed (INFO / CAPTION / SLOT / REV.), long hints sit behind an "i" (`InfoTip` / `InfoTitle` in admin/Ui.kt). The admin app's tab "PROMO" plays / slides them, approves (slot or now), asks for revisions (one tap takes the
reviewers' suggestion), edits captions, retries a failed latest revision (`/retry`). Channels
(`server/promo_channels.py`; keys in the server's `.env`, empty = that channel off): Instagram (API with Instagram Login:
Reels / carousels, the files fetched from the signed public route `/api/promo-public/<rev>/<i>/<sig>.jpg|mp4`, slides
padded to JPEG there) and TikTok (Content Posting API, videos only; photo carousels stay "manual" until the domain is
verified at TikTok; without an audit TikTok only allows SELF_ONLY). Instagram runs on the account `momentum.zeta` (live
since 2026-12-08) with a Meta app "Unified Login" system user token ("EAA...", never expires, `graph.facebook.com` only - the
host is picked by the token's prefix, `Instagram._api`; no refresh); tokens starting otherwise use `graph.instagram.com`.
The API can't delete posts. `INSTAGRAM_USER_ID`, `INSTAGRAM_TOKEN`,
`TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REFRESH_TOKEN`, optional `PUBLIC_URL`, `PROMO_PUBLIC_SECRET`; the
tokens are only seeds - rotated ones live in Config `promo_ig_*` / `promo_tt_*` and win. Publishing is a task of its
own (`promo.start_publish`, status "publishing"); platform ids go into `PromoPost.result` at once, a restart resumes
(Instagram: container `status_code`) and a "publishing" post without saved ids FAILS instead of being sent again.
A post whose publishing failed (`failed` with a revision) is no dead end: it stays in the plan list with its past slot and
`publish_error`, an alert goes out, no automatic second try; approve / "now" sends again, a new slot reschedules.
TikTok's account is connected on the page `/tiktok` (`server/tiktok_connect.py`, `server/tiktok.html`: admin login, "Mit TikTok
verbinden" = Login Kit, redirect URI `<origin>/tiktok` must be registered in TikTok's portal; stores `promo_tt_*`, `TikTok.enabled` =
key + secret only, a refresh token from .env is just a seed). A platform without a channel = "manual" (shared from the admin app by hand). Files under `promo/` (admin API only,
category "promo").
The factory (2026-12-15, owner: "a factory for viral posts, damn high quality - a mechanical AI monster"): 1 post a day
(`DEFAULT_SLOTS` 18:00 Berlin, owner's call 2026-12-26, was 3; the stored `promo_slots` config wins; kind "video" - 2026-12-16: no carousels), planned
`PLAN_AHEAD` (48 h) before they go out (`promo.plan_ahead`, no weekly batch; a slot within `SLOT_GAP` of a post already that
day is skipped, so is a day with as many posts as slots - `free_slots`, also used by the admin app's calendar `admin/PromoCalendar.kt` = `/api/admin/promo/calendar`,
which shows the slots still to come as outlined squares). The worker gets the nearest slot first (feedback only breaks
ties, since 2026-12-16). No ideas list, no playbook, no analyst (Fable, proposals, `PromoRule` / `PromoAnalysis` tables are unused),
no usage limit of our own (only Claude's hard limit pauses). The maker (Opus, worker 8) reads everything itself with its
job key (`promo.job_key`, HMAC of the worker token, valid only while its revision is `making`; `promo_insights.register`):
`/kb` = a fresh SQLite of every post / revision / metric / comment / website event / signups per day (no secrets, no
players; `about` table), `/files/<rev>/<i>`, `/api` (read-only platform requests), `/sounds`. Worker side (not in git):
`tools/kb.py`, `tools/board.py` (the running makers talk: /work/board), `tools/voices.py` (since 2026-12-16 any studio
voice: the ElevenLabs library's "High Quality" ones, tts.py refuses others), the archive /work/posts/p<id>/r<n>/ (session as
text, plan, meta, frames - since 2026-12-15), the maker asks for the 3 reviewers itself (REVIEW) and delivers with DONE,
at most 2 h (`MAKER_SECONDS`), then one last run. Numbers 1/3/7 days after posting (`promo_insights.collect`, channels'
`insights`; TikTok SELF_ONLY = "private") stay.
Instagram sounds (2026-12-15): only Instagram library music (it has a file): Instagram attaches it when the Reel goes out
(Audio API `audio_configuration`, always from 0:00 - no offset; no chart hits for our business account). The maker
(`tools/sounds.py` -> `/sounds`, `get` downloads the track) delivers `plain0` (without our `<Music>`, `render.py --plain`)
and the worker makes `preview0` (plain + the track at its volume) - `PromoRevision.sound`, `media[0].plain/preview`:
Instagram gets plain + the sound (`?plain=1`), TikTok the video with our music, the admin app plays the preview.
Website tracking (2026-12-14, `server/webstats.py`): the bio links `/ig` and `/tt` (and `/` by referrer / in-app browser)
store every welcome-page visit and every Play tap (`/go/play?src=`, redirects with a UTM referrer) as a `WebEvent` with
its source - no cookies, no IP (a daily salted hash for unique visitors), bots and reloads not counted; legal.html says
so. Admin app Stats -> "Webseite & Herkunft" (`/api/admin/web`); the makers read every event (`kb`).

## Shared decays (`server/decays.py`, clients: `ui/Decays.kt`, `web/src/screens/Decays.tsx`)

A player has exactly one decay: their own or a followed one (a person's public decay or a group
decay); the followed settings replace theirs, the streak stays their own (`decays.effective`).
Groups have several decays (own or linked to a public one). A challenge has at most one decay;
joining forces it (`force_follow`), leaving restores the previous follow (`release`).
