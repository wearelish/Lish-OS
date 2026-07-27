"use client";

import type { WorkflowStep, TaskStatus } from "@/lib/api";

// ── Static pipeline stages (shown before plan arrives) ────────────────────────

export interface PipelineStageUI {
  id: string;
  label: string;
  status: "idle" | "pending" | "active" | "done" | "failed";
  detail?: string;
}

const PIPELINE_STAGES: PipelineStageUI[] = [
  { id: "planning",      label: "Planning",       status: "idle" },
  { id: "tool_selection",label: "Tool Selection",  status: "idle" },
  { id: "dispatch",      label: "Dispatch",        status: "idle" },
  { id: "executing",     label: "Execution",       status: "idle" },
  { id: "aggregation",   label: "Aggregation",     status: "idle" },
];

export function taskStatusToStages(
  taskStatus: TaskStatus,
  currentStage: string | null,
): PipelineStageUI[] {
  const order = ["planning", "tool_selection", "dispatch", "executing", "aggregation"];
  const activeIdx = currentStage ? order.indexOf(currentStage) : -1;

  const terminalFailed  = taskStatus === "FAILED";
  const terminalSuccess = taskStatus === "COMPLETED";

  return PIPELINE_STAGES.map((s, i) => {
    if (terminalSuccess) return { ...s, status: "done" };
    if (terminalFailed) {
      if (i < activeIdx) return { ...s, status: "done" };
      if (i === activeIdx) return { ...s, status: "failed" };
      return { ...s, status: "idle" };
    }
    if (i < activeIdx) return { ...s, status: "done" };
    if (i === activeIdx) return { ...s, status: "active" };
    return { ...s, status: "idle" };
  });
}

// ── Component ─────────────────────────────────────────────────────────────────

interface WorkflowTimelineProps {
  /** Static pipeline stages (shown before plan arrives). */
  stages: PipelineStageUI[];
  /** Actual WorkflowPlan steps from GET /task/{id}/workflow. */
  workflowSteps?: WorkflowStep[];
}

export function WorkflowTimeline({ stages, workflowSteps }: WorkflowTimelineProps) {
  const hasPlan = workflowSteps && workflowSteps.length > 0;

  return (
    <div className="glass-panel p-4 flex flex-col gap-3 min-w-0">
      {/* Static pipeline overview */}
      <p className="text-xs font-semibold uppercase tracking-widest text-gray-400 mb-1">
        Pipeline
      </p>
      <div className="flex flex-col gap-1">
        {stages.map((stage, idx) => (
          <StaticStageRow
            key={stage.id}
            stage={stage}
            isLast={idx === stages.length - 1}
          />
        ))}
      </div>

      {/* Actual plan steps — shown once plan arrives */}
      {hasPlan && (
        <>
          <div className="border-t border-white/8 pt-3 mt-1">
            <p className="text-xs font-semibold uppercase tracking-widest text-gray-400 mb-2">
              Task Steps
            </p>
            <div className="flex flex-col gap-1.5">
              {workflowSteps.map((step) => (
                <PlanStepRow key={step.task_id} step={step} />
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

// ── Static stage row ──────────────────────────────────────────────────────────

const STAGE_STYLES: Record<string, string> = {
  idle:    "border-white/10 bg-white/5 text-gray-500",
  pending: "border-yellow-500/30 bg-yellow-500/10 text-yellow-400",
  active:  "border-brand-500/40 bg-brand-500/15 text-brand-300",
  done:    "border-emerald-500/30 bg-emerald-500/10 text-emerald-400",
  failed:  "border-red-500/30 bg-red-500/10 text-red-400",
};

function StaticStageRow({
  stage,
  isLast,
}: {
  stage: PipelineStageUI;
  isLast: boolean;
}) {
  return (
    <div className="flex items-start gap-2">
      <div className="flex flex-col items-center">
        <div
          className={`flex h-5 w-5 shrink-0 items-center justify-center
                       rounded-md border text-[10px] transition-all duration-500
                       ${STAGE_STYLES[stage.status]}`}
        >
          <StageIcon status={stage.status} />
        </div>
        {!isLast && (
          <div
            className={`w-px flex-1 min-h-[10px]
                         ${stage.status === "done" ? "bg-emerald-500/30" : "bg-white/8"}`}
          />
        )}
      </div>
      <p
        className={`text-xs pb-1.5 transition-colors duration-300
                     ${stage.status === "idle"   ? "text-gray-500"
                       : stage.status === "active"  ? "text-white font-medium"
                       : stage.status === "done"    ? "text-emerald-300"
                       : stage.status === "failed"  ? "text-red-300"
                       : "text-yellow-300"}`}
      >
        {stage.label}
      </p>
    </div>
  );
}

// ── Plan step row ─────────────────────────────────────────────────────────────

const STEP_STATUS_STYLES: Record<string, string> = {
  pending: "border-white/10 bg-white/3 text-gray-500",
  running: "border-brand-500/40 bg-brand-500/10 text-brand-300 animate-pulse-soft",
  success: "border-emerald-500/30 bg-emerald-500/8 text-emerald-400",
  failed:  "border-red-500/30 bg-red-500/8 text-red-400",
  skipped: "border-white/10 bg-white/3 text-gray-600",
};

const STEP_STATUS_ICON: Record<string, string> = {
  pending: "○",
  running: "◎",
  success: "✓",
  failed:  "✕",
  skipped: "–",
};

const EMPLOYEE_COLOR: Record<string, string> = {
  researcher: "text-violet-400",
  designer:   "text-pink-400",
  developer:  "text-brand-400",
  marketing:  "text-amber-400",
  ceo:        "text-emerald-400",
};

function PlanStepRow({ step }: { step: WorkflowStep }) {
  const s = step.status;
  const empColor = EMPLOYEE_COLOR[step.employee_type] ?? "text-gray-400";

  return (
    <div
      className={`flex items-start gap-2 rounded-lg border px-2.5 py-2
                   transition-all duration-300 ${STEP_STATUS_STYLES[s]}`}
    >
      <span className="shrink-0 text-[10px] font-mono mt-0.5 w-3 text-center">
        {STEP_STATUS_ICON[s] ?? "○"}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className="text-xs font-medium truncate text-white/80">
            {step.title}
          </span>
          <span className={`text-[10px] font-semibold shrink-0 ${empColor}`}>
            {step.employee_type}
          </span>
        </div>
        {step.duration_ms > 0 && s === "success" && (
          <p className="text-[10px] text-gray-500 mt-0.5">
            {step.duration_ms.toFixed(0)}ms
          </p>
        )}
        {step.error && (
          <p className="text-[10px] text-red-400/80 mt-0.5 truncate">{step.error}</p>
        )}
      </div>
    </div>
  );
}

// ── Icons ─────────────────────────────────────────────────────────────────────

function StageIcon({ status }: { status: string }) {
  if (status === "active") {
    return (
      <svg className="h-2.5 w-2.5 animate-spin" viewBox="0 0 24 24" fill="none">
        <circle className="opacity-25" cx="12" cy="12" r="10"
                stroke="currentColor" strokeWidth="4" />
        <path className="opacity-75" fill="currentColor"
              d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
      </svg>
    );
  }
  if (status === "done") {
    return (
      <svg className="h-2.5 w-2.5" viewBox="0 0 20 20" fill="currentColor">
        <path fillRule="evenodd"
              d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 111.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z"
              clipRule="evenodd" />
      </svg>
    );
  }
  if (status === "failed") {
    return (
      <svg className="h-2.5 w-2.5" viewBox="0 0 20 20" fill="currentColor">
        <path fillRule="evenodd"
              d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z"
              clipRule="evenodd" />
      </svg>
    );
  }
  return <span className="h-1.5 w-1.5 rounded-full bg-current" />;
}
