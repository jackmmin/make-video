import { useEffect, useRef, useState } from "react";
import { api, Job, Limits, Profile } from "../api";
import { DurationInput } from "./DurationInput";

interface Props {
  profiles: Profile[];
  onCreated: (job: Job) => void;
}

const mb = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(0)} MB`;
const gb = (bytes: number) => `${+(bytes / 1024 ** 3).toFixed(1)}GB`;
const DEFAULT_LIMITS: Limits = { max_files: 20, max_file_bytes: 5 * 1024 ** 3 };

export function UploadPanel({ profiles, onCreated }: Props) {
  const [files, setFiles] = useState<File[]>([]);
  const [profile, setProfile] = useState(profiles[0]?.name ?? "");
  const [target, setTarget] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [limits, setLimits] = useState<Limits>(DEFAULT_LIMITS);
  const [notices, setNotices] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.limits().then(setLimits).catch(() => undefined);
  }, []);

  /** Adds picked files, skipping (and reporting) ones over the size limit or beyond the count limit. */
  const add = (list: FileList | null) => {
    const videos = Array.from(list ?? []).filter((f) => f.type.startsWith("video/") || /\.(mp4|mov|mkv|avi|webm|m4v|mts|ts)$/i.test(f.name));
    const skipped: string[] = [];
    const fitting = videos.filter((f) => {
      if (f.size <= limits.max_file_bytes) return true;
      skipped.push(`${f.name} – ${gb(limits.max_file_bytes)} 초과로 제외`);
      return false;
    });
    const room = Math.max(0, limits.max_files - files.length);
    if (fitting.length > room) {
      skipped.push(`최대 ${limits.max_files}개까지 올릴 수 있어 ${fitting.length - room}개는 추가하지 않았습니다`);
    }
    setNotices(skipped);
    if (room > 0 && fitting.length) setFiles((prev) => [...prev, ...fitting.slice(0, room)]);
  };
  const move = (i: number, delta: number) =>
    setFiles((prev) => {
      const next = [...prev];
      const j = i + delta;
      if (j < 0 || j >= next.length) return prev;
      [next[i], next[j]] = [next[j], next[i]];
      return next;
    });
  const remove = (i: number) => setFiles((prev) => prev.filter((_, idx) => idx !== i));

  const totalSize = files.reduce((s, f) => s + f.size, 0);
  const ready = files.length > 0 && target !== null && target > 0 && progress === null;

  const submit = async () => {
    if (!ready) return;
    setError(null);
    setProgress(0);
    try {
      onCreated(await api.upload(files, { profile, query, target_duration: String(target) }, setProgress));
    } catch (e) {
      setError((e as Error).message);
      setProgress(null);
    }
  };

  return (
    <section className="card">
      <h2>1. 영상 업로드</h2>
      <div
        className={`drop ${files.length ? "has-file" : ""}`}
        onClick={() => input.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          add(e.dataTransfer.files);
        }}
      >
        <input
          ref={input} type="file" accept="video/*" multiple hidden
          onChange={(e) => { add(e.target.files); e.target.value = ""; }}
        />
        클릭하거나 영상 파일들을 끌어다 놓으세요
        <br />
        <small>최대 {limits.max_files}개 · 파일당 최대 {gb(limits.max_file_bytes)}</small>
      </div>
      {notices.map((n) => <p key={n} className="warn">⚠ {n}</p>)}

      {files.length > 0 && (
        <div className="files">
          <small>
            아래 순서대로 이어 붙여 하나로 편집합니다 · {files.length}/{limits.max_files}개, {mb(totalSize)}
          </small>
          <ol>
            {files.map((f, i) => (
              <li key={`${f.name}-${f.size}-${i}`}>
                <span className="name" title={f.name}>{f.name}</span>
                <small>{mb(f.size)}</small>
                <button className="icon" disabled={i === 0} onClick={() => move(i, -1)} title="위로">▲</button>
                <button className="icon" disabled={i === files.length - 1} onClick={() => move(i, 1)} title="아래로">▼</button>
                <button className="icon" onClick={() => remove(i)} title="빼기">✕</button>
              </li>
            ))}
          </ol>
        </div>
      )}

      <div className="field">
        화면 비율
        <div className="segmented">
          {profiles.map((p) => (
            <button key={p.name} className={p.name === profile ? "on" : ""} onClick={() => setProfile(p.name)}>
              {p.label}
            </button>
          ))}
        </div>
      </div>

      <div className="field">
        목표 길이
        <DurationInput seconds={target} onChange={setTarget} />
        <small>상한입니다. 쓸만한 장면이 부족하면 더 짧게 편집됩니다.</small>
      </div>

      <label>
        찾고 싶은 장면 (선택)
        <input
          type="text" value={query} placeholder="예: 골 넣는 장면, 웃는 사람들"
          onChange={(e) => setQuery(e.target.value)}
        />
        <small>CLIP/Whisper 플러그인이 설치된 경우에만 반영됩니다.</small>
      </label>

      {progress !== null && <progress value={progress} max={1} />}
      {error && <p className="error">{error}</p>}
      <button className="primary" disabled={!ready} onClick={submit}>
        {progress === null ? "분석 시작" : `업로드 중... ${Math.round(progress * 100)}%`}
      </button>
    </section>
  );
}
