import { useEffect, useMemo, useRef, useState } from "react";
import { api, Clip, fmtTime, Job, Profile } from "../api";

interface Props {
  job: Job;
  profiles: Profile[];
  onJob: (job: Job) => void;
}

interface EditableClip extends Clip {
  enabled: boolean;
}

export function ClipEditor({ job, profiles, onJob }: Props) {
  const video = useRef<HTMLVideoElement>(null);
  const stopAt = useRef<number | null>(null);
  const [clips, setClips] = useState<EditableClip[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [minutes, setMinutes] = useState((job.target_duration ?? 600) / 60);
  const [query, setQuery] = useState(job.query ?? "");

  const profile = profiles.find((p) => p.name === job.profile);
  const maxSec = profile?.hard_max_duration ?? 900;
  const sourceDuration = job.media?.duration ?? 1;

  useEffect(() => {
    setClips((job.plan?.clips ?? []).map((c) => ({ ...c, enabled: true })));
  }, [job.plan]);

  const total = useMemo(() => clips.filter((c) => c.enabled).reduce((s, c) => s + (c.end - c.start), 0), [clips]);
  const overLimit = total > maxSec + 0.5;

  const play = (c: Clip) => {
    const v = video.current;
    if (!v) return;
    v.currentTime = c.start;
    stopAt.current = c.end;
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
      <h2>2. 장면 검토 · 편집</h2>
      {job.plan?.warnings.map((w) => <p key={w} className="warn">⚠ {w}</p>)}

      <video
        ref={video} controls src={api.sourceUrl(job.id)}
        onTimeUpdate={(e) => {
          if (stopAt.current !== null && e.currentTarget.currentTime >= stopAt.current) {
            e.currentTarget.pause();
            stopAt.current = null;
          }
        }}
      />

      <div className="timeline" title="원본 영상에서 선택된 구간">
        {clips.map((c, i) => (
          <div
            key={i} className={c.enabled ? "seg" : "seg off"}
            style={{ left: `${(c.start / sourceDuration) * 100}%`, width: `${Math.max(0.3, ((c.end - c.start) / sourceDuration) * 100)}%` }}
            onClick={() => play(c)}
          />
        ))}
      </div>

      <div className="replan">
        <label>
          목표 {minutes.toFixed(1)}분
          <input type="range" min={1} max={maxSec / 60} step={0.5} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} />
        </label>
        <input type="text" value={query} placeholder="찾고 싶은 장면" onChange={(e) => setQuery(e.target.value)} />
        <button disabled={busy} onClick={() => guarded(() => api.replan(job.id, { target_duration: minutes * 60, query }))}>
          다시 선별
        </button>
      </div>

      <table>
        <thead><tr><th /><th>#</th><th>시작</th><th>끝</th><th>길이</th><th>점수</th><th /></tr></thead>
        <tbody>
          {clips.map((c, i) => (
            <tr key={`${c.start}-${i}`} className={c.enabled ? "" : "off"}>
              <td><input type="checkbox" checked={c.enabled} onChange={(e) => patch(i, { enabled: e.target.checked })} /></td>
              <td>{i + 1}</td>
              <td><TimeInput value={c.start} max={c.end - 1} onChange={(start) => patch(i, { start })} /></td>
              <td><TimeInput value={c.end} min={c.start + 1} max={sourceDuration} onChange={(end) => patch(i, { end })} /></td>
              <td>{(c.end - c.start).toFixed(0)}s</td>
              <td><span className="bar"><i style={{ width: `${Math.min(100, c.score * 100)}%` }} /></span></td>
              <td><button className="link" onClick={() => play(c)}>▶</button></td>
            </tr>
          ))}
        </tbody>
      </table>

      <p className={overLimit ? "error" : ""}>
        선택된 총 길이 <b>{fmtTime(total)}</b> / 최대 {fmtTime(maxSec)}
        {overLimit && " — 초과: 클립을 줄여주세요"}
      </p>
      {error && <p className="error">{error}</p>}
      <button
        className="primary" disabled={busy || overLimit || total <= 0}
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
