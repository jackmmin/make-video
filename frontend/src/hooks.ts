import { useEffect, useState } from "react";
import { api, Job } from "./api";

/** Polls a job while it is in a running state; stops by itself once it settles. */
export function useJob(initial: Job | null) {
  const [job, setJob] = useState<Job | null>(initial);
  const running = job && ["queued", "analyzing", "rendering"].includes(job.status);

  useEffect(() => {
    if (!job || !running) return;
    const timer = setInterval(() => api.getJob(job.id).then(setJob).catch(() => undefined), 1000);
    return () => clearInterval(timer);
  }, [job?.id, running]);

  return [job, setJob] as const;
}
