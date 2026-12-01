import { useEffect, useState } from "react";
import { api, fmtTime, isActive, JobSummary, Profile, statusLabel } from "../api";

interface Props {
  currentId: string | null;
  profiles: Profile[];
  refreshKey: string; // changes whenever the current job changes state, forcing a reload
  onOpen: (id: string) => void;
  onDeleted: (id: string) => void;
}

const POLL_MS = 2000;

/** Stop every player streaming this job's files: a paused <video> keeps its download open,
 *  which on Windows locks the file on the server so the job folder can't be deleted. */
function releaseMedia(jobId: string) {
  document.querySelectorAll("video").forEach((v) => {
    if (!v.currentSrc.includes(`/api/jobs/${jobId}/`)) return;
    v.pause();
    v.removeAttribute("src");
    v.load(); // aborts the pending request
  });
}

/** Every job on the server, newest first. Keeps polling while any of them is still working. */
export function JobList({ currentId, profiles, refreshKey, onOpen, onDeleted }: Props) {
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const anyActive = jobs.some(isActive);

  useEffect(() => {
    let alive = true;
    const load = () => api.listJobs().then((j) => alive && setJobs(j)).catch(() => undefined);
    void load();
    const timer = anyActive ? setInterval(load, POLL_MS) : undefined;
    return () => {
      alive = false;
      if (timer) clearInterval(timer);
    };
  }, [refreshKey, anyActive]);

  if (jobs.length === 0) return null;

  const remove = async (j: JobSummary, title: string) => {
    if (!confirm(`"${title}" 작업을 삭제할까요?
업로드한 원본과 분석·렌더링 결과 파일이 모두 지워지며 되돌릴 수 없습니다.`)) return;
    setError(null);
    try {
      releaseMedia(j.id);
      await api.deleteJob(j.id);
      setJobs((prev) => prev.filter((x) => x.id !== j.id));
      onDeleted(j.id);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <section className="card">
      <h2>작업 목록</h2>
      {error && <p className="error">{error}</p>}
      <ul className="jobs">
        {jobs.map((j) => {
          const title = j.names.length > 1 ? `${j.names[0]} 외 ${j.names.length - 1}개` : j.names[0] ?? "영상";
          const ratio = profiles.find((p) => p.name === j.profile)?.label ?? j.profile;
          return (
            <li key={j.id} className="job-row">
              <button className={`job ${j.id === currentId ? "current" : ""}`} onClick={() => onOpen(j.id)} title={j.names.join("\n")}>
                <span className="job-title">{title}</span>
                <span className={`status ${j.status}`}>{statusLabel(j)}</span>
                <small>
                  {ratio} · 목표 {fmtTime(j.target_duration)} · {new Date(j.created_at * 1000).toLocaleString()}
                </small>
                {isActive(j) && <progress value={j.queue_ahead ? 0 : j.progress} max={1} />}
                {j.status === "failed" && j.error && <small className="error">{j.error}</small>}
              </button>
              <button
                className="icon delete" disabled={isActive(j)} onClick={() => remove(j, title)}
                title={isActive(j) ? "진행 중인 작업은 삭제할 수 없습니다" : "작업 삭제"} aria-label="작업 삭제"
              >
                🗑
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
