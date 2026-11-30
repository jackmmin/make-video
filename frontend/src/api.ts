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

export type JobStatus = "queued" | "analyzing" | "planned" | "rendering" | "done" | "failed";

export interface Job {
  id: string;
  profile: string;
  target_duration: number | null;
  query: string | null;
  status: JobStatus;
  progress: number;
  error: string | null;
  media: { duration: number; width: number; height: number; has_audio: boolean } | null;
  plan: Plan | null;
}

export interface Profile {
  name: string;
  label: string;
  description: string;
  target_duration: number;
  hard_max_duration: number;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `요청 실패 (${res.status})`);
  }
  return res.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  profiles: () => request<Profile[]>("/api/profiles"),
  getJob: (id: string) => request<Job>(`/api/jobs/${id}`),
  replan: (id: string, body: { profile?: string; target_duration?: number; query?: string }) =>
    request<Job>(`/api/jobs/${id}/plan`, json(body)),
  render: (id: string, clips: Clip[]) => request<Job>(`/api/jobs/${id}/render`, json({ clips })),
  sourceUrl: (id: string) => `/api/jobs/${id}/source`,
  outputUrl: (id: string, download = false) => `/api/jobs/${id}/output${download ? "?download=true" : ""}`,

  /** Upload with progress (fetch cannot report upload progress). */
  upload(file: File, fields: Record<string, string>, onProgress: (p: number) => void): Promise<Job> {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      Object.entries(fields).forEach(([k, v]) => v && form.append(k, v));
      form.append("file", file);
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
