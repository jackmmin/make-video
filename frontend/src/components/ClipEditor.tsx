import { useEffect, useMemo, useRef, useState } from "react";
import { api, Clip, fmtTime, Job, Profile, sourceAt } from "../api";
import { DurationInput } from "./DurationInput";

interface Props {
  job: Job;
  profiles: Profile[];
  onJob: (job: Job) => void;
}

interface EditableClip extends Clip {
  enabled: boolean;
}

/** Clip times are on the combined timeline (all sources back to back); the player shows one source at a time. */
export function ClipEditor({ job, profiles, onJob }: Props) {
  const video = useRef<HTMLVideoElement>(null);
  const stopAt = useRef<number | null>(null); // local time in the current source
  const pendingSeek = useRef<number | null>(null);
  const [current, setCurrent] = useState(0);
  const [clips, setClips] = useState<EditableClip[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [target, setTarget] = useState<number | null>(job.target_duration);
  const [query, setQuery] = useState(job.query ?? "");

  const sources = job.sources;
  const totalDuration = job.total_duration || 1;
  const ratio = profiles.find((p) => p.name === job.profile)?.label ?? "";

  useEffect(() => {
    setClips((job.plan?.clips ?? []).map((c) => ({ ...c, enabled: true })));
  }, [job.plan]);

  const total = useMemo(() => clips.filter((c) => c.enabled).reduce((s, c) => s + (c.end - c.start), 0), [clips]);

  const play = (c: Clip) => {
    const i = sourceAt(sources, c.start);
    const local = c.start - sources[i].offset;
    stopAt.current = Math.min(c.end, sources[i].offset + sources[i].duration) - sources[i].offset;
    if (i !== current) {
      pendingSeek.current = local; // applied once the other file has loaded
      setCurrent(i);
      return;
    }
    const v = video.current;
    if (!v) return;
    v.currentTime = local;
    void v.play();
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

  return (
    <section className="card">
      <h2>2. 장면 검토 · 편집 <small>({ratio})</small></h2>
      {job.plan?.warnings.map((w) => <p key={w} className="warn">⚠ {w}</p>)}

      {sources.length > 1 && (
        <div className="segmented sources">
          {sources.map((s, i) => (
            <button key={i} className={i === current ? "on" : ""} onClick={() => setCurrent(i)} title={s.name}>
              {i + 1}. {s.name}
            </button>
          ))}
        </div>
      )}

      <video
        ref={video} controls src={api.sourceUrl(job.id, current)}
        onLoadedMetadata={(e) => {
          if (pendingSeek.current === null) return;
          e.currentTarget.currentTime = pendingSeek.current;
          pendingSeek.current = null;
          void e.currentTarget.play();
        }}
        onTimeUpdate={(e) => {
          if (stopAt.current !== null && e.currentTarget.currentTime >= stopAt.current) {
            e.currentTarget.pause();
            stopAt.current = null;
          }
        }}
      />

      <div className="timeline" title="전체 원본(업로드 순서로 이어 붙임)에서 선택된 구간">
        {sources.slice(1).map((s) => (
          <div key={s.offset} className="junction" style={{ left: `${(s.offset / totalDuration) * 100}%` }} />
        ))}
        {clips.map((c, i) => (
          <div
            key={i} className={c.enabled ? "seg" : "seg off"}
            style={{ left: `${(c.start / totalDuration) * 100}%`, width: `${Math.max(0.3, ((c.end - c.start) / totalDuration) * 100)}%` }}
            onClick={() => play(c)}
          />
        ))}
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
            <tr key={`${c.start}-${i}`} className={c.enabled ? "" : "off"}>
              <td><input type="checkbox" checked={c.enabled} onChange={(e) => patch(i, { enabled: e.target.checked })} /></td>
              <td>{i + 1}</td>
              {sources.length > 1 && <td>{sourceAt(sources, c.start) + 1}</td>}
              <td><TimeInput value={c.start} max={c.end - 1} onChange={(start) => patch(i, { start })} /></td>
              <td><TimeInput value={c.end} min={c.start + 1} max={totalDuration} onChange={(end) => patch(i, { end })} /></td>
              <td>{(c.end - c.start).toFixed(0)}s</td>
              <td><span className="bar"><i style={{ width: `${Math.min(100, c.score * 100)}%` }} /></span></td>
              <td><button className="link" onClick={() => play(c)}>▶</button></td>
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
