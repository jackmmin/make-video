import type { MusicSettings } from "./music";

export interface Clip {
  start: number;
  end: number;
  score: number;
}

export interface Plan {
  profile: string;
  clips: Clip[];
  total_duration: number;
  warnings: string[];
}

export type JobStatus = "queued" | "analyzing" | "planned" | "rendering" | "done" | "mixing" | "failed";

export interface Source {
  name: string;
  offset: number; // start on the combined timeline (sources play back to back)
  duration: number;
  width: number;
  height: number;
  has_audio: boolean;
}

export interface Job {
  id: string;
  profile: string;
  target_duration: number;
  query: string | null;
  names: string[];
  status: JobStatus;
  progress: number;
  error: string | null;
  sources: Source[];
  total_duration: number;
  plan: Plan | null;
  created_at: number; // unix seconds
  queue_ahead: number | null; // jobs that run before this one (null when not waiting)
  output_duration: number | null; // length of the rendered highlight
  output_rev: number | null; // changes whenever the served highlight file is replaced
  music_name: string | null; // uploaded background music (null = none)
  music: MusicSettings | null; // music settings last applied
  music_applied: boolean; // false while the uploaded music is not mixed in yet
  music_warning: string | null;
}

export interface Waveform {
  duration: number;
  peaks: number[]; // 0..1
  gain_db?: number; // music only: gain the server mix applies (loudness normalisation)
}

/** A job as listed in the job list (no plan). */
export type JobSummary = Omit<Job, "plan">;

export const ACTIVE_STATUSES: JobStatus[] = ["queued", "analyzing", "rendering", "mixing"];
export const isActive = (j: Pick<Job, "status">) => ACTIVE_STATUSES.includes(j.status);

/** Human label for a job state, accounting for jobs still waiting for the single worker. */
export const statusLabel = (j: Pick<Job, "status" | "queue_ahead">): string => {
  if (j.queue_ahead !== null && j.queue_ahead > 0) return `대기 중 (앞에 ${j.queue_ahead}개)`;
  return { queued: "대기 중", analyzing: "분석 중", planned: "검토 대기", rendering: "렌더링 중", done: "완료", mixing: "음악 적용 중", failed: "실패" }[j.status];
};

export interface Profile {
  name: string;
  label: string;
  width: number;
  height: number;
}

/** Index of the source that contains combined time `t`. */
export const sourceAt = (sources: Source[], t: number): number => {
  let i = 0;
  while (i + 1 < sources.length && t >= sources[i + 1].offset) i++;
  return i;
};

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `요청 실패 (${res.status})`);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export interface Limits {
  max_files: number;
  max_file_bytes: number;
}

export const api = {
  profiles: () => request<Profile[]>("/api/profiles"),
  limits: () => request<Limits>("/api/limits"),
  getJob: (id: string) => request<Job>(`/api/jobs/${id}`),
  listJobs: () => request<JobSummary[]>("/api/jobs"),
  deleteJob: (id: string) => request<void>(`/api/jobs/${id}`, { method: "DELETE" }),
  replan: (id: string, body: { profile?: string; target_duration?: number; query?: string }) =>
    request<Job>(`/api/jobs/${id}/plan`, json(body)),
  render: (id: string, clips: Clip[]) => request<Job>(`/api/jobs/${id}/render`, json({ clips })),
  sourceUrl: (id: string, index: number, download = false) =>
    `/api/jobs/${id}/sources/${index}${download ? "?download=true" : ""}`,
  /** ``rev`` (Job.output_rev) makes the browser fetch a re-mixed file instead of its cached copy. */
  outputUrl: (id: string, download = false, rev?: number | null, plain = false) => {
    const q = new URLSearchParams();
    if (download) q.set("download", "true");
    if (plain) q.set("plain", "true");
    if (rev) q.set("v", String(rev));
    const qs = q.toString();
    return `/api/jobs/${id}/output${qs ? `?${qs}` : ""}`;
  },
  musicUrl: (id: string, rev: string) => `/api/jobs/${id}/music?v=${encodeURIComponent(rev)}`,
  waveform: (id: string, track: "base" | "music") => request<Waveform>(`/api/jobs/${id}/waveform?track=${track}`),
  uploadMusic: (id: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Job>(`/api/jobs/${id}/music`, { method: "PUT", body: form });
  },
  deleteMusic: (id: string) => request<Job>(`/api/jobs/${id}/music`, { method: "DELETE" }),
  applyMusic: (id: string, settings: MusicSettings) => request<Job>(`/api/jobs/${id}/music/apply`, json(settings)),

  /** Upload with progress (fetch cannot report upload progress). Files are edited in this order. */
  upload(files: File[], fields: Record<string, string>, onProgress: (p: number) => void): Promise<Job> {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      Object.entries(fields).forEach(([k, v]) => v && form.append(k, v));
      files.forEach((f) => form.append("files", f));
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/jobs");
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      xhr.onload = () => {
        if (xhr.status === 201) return resolve(JSON.parse(xhr.responseText));
        let detail = `업로드 실패 (${xhr.status})`;
        try { detail = JSON.parse(xhr.responseText).detail ?? detail; } catch { /* keep default */ }
        reject(new Error(detail));
      };
      xhr.onerror = () => reject(new Error("네트워크 오류"));
      xhr.send(form);
    });
  },
};

export const fmtTime = (s: number): string => {
  const m = Math.floor(s / 60);
  return `${m}:${Math.floor(s % 60).toString().padStart(2, "0")}`;
};
