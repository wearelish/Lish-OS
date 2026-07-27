"use client";

import type { TaskStatusResponse, TaskResultResponse } from "@/lib/api";

interface ResultPanelProps {
  task: TaskStatusResponse | null;
  result: TaskResultResponse | null;
}

export function ResultPanel({ task, result }: ResultPanelProps) {
  if (!task) {
    return (
      <div className="glass-panel p-6 flex flex-col items-center justify-center
                      min-h-[160px] text-center">
        <div className="mb-3 h-10 w-10 rounded-xl bg-white/5 flex items-center
                        justify-center text-gray-600 text-lg select-none">
          ✦
        </div>
        <p className="text-sm text-gray-500">Submit a task to see results here.</p>
      </div>
    );
  }

  const isRunning = ["PENDING","PLANNING","DISPATCHING","EXECUTING","AGGREGATING"]
    .includes(task.status);
  const isFailed  = task.status === "FAILED";

  return (
    <div className="glass-panel p-4 flex flex-col gap-4">
      {/* Header */}
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <p className="text-xs font-semibold uppercase tracking-widest text-gray-400">
          Result
        </p>
        <div className="flex items-center gap-3 text-xs text-gray-500 flex-wrap">
          {task.duration_ms > 0 && (
            <span>{(task.duration_ms / 1000).toFixed(1)}s</span>
          )}
          {task.step_count > 0 && (
            <span>{task.step_count} tasks</span>
          )}
          {task.plan_category && (
            <span className="rounded px-1.5 py-0.5 bg-white/5 text-gray-400 text-[10px]
                             uppercase tracking-widest">
              {task.plan_category}
            </span>
          )}
          <StatusBadge status={task.status} />
        </div>
      </div>

      {/* Running skeleton */}
      {isRunning && !result && (
        <div className="space-y-2 animate-pulse">
          <div className="h-3 w-3/4 rounded bg-white/5" />
          <div className="h-3 w-1/2 rounded bg-white/5" />
          <div className="h-3 w-2/3 rounded bg-white/5" />
        </div>
      )}

      {/* Error */}
      {isFailed && result?.error && (
        <div className="rounded-xl border border-red-500/20 bg-red-500/8 px-4 py-3">
          <p className="text-xs font-semibold text-red-400 mb-1">Error</p>
          <p className="text-xs text-red-400/80 font-mono whitespace-pre-wrap break-words">
            {result.error}
          </p>
        </div>
      )}

      {/* Output narrative */}
      {result?.output && (
        <div
          className="rounded-xl border border-white/8 bg-white/3 px-4 py-3
                      text-xs text-gray-200 whitespace-pre-wrap leading-relaxed
                      max-h-96 overflow-y-auto scrollbar-thin
                      scrollbar-track-transparent scrollbar-thumb-white/10
                      font-mono"
        >
          {result.output}
        </div>
      )}

      {/* Stats */}
      {result && <ExecutionStats result={result} />}
    </div>
  );
}

// ── Status badge ──────────────────────────────────────────────────────────────

const BADGE_STYLES: Record<string, string> = {
  PENDING:     "bg-gray-500/20 text-gray-400",
  PLANNING:    "bg-yellow-500/20 text-yellow-400",
  DISPATCHING: "bg-sky-500/20 text-sky-400",
  EXECUTING:   "bg-brand-500/20 text-brand-400",
  AGGREGATING: "bg-purple-500/20 text-purple-400",
  COMPLETED:   "bg-emerald-500/20 text-emerald-400",
  FAILED:      "bg-red-500/20 text-red-400",
};

function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold uppercase
                       tracking-wider ${BADGE_STYLES[status] ?? "bg-white/10 text-gray-300"}`}>
      {status}
    </span>
  );
}

// ── Execution stats ───────────────────────────────────────────────────────────

function ExecutionStats({ result }: { result: TaskResultResponse }) {
  const meta = result.metadata as Record<string, unknown>;

  const total    = meta.total_tasks      as number | undefined;
  const ok       = meta.successful_tasks as number | undefined;
  const fail     = meta.failed_tasks     as number | undefined;
  const cat      = meta.plan_category    as string | undefined;
  const toolExec = meta.tool_execution_count as number | undefined;
  const toolOk   = meta.tool_success_count   as number | undefined;
  const avgMs    = meta.tool_avg_duration_ms as number | undefined;

  const hasStats = total !== undefined || toolExec !== undefined || cat;
  if (!hasStats) return null;

  return (
    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3
                    border-t border-white/5 pt-3">
      {cat && (
        <Stat label="Category" value={cat} />
      )}
      {total !== undefined && (
        <Stat label="Tasks" value={String(total)} />
      )}
      {ok !== undefined && (
        <Stat label="Succeeded" value={String(ok)} color="emerald" />
      )}
      {fail !== undefined && fail > 0 && (
        <Stat label="Failed" value={String(fail)} color="red" />
      )}
      {toolExec !== undefined && toolExec > 0 && (
        <Stat label="Tool Calls" value={String(toolExec)} />
      )}
      {toolOk !== undefined && toolExec !== undefined && toolExec > 0 && (
        <Stat
          label="Tool Success"
          value={`${toolOk}/${toolExec}`}
          color={toolOk === toolExec ? "emerald" : "amber"}
        />
      )}
      {avgMs !== undefined && avgMs > 0 && (
        <Stat label="Avg Tool ms" value={avgMs.toFixed(1)} />
      )}
      <Stat
        label="Duration"
        value={`${(result.duration_ms / 1000).toFixed(2)}s`}
      />
    </div>
  );
}

function Stat({
  label,
  value,
  color = "brand",
}: {
  label: string;
  value: string;
  color?: "brand" | "emerald" | "red" | "amber";
}) {
  const textColor =
    color === "emerald" ? "text-emerald-400" :
    color === "red"     ? "text-red-400" :
    color === "amber"   ? "text-amber-400" :
                          "text-brand-400";
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-[10px] uppercase tracking-widest text-gray-600">
        {label}
      </span>
      <span className={`text-sm font-semibold ${textColor}`}>{value}</span>
    </div>
  );
}
