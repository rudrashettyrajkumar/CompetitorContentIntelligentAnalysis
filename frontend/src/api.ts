import type {
  AuthState,
  CalendarPayload,
  Campaign,
  Competitor,
  CrossInsights,
  DiffPayload,
  KeywordPerf,
  OpportunitiesPayload,
  Paged,
  PerfRow,
  PostRow,
  Profile,
  Run,
  Schedule,
  Strategy,
  Summary,
  TopContent,
} from "./types";

async function j<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    // The browser sets the multipart header (with its boundary) itself.
    headers: init?.body instanceof FormData ? {} : { "Content-Type": "application/json" },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail || body.title || detail;
    } catch {
      /* non-JSON error body */
    }
    // Validation errors arrive as a list of {msg}; everything else is plain text.
    if (Array.isArray(detail)) detail = detail.map((d) => d.msg).join("; ");
    throw new Error(detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  me: () => j<AuthState>("/api/auth/me"),
  login: (token: string) =>
    j<AuthState>("/api/auth/login", { method: "POST", body: JSON.stringify({ token }) }),
  logout: () => j<AuthState>("/api/auth/logout", { method: "POST" }),

  competitors: () => j<Competitor[]>("/api/competitors"),
  deleteCompetitor: (id: number) =>
    j<void>(`/api/competitors/${id}`, { method: "DELETE" }),
  uploadCompetitors: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return j<{ accepted: number; rejected: { row: number; reason: string }[] }>(
      "/api/competitors/upload",
      { method: "POST", body: form },
    );
  },

  runs: () => j<Run[]>("/api/runs"),
  run: (id: number) => j<Run>(`/api/runs/${id}`),
  startRun: (body: { period_days: number; adapter: string; competitor_ids?: number[] }) =>
    j<Run>("/api/runs", { method: "POST", body: JSON.stringify(body) }),

  summary: (r: number) => j<Summary>(`/api/results/${r}/summary`),
  posts: (r: number, qs: string) => j<Paged<PostRow>>(`/api/results/${r}/posts?${qs}`),
  formats: (r: number) => j<PerfRow[]>(`/api/results/${r}/formats`),
  topics: (r: number) => j<PerfRow[]>(`/api/results/${r}/topics`),
  keywords: (r: number) => j<KeywordPerf[]>(`/api/results/${r}/keywords`),
  campaigns: (r: number) => j<Campaign[]>(`/api/results/${r}/campaigns`),
  profiles: (r: number) => j<Profile[]>(`/api/results/${r}/profiles`),
  cross: (r: number) => j<CrossInsights>(`/api/results/${r}/cross`),
  topContent: (r: number) => j<TopContent>(`/api/results/${r}/top-content`),
  strategy: (r: number) => j<Strategy>(`/api/results/${r}/strategy`),
  opportunities: (r: number) => j<OpportunitiesPayload>(`/api/results/${r}/opportunities`),
  calendar: (r: number) => j<CalendarPayload>(`/api/results/${r}/calendar`),
  diff: (r: number) => j<DiffPayload>(`/api/results/${r}/diff`),

  schedules: () => j<Schedule[]>("/api/schedule"),
  createSchedule: (body: { cron: string; period_days: number; adapter: string; enabled: boolean }) =>
    j<Schedule>("/api/schedule", { method: "POST", body: JSON.stringify(body) }),
  deleteSchedule: (id: number) => j<void>(`/api/schedule/${id}`, { method: "DELETE" }),

  exportUrl: (r: number, kind: "json" | "xlsx") => `/api/exports/${r}.${kind}`,
};
