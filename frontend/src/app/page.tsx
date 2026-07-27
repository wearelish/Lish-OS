"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import { TaskInput } from "@/components/TaskInput";
import {
  WorkflowTimeline,
  taskStatusToStages,
  type PipelineStageUI,
} from "@/components/WorkflowTimeline";
import { LogPanel } from "@/components/LogPanel";
import { ResultPanel } from "@/components/ResultPanel";
import {
  api,
  type TaskStatusResponse,
  type TaskResultResponse,
  type LogEntry,
  type WorkflowStep,
  type PipelineStage,
} from "@/lib/api";

const INITIAL_STAGES: PipelineStageUI[] = [
  { id: "planning",       label: "Planning",       status: "idle" },
  { id: "tool_selection", label: "Tool Selection",  status: "idle" },
  { id: "dispatch",       label: "Dispatch",        status: "idle" },
  { id: "executing",      label: "Execution",       status: "idle" },
  { id: "aggregation",    label: "Aggregation",     status: "idle" },
];

const TERMINAL = new Set(["COMPLETED", "FAILED"]);

export default function WorkspacePage() {
  const [goal,          setGoal]          = useState("");
  const [loading,       setLoading]       = useState(false);
  const [stages,        setStages]        = useState<PipelineStageUI[]>(INITIAL_STAGES);
  const [logs,          setLogs]          = useState<LogEntry[]>([]);
  const [task,          setTask]          = useState<TaskStatusResponse | null>(null);
  const [result,        setResult]        = useState<TaskResultResponse | null>(null);
  const [workflowSteps, setWorkflowSteps] = useState<WorkflowStep[]>([]);
  // Track the current pipeline stage from SSE events
  const currentStageRef = useRef<PipelineStage | null>(null);

  const esRef      = useRef<EventSource | null>(null);
  const pollRef    = useRef<ReturnType<typeof setInterval> | null>(null);
  const wfPollRef  = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopAll = useCallback(() => {
    esRef.current?.close();
    esRef.current = null;
    if (pollRef.current)   { clearInterval(pollRef.current);   pollRef.current   = null; }
    if (wfPollRef.current) { clearInterval(wfPollRef.current); wfPollRef.current = null; }
  }, []);

  useEffect(() => () => stopAll(), [stopAll]);

  // ── Submit ────────────────────────────────────────────────────────────────

  const handleRun = useCallback(async () => {
    if (!goal.trim() || loading) return;

    stopAll();
    setLoading(true);
    setLogs([]);
    setResult(null);
    setWorkflowSteps([]);
    setStages(INITIAL_STAGES);
    setTask(null);
    currentStageRef.current = null;

    let taskId: string;

    try {
      const created = await api.task.create(goal.trim());
      taskId = created.task_id;
      setTask(created);
      setStages(taskStatusToStages(created.status, null));

      // ── SSE log stream ──────────────────────────────────────────────────
      const es = new EventSource(api.task.logsUrl(taskId));
      esRef.current = es;

      es.onmessage = (ev) => {
        try {
          const entry = JSON.parse(ev.data) as LogEntry & { event?: string };
          if (entry.event === "__done__") { es.close(); return; }

          // Update stage from event
          if (entry.stage) {
            currentStageRef.current = entry.stage as PipelineStage;
          }

          setLogs((prev) => [...prev, entry]);
        } catch { /* ignore malformed */ }
      };
      es.onerror = () => es.close();

      // ── Poll task status ─────────────────────────────────────────────────
      const statusId = setInterval(async () => {
        try {
          const t = await api.task.get(taskId);
          setTask(t);
          setStages(taskStatusToStages(t.status, currentStageRef.current));

          if (TERMINAL.has(t.status)) {
            clearInterval(statusId);
            setLoading(false);
            try {
              const r = await api.task.result(taskId);
              setResult(r);
            } catch { /* 202 — not ready */ }
          }
        } catch { clearInterval(statusId); setLoading(false); }
      }, 800);
      pollRef.current = statusId;

      // ── Poll workflow steps (drives timeline task list) ──────────────────
      const wfId = setInterval(async () => {
        try {
          const wf = await api.task.workflow(taskId);
          if (wf.steps.length > 0) setWorkflowSteps(wf.steps);
          if (TERMINAL.has(task?.status ?? "")) {
            clearInterval(wfId);
            // One final fetch after completion
            const wfFinal = await api.task.workflow(taskId);
            setWorkflowSteps(wfFinal.steps);
          }
        } catch { /* ignore */ }
      }, 1200);
      wfPollRef.current = wfId;

    } catch (err) {
      setLoading(false);
      setLogs([{
        ts:       new Date().toISOString(),
        type:     "task_failed",
        event:    "Error",
        detail:   String(err),
        stage:    "error",
        metadata: {},
      }]);
    }
  }, [goal, loading, stopAll, task?.status]);

  // ── Render ────────────────────────────────────────────────────────────────

  return (
    <div className="min-h-screen flex flex-col bg-gray-950 text-white">
      {/* Top bar */}
      <header
        className="shrink-0 border-b border-white/8 px-6 py-3
                   flex items-center justify-between backdrop-blur-sm
                   bg-gray-950/80 sticky top-0 z-20"
      >
        <Logo />
          <nav className="flex items-center gap-1">
            <span className="px-3 py-1.5 rounded-lg text-xs font-medium
                             bg-white/8 text-white">
              Workspace
            </span>
            <Link href="/repository"
                  className="px-3 py-1.5 rounded-lg text-xs font-medium
                             text-gray-400 hover:text-white hover:bg-white/8
                             transition-colors">
              Repository
            </Link>
            <Link href="/memory"
                  className="px-3 py-1.5 rounded-lg text-xs font-medium
                             text-gray-400 hover:text-white hover:bg-white/8
                             transition-colors">
              Memory
            </Link>
            <Link href="/collaboration"
                  className="px-3 py-1.5 rounded-lg text-xs font-medium
                             text-gray-400 hover:text-white hover:bg-white/8
                             transition-colors">
              Collaboration
            </Link>
            <Link href="/engineering"
                  className="px-3 py-1.5 rounded-lg text-xs font-medium
                             text-gray-400 hover:text-white hover:bg-white/8
                             transition-colors">
              Engineering
            </Link>
          </nav>
        <div className="flex items-center gap-2 text-xs text-gray-500">
          <span className="inline-block h-2 w-2 rounded-full bg-emerald-500
                           shadow-sm shadow-emerald-500/60" />
          System online
        </div>
      </header>

      {/* Body */}
      <main
        className="flex-1 grid gap-4 p-4 max-w-[1400px] mx-auto w-full
                   grid-cols-1 lg:grid-cols-[1fr_320px]"
      >
        {/* Left column */}
        <div className="flex flex-col gap-4 min-w-0">
          <TaskInput
            value={goal}
            onChange={setGoal}
            onSubmit={handleRun}
            loading={loading}
          />

          {/* Timeline + Result */}
          <div className="grid grid-cols-1 sm:grid-cols-[220px_1fr] gap-4 flex-1">
            <WorkflowTimeline
              stages={stages}
              workflowSteps={workflowSteps}
            />
            <ResultPanel task={task} result={result} />
          </div>
        </div>

        {/* Right column — logs */}
        <div className="min-h-[400px] lg:min-h-0 flex flex-col">
          <LogPanel logs={logs} />
        </div>
      </main>
    </div>
  );
}
