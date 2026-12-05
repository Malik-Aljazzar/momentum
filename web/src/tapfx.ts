// What a tap on a rule does on screen besides the numbers (= android/.../ui/TapFx.kt): the daily-limit bar fills
// live in pixel steps (a segment in quarters, the segment being filled glints), shakes a little on the pixel grid
// (CSS .limit-shake in ui/theme.css) and ticks a segment at a time; nothing (more) fits today = a harder shake in
// orange. Only a real tap shakes and buzzes - a new value from the server just settles there.
import type { AppState, DailyLimit, Rule } from "./model"

/** The banner's bar has 16 segments (the limit sheet 20); each fills in quarters. */
export const LIMIT_SEGMENTS = 16
export const FILL_STEPS = 4
/** how long the bar takes to fill up to a tap's value (reduced motion: quicker, no shake) */
export const FILL_MS = 560
export const FILL_MS_REDUCED = 160
/** the segment being filled while the bar fills (a light lime) */
export const HEAD_COLOR = "#e2ffc6"
/** vibration patterns (Android Chrome; an iPhone has none, the shake carries it there) */
export const TICK_BUZZ = 8
export const FULL_BUZZ = [20, 40, 20]

/** A tap that reached the limit bar: it shakes (harder when nothing more fits today). */
export interface LimitKick { nonce: number; full: boolean }

/** Today's share of the limit, 0..1 (no limit = full, like the server's bar). */
export function limitFraction(l: DailyLimit): number {
  return l.cap > 0 ? Math.max(0, Math.min(1, l.gained / l.cap)) : 1
}

/** Whole segments lit at a fraction (a hair under a boundary still counts as reached: float noise). */
export function fullSegments(fraction: number, segments: number): number {
  return Math.max(0, Math.min(segments, Math.floor(fraction * segments + 1e-9)))
}

/** Each segment's fill, 0..1 in steps of 1/steps (the bar fills in pixel steps, never smoothly). */
export function segmentFills(fraction: number, segments: number, steps = FILL_STEPS): number[] {
  const units = Math.max(0, Math.min(segments * steps, Math.floor(fraction * segments * steps + 1e-9)))
  return Array.from({ length: segments }, (_, i) => Math.max(0, Math.min(steps, units - i * steps)) / steps)
}

/** The segment the fill's edge is in (-1 = empty): it glints while the bar fills. */
export function headSegment(fills: number[]): number {
  for (let i = fills.length - 1; i >= 0; i--) if (fills[i] > 0) return i
  return -1
}

/** Fast at first, then slowing down (the momentum counter's curve). */
export const easeOut = (k: number) => 1 - (1 - k) ** 3

/** What the limit bar does for a tap on [rule]: null = nothing (a decelerator, playing without the limit); `full` =
 *  nothing (more) fits today. [after] = the state after the tap, null = refused (the limit was used up). */
export function limitKick(rule: Rule, before: AppState, after: AppState | null): { full: boolean } | null {
  if (rule.kind !== "acc" || before.settings.daily_limit === false) return null
  return { full: after == null || after.limit.remaining < 1 }
}

/** The system asks for less motion: no shake, a quicker fill (the CSS does the same for the shake). */
export function reducedMotion(): boolean {
  try { return typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches } catch { return false }
}
