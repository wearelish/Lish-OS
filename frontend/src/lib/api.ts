/**
 * Typed API client — all requests go through Nginx → backend at /api.
 */

const API_BASE =
  typeof window === "undefined"
    ? (process.env.INTERNAL_API_BASE_URL ?? "http://backend:8000/api")
    : "/api";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path}`;
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...init?.headers },
    ...init,
  });
  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText);
    throw new ApiError(res.status, text);
  }
  return res.json() as Promise<T>;
}

// ── Types ─────────────────────────────────────────────────────────────────────

export interface HealthResponse {
  status: "healthy" | "degraded" | "unhealthy";
  version: string;
  environment: string;
  services: { database: string; cache: string };
}

export type TaskStatus =
  | "PENDING"
  | "PLANNING"
  | "DISPATCHING"
  | "EXECUTING"
  | "AGGREGATING"
  | "COMPLETED"
  | "FAILED";

export interface TaskStatusResponse {
  task_id: string;
  status: TaskStatus;
  goal: string;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number;
  step_count: number;
  log_count: number;
  plan_category: string | null;
}

export interface WorkflowStep {
  step_index: number;
  task_id: string;
  title: string;
  description: string;
  employee_type: string;
  status: "pending" | "running" | "success" | "failed" | "skipped";
  duration_ms: number;
  output_preview: string;
  error: string | null;
}

export interface WorkflowResponse {
  task_id: string;
  goal: string;
  plan_id: string | null;
  plan_category: string | null;
  total_steps: number;
  completed_steps: number;
  failed_steps: number;
  steps: WorkflowStep[];
}

export interface TaskResultResponse {
  task_id: string;
  status: string;
  output: string;
  error: string | null;
  duration_ms: number;
  metadata: Record<string, unknown>;
}

export type EventType =
  | "task_created"
  | "planning_started"
  | "planning_finished"
  | "workflow_built"
  | "employee_assigned"
  | "tool_selected"
  | "tool_started"
  | "tool_finished"
  | "aggregation_started"
  | "aggregation_finished"
  | "task_completed"
  | "task_failed"
  | "__done__";

export type PipelineStage =
  | "planning"
  | "tool_selection"
  | "dispatch"
  | "executing"
  | "aggregation"
  | "done"
  | "error";

export interface LogEntry {
  ts: string;
  type: EventType;
  event: string;
  detail: string;
  stage: PipelineStage;
  metadata: Record<string, unknown>;
}

// ── API helpers ───────────────────────────────────────────────────────────────

export const api = {
  health: {
    get: () => request<HealthResponse>("/v1/health"),
  },
  task: {
    create:   (goal: string, priority = 5) =>
      request<TaskStatusResponse>("/v1/task", {
        method: "POST",
        body: JSON.stringify({ goal, priority }),
      }),
    get:      (id: string) => request<TaskStatusResponse>(`/v1/task/${id}`),
    workflow: (id: string) => request<WorkflowResponse>(`/v1/task/${id}/workflow`),
    result:   (id: string) => request<TaskResultResponse>(`/v1/task/${id}/result`),
    logsUrl:  (id: string) => `${API_BASE}/v1/task/${id}/logs`,
  },
};
