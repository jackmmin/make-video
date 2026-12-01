/** Music volume curve — a line-for-line port of backend/app/editing/music.py (envelope, gain_at),
 * so the live preview and the lane drawing follow exactly what the server mix will do. */

export type MusicMode = "replace" | "mix" | "duck";

export interface VolumeRange {
  start: number; // seconds on the finished highlight
  end: number;
  volume: number; // 0..1, replaces the overall volume inside the range
  fade: number; // seconds the change into / out of the range takes
}

export interface MusicSettings {
  mode: MusicMode;
  volume: number; // overall music volume outside of ranges
  ranges: VolumeRange[];
}

export const DEFAULT_FADE = 0.3;
export const DEFAULT_MUSIC: MusicSettings = { mode: "duck", volume: 0.3, ranges: [] };
export const MODE_LABELS: Record<MusicMode, string> = { replace: "원본 대체", mix: "함께 믹스", duck: "자동 더킹" };
export const MODE_HELP: Record<MusicMode, string> = {
  replace: "원본 소리를 빼고 음악만 넣습니다.",
  mix: "원본 소리 위에 음악을 일정한 크기로 깝니다.",
  duck: "말소리·큰 소리가 날 때만 음악을 자동으로 줄입니다. (미리듣기에는 반영되지 않고 적용 후 결과에서 들을 수 있습니다)",
};

const EPS = 1e-6;
const FADE_IN = 1.0;
const FADE_OUT = 2.0;

export type Point = [number, number]; // (time, gain)

export function envelope(settings: MusicSettings, duration: number): Point[] {
  const base = settings.volume;
  const bounds: [number, number, number, number][] = []; // time, before, after, fade
  let prevEnd: number | null = null;
  let prevLevel = base;
  for (const r of [...settings.ranges].sort((a, b) => a.start - b.start)) {
    const start = Math.max(0, r.start);
    const end = Math.min(duration, r.end);
    if (end <= start) continue;
    if (prevEnd !== null && Math.abs(start - prevEnd) < EPS) {
      bounds[bounds.length - 1] = [bounds[bounds.length - 1][0], prevLevel, r.volume, r.fade];
    } else {
      bounds.push([start, base, r.volume, r.fade]);
    }
    bounds.push([end, r.volume, base, r.fade]);
    prevEnd = end;
    prevLevel = r.volume;
  }

  const points: Point[] = [];
  bounds.forEach(([t, before, after, fade], i) => {
    const roomBefore = t - (i ? bounds[i - 1][0] : 0);
    const roomAfter = (i + 1 < bounds.length ? bounds[i + 1][0] : duration) - t;
    const half = Math.min(
      fade / 2,
      i === 0 ? roomBefore : roomBefore / 2,
      i + 1 === bounds.length ? roomAfter : roomAfter / 2,
    );
    if (before === after) return;
    if (half <= EPS) {
      if (t > 0) points.push([t, before], [t, after]);
      else points.push([0, after]);
    } else {
      points.push([t - half, before], [t + half, after]);
    }
  });
  return points;
}

export function gainAt(points: Point[], base: number, t: number): number {
  if (!points.length) return base;
  if (t < points[0][0]) return points[0][1];
  for (let i = 0; i + 1 < points.length; i++) {
    const [t0, v0] = points[i];
    const [t1, v1] = points[i + 1];
    if (t0 <= t && t < t1) return v0 + ((v1 - v0) * (t - t0)) / (t1 - t0);
  }
  return points[points.length - 1][1];
}

/** The whole-track fade at the start and end of the highlight (same lengths as the server). */
export function edgeFade(t: number, duration: number): number {
  const fadeIn = Math.min(FADE_IN, duration / 4);
  const fadeOut = Math.min(FADE_OUT, duration / 4);
  let g = 1;
  if (fadeIn > 0 && t < fadeIn) g = Math.max(0, t / fadeIn);
  if (fadeOut > 0 && t > duration - fadeOut) g = Math.min(g, Math.max(0, (duration - t) / fadeOut));
  return g;
}

/** Ranges compared by value (ignores order), for "are there unapplied changes?". */
export const sameSettings = (a: MusicSettings, b: MusicSettings): boolean => {
  const norm = (s: MusicSettings) =>
    JSON.stringify({
      mode: s.mode,
      volume: +s.volume.toFixed(3),
      ranges: [...s.ranges]
        .sort((x, y) => x.start - y.start)
        .map((r) => [+r.start.toFixed(3), +r.end.toFixed(3), +r.volume.toFixed(3), +r.fade.toFixed(3)]),
    });
  return norm(a) === norm(b);
};

// ---- range editing (ranges are kept sorted and never overlap, so an index identifies a range) ----
export const MIN_RANGE = 0.2; // shortest range, seconds
export const NEW_RANGE = 5; // length of a newly added range
const round = (t: number) => Math.round(t * 100) / 100;
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** Free room around range ``i``: from the previous range's end to the next one's start. */
const room = (ranges: VolumeRange[], i: number, duration: number): [number, number] => [
  i > 0 ? ranges[i - 1].end : 0,
  i + 1 < ranges.length ? ranges[i + 1].start : duration,
];

const replaceAt = (ranges: VolumeRange[], i: number, r: VolumeRange) => ranges.map((x, j) => (j === i ? r : x));

/** Move range ``i`` (keeping its length) so it starts near ``start``, stopping at its neighbours. */
export function moveRange(ranges: VolumeRange[], i: number, start: number, duration: number): VolumeRange[] {
  const r = ranges[i];
  const len = r.end - r.start;
  const [lo, hi] = room(ranges, i, duration);
  const s = round(clamp(start, lo, Math.max(lo, hi - len)));
  return replaceAt(ranges, i, { ...r, start: s, end: round(Math.min(hi, s + len)) });
}

export function setRangeStart(ranges: VolumeRange[], i: number, t: number, duration: number): VolumeRange[] {
  const r = ranges[i];
  const [lo] = room(ranges, i, duration);
  return replaceAt(ranges, i, { ...r, start: round(clamp(t, lo, r.end - MIN_RANGE)) });
}

export function setRangeEnd(ranges: VolumeRange[], i: number, t: number, duration: number): VolumeRange[] {
  const r = ranges[i];
  const [, hi] = room(ranges, i, duration);
  return replaceAt(ranges, i, { ...r, end: round(clamp(t, r.start + MIN_RANGE, hi)) });
}

export const rangeAt = (ranges: VolumeRange[], t: number) => ranges.findIndex((r) => t >= r.start && t < r.end);

/** Insert a new range at ``t`` in the free gap there. Returns null when ``t`` is inside a range or the gap is too small. */
export function addRange(
  ranges: VolumeRange[], t: number, duration: number, volume = 0.1,
): { ranges: VolumeRange[]; index: number } | null {
  if (rangeAt(ranges, t) >= 0) return null;
  const index = ranges.filter((r) => r.end <= t).length;
  const lo = index > 0 ? ranges[index - 1].end : 0;
  const hi = index < ranges.length ? ranges[index].start : duration;
  let start = clamp(t, lo, hi);
  let end = Math.min(hi, start + NEW_RANGE);
  if (end - start < MIN_RANGE) start = Math.max(lo, end - NEW_RANGE); // near the next range: grow backwards
  end = Math.min(hi, Math.max(end, start + MIN_RANGE));
  if (end - start < MIN_RANGE) return null;
  const r: VolumeRange = { start: round(start), end: round(end), volume, fade: DEFAULT_FADE };
  return { ranges: [...ranges.slice(0, index), r, ...ranges.slice(index)], index };
}
