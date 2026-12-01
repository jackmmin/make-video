import { useEffect, useRef } from "react";
import { Waveform } from "../api";
import { edgeFade, gainAt, moveRange, Point, setRangeEnd, setRangeStart, VolumeRange } from "../music";

interface Props {
  duration: number; // highlight length: the lane spans the finished video, not the sources
  time: number; // playhead
  ranges: VolumeRange[];
  selected: number | null;
  points: Point[]; // volume envelope
  base: number; // overall music volume
  baseWave: Waveform | null; // the highlight's own sound
  musicWave: Waveform | null;
  onSeek: (t: number) => void;
  onSelect: (index: number | null) => void;
  onRanges: (ranges: VolumeRange[]) => void;
}

type Drag =
  | { kind: "seek" }
  | { kind: "move" | "start" | "end"; index: number; grab: number; moved: boolean };

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/**
 * One lane over the finished highlight: original sound (top), music after the volume curve (bottom),
 * the curve itself, and the volume ranges — drag a range to move it, drag its edges to resize it,
 * click empty space to seek.
 */
export function MusicLane({
  duration, time, ranges, selected, points, base, baseWave, musicWave, onSeek, onSelect, onRanges,
}: Props) {
  const lane = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const drag = useRef<Drag | null>(null);
  const span = duration || 1;
  const pct = (t: number) => `${Math.min(100, Math.max(0, (t / span) * 100))}%`;

  const timeAt = (clientX: number) => {
    const rect = lane.current!.getBoundingClientRect();
    return Math.min(1, Math.max(0, (clientX - rect.left) / (rect.width || 1))) * span;
  };

  // redraw on data change and on resize
  useEffect(() => {
    const el = canvas.current;
    const box = lane.current;
    if (!el || !box) return;
    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      const w = box.clientWidth;
      const h = box.clientHeight;
      el.width = Math.round(w * dpr);
      el.height = Math.round(h * dpr);
      const g = el.getContext("2d");
      if (!g || w === 0) return;
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);
      const mid = h / 2;
      const peakAt = (wave: Waveform, t: number) => {
        const n = wave.peaks.length;
        return n ? wave.peaks[Math.min(n - 1, Math.floor((t / (wave.duration || 1)) * n))] : 0;
      };
      if (baseWave) {
        g.fillStyle = css("--muted");
        for (let x = 0; x < w; x++) {
          const p = peakAt(baseWave, ((x + 0.5) / w) * span);
          g.fillRect(x, mid - p * (mid - 2), 1, Math.max(0.5, p * (mid - 2)));
        }
      }
      if (musicWave && musicWave.duration > 0) {
        g.fillStyle = css("--accent");
        for (let x = 0; x < w; x++) {
          const t = ((x + 0.5) / w) * span;
          const level = gainAt(points, base, t) * edgeFade(t, span);
          const p = peakAt(musicWave, t % musicWave.duration) * level;
          g.fillRect(x, mid, 1, Math.max(0.5, p * (mid - 2)));
        }
      }
      // the volume curve: top of the lane = 100%, bottom = 0%
      g.strokeStyle = css("--warn");
      g.lineWidth = 1.5;
      g.beginPath();
      for (let x = 0; x <= w; x++) {
        const y = 2 + (1 - gainAt(points, base, (x / w) * span)) * (h - 4);
        if (x === 0) g.moveTo(x, y);
        else g.lineTo(x, y);
      }
      g.stroke();
      g.strokeStyle = css("--line");
      g.lineWidth = 1;
      g.beginPath();
      g.moveTo(0, mid);
      g.lineTo(w, mid);
      g.stroke();
    };
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(box);
    return () => observer.disconnect();
  }, [span, points, base, baseWave, musicWave]);

  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    const target = e.target as HTMLElement;
    const kind = target.dataset.drag as "move" | "start" | "end" | undefined;
    const index = target.dataset.index !== undefined ? Number(target.dataset.index) : null;
    e.currentTarget.setPointerCapture(e.pointerId);
    const t = timeAt(e.clientX);
    if (kind && index !== null) {
      onSelect(index);
      drag.current = { kind, index, grab: t - ranges[index].start, moved: false };
    } else {
      onSelect(null);
      drag.current = { kind: "seek" };
      onSeek(t);
    }
  };

  const onPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    const t = timeAt(e.clientX);
    if (d.kind === "seek") return onSeek(t);
    d.moved = true;
    if (d.kind === "move") onRanges(moveRange(ranges, d.index, t - d.grab, span));
    if (d.kind === "start") onRanges(setRangeStart(ranges, d.index, t, span));
    if (d.kind === "end") onRanges(setRangeEnd(ranges, d.index, t, span));
  };

  const onPointerUp = () => {
    const d = drag.current;
    if (d && d.kind === "move" && !d.moved) onSeek(ranges[d.index].start); // a click on a range jumps to it
    drag.current = null;
  };

  return (
    <div
      ref={lane} className="music-lane" role="group" aria-label="음악 볼륨 구간"
      onPointerDown={onPointerDown} onPointerMove={onPointerMove}
      onPointerUp={onPointerUp} onPointerCancel={() => { drag.current = null; }}
    >
      <canvas ref={canvas} />
      <span className="lane-label top">원본 소리</span>
      <span className="lane-label bottom">음악</span>
      {ranges.map((r, i) => (
        <div
          key={i} data-drag="move" data-index={i}
          className={`vol-range${i === selected ? " on" : ""}`}
          style={{ left: pct(r.start), width: `calc(${pct(r.end)} - ${pct(r.start)})` }}
          title={`${r.start.toFixed(1)}초 ~ ${r.end.toFixed(1)}초 · 볼륨 ${Math.round(r.volume * 100)}%`}
        >
          <span className="handle start" data-drag="start" data-index={i} />
          <span className="vol-label" data-drag="move" data-index={i}>{Math.round(r.volume * 100)}%</span>
          <span className="handle end" data-drag="end" data-index={i} />
        </div>
      ))}
      <div className="playhead" style={{ left: pct(time) }} />
    </div>
  );
}
