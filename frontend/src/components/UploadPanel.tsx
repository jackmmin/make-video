import { useRef, useState } from "react";
import { api, Job, Profile } from "../api";

interface Props {
  profiles: Profile[];
  onCreated: (job: Job) => void;
}

export function UploadPanel({ profiles, onCreated }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [profile, setProfile] = useState(profiles[0]?.name ?? "");
  const [minutes, setMinutes] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const selected = profiles.find((p) => p.name === profile);
  const maxMin = selected ? selected.hard_max_duration / 60 : 15;
  const defaultMin = selected ? selected.target_duration / 60 : 10;

  const submit = async () => {
    if (!file) return;
    setError(null);
    setProgress(0);
    try {
      const job = await api.upload(
        file,
        { profile, query, target_duration: String((minutes ?? defaultMin) * 60) },
        setProgress,
      );
      onCreated(job);
    } catch (e) {
      setError((e as Error).message);
      setProgress(null);
    }
  };

  return (
    <section className="card">
      <h2>1. 영상 업로드</h2>
      <div
        className={`drop ${file ? "has-file" : ""}`}
        onClick={() => input.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          setFile(e.dataTransfer.files[0] ?? null);
        }}
      >
        <input ref={input} type="file" accept="video/*" hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        {file ? `${file.name} (${(file.size / 1024 / 1024).toFixed(0)} MB)` : "클릭하거나 영상 파일을 끌어다 놓으세요"}
      </div>

      <label>
        프리셋
        <select value={profile} onChange={(e) => { setProfile(e.target.value); setMinutes(null); }}>
          {profiles.map((p) => <option key={p.name} value={p.name}>{p.label}</option>)}
        </select>
        <small>{selected?.description}</small>
      </label>

      <label>
        목표 길이: <b>{(minutes ?? defaultMin).toFixed(1)}분</b> (최대 {maxMin}분)
        <input
          type="range" min={1} max={maxMin} step={0.5}
          value={minutes ?? defaultMin} onChange={(e) => setMinutes(Number(e.target.value))}
        />
      </label>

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
      <button className="primary" disabled={!file || progress !== null} onClick={submit}>
        {progress === null ? "분석 시작" : "업로드 중..."}
      </button>
    </section>
  );
}
