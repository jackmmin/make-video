import { useEffect, useState } from "react";
import { api, isActive, Job, Profile, statusLabel } from "./api";
import { ClipEditor } from "./components/ClipEditor";
import { JobList } from "./components/JobList";
import { OutputPanel } from "./components/OutputPanel";
import { UploadPanel } from "./components/UploadPanel";
import { useJob } from "./hooks";

/** The open job lives in the URL (#job=<id>) so a refresh or bookmark returns to it. */
const jobIdFromHash = () => new URLSearchParams(location.hash.slice(1)).get("job");

export default function App() {
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [job, setJob] = useJob(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    api.profiles().then(setProfiles).catch((e: Error) => setLoadError(e.message));
  }, []);

  const open = (id: string | null) => {
    if (!id) return setJob(null);
    api.getJob(id).then(setJob).catch(() => setJob(null));
  };

  // restore from the URL on load, and follow back/forward navigation
  useEffect(() => {
    open(jobIdFromHash());
    const onHash = () => open(jobIdFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // keep the URL in sync with the open job
  useEffect(() => {
    const want = job ? `#job=${job.id}` : "";
    if (location.hash !== want) history.replaceState(null, "", want || location.pathname);
  }, [job?.id]);

  const reset = () => setJob(null);
  const running = job && isActive(job) && job.status !== "mixing"; // mixing happens inside the output card
  const rendered = job && (job.status === "done" || job.status === "mixing");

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
          <h2>{statusLabel(job)}</h2>
          {job.queue_ahead ? (
            <p>앞에 {job.queue_ahead}개 작업을 처리한 뒤 시작합니다. 이 화면을 떠나도 작업은 계속 진행되며, 아래 작업 목록에서 다시 열 수 있습니다.</p>
          ) : (
            <>
              <progress value={job.progress} max={1} />
              <p>{Math.round(job.progress * 100)}% · 이 화면을 떠나도 작업은 계속 진행됩니다.</p>
            </>
          )}
        </section>
      )}

      {job?.status === "failed" && (
        <section className="card">
          <p className="error">작업 실패: {job.error}</p>
          <button onClick={reset}>처음으로</button>
        </section>
      )}

      {job && (job.status === "planned" || rendered) && job.plan && (
        <ClipEditor job={job} profiles={profiles} onJob={setJob} />
      )}

      {job && rendered && <OutputPanel key={job.id} job={job} onJob={setJob} />}

      <JobList
        currentId={job?.id ?? null}
        profiles={profiles}
        refreshKey={`${job?.id}-${job?.status}`}
        onOpen={open}
        onDeleted={(id) => { if (id === job?.id) reset(); }}
      />
    </main>
  );
}
