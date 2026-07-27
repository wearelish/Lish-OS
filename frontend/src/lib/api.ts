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

// ── Repository Intelligence types ─────────────────────────────────────────────

export type AnalysisStatus = "PENDING" | "RUNNING" | "COMPLETED" | "FAILED";

export interface LanguageInfo {
  name: string;
  file_count: number;
  line_count: number;
  percentage: number;
  extensions: string[];
}

export interface FrameworkInfo {
  name: string;
  category: string;
  language: string;
  confidence: number;
  detected_via: string;
}

export interface ArchitectureLayer {
  name: string;
  file_paths: string[];
  pattern: string;
}

export interface EntryPoint {
  file_path: string;
  entry_type: string;
  language: string;
  framework: string;
}

export interface DatabaseInfo {
  name: string;
  db_type: string;
  detected_via: string;
}

export interface ApiRoute {
  method: string;
  path: string;
  file_path: string;
  line_no: number;
  framework: string;
}

export interface CiCdInfo {
  system: string;
  file_path: string;
  stages: string[];
}

export interface TestingInfo {
  framework: string;
  language: string;
  config_file: string;
  test_directories: string[];
  test_file_count: number;
}

export interface ConfigFileInfo {
  file_path: string;
  config_type: string;
  exists: boolean;
}

export interface ProjectRisk {
  severity: string;
  category: string;
  message: string;
  file_path: string;
}

export interface DependencyNode {
  module: string;
  file_path: string;
  imports: string[];
  imported_by: string[];
  is_entry_point: boolean;
  is_external: boolean;
}

export interface RepositoryAnalysis {
  analysis_id: string;
  status: AnalysisStatus;
  path: string;
  project_name: string;
  project_type: string;
  created_at: string;
  completed_at: string | null;
  duration_ms: number;
  error: string | null;
  languages: LanguageInfo[];
  primary_language: string;
  frameworks: FrameworkInfo[];
  databases: DatabaseInfo[];
  entry_points: EntryPoint[];
  api_routes: ApiRoute[];
  architecture_layers: ArchitectureLayer[];
  dependency_graph: DependencyNode[];
  config_files: ConfigFileInfo[];
  ci_cd: CiCdInfo[];
  testing: TestingInfo[];
  risks: ProjectRisk[];
  total_files: number;
  total_lines: number;
  total_dirs: number;
  health_score: number;
  health_breakdown: Record<string, number>;
}

export interface ProjectSummary {
  analysis_id: string;
  project_name: string;
  project_type: string;
  primary_language: string;
  languages: string[];
  frameworks: string[];
  databases: string[];
  architecture: string[];
  entry_points: string[];
  has_tests: boolean;
  has_ci_cd: boolean;
  has_docker: boolean;
  has_documentation: boolean;
  api_route_count: number;
  total_files: number;
  total_lines: number;
  health_score: number;
  risks: string[];
  build_tools: string[];
  package_managers: string[];
  missing_documentation: string[];
  overview: string;
}

export interface AnalysisListItem {
  analysis_id: string;
  status: AnalysisStatus;
  path: string;
  project_name: string;
  project_type: string;
  primary_language: string;
  health_score: number;
  created_at: string;
  completed_at: string | null;
  duration_ms: number;
}

// ── Memory / Knowledge types ──────────────────────────────────────────────────

export type MemoryType =
  | "conversation" | "repository" | "knowledge"
  | "decision" | "task" | "tool_usage" | "error";

export interface MemoryListItem {
  memory_id: string;
  type: MemoryType;
  title: string;
  summary: string;
  importance_score: number;
  tags: string[];
  repository_id: string;
  created_at: string;
  updated_at: string;
  source: string;
}

export interface MemoryRecord extends MemoryListItem {
  content: string;
  metadata: Record<string, unknown>;
}

export interface MemorySearchResult {
  record: MemoryListItem;
  score: number;
}

export interface MemorySearchResponse {
  query: string;
  results: MemorySearchResult[];
  total: number;
}

export interface MemoryStats {
  total: number;
  by_type: Record<string, number>;
  recent_count: number;
}

export interface StoreMemoryRequest {
  type: MemoryType;
  title: string;
  summary: string;
  content?: string;
  importance_score?: number;
  tags?: string[];
  source?: string;
  repository_id?: string;
  metadata?: Record<string, unknown>;
}

// ── Collaboration Engine types ────────────────────────────────────────────────

export type CollaborationStatus =
  | "PENDING"
  | "PLANNING"
  | "RUNNING"
  | "RESOLVING_CONFLICTS"
  | "MERGING"
  | "COMPLETED"
  | "FAILED";

export interface CollaborationTaskItem {
  id: string;
  title: string;
  description: string;
  employee_type: string;
  dependencies: string[];
  workspace_key: string;
  priority: number;
  status: string;
  worker_id: string | null;
  output: string;
  error: string | null;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number;
}

export interface CollaborationStatusResponse {
  collaboration_id: string;
  goal: string;
  status: CollaborationStatus;
  total_tasks: number;
  successful_tasks: number;
  failed_tasks: number;
  skipped_tasks: number;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  wall_duration_ms: number;
  error: string | null;
  tasks: CollaborationTaskItem[];
}

export interface CollaborationTimelineEvent {
  event: string;
  occurred_at: string;
  data: Record<string, unknown>;
}

export interface CollaborationTimelineResponse {
  collaboration_id: string;
  goal: string;
  status: string;
  total_events: number;
  events: CollaborationTimelineEvent[];
}

export interface CollaborationConflict {
  conflict_id: string;
  conflict_type: string;
  task_ids: string[];
  worker_ids: string[];
  description: string;
  resolution: string;
  resolution_detail: string;
  resolved: boolean;
}

export interface CollaborationSection {
  task_id: string;
  task_title: string;
  employee_type: string;
  content: string;
  status: string;
  duration_ms: number;
}

export interface CollaborationResultResponse {
  collaboration_id: string;
  goal: string;
  status: string;
  narrative: string;
  sections: CollaborationSection[];
  is_successful: boolean;
  total_tasks: number;
  successful_count: number;
  failed_count: number;
  skipped_count: number;
  duplicates_removed: number;
  total_duration_ms: number;
  wall_duration_ms: number;
  error_summary: string | null;
  conflicts: CollaborationConflict[];
  merged_at: string | null;
}

export interface CollaborationWorkspaceEntry {
  key: string;
  worker_id: string;
  worker_type: string;
  content: string;
  revision: number;
  published_at: string;
}

export interface CollaborationWorkspaceActivity {
  action: string;
  worker_id: string;
  subject: string;
  detail: string;
  occurred_at: string;
}

export interface CollaborationWorkspaceResponse {
  collaboration_id: string;
  entries: CollaborationWorkspaceEntry[];
  resource_claims: Record<string, string>;
  activity: CollaborationWorkspaceActivity[];
  progress_notes: Array<Record<string, unknown>>;
}

export interface CollaborationListItem {
  collaboration_id: string;
  goal: string;
  status: CollaborationStatus;
  total_tasks: number;
  created_at: string;
  completed_at: string | null;
  wall_duration_ms: number;
  error: string | null;
}

// ── Engineering Engine types ──────────────────────────────────────────────────

export type EngineeringStatus =
  | "PENDING"
  | "INTERPRETING"
  | "PLANNING"
  | "EXECUTING"
  | "VALIDATING"
  | "REPORTING"
  | "COMPLETED"
  | "FAILED";

export type EngineeringCategory =
  | "BUG" | "FEATURE" | "REFACTOR" | "TESTING"
  | "DOCUMENTATION" | "PERFORMANCE" | "SECURITY" | "MAINTENANCE";

export type ComplexityLevel = "TRIVIAL" | "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";

export interface EngineeringGoalInterpretation {
  goal: string;
  category: EngineeringCategory;
  complexity: ComplexityLevel;
  required_agents: string[];
  estimated_duration_min: number;
  keywords_matched: string[];
  complexity_score: number;
}

export interface EngineeringStageRecord {
  stage: string;
  started_at: string;
  completed_at: string | null;
  duration_ms: number;
  success: boolean;
  summary: string;
  error: string | null;
}

export interface EngineeringWorkerProgress {
  worker_id: string;
  worker_type: string;
  task_id: string;
  task_title: string;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number;
  output: string;
  error: string | null;
  retries: number;
}

export interface ValidationCheckResult {
  name: string;
  status: string;
  severity: string;
  message: string;
  duration_ms: number;
}

export interface EngineeringValidationResult {
  is_passing: boolean;
  total_checks: number;
  passed_checks: number;
  failed_checks: number;
  warning_checks: number;
  skipped_checks: number;
  test_count: number;
  test_passed: number;
  test_failed: number;
  summary: string;
  checks: ValidationCheckResult[];
}

export interface EngineeringSessionResponse {
  session_id: string;
  goal: string;
  status: EngineeringStatus;
  current_stage: string | null;
  interpretation: EngineeringGoalInterpretation | null;
  stages: EngineeringStageRecord[];
  workers: EngineeringWorkerProgress[];
  completed_tasks: string[];
  failed_tasks: Array<Record<string, unknown>>;
  retries: number;
  files_modified: string[];
  tests_executed: string[];
  validation_result: EngineeringValidationResult | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  wall_duration_ms: number;
  error: string | null;
  metadata: Record<string, unknown>;
}

export interface EngineeringStatusResponse {
  session_id: string;
  goal: string;
  status: EngineeringStatus;
  current_stage: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  wall_duration_ms: number;
  error: string | null;
  category: EngineeringCategory | null;
  complexity: ComplexityLevel | null;
  completed_tasks: number;
  failed_tasks: number;
  retries: number;
  is_passing: boolean | null;
}

export interface EngineeringTimelineEvent {
  event: string;
  occurred_at: string;
  data: Record<string, unknown>;
}

export interface EngineeringTimelineResponse {
  session_id: string;
  goal: string;
  status: string;
  total_events: number;
  events: EngineeringTimelineEvent[];
}

export interface EngineeringReportResponse {
  session_id: string;
  goal: string;
  final_status: string;
  execution_summary: string;
  plan_steps: Array<Record<string, unknown>>;
  workers_used: Array<Record<string, unknown>>;
  files_modified: string[];
  validation_summary: string;
  tests_executed: string[];
  test_passed: number;
  test_failed: number;
  warnings: string[];
  risks: string[];
  recommendations: string[];
  wall_duration_ms: number;
  generated_at: string;
  metadata: Record<string, unknown>;
}

export interface EngineeringListItem {
  session_id: string;
  goal: string;
  status: EngineeringStatus;
  category: EngineeringCategory | null;
  complexity: ComplexityLevel | null;
  created_at: string;
  completed_at: string | null;
  wall_duration_ms: number;
  error: string | null;
  final_status: string | null;
}

// ── API helpers ───────────────────────────────────────────────────────────────

export const api = {
  health: {
    get: () => request<HealthResponse>("/v1/health"),
  },
  memory: {
    store:  (body: StoreMemoryRequest) =>
      request<{ memory_id: string; type: string; title: string; created_at: string }>(
        "/v1/memory/store",
        { method: "POST", body: JSON.stringify(body) }
      ),
    search: (query: string, opts?: {
      repository_id?: string;
      memory_type?: string;
      limit?: number;
      min_score?: number;
    }) =>
      request<MemorySearchResponse>("/v1/memory/search", {
        method: "POST",
        body: JSON.stringify({ query, ...opts }),
      }),
    list: (opts?: {
      limit?: number;
      offset?: number;
      memory_type?: string;
      repository_id?: string;
    }) => {
      const params = new URLSearchParams();
      if (opts?.limit)         params.set("limit",         String(opts.limit));
      if (opts?.offset)        params.set("offset",        String(opts.offset));
      if (opts?.memory_type)   params.set("memory_type",   opts.memory_type);
      if (opts?.repository_id) params.set("repository_id", opts.repository_id);
      const qs = params.toString() ? `?${params}` : "";
      return request<MemoryListItem[]>(`/v1/memory${qs}`);
    },
    get:          (id: string) => request<MemoryRecord>(`/v1/memory/${id}`),
    delete:       (id: string) => request<void>(`/v1/memory/${id}`, { method: "DELETE" }),
    stats:        () => request<MemoryStats>("/v1/memory/stats"),
    byRepository: (repoId: string, limit = 50) =>
      request<MemoryListItem[]>(`/v1/memory/repository/${repoId}?limit=${limit}`),
    consolidate:  (maxAgeDays = 90, minImportance = 0.3) =>
      request<{ merged: number; deleted: number }>(
        `/v1/memory/consolidate?max_age_days=${maxAgeDays}&min_importance=${minImportance}`,
        { method: "POST" }
      ),
  },
  repository: {
    analyze: (path: string, options?: {
      include_dependency_graph?: boolean;
      max_file_size_kb?: number;
      exclude_dirs?: string[];
    }) =>
      request<RepositoryAnalysis>("/v1/repository/analyze", {
        method: "POST",
        body: JSON.stringify({ path, ...options }),
      }),
    list:    ()   => request<AnalysisListItem[]>("/v1/repository"),
    get:     (id: string) => request<RepositoryAnalysis>(`/v1/repository/${id}`),
    summary: (id: string) => request<ProjectSummary>(`/v1/repository/${id}/summary`),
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

  collaboration: {
    start: (goal: string, opts?: { session_id?: string; metadata?: Record<string, unknown> }) =>
      request<CollaborationStatusResponse>("/v1/collaboration/start", {
        method: "POST",
        body: JSON.stringify({ goal, ...opts }),
      }),
    get:       (id: string) => request<CollaborationStatusResponse>(`/v1/collaboration/${id}`),
    timeline:  (id: string) => request<CollaborationTimelineResponse>(`/v1/collaboration/${id}/timeline`),
    results:   (id: string) => request<CollaborationResultResponse>(`/v1/collaboration/${id}/results`),
    workspace: (id: string) => request<CollaborationWorkspaceResponse>(`/v1/collaboration/${id}/workspace`),
    list:      () => request<CollaborationListItem[]>("/v1/collaboration"),
  },

  engineering: {
    start: (
      goal: string,
      opts?: { session_id?: string; run_tests?: boolean; metadata?: Record<string, unknown> }
    ) =>
      request<EngineeringStatusResponse>("/v1/engineering/start", {
        method: "POST",
        body: JSON.stringify({ goal, ...opts }),
      }),
    list:     () => request<EngineeringListItem[]>("/v1/engineering"),
    get:      (id: string) => request<EngineeringSessionResponse>(`/v1/engineering/${id}`),
    status:   (id: string) => request<EngineeringStatusResponse>(`/v1/engineering/${id}/status`),
    timeline: (id: string) => request<EngineeringTimelineResponse>(`/v1/engineering/${id}/timeline`),
    report:   (id: string) => request<EngineeringReportResponse>(`/v1/engineering/${id}/report`),
  },
};
