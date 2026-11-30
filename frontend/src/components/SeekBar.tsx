import { useRef } from "react";

export interface BarSegment {
  start: number;
  end: number;
  enabled: boolean;
  active: boolean; // the playhead is inside this segment
}

interface Props {
  duration: number;
  value: number; // playhead position (same unit as duration)
  segments: BarSegment[];
  markers?: number[]; // e.g. junctions between source files
  onSeek: (t: number) => void;
  label: string;
}

/** Bar showing highlight segments plus a playhead; click or drag anywhere to seek. */
export function SeekBar({ duration, value, segments, markers = [], onSeek, label }: Props) {
  const bar = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const pct = (t: number) => `${Math.min(100, Math.max(0, (t / (duration || 1)) * 100))}%`;

  const seekTo = (clientX: number) => {
    const rect = bar.current?.getBoundingClientRect();
    if (!rect || rect.width === 0) return;
    onSeek(Math.min(1, Math.max(0, (clientX - rect.left) / rect.width)) * duration);
  };

  return (
    <div
      ref={bar} className="seekbar" role="slider" aria-label={label} tabIndex={0}
      aria-valuemin={0} aria-valuemax={duration} aria-valuenow={value}
      onPointerDown={(e) => {
        dragging.current = true;
        e.currentTarget.setPointerCapture(e.pointerId);
        seekTo(e.clientX);
      }}
      onPointerMove={(e) => dragging.current && seekTo(e.clientX)}
      onPointerUp={() => { dragging.current = false; }}
      onPointerCancel={() => { dragging.current = false; }}
      onKeyDown={(e) => {
        if (e.key === "ArrowLeft") onSeek(Math.max(0, value - 5));
        if (e.key === "ArrowRight") onSeek(Math.min(duration, value + 5));
      }}
    >
      {segments.map((s, i) => (
        <div
          key={i}
          className={`seg${s.enabled ? "" : " off"}${s.active ? " active" : ""}`}
          style={{ left: pct(s.start), width: `max(2px, calc(${pct(s.end)} - ${pct(s.start)}))` }}
        />
      ))}
      {markers.map((m) => <div key={m} className="junction" style={{ left: pct(m) }} />)}
      <div className="playhead" style={{ left: pct(value) }} />
    </div>
  );
}
