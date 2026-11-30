import { useEffect, useMemo, useRef, useState } from "react";
import { api, Clip, fmtTime, Job, Profile, sourceAt } from "../api";
import { DurationInput } from "./DurationInput";
import { BarSegment, SeekBar } from "./SeekBar";

interface Props {
  job: Job;
  profiles: Profile[];
  onJob: (job: Job) => void;
}

interface EditableClip extends Clip {
  enabled: boolean;
}

const SPEEDS = [0.5, 1, 1.25, 1.5, 2];

/** Clip times are on the combined timeline (all sources back to back); the player shows one source at a time. */
export function ClipEditor({ job, profiles, onJob }: Props) {
  const video = useRef<HTMLVideoElement>(null);
  const player = useRef<HTMLDivElement>(null);
  const stopAt = useRef<number | null>(null); // local time in the current source
  const pending = useRef<{ time: number; play: boolean } | null>(null); // applied after a source switch loads
  const [current, setCurrent] = useState(0);
  const [localTime, setLocalTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [clips, setClips] = useState<EditableClip[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [target, setTarget] = useState<number | null>(job.target_duration);
  const [query, setQuery] = useState(job.query ?? "");

  const sources = job.sources;
  const src = sources[current] ?? { offset: 0, duration: 1, name: "" };
  const totalDuration = job.total_duration || 1;
  const ratio = profiles.find((p) => p.name === job.profile)?.label ?? "";
  const combinedTime = src.offset + localTime;

  useEffect(() => {
    setClips((job.plan?.clips ?? []).map((c) => ({ ...c, enabled: true })));
  }, [job.plan]);

  // smooth playhead while playing (timeupdate alone only fires ~4 times a second)
  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    const tick = () => {
      if (video.current) setLocalTime(video.current.currentTime);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing]);

  const total = useMemo(() => clips.filter((c) => c.enabled).reduce((s, c) => s + (c.end - c.start), 0), [clips]);
  const activeIndex = clips.findIndex((c) => combinedTime >= c.start && combinedTime < c.end);

  /** Seek on the combined timeline, switching the player to another source file when needed. */
  const seekCombined = (t: number, play = false) => {
    const i = sourceAt(sources, t);
    const local = Math.max(0, t - sources[i].offset);
    if (i !== current) {
      pending.current = { time: local, play };
      setLocalTime(local);
      setCurrent(i);
      return;
    }
    const v = video.current;
    if (!v) return;
    v.currentTime = local;
    setLocalTime(local);
    if (play) void v.play();
  };

  const seekLocal = (t: number) => {
    stopAt.current = null; // manual seek cancels "stop at end of clip"
    if (video.current) video.current.currentTime = t;
    setLocalTime(t);
  };

  const playClip = (c: Clip) => {
    const i = sourceAt(sources, c.start);
    stopAt.current = Math.min(c.end, sources[i].offset + sources[i].duration) - sources[i].offset;
    seekCombined(c.start, true);
  };

  const togglePlay = () => {
    const v = video.current;
    if (!v) return;
    stopAt.current = null;
    if (v.paused) void v.play();
    else v.pause();
  };

  const toggleFullscreen = () => {
    if (document.fullscreenElement) void document.exitFullscreen();
    else void player.current?.requestFullscreen();
  };

  const patch = (i: number, changes: Partial<EditableClip>) =>
    setClips((prev) => prev.map((c, idx) => (idx === i ? { ...c, ...changes } : c)));

  const guarded = async (fn: () => Promise<Job>) => {
    setBusy(true);
    setError(null);
    try {
      onJob(await fn());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // highlight segments that fall inside the current source, in its local time
  const localSegments: BarSegment[] = clips
    .map((c, i) => ({ c, i }))
    .filter(({ c }) => c.end > src.offset && c.start < src.offset + src.duration)
    .map(({ c, i }) => ({
      start: Math.max(0, c.start - src.offset),
      end: Math.min(src.duration, c.end - src.offset),
      enabled: c.enabled,
      active: i === activeIndex,
    }));
  const allSegments: BarSegment[] = clips.map((c, i) => ({ ...c, active: i === activeIndex }));

  return (
    <section className="card">
      <h2>2. 장면 검토 · 편집 <small>({ratio})</small></h2>
      {job.plan?.warnings.map((w) => <p key={w} className="warn">⚠ {w}</p>)}

      {sources.length > 1 && (
        <div className="segmented sources">
          {sources.map((s, i) => (
            <button key={i} className={i === current ? "on" : ""} onClick={() => seekCombined(s.offset)} title={s.name}>
              {i + 1}. {s.name}
            </button>
          ))}
        </div>
      )}

      <div className="player" ref={player}>
        <video
          ref={video} src={api.sourceUrl(job.id, current)} onClick={togglePlay}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onLoadedMetadata={(e) => {
            const v = e.currentTarget;
            v.playbackRate = speed;
            v.muted = muted;
            const next = pending.current;
            pending.current = null;
            if (next) {
              v.currentTime = next.time;
              if (next.play) void v.play();
            }
            setLocalTime(v.currentTime);
          }}
          onTimeUpdate={(e) => {
            const v = e.currentTarget;
            setLocalTime(v.currentTime);
            if (stopAt.current !== null && v.currentTime >= stopAt.current) {
              v.pause();
              stopAt.current = null;
            }
          }}
        />
        <div className="controls">
          <SeekBar
            label="현재 영상 재생 위치" duration={src.duration} value={localTime}
            segments={localSegments} onSeek={seekLocal}
          />
          <div className="control-row">
            <button className="icon" onClick={togglePlay} title={playing ? "일시정지" : "재생"}>{playing ? "⏸" : "▶"}</button>
            <span className="clock">{fmtTime(localTime)} / {fmtTime(src.duration)}</span>
            <span className="spacer" />
            <button
              className="icon" title={muted ? "소리 켜기" : "음소거"}
              onClick={() => { const m = !muted; setMuted(m); if (video.current) video.current.muted = m; }}
            >
              {muted ? "🔇" : "🔊"}
            </button>
            <select
              className="speed" value={speed} title="재생 속도"
              onChange={(e) => { const s = Number(e.target.value); setSpeed(s); if (video.current) video.current.playbackRate = s; }}
            >
              {SPEEDS.map((s) => <option key={s} value={s}>{s}x</option>)}
            </select>
            <a className="btn icon" href={api.sourceUrl(job.id, current, true)} download={src.name} title="원본 다운로드">⬇</a>
            <button className="icon" onClick={toggleFullscreen} title="전체화면">⛶</button>
          </div>
        </div>
      </div>

      <div className="field">
        <small>전체 원본 타임라인 (업로드 순서로 이어 붙임) · {fmtTime(combinedTime)} / {fmtTime(totalDuration)}</small>
        <SeekBar
          label="전체 타임라인 재생 위치" duration={totalDuration} value={combinedTime}
          segments={allSegments} markers={sources.slice(1).map((s) => s.offset)}
          onSeek={(t) => { stopAt.current = null; seekCombined(t); }}
        />
      </div>

      <div className="replan">
        <div className="field">
          목표 길이
          <DurationInput seconds={target} onChange={setTarget} />
        </div>
        <input type="text" value={query} placeholder="찾고 싶은 장면" onChange={(e) => setQuery(e.target.value)} />
        <button
          disabled={busy || !target}
          onClick={() => guarded(() => api.replan(job.id, { target_duration: target ?? undefined, query }))}
        >
          다시 선별
        </button>
      </div>

      <table>
        <thead><tr><th /><th>#</th>{sources.length > 1 && <th>영상</th>}<th>시작</th><th>끝</th><th>길이</th><th>점수</th><th /></tr></thead>
        <tbody>
          {clips.map((c, i) => (
            <tr key={`${c.start}-${i}`} className={`${c.enabled ? "" : "off"}${i === activeIndex ? " playing" : ""}`}>
              <td><input type="checkbox" checked={c.enabled} onChange={(e) => patch(i, { enabled: e.target.checked })} /></td>
              <td>{i + 1}</td>
              {sources.length > 1 && <td>{sourceAt(sources, c.start) + 1}</td>}
              <td><TimeInput value={c.start} max={c.end - 1} onChange={(start) => patch(i, { start })} /></td>
              <td><TimeInput value={c.end} min={c.start + 1} max={totalDuration} onChange={(end) => patch(i, { end })} /></td>
              <td>{(c.end - c.start).toFixed(0)}s</td>
              <td><span className="bar"><i style={{ width: `${Math.min(100, c.score * 100)}%` }} /></span></td>
              <td><button className="link" onClick={() => playClip(c)} title="이 클립 재생">▶</button></td>
            </tr>
          ))}
        </tbody>
      </table>

      <p>
        선택된 총 길이 <b>{fmtTime(total)}</b> / 목표 {fmtTime(job.target_duration)} · 원본 전체 {fmtTime(totalDuration)}
      </p>
      {error && <p className="error">{error}</p>}
      <button
        className="primary" disabled={busy || total <= 0}
        onClick={() => guarded(() => api.render(job.id, clips.filter((c) => c.enabled).map(({ start, end, score }) => ({ start, end, score }))))}
      >
        최종 영상 렌더링
      </button>
    </section>
  );
}

function TimeInput({ value, min = 0, max, onChange }: { value: number; min?: number; max: number; onChange: (v: number) => void }) {
  return (
    <input
      className="time" type="number" step={1} min={min} max={max} value={Math.round(value)}
      onChange={(e) => onChange(Math.min(max, Math.max(min, Number(e.target.value))))}
    />
  );
}
