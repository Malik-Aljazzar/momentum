// Profiles, people lists, search, activity (android/.../ui/ProfileScreens.kt).
import { useEffect, useRef, useState } from "preact/hooks"
import { fmt, fmtShort, fmtVal, secondsSince, signed } from "../format"
import { activityText } from "../lines"
import { opensComments } from "../comments"
import { bannerNight, defaultBanner } from "../gfx/banners"
import { NineIcon } from "./Nine"
import { vehicleSpeed } from "../gfx/vehicles"
import type { AppState, GroupHit, HistoryItem, NotificationItem, Post, Profile, PublicRule, Story, UserCard } from "../model"
import { nav } from "../nav"
import { clearNotifications } from "../push"
import { meta, nineLore, online, refresh, req, state } from "../store"
import { lang, S } from "../strings"
import {
  Avatar, BannerBg, EmptyFriends, EmptyHint, FitText, FollowButton, IconBtn, Label, LoadMore, MentionText, OfflineState, OfflineStrip,
  PixelIcon, PxButton, PxTextField, RemoteImage, ScoreLabel, SegBar, Sheet, TopBar, UserRow, UserText, useUserPages, VehicleSprite,
} from "../ui/components"
import { MilestoneTile, RuleDetailSheet, SharePicker, stamp } from "./shared"
import { DecayDetailSheet, DecayRow } from "./Decays"
import { ContentReportSheet } from "./ContentReport"
import { HighlightsRow, StoryAvatar, storyViewer } from "./Stories"
import { MyHistory, MyNotes, todayStats, useCountUp } from "./Me"

/** Toggle following; returns the updated card. */
export async function toggleFollow(u: UserCard): Promise<UserCard | null> {
  const r = await req<{ profile: Profile }>(u.following ? "DELETE" : "POST", `/users/${u.username}/follow`)
  return r ? cardOf(r.profile) : null
}
const cardOf = (p: Profile): UserCard => ({
  username: p.username, display_name: p.display_name, avatar: p.avatar, vehicle: p.vehicle, is_me: p.is_me,
  following: p.following, follows_me: p.follows_me, friend: p.friend, private: p.private,
})

/** Profile tabs (like Instagram); the first one is the momentum card with the banner. */
type Section = "momentum" | "posts" | "tagged" | "rules" | "history"
const SECTIONS: Section[] = ["momentum", "posts", "tagged", "rules", "history"]
const SECTION_ICONS: Record<Section, string> = { momentum: "ui_gauge", posts: "ui_grid", tagged: "tab_tag", rules: "ui_rules", history: "ui_clock" }

export function ProfileScreen({ username, isTab }: { username: string; isTab: boolean }) {
  const s = S.value
  const [profile, setProfile] = useState<Profile | null>(null)
  const [posts, setPosts] = useState<Post[]>([])
  const [more, setMore] = useState(true)
  const [reload, setReload] = useState(0)
  const [section, setSection] = useState<Section>("momentum")
  const [openRule, setOpenRule] = useState<number | null>(null)
  const [openDecay, setOpenDecay] = useState<string | null>(null)
  const [sharing, setSharing] = useState(false)
  // posts this person is tagged in: loaded when their tab is opened
  const [tagged, setTagged] = useState<Post[] | null>(null)
  const [taggedMore, setTaggedMore] = useState<number | null>(null)       // the "before" of the next page
  const loadTagged = async (before: number | null) => {
    const r = await req<{ posts: Post[]; more: boolean; last: number | null }>("GET", `/users/${username}/tagged?limit=30${before ? `&before=${before}` : ""}`)
    if (!r) return
    setTagged((old) => { const base = before ? old ?? [] : []; const seen = new Set(base.map((x) => x.id)); return [...base, ...r.posts.filter((x) => !seen.has(x.id))] })
    setTaggedMore(r.more ? r.last : null)
  }
  useEffect(() => { if (section === "tagged" && tagged === null) void loadTagged(null) }, [section, tagged])
  const me = state.value?.user
  useEffect(() => {
    void (async () => {
      setTagged(null)
      setProfile((await req<{ profile: Profile }>("GET", `/users/${username}`))?.profile ?? null)
      const first = (await req<{ posts: Post[] }>("GET", `/users/${username}/posts?limit=30`))?.posts ?? []
      setPosts(first)
      setMore(first.length >= 30)
    })()
  }, [username, reload, me?.avatar, me?.bio, me?.banner, me?.username])
  // older posts as the grid is scrolled
  const loadMore = async () => {
    const older = (await req<{ posts: Post[] }>("GET", `/users/${username}/posts?limit=30&before=${posts.at(-1)?.id ?? 0}`))?.posts
    if (older) { const seen = new Set(posts.map((p) => p.id)); setPosts([...posts, ...older.filter((p) => !seen.has(p.id))]); setMore(older.length >= 30) }
  }
  const p = profile
  const [menu, setMenu] = useState(false)
  const [reporting, setReporting] = useState(false)
  const [confirmBlock, setConfirmBlock] = useState(false)
  const setBlock = async (on: boolean) => {
    const r = await req<{ profile: Profile }>(on ? "POST" : "DELETE", `/users/${username}/block`)
    if (r) { setProfile(r.profile); setReload((n) => n + 1) }
  }
  return <div class="fill col">
    <TopBar title={username} onBack={isTab ? null : nav.pop}>
      {p && <IconBtn icon="ui_share" alpha={.8} onClick={() => setSharing(true)} label="share" />}
      {p?.is_me && <IconBtn icon="ui_gear" onClick={() => nav.push({ r: "settings" })} label="settings" />}
      {p && !p.is_me && <IconBtn icon="ui_dots" alpha={.8} onClick={() => setMenu(true)} label="menu" />}
    </TopBar>
    {menu && p && <Sheet onClose={() => setMenu(false)}>
      <PxButton text={s.reportAction} kind="ghost" onClick={() => { setMenu(false); setReporting(true) }} />
      <PxButton text={p.blocked ? s.unblockUser : s.blockUser} kind={p.blocked ? "ghost" : "danger"} onClick={() => {
        setMenu(false)
        if (p.blocked) void setBlock(false); else setConfirmBlock(true)
      }} />
    </Sheet>}
    {reporting && p && <ContentReportSheet target={{ kind: "user", username: p.username }} onClose={() => setReporting(false)}
      onBlocked={() => setReload((n) => n + 1)} />}
    {confirmBlock && p && <Sheet onClose={() => setConfirmBlock(false)}>
      <div class="t-title" style={{ fontSize: 20 }}>{s.blockConfirm(p.username)}</div>
      <span class="t-small">{s.blockConfirmHint}</span>
      <PxButton text={s.blockUser} kind="danger" onClick={() => { setConfirmBlock(false); void setBlock(true) }} />
    </Sheet>}
    <OfflineStrip />
    {!p ? (!online.value && <OfflineState />) : <div class="scroll" style={{ flex: 1, paddingBottom: "calc(var(--tabbar) + 40px + var(--safe-bottom))" }}>
      {/* like Instagram: the picture on the left, the numbers next to it, then name and bio */}
      <div class="col" style={{ padding: "0 16px" }}>
        <div class="row profile-head" style={{ padding: "6px 0 10px", gap: 4 }}>
          {/* the picture: my own starts a story (or shows the running one), others show theirs */}
          <StoryAvatar user={cardOf(p)} size={80} ring={p.story?.active ? (p.story.unseen ? "new" : "seen") : null}
            plus={p.is_me ? () => nav.push({ r: "newStory" }) : undefined}
            onClick={async () => {
              if (!p.story?.active) { if (p.is_me) nav.push({ r: "newStory" }); return }
              const r = await req<{ stories: Story[] }>("GET", `/users/${p.username}/stories`)
              if (r?.stories.length) storyViewer.value = { rows: [{ user: cardOf(p), stories: r.stories, unseen: !!p.story.unseen }], row: 0, onChange: () => setReload((n) => n + 1) }
            }} />
          <div class="row grow" style={{ justifyContent: "space-evenly" }}>
            <Stat n={p.posts} label={s.posts} />
            {/* private account: the numbers stay visible, the lists only for followers */}
            <Stat n={p.followers_count} label={s.followers} onClick={() => { if (!p.locked) nav.push({ r: "follows", username: p.username, followers: true }) }} />
            <Stat n={p.following_count} label={s.followingLabel} onClick={() => { if (!p.locked) nav.push({ r: "follows", username: p.username, followers: false }) }} />
          </div>
        </div>
        <div class="row" style={{ gap: 6, padding: "0 2px" }}>
          <span class="t-strong ellipsis">{p.display_name}</span>
          {p.private && <PixelIcon name="ui_lock" size={14} alpha={.7} />}
          {p.friend && <Label text={s.friend} color="var(--lime)" />}
        </div>
        {/* One of the Nine: the titles this player holds; tap = the title screen */}
        {!!p.titles?.length && <div class="row" style={{ gap: 8, padding: "4px 2px 0" }}>
          {p.titles.map((k) => <button key={k} class="badge-btn" onClick={() => { nineLore.value = k }} aria-label={s.nineName(k)}>
            <NineIcon nkey={k} size={28} />
          </button>)}
        </div>}
        {p.bio.trim() && <div style={{ padding: "2px 4px 0 2px" }}><MentionText text={p.bio} /></div>}
        <div style={{ height: 12 }} />
        {!p.locked && <HighlightsRow username={p.username} mine={!!p.is_me} />}
        {!p.is_me && <div class="row" style={{ gap: 8 }}>
          {p.blocked ? <PxButton text={s.unblockUser} kind="ghost" class="grow" onClick={() => setBlock(false)} /> : <>
            <div class="grow" style={{ display: "flex" }}>
              <FollowButton user={cardOf(p)} small={false} requested={p.requested} onToggle={async () => {
                // follow, or for private accounts: request / withdraw the request
                const r = await req<{ profile: Profile }>(p.following || p.requested ? "DELETE" : "POST", `/users/${p.username}/follow`)
                if (r) { setProfile(r.profile); setReload((n) => n + 1) }
              }} />
            </div>
            {(p.following || p.follows_me) && <PxButton text={s.message} kind="ghost" class="grow" onClick={async () => {
              const r = await req<{ conversation: { id: number } }>("POST", "/conversations/direct", { username: p.username })
              if (r) nav.push({ r: "chat", id: r.conversation.id })
            }} />}
          </>}
        </div>}
        <div style={{ height: 14 }} />
      </div>
      {/* my own profile is the main page: what wants my attention comes first */}
      {p.is_me && <><MyNotes /><div style={{ height: 14 }} /></>}
      {p.locked ? <>
        {/* private: the momentum stays visible, the rest only for followers */}
        {!p.blocked && <ProfileHero hero={heroOf(p, null)} />}
        <div style={{ height: 1, background: "var(--line)" }} />
        {p.blocked ? <EmptyHint title={s.blockedTitle} sub={s.blockedSub} icon="ui_lock" />
          : <EmptyHint title={s.lockedTitle} sub={s.lockedSub} icon="ui_lock" />}
      </> : <>
        {/* posts / rules / history as tabs, like posts and reels on Instagram */}
        <div class="col" style={{ position: "sticky", top: 0, zIndex: 2, background: "var(--bg)" }}>
          <div class="row">{SECTIONS.map((sec) => <button key={sec} class="col grow" aria-label={sec}
            style={{ alignItems: "center", paddingTop: 12 }} onClick={() => setSection(sec)}>
            <PixelIcon name={SECTION_ICONS[sec]} size={20} alpha={sec === section ? 1 : .4} />
            <i style={{ marginTop: 10, height: 2, width: "100%", background: sec === section ? "var(--text)" : "transparent" }} />
          </button>)}</div>
          <div style={{ height: 1, background: "var(--line)" }} />
        </div>
        {section === "momentum" && <><div style={{ height: 12 }} /><ProfileHero hero={heroOf(p, p.is_me ? state.value : null)} /></>}
        {section === "posts" && (posts.length === 0 ? <EmptyHint title={s.noPosts} icon="ui_image" /> : <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 2, padding: "0 1px" }}>
            {posts.map((post) => <PostTile key={post.id} post={post} onClick={() => nav.push({ r: "post", id: post.id })} />)}
          </div>
          <LoadMore hasMore={more} load={loadMore} />
        </>)}
        {section === "tagged" && tagged && (tagged.length === 0 ? <EmptyHint title={s.noTaggedPosts} icon="tab_tag" /> : <>
          <div class="tagged-grid" style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 2, padding: "0 1px" }}>
            {tagged.map((post) => <PostTile key={post.id} post={post} onClick={() => nav.push({ r: "post", id: post.id })} />)}
          </div>
          <LoadMore hasMore={taggedMore != null} load={() => loadTagged(taggedMore)} />
        </>)}
        {section === "rules" && p.decay && <DecayRow d={p.decay} onClick={() => setOpenDecay(p.username)} />}
        {section === "rules" && (p.rules.length === 0 ? (!p.decay && <EmptyHint title={s.noPublicRules} sub={p.is_me ? s.noPublicRulesMine : undefined} icon="ui_rules" />)
          : p.rules.map((r) => <PublicRuleRow key={r.id} r={r} onClick={() => setOpenRule(r.id)} />))}
        {/* mine: everything that happened (undoable taps); others: what they made public */}
        {section === "history" && p.is_me && state.value && <MyHistory st={state.value} />}
        {section === "history" && !p.is_me && (p.history.length === 0
          ? <EmptyHint title={s.noHistory} sub={p.is_me && p.rules.length === 0 ? s.noPublicRulesMine : undefined} icon="ui_clock" />
          : p.history.map((h, i) => <HistoryRow key={i} e={h} />))}
      </>}
    </div>}
    {openRule != null && <RuleDetailSheet ruleId={openRule} onClose={() => setOpenRule(null)} />}
    {openDecay != null && <DecayDetailSheet dref={{ user: openDecay }} onClose={() => { setOpenDecay(null); setReload((n) => n + 1) }} />}
    {sharing && p && <SharePicker shares={[{ kind: "profile", username: p.username }]} onClose={() => setSharing(false)} />}
  </div>
}

/** What the competition card shows: a profile's values, for my own the live state's (and today's numbers). */
interface Hero {
  momentum: number; competing: boolean; ranked: number; idx: number; milestones?: number[]
  nextAt?: number | null; reachedAt: number
  /** the background behind a vehicle of this kind (land / air / space) */
  banner: (kind: string) => string
  stats?: [string, string][]
}

type Kind = "land" | "air" | "space"
const kindOf = (category?: string): Kind => (category === "air" || category === "space" ? category : "land")

function heroOf(p: Profile, st: AppState | null): Hero {
  if (st) {
    const own = st.user.banners
    const current = kindOf(meta.value?.vehicles[st.vehicle.index]?.category)
    return {
      momentum: st.momentum, competing: st.settings.daily_limit !== false, ranked: st.ranked_momentum ?? 0, idx: st.vehicle.index,
      milestones: st.vehicle.milestones, nextAt: st.vehicle.next_at, reachedAt: st.vehicle.reached_at ?? 0,
      banner: (k) => (k === current ? st.user.banner : own?.[k as Kind]) ?? defaultBanner(k),
      stats: todayStats(st),
    }
  }
  const current = kindOf(meta.value?.vehicles[p.vehicle ?? 0]?.category)
  return {
    momentum: p.momentum, competing: p.competing !== false, ranked: p.ranked_momentum ?? 0, idx: p.vehicle ?? 0,
    milestones: p.milestones, nextAt: p.next_at, reachedAt: p.reached_at ?? 0,
    banner: (k) => (k === current ? p.banner : p.banners?.[k as Kind]) ?? defaultBanner(k),
  }
}

/** Momentum is the centre of a profile: the big number over the current vehicle's scene. Swiping sideways shows the
 *  other vehicles - those not reached yet only as a silhouette with the momentum they need (= ProfileHero in
 *  ProfileScreens.kt). Mine also has today's numbers at the bottom. */
function ProfileHero({ hero }: { hero: Hero }) {
  const s = S.value
  const vs = meta.value?.vehicles
  const strip = useRef<HTMLDivElement>(null)
  const idx = Math.max(0, Math.min((vs?.length ?? 1) - 1, hero.idx))
  const [shown, setShown] = useState(idx)
  const number = useCountUp(hero.momentum)
  // at the reached vehicle (also after a milestone)
  useEffect(() => {
    const el = strip.current
    if (el) el.scrollTo({ left: idx * el.clientWidth, behavior: "instant" })
    setShown(idx)
  }, [idx])
  if (!vs) return null
  const v = vs[shown] ?? vs[idx]
  const kind = kindOf(v.category)
  const land = kind === "land"
  const bkey = hero.banner(kind)
  const stats = hero.stats
  // road vehicles stand on the road, planes fly just above the landscape, spaceships stay low
  const lift = (land ? 64 : kind === "air" ? 44 : 20) + (stats ? 58 : 0)
  const next = vs[idx + 1]
  const locked = shown > idx
  return <div class="col" style={{ padding: "0 16px" }}>
    <div class={hero.competing ? "banner-card glow competition-card" : "banner-card competition-card"}
      style={{ position: "relative", height: stats ? 360 : 300, borderRadius: "var(--card-radius)", overflow: "hidden" }}>
      <BannerBg bkey={bkey} groundDp={land ? (stats ? 120 : 70) : 0} speed={locked ? 0 : vehicleSpeed(v.key)} />
      {/* the vehicles side by side: swipe through them */}
      <div ref={strip} class="vehicle-strip" aria-label="vehicles" onScroll={() => {
        const el = strip.current
        if (el) setShown(Math.max(0, Math.min(vs.length - 1, Math.round(el.scrollLeft / el.clientWidth))))
      }} style={{
        position: "absolute", inset: 0, display: "flex", overflowX: "auto", overflowY: "hidden", scrollSnapType: "x mandatory",
        scrollbarWidth: "none", overscrollBehaviorX: "contain", zIndex: 1,
      }}>
        {vs.map((g, i) => <div key={g.key} class="vehicle-page" data-vehicle={g.key}
          style={{ flex: "0 0 100%", height: "100%", scrollSnapAlign: "center", position: "relative" }}>
          {Math.abs(i - shown) <= 1 && <div style={{ position: "absolute", left: 0, right: 0, bottom: lift, display: "flex", justifyContent: "center" }}>
            {i > idx ? <VehicleSprite vkey={g.key} dpPerPixel={2.5} animate={false} tint="black" alpha={.55} />
              : <VehicleSprite vkey={g.key} dpPerPixel={2.5} night={bannerNight(hero.banner(kindOf(g.category)))} />}
          </div>}
        </div>)}
      </div>
      <div class="col" style={{ position: "relative", padding: 20, zIndex: 2, pointerEvents: "none" }}>
        <ScoreLabel competing={hero.competing} />
        <FitText text={fmt(number)} fitFor={fmt(hero.momentum).padStart(4, "0")} max={64} class="t-block" />
        <span class="t-small vehicle-label" style={{ color: "var(--text)" }}>
          {locked ? `${s.stage(shown + 1, vs.length)} · ${s.vehicleFrom(fmtShort(hero.milestones?.[shown] ?? 0))}`
            : `${s.vehicle(v.key, v.label)} · ${s.stage(shown + 1, vs.length)}`}
        </span>
        {!hero.competing && <span class="t-small" style={{ fontSize: 12 }}>{s.rankedPaused(fmt(hero.ranked))}</span>}
      </div>
      {stats && <div class="row today-stats" style={{
        position: "absolute", left: 0, right: 0, bottom: 0, padding: `${land ? 0 : 40}px 20px 16px`, zIndex: 2, pointerEvents: "none",
        background: land ? undefined : "linear-gradient(180deg, transparent, rgba(0,0,0,0.35))", alignItems: "flex-start",
      }}>
        {stats.map(([k, value]) => <div key={k} class="col grow"><Label text={k} /><span class="t-block" style={{ fontSize: 16 }}>{value}</span></div>)}
      </div>}
    </div>
    {/* where in the line of vehicles the shown one is: reached ones brighter */}
    <div class="row vehicle-dots" style={{ justifyContent: "center", gap: 5, paddingTop: 10 }}>
      {vs.map((g, i) => <i key={g.key} style={{
        width: i === shown ? 10 : 5, height: 5, borderRadius: 1,
        background: i === shown ? "var(--text)" : i === idx ? "var(--yellow)" : i < idx ? "var(--muted)" : "var(--faint)",
      }} />)}
    </div>
    {next && hero.nextAt != null && <>
      <div style={{ height: 10 }} />
      <SegBar fraction={hero.nextAt > hero.reachedAt ? (hero.momentum - hero.reachedAt) / (hero.nextAt - hero.reachedAt) : 1} segments={24} />
      <span class="t-small" style={{ paddingTop: 6 }}>{s.toGo(fmt(hero.nextAt - hero.momentum))} · {s.vehicle(next.key, next.label)}</span>
    </>}
    <div style={{ height: 6 }} />
  </div>
}

function Stat({ n, label, onClick }: { n: number; label: string; onClick?: () => void }) {
  return <button class="col" style={{ alignItems: "center", padding: 8, borderRadius: 12 }} onClick={onClick}>
    <span class="t-block" style={{ fontSize: 18 }}>{n}</span>
    <span class="t-small" style={{ fontSize: 12 }}>{label}</span>
  </button>
}

function PublicRuleRow({ r, onClick }: { r: PublicRule; onClick: () => void }) {
  const s = S.value
  const acc = r.kind === "acc"
  return <div class="row list-item" style={{ padding: "10px 16px", gap: 12, cursor: "pointer" }} onClick={onClick}>
    <div class="center" style={{ width: 44, height: 44, borderRadius: 14, background: "var(--faint)", flex: "none" }}><PixelIcon name={r.icon} size={24} /></div>
    <div class="col grow">
      <span class="t-strong ellipsis">{r.name}</span>
      <span class="t-small">{acc ? s.accTitle : s.decTitle}</span>
    </div>
    <span class="t-block" style={{ fontSize: 16, color: acc ? "var(--lime)" : "var(--orange)" }}>{(acc ? "+" : "−") + fmtVal(r.value)}</span>
  </div>
}

function HistoryRow({ e }: { e: HistoryItem }) {
  return <div class="row list-item" style={{ padding: "10px 16px", gap: 12 }}>
    <PixelIcon name={e.icon} size={24} />
    <div class="col grow">
      <span class="t-body ellipsis">{e.label}</span>
      <span class="t-small" style={{ fontSize: 12 }}>{stamp(e.at, lang.value)}</span>
    </div>
    <span class="t-block" style={{ fontSize: 14, color: e.delta >= 0 ? "var(--lime)" : "var(--orange)" }}>{signed(e.delta, fmt)}</span>
  </div>
}

/** Square grid tile: first photo/video frame, milestone scene, or text. */
export function PostTile({ post, onClick }: { post: Post; onClick: () => void }) {
  const first = post.media[0]
  return <div class="post-tile" onClick={onClick} style={{ position: "relative", aspectRatio: "1", background: "var(--card2)", cursor: "pointer", overflow: "hidden" }}>
    {post.kind === "milestone" ? <MilestoneTile vehicle={post.vehicle ?? ""} dpPerPixel={1.5} />
      : first ? <>
        <RemoteImage url={first.thumb} class="fill" />
        {first.kind === "video" && <div style={{ position: "absolute", top: 6, right: 6 }}><PixelIcon name="ui_video" size={16} /></div>}
        {post.media.length > 1 && <div style={{ position: "absolute", top: 6, left: 6 }}><PixelIcon name="ui_feed" size={16} /></div>}
      </> : <div class="t-small" style={{ color: "var(--text)", padding: 10, overflow: "hidden", display: "-webkit-box", WebkitLineClamp: 5, WebkitBoxOrient: "vertical" }}>{post.text}</div>}
    {/* pinned to the top of the profile */}
    {post.pinned && <div class="pinned-mark" style={{ position: "absolute", bottom: 6, right: 6 }}><PixelIcon name="tab_pin" size={16} /></div>}
  </div>
}

function PeopleList({ users, onChange, hasMore, more }: { users: UserCard[] | null; onChange: (u: UserCard) => void; hasMore: boolean; more: () => Promise<void> }) {
  return <div class="scroll" style={{ flex: 1 }}>
    {(users ?? []).map((u) => <UserRow key={u.username} user={u} onClick={() => nav.push({ r: "user", username: u.username })}
      trailing={<FollowButton user={u} onToggle={async () => { const c = await toggleFollow(u); if (c) onChange(c) }} />} />)}
    <LoadMore hasMore={hasMore && !!users?.length} load={more} />
  </div>
}

export function FollowListScreen({ username, followers }: { username: string; followers: boolean }) {
  const s = S.value
  const mine = state.value?.user.username === username
  const ctx = (followers ? "followers" : "following") + (mine ? "" : "Of")
  const path = followers ? "followers" : "following"
  const pages = useUserPages(async (offset, limit) => (await req<{ users: UserCard[] }>("GET", `/users/${username}/${path}?offset=${offset}&limit=${limit}`))?.users ?? null, [username, followers])
  const [t, sub] = s.empty(ctx, username)
  return <div class="fill col">
    <TopBar title={followers ? s.followers : s.followingLabel} />
    {pages.users?.length === 0 ? <EmptyFriends title={t} sub={sub} /> : <PeopleList users={pages.users} onChange={pages.update} hasMore={pages.hasMore} more={pages.more} />}
  </div>
}

/** The people I blocked (settings); their profile has "unblock". */
export function BlockedListScreen() {
  const s = S.value
  const pages = useUserPages(async (offset, limit) => (await req<{ users: UserCard[] }>("GET", `/blocks?offset=${offset}&limit=${limit}`))?.users ?? null, [])
  return <div class="fill col">
    <TopBar title={s.blockedAccounts} />
    {pages.users?.length === 0 ? <EmptyFriends title={s.blockedAccounts} sub={s.noBlocked} />
      : <PeopleList users={pages.users} onChange={pages.update} hasMore={pages.hasMore} more={pages.more} />}
  </div>
}

export function SearchScreen() {
  const s = S.value
  const [q, setQ] = useState("")
  const [term, setTerm] = useState("")
  const [groups, setGroups] = useState<GroupHit[]>([])
  useEffect(() => { const h = setTimeout(() => setTerm(q.trim()), 300); return () => clearTimeout(h) }, [q])     // debounce typing
  const pages = useUserPages(async (offset, limit) => term
    ? (await req<{ users: UserCard[] }>("GET", `/users/search?q=${encodeURIComponent(term)}&offset=${offset}&limit=${limit}`))?.users ?? null : [], [term])
  useEffect(() => {
    if (!term) { setGroups([]); return }
    void req<{ groups: GroupHit[] }>("GET", `/groups/search?q=${encodeURIComponent(term)}`).then((r) => setGroups(r?.groups ?? []))
  }, [term])
  return <div class="fill col">
    <TopBar title={s.findPeople} />
    {!online.value ? <OfflineState /> : <>
      <div style={{ padding: "4px 16px" }}><PxTextField value={q} onInput={setQ} placeholder={s.searchHint} autoFocus /></div>
      {groups.length > 0 && <>
        {/* public groups: a horizontal row above the people */}
        <Label text={s.groupsTitle} style={{ padding: "10px 16px 6px" }} />
        <div class="row scroll" style={{ overflowX: "auto", gap: 10, padding: "0 16px", flex: "none" }}>
          {groups.map((gr) => <div key={gr.id} onClick={() => nav.push({ r: "group", id: gr.id })} style={{
            position: "relative", width: 150, height: 96, borderRadius: 16, overflow: "hidden", flex: "none", cursor: "pointer",
          }}>
            <BannerBg bkey={gr.banner ?? "dusk"} still />
            <div class="fill" style={{ background: "rgba(0,0,0,0.33)" }} />
            <div class="col" style={{ position: "absolute", left: 10, right: 10, bottom: 10 }}>
              <span class="t-strong ellipsis">{gr.name}</span>
              <span class="t-small" style={{ fontSize: 11, color: "var(--text)" }}>{s.members(gr.members ?? 0) + (gr.open ? " · " + s.tagOpen : "")}</span>
            </div>
          </div>)}
        </div>
      </>}
      {term && pages.users?.length === 0 ? <EmptyHint title={s.noUsers} icon="ui_search" />
        : <PeopleList users={term ? pages.users : null} onChange={pages.update} hasMore={pages.hasMore} more={pages.more} />}
    </>}
  </div>
}

/** The comment an activity is about: at most two lines behind a quote bar (= CommentPreview in ProfileScreens.kt). */
function CommentPreview({ text }: { text: string }) {
  return <UserText text={text} class="t-small comment-preview" style={{
    display: "-webkit-box", WebkitLineClamp: "2", WebkitBoxOrient: "vertical", overflow: "hidden", whiteSpace: "normal",
    borderLeft: "2px solid var(--muted)", paddingLeft: 8, margin: "3px 0 2px",
  }} />
}

export function NotificationsScreen() {
  const s = S.value
  const [items, setItems] = useState<NotificationItem[] | null>(null)
  const [requests, setRequests] = useState(0)
  const [more, setMore] = useState(true)
  useEffect(() => {
    void req<{ items: NotificationItem[]; requests: number }>("GET", "/notifications?limit=30").then((r) => {
      if (r) {
        setItems(r.items); setRequests(r.requests); setMore(r.items.length >= 30)
        void clearNotifications((tag) => tag.startsWith("note-"))      // seen: its notifications go away
      }
      void refresh()     // clears the badge
    })
  }, [])
  const loadMore = async () => {
    const r = await req<{ items: NotificationItem[] }>("GET", `/notifications?limit=30&before=${items?.at(-1)?.id ?? 0}`)
    if (r) { const seen = new Set((items ?? []).map((n) => n.id)); setItems([...(items ?? []), ...r.items.filter((n) => !seen.has(n.id))]); setMore(r.items.length >= 30) }
  }
  return <div class="fill col">
    <TopBar title={s.activity} />
    <OfflineStrip />
    {!items ? (!online.value && <OfflineState />) : <div class="scroll" style={{ flex: 1 }}>
      {items.length === 0 && requests === 0 && <EmptyHint title={s.noActivity} icon="ui_heart" />}
      {requests > 0 && <div class="row" style={{ padding: "14px 16px", gap: 12, cursor: "pointer" }} onClick={() => nav.push({ r: "requests" })}>
        <div class="center" style={{ width: 40, height: 40, borderRadius: 20, background: "var(--faint)" }}><PixelIcon name="ui_lock" size={18} /></div>
        <div class="col grow"><span class="t-strong">{s.followRequests}</span><span class="t-small">{s.requestsCount(requests)}</span></div>
        <i style={{ width: 8, height: 8, background: "var(--orange)" }} />
      </div>}
      {items.map((n) => {
        const ch = n.challenge
        const sec = secondsSince(n.at)
        return <div key={n.id} class="row list-item" style={{ padding: "10px 16px", gap: 12, cursor: "pointer", background: n.read ? undefined : "var(--faint)" }}
          onClick={() => nav.push(ch ? { r: "challenge", id: ch.id } : n.kind === "request" ? { r: "requests" } : n.post_id != null ? { r: "post", id: n.post_id, comments: opensComments(n) }
            : n.group ? { r: "group", id: n.group.id } : { r: "user", username: n.actor.username })}>
          <Avatar name={n.actor.display_name} url={n.actor.avatar} size={40} />
          <div class="col grow">
            {n.kind === "ch_end" && ch ? <span class="t-body">{s.challengeResult(ch.title, ch.mode === "ranking" ? ch.rank ?? null : null, fmt(ch.reward ?? 0))}</span>
              : n.kind === "ch_cancel" && ch ? <MentionText prefixBold={n.actor.display_name} text={s.challengeCancelled(ch.title)} />
                : <MentionText prefixBold={n.actor.display_name} text={activityText(s, n)} />}
            {n.comment && <CommentPreview text={n.comment} />}
            <span class="t-small" style={{ fontSize: 12 }}>{sec != null ? s.timeAgo(sec) : ""}</span>
          </div>
          {n.post_thumb && <RemoteImage url={n.post_thumb} style={{ width: 44, height: 44, borderRadius: 6, flex: "none" }} />}
        </div>
      })}
      <LoadMore hasMore={more} load={loadMore} />
    </div>}
  </div>
}
