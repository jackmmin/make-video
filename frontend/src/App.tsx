import { useEffect, useState } from "react";
import { api, Job, Profile } from "./api";
import { ClipEditor } from "./components/ClipEditor";
import { UploadPanel } from "./components/UploadPanel";
import { useJob } from "./hooks";

const STAGE_LABEL: Record<string, string> = {
  queued: "대기 중", analyzing: "영상 분석 중", rendering: "렌더링 중",
};

export default function App() {
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [job, setJob] = useJob(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    api.profiles().then(setProfiles).catch((e: Error) => setLoadError(e.message));
  }, []);

  const reset = () => setJob(null);
  const running = job && ["queued", "analyzing", "rendering"].includes(job.status);

  return (
    <main>
      <header>
        <h1>🎬 Highlight Studio</h1>
        {job && <button className="link" onClick={reset}>새 작업</button>}
      </header>

      {loadError && <p className="error">서버에 연결할 수 없습니다: {loadError}</p>}
      {!job && profiles.length > 0 && <UploadPanel profiles={profiles} onCreated={(j: Job) => setJob(j)} />}

      {running && (
        <section className="card">
          <h2>{STAGE_LABEL[job.status]}</h2>
          <progress value={job.progress} max={1} />
          <p>{Math.round(job.progress * 100)}%</p>
        </section>
      )}

      {job?.status === "failed" && (
        <section className="card">
          <p className="error">작업 실패: {job.error}</p>
          <button onClick={reset}>처음으로</button>
        </section>
      )}

      {job && (job.status === "planned" || job.status === "done") && job.plan && (
        <ClipEditor job={job} profiles={profiles} onJob={setJob} />
      )}

      {job?.status === "done" && (
        <section className="card">
          <h2>3. 완성된 영상</h2>
          <video controls src={api.outputUrl(job.id)} />
          <a className="primary btn" href={api.outputUrl(job.id, true)}>다운로드</a>
        </section>
      )}
    </main>
  );
}
