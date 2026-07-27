"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import {
  api,
  type EngineeringListItem,
  type EngineeringSessionResponse,
  type EngineeringTimelineResponse,
  type EngineeringReportResponse,
  type EngineeringWorkerProgress,
  type EngineeringStageRecord,
  type ValidationCheckResult,
} from "@/lib/api";

// ── Constants ─────────────────────────────────────────────────────────────────

const TERMINAL = new Set(["COMPLETED", "FAILED"]);

const CATEGORY_COLOR: Record<string, string> = {
  BUG:           "bg-red-500/20 text-red-300 border-red-500/30",
  FEATURE:       "bg-brand-500/20 text-brand-300 border-brand-500/30",
  REFACTOR:      "bg-violet-500/20 text-violet-300 border-violet-500/30",
  TESTING:       "bg-emerald-500/20 text-emerald-300 border-emerald-500/30",
  DOCUMENTATION: "bg-sky-500/20 text-sky-300 border-sky-500/30",
  PERFORMANCE:   "bg-amber-500/20 text-amber-300 border-amber-500/30",
  SECURITY:      "bg-orange-500/20 text-orange-300 border-orange-500/30",
  MAINTENANCE:   "bg-gray-500/20 text-gray-300 border-gray-500/30",
};

const COMPLEXITY_COLOR: Record<string, string> = {
  TRIVIAL:  "text-gray-400",
  LOW:      "text-emerald-400",
  MEDIUM:   "text-amber-400",
  HIGH:     "text-orange-400",
  CRITICAL: "text-red-400",
};

const STATUS_COLOR: Record<string, string> = {
  PENDING:      "text-gray-400",
  INTERPRETING: "text-sky-400",
  PLANNING:     "text-amber-400",
  EXECUTING:    "text-brand-400 animate-pulse",
  VALIDATING:   "text-violet-400",
  REPORTING:    "text-indigo-400",
  COMPLETED:    "text-emerald-400",
  FAILED:       "text-red-400",
};

const CHECK_STATUS_COLOR: Record<string, string> = {
  PASSED:  "text-emerald-400",
  FAILED:  "text-red-400",
  WARNING: "text-amber-400",
  SKIPPED: "text-gray-500",
};

// ── Sub-components ────────────────────────────────────────────────────────────

function CategoryBadge({ category }: { category: string }) {
  const cls = CATEGORY_COLOR[category] ?? "bg-white/10 text-gray-300 border-white/15";
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5
                      text-[10px] font-semibold uppercase tracking-wide ${cls}`}>
      {category}
    </span>
  );
}

function ComplexityBadge({ complexity }: { complexity: string }) {
  const cls = COMPLEXITY_COLOR[complexity] ?? "text-gray-400";
  return (
    <span className={`text-[10px] font-semibold uppercase tracking-wide ${cls}`}>
      {complexity}
    </span>
  );
}

function StatusDot({ status }: { status: string }) {
  const color =
    status === "COMPLETED"   ? "bg-emerald-500" :
    status === "FAILED"      ? "bg-red-500" :
    status === "EXECUTING"   ? "bg-brand-500 animate-pulse" :
    status === "VALIDATING"  ? "bg-violet-500 animate-pulse" :
    status === "PLANNING"    ? "bg-amber-500 animate-pulse" :
    status === "INTERPRETING"? "bg-sky-500 animate-pulse" :
    status === "REPORTING"   ? "bg-indigo-500 animate-pulse" :
    "bg-gray-600";
  return <span className={`inline-block h-2 w-2 rounded-full shrink-0 ${color}`} />;
}

function StatCard({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className="rounded-xl border border-white/8 bg-white/3 px-4 py-3 text-center">
      <p className="text-2xl font-bold text-white tabular-nums">{value}</p>
      {sub && <p className="text-[10px] text-gray-500 font-mono">{sub}</p>}
      <p className="text-[10px] uppercase tracking-widest text-gray-500 mt-0.5">{label}</p>
    </div>
  );
}

function StageTimeline({ stages }: { stages: EngineeringStageRecord[] }) {
  if (stages.length === 0) return (
    <p className="text-xs text-gray-600 py-2 text-center">No stages yet.</p>
  );
  return (
    <div className="flex flex-col gap-1.5">
      {stages.map((s, i) => (
        <div key={i} className="flex items-start gap-2.5">
          <span className={`shrink-0 h-4 w-4 rounded-full flex items-center justify-center
                            text-[9px] font-bold mt-0.5
                            ${s.success ? "bg-emerald-500/20 text-emerald-300" : "bg-red-500/20 text-red-300"}`}>
            {s.success ? "✓" : "✗"}
          </span>
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-medium text-gray-200">
                {s.stage.replace(/_/g, " ")}
              </span>
              {s.duration_ms > 0 && (
                <span className="text-[10px] text-gray-600 font-mono">
                  {(s.duration_ms / 1000).toFixed(1)}s
                </span>
              )}
            </div>
            {s.summary && (
              <p className="text-[11px] text-gray-500 mt-0.5 leading-relaxed">{s.summary}</p>
            )}
            {s.error && (
              <p className="text-[10px] text-red-400 mt-0.5 bg-red-500/10 rounded px-2 py-0.5">
                {s.error}
              </p>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

function WorkerGrid({ workers }: { workers: EngineeringWorkerProgress[] }) {
  if (workers.length === 0) return (
    <p className="text-xs text-gray-600 py-2 text-center">No workers yet.</p>
  );
  return (
    <div className="flex flex-col gap-2">
      {workers.map((w) => (
        <div key={w.worker_id}
             className="rounded-lg border border-white/8 bg-white/3 p-3
                        hover:border-white/15 transition-colors">
          <div className="flex items-center gap-2 flex-wrap mb-1">
            <StatusDot status={w.status} />
            <span className="text-xs font-medium text-gray-100">{w.task_title}</span>
            <span className={`text-[10px] px-1.5 py-0.5 rounded-full font-semibold uppercase
                              ${CATEGORY_COLOR[w.worker_type.toUpperCase()] ??
                                "bg-white/10 text-gray-300 border border-white/15"}`}>
              {w.worker_type}
            </span>
            {w.retries > 0 && (
              <span className="text-[10px] text-amber-400">↺ {w.retries}</span>
            )}
          </div>
          <div className="flex items-center gap-3">
            <span className={`text-[10px] font-semibold ${
              w.status === "COMPLETED" ? "text-emerald-400" :
              w.status === "FAILED"    ? "text-red-400" :
              w.status === "RUNNING"   ? "text-brand-400" : "text-gray-500"
            }`}>{w.status}</span>
            {w.duration_ms > 0 && (
              <span className="text-[10px] text-gray-600 font-mono">
                {(w.duration_ms / 1000).toFixed(1)}s
              </span>
            )}
          </div>
          {w.error && (
            <p className="mt-1 text-[10px] text-red-400 bg-red-500/10 rounded px-2 py-0.5">
              {w.error}
            </p>
          )}
        </div>
      ))}
    </div>
  );
}

function ValidationPanel({ vr }: { vr: NonNullable<EngineeringSessionResponse["validation_result"]> }) {
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <span className={`text-sm font-semibold ${vr.is_passing ? "text-emerald-400" : "text-red-400"}`}>
          {vr.is_passing ? "✓ PASSING" : "✗ FAILING"}
        </span>
        <span className="text-xs text-gray-500">{vr.summary}</span>
      </div>
      <div className="flex flex-wrap gap-2">
        {vr.checks.map((c: ValidationCheckResult) => (
          <div key={c.name}
               className="rounded-lg border border-white/8 bg-white/3 px-3 py-2 min-w-[120px]">
            <p className={`text-[10px] font-semibold ${CHECK_STATUS_COLOR[c.status] ?? "text-gray-400"}`}>
              {c.status}
            </p>
            <p className="text-xs font-medium text-gray-200 mt-0.5">{c.name}</p>
            <p className="text-[10px] text-gray-500 mt-0.5 leading-tight">{c.message}</p>
          </div>
        ))}
      </div>
      {(vr.test_count > 0) && (
        <p className="text-xs text-gray-400">
          Tests: <span className="text-emerald-400 font-semibold">{vr.test_passed} passed</span>
          {vr.test_failed > 0 && (
            <> · <span className="text-red-400 font-semibold">{vr.test_failed} failed</span></>
          )}
          {" "}/ {vr.test_count} total
        </p>
      )}
    </div>
  );
}

function TimelinePanel({ events }: { events: EngineeringTimelineResponse["events"] }) {
  if (events.length === 0) return (
    <p className="text-xs text-gray-600 py-4 text-center">No events yet.</p>
  );
  return (
    <div className="flex flex-col gap-1 max-h-56 overflow-y-auto pr-1">
      {events.map((ev, i) => (
        <div key={i} className="flex items-start gap-2.5 text-xs">
          <span className="shrink-0 text-[10px] text-gray-600 font-mono mt-0.5 w-20">
            {new Date(ev.occurred_at).toLocaleTimeString("en-US", {
              hour: "2-digit", minute: "2-digit", second: "2-digit",
            })}
          </span>
          <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold
                            uppercase tracking-wide
                            ${ev.event.includes("fail") ? "bg-red-500/15 text-red-400" :
                              ev.event.includes("complete") || ev.event.includes("success")
                                ? "bg-emerald-500/15 text-emerald-400"
                                : "bg-white/5 text-gray-400"}`}>
            {ev.event.replace(/_/g, " ")}
          </span>
          <span className="text-gray-500 truncate text-[11px]">
            {typeof ev.data?.stage === "string" ? ev.data.stage.replace(/_/g, " ") :
             typeof ev.data?.summary === "string" ? ev.data.summary :
             JSON.stringify(ev.data).slice(0, 60)}
          </span>
        </div>
      ))}
    </div>
  );
}

function ReportPanel({ report }: { report: EngineeringReportResponse }) {
  const [tab, setTab] = useState<"summary" | "warnings" | "risks" | "recs">("summary");
  const statusColor =
    report.final_status === "PASSED"  ? "text-emerald-400" :
    report.final_status === "FAILED"  ? "text-red-400" : "text-amber-400";

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <span className={`text-sm font-bold ${statusColor}`}>{report.final_status}</span>
        <span className="text-[10px] text-gray-500 font-mono">
          {(report.wall_duration_ms / 1000).toFixed(1)}s
        </span>
      </div>
      <div className="flex gap-1 border-b border-white/8 pb-2">
        {(["summary", "warnings", "risks", "recs"] as const).map((t) => (
          <button key={t} onClick={() => setTab(t)}
                  className={`px-3 py-1 rounded-lg text-[10px] font-semibold uppercase tracking-wide
                              transition-colors ${tab === t
                                ? "bg-white/10 text-white"
                                : "text-gray-500 hover:text-gray-300"}`}>
            {t === "recs" ? "Recommendations" : t}
            {t === "warnings" && report.warnings.length > 0 &&
              <span className="ml-1 text-amber-400">({report.warnings.length})</span>}
            {t === "risks" && report.risks.length > 0 &&
              <span className="ml-1 text-red-400">({report.risks.length})</span>}
          </button>
        ))}
      </div>

      {tab === "summary" && (
        <div className="flex flex-col gap-2">
          <p className="text-xs text-gray-300 leading-relaxed">{report.execution_summary}</p>
          {report.validation_summary && (
            <p className="text-xs text-gray-400 leading-relaxed">{report.validation_summary}</p>
          )}
          {report.files_modified.length > 0 && (
            <div>
              <p className="text-[10px] text-gray-500 mb-1">
                Files modified ({report.files_modified.length})
              </p>
              <div className="flex flex-wrap gap-1">
                {report.files_modified.map((f) => (
                  <span key={f} className="text-[10px] font-mono bg-white/5 rounded px-1.5 py-0.5 text-gray-400">
                    {f.split("/").pop()}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
      {tab === "warnings" && (
        <ul className="flex flex-col gap-1.5">
          {report.warnings.length === 0
            ? <li className="text-xs text-gray-600">No warnings.</li>
            : report.warnings.map((w, i) => (
                <li key={i} className="text-xs text-amber-300 bg-amber-500/8 rounded px-2 py-1">
                  {w}
                </li>
              ))}
        </ul>
      )}
      {tab === "risks" && (
        <ul className="flex flex-col gap-1.5">
          {report.risks.length === 0
            ? <li className="text-xs text-gray-600">No risks identified.</li>
            : report.risks.map((r, i) => (
                <li key={i} className="text-xs text-red-300 bg-red-500/8 rounded px-2 py-1">
                  {r}
                </li>
              ))}
        </ul>
      )}
      {tab === "recs" && (
        <ul className="flex flex-col gap-1.5">
          {report.recommendations.length === 0
            ? <li className="text-xs text-gray-600">No recommendations.</li>
            : report.recommendations.map((r, i) => (
                <li key={i} className="flex gap-2 text-xs text-gray-300">
                  <span className="text-brand-400 shrink-0">→</span>
                  <span>{r}</span>
                </li>
              ))}
        </ul>
      )}
    </div>
  );
}

// ── Session detail panel ──────────────────────────────────────────────────────

type DetailTab = "stages" | "workers" | "validation" | "timeline" | "report";

function SessionDetail({
  session,
  timeline,
  report,
  onClose,
}: {
  session: EngineeringSessionResponse;
  timeline: EngineeringTimelineResponse | null;
  report: EngineeringReportResponse | null;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<DetailTab>("stages");
  const vr = session.validation_result;
  const isTerminal = TERMINAL.has(session.status);

  const tabs: { key: DetailTab; label: string }[] = [
    { key: "stages",     label: "Pipeline" },
    { key: "workers",    label: "Workers"  },
    { key: "validation", label: "Validation" },
    { key: "timeline",   label: "Timeline"  },
    { key: "report",     label: "Report"    },
  ];

  return (
    <div className="rounded-xl border border-white/10 bg-gray-900/60 backdrop-blur-sm p-4
                    flex flex-col gap-4">
      {/* Header */}
      <div className="flex items-start gap-3">
        <StatusDot status={session.status} />
        <div className="flex-1 min-w-0">
          <p className="text-sm font-semibold text-gray-100 leading-snug">{session.goal}</p>
          <div className="flex items-center gap-2 mt-1 flex-wrap">
            {session.interpretation && (
              <>
                <CategoryBadge category={session.interpretation.category} />
                <ComplexityBadge complexity={session.interpretation.complexity} />
                <span className="text-[10px] text-gray-500">
                  ~{session.interpretation.estimated_duration_min}min est.
                </span>
              </>
            )}
            <span className={`text-[10px] font-semibold ${STATUS_COLOR[session.status] ?? "text-gray-400"}`}>
              {session.status}
            </span>
            {session.wall_duration_ms > 0 && (
              <span className="text-[10px] text-gray-600 font-mono">
                {(session.wall_duration_ms / 1000).toFixed(1)}s
              </span>
            )}
          </div>
        </div>
        <button onClick={onClose}
                className="text-gray-500 hover:text-gray-200 transition-colors text-sm px-2">
          ✕
        </button>
      </div>

      {/* Stats row */}
      <div className="grid grid-cols-4 gap-2">
        <StatCard label="Stages"    value={session.stages.length} />
        <StatCard label="Completed" value={session.completed_tasks.length} />
        <StatCard label="Failed"    value={session.failed_tasks.length} />
        <StatCard label="Retries"   value={session.retries} />
      </div>

      {/* Tab bar */}
      <div className="flex gap-1 border-b border-white/8 pb-2">
        {tabs.map((t) => (
          <button key={t.key} onClick={() => setTab(t.key)}
                  className={`px-3 py-1 rounded-lg text-[10px] font-semibold uppercase tracking-wide
                              transition-colors ${tab === t.key
                                ? "bg-white/10 text-white"
                                : "text-gray-500 hover:text-gray-300"}`}>
            {t.label}
          </button>
        ))}
      </div>

      {/* Tab content */}
      <div>
        {tab === "stages" && <StageTimeline stages={session.stages} />}
        {tab === "workers" && <WorkerGrid workers={session.workers} />}
        {tab === "validation" && (
          vr
            ? <ValidationPanel vr={vr} />
            : <p className="text-xs text-gray-600 py-2 text-center">Validation not yet run.</p>
        )}
        {tab === "timeline" && (
          timeline
            ? <TimelinePanel events={timeline.events} />
            : <p className="text-xs text-gray-600 py-2 text-center">Loading timeline…</p>
        )}
        {tab === "report" && (
          isTerminal
            ? report
              ? <ReportPanel report={report} />
              : <p className="text-xs text-gray-600 py-2 text-center">Loading report…</p>
            : <p className="text-xs text-gray-600 py-2 text-center">Report available once completed.</p>
        )}
      </div>
    </div>
  );
}

// ── Session list item ─────────────────────────────────────────────────────────

function SessionListItem({
  item,
  active,
  onClick,
}: {
  item: EngineeringListItem;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className={`w-full text-left rounded-xl border p-3.5 transition-colors
                  hover:border-white/15 hover:bg-white/4
                  ${active
                    ? "border-brand-500/40 bg-brand-500/8"
                    : "border-white/8 bg-white/3"}`}
    >
      <div className="flex items-start gap-2.5">
        <StatusDot status={item.status} />
        <div className="flex-1 min-w-0">
          <p className="text-sm text-gray-100 leading-snug line-clamp-2">{item.goal}</p>
          <div className="flex items-center gap-2 mt-1 flex-wrap">
            {item.category && <CategoryBadge category={item.category} />}
            {item.complexity && <ComplexityBadge complexity={item.complexity} />}
            <span className={`text-[10px] font-semibold ${STATUS_COLOR[item.status] ?? "text-gray-400"}`}>
              {item.status}
            </span>
            {item.final_status && TERMINAL.has(item.status) && (
              <span className={`text-[10px] font-bold
                ${item.final_status === "PASSED"  ? "text-emerald-400" :
                  item.final_status === "FAILED"  ? "text-red-400" : "text-amber-400"}`}>
                [{item.final_status}]
              </span>
            )}
          </div>
          <p className="text-[10px] text-gray-600 mt-0.5 font-mono">
            {new Date(item.created_at).toLocaleString()}
            {item.wall_duration_ms > 0 && ` · ${(item.wall_duration_ms / 1000).toFixed(1)}s`}
          </p>
        </div>
      </div>
    </button>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function EngineeringPage() {
  const [goal, setGoal]           = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError]         = useState<string | null>(null);
  const [sessions, setSessions]   = useState<EngineeringListItem[]>([]);
  const [activeId, setActiveId]   = useState<string | null>(null);
  const [detail, setDetail]       = useState<EngineeringSessionResponse | null>(null);
  const [timeline, setTimeline]   = useState<EngineeringTimelineResponse | null>(null);
  const [report, setReport]       = useState<EngineeringReportResponse | null>(null);

  const pollRef   = useRef<ReturnType<typeof setInterval> | null>(null);
  const detailRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopPoll = useCallback(() => {
    if (pollRef.current)   { clearInterval(pollRef.current);   pollRef.current   = null; }
    if (detailRef.current) { clearInterval(detailRef.current); detailRef.current = null; }
  }, []);

  useEffect(() => () => stopPoll(), [stopPoll]);

  // Load session list on mount
  useEffect(() => {
    api.engineering.list()
      .then(setSessions)
      .catch(() => {/* ignore initial load errors */});
  }, []);

  // Reload list periodically when a session is active
  const refreshList = useCallback(async () => {
    try { setSessions(await api.engineering.list()); } catch { /* ignore */ }
  }, []);

  // Poll active session detail
  const pollDetail = useCallback(async (sid: string) => {
    try {
      const s = await api.engineering.get(sid);
      setDetail(s);
      const t = await api.engineering.timeline(sid);
      setTimeline(t);
      if (TERMINAL.has(s.status)) {
        if (detailRef.current) { clearInterval(detailRef.current); detailRef.current = null; }
        try { setReport(await api.engineering.report(sid)); } catch { /* report may not be ready */ }
        await refreshList();
      }
    } catch { /* ignore */ }
  }, [refreshList]);

  const selectSession = useCallback(async (sid: string) => {
    setActiveId(sid);
    setDetail(null);
    setTimeline(null);
    setReport(null);
    if (detailRef.current) { clearInterval(detailRef.current); detailRef.current = null; }
    await pollDetail(sid);
    detailRef.current = setInterval(() => pollDetail(sid), 1200);
  }, [pollDetail]);

  const handleSubmit = useCallback(async () => {
    const g = goal.trim();
    if (!g || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const initial = await api.engineering.start(g);
      await refreshList();
      await selectSession(initial.session_id);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }, [goal, submitting, refreshList, selectSession]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") handleSubmit();
  };

  return (
    <div className="min-h-screen flex flex-col bg-gray-950 text-white">
      {/* ── Header ── */}
      <header className="shrink-0 border-b border-white/8 px-6 py-3
                         flex items-center justify-between backdrop-blur-sm
                         bg-gray-950/80 sticky top-0 z-20">
        <div className="flex items-center gap-6">
          <Logo />
          <nav className="flex items-center gap-1">
            <Link href="/"
                  className="px-3 py-1.5 rounded-lg text-xs font-medium
                             text-gray-400 hover:text-white hover:bg-white/8 transition-colors">
              Workspace
            </Link>
            <Link href="/repository"
                  className="px-3 py-1.5 rounded-lg text-xs font-medium
                             text-gray-400 hover:text-white hover:bg-white/8 transition-colors">
              Repository
            </Link>
            <Link href="/memory"
                  className="px-3 py-1.5 rounded-lg text-xs font-medium
                             text-gray-400 hover:text-white hover:bg-white/8 transition-colors">
              Memory
            </Link>
            <Link href="/collaboration"
                  className="px-3 py-1.5 rounded-lg text-xs font-medium
                             text-gray-400 hover:text-white hover:bg-white/8 transition-colors">
              Collaboration
            </Link>
            <span className="px-3 py-1.5 rounded-lg text-xs font-medium bg-white/8 text-white">
              Engineering
            </span>
          </nav>
        </div>
        <div className="flex items-center gap-2 text-xs text-gray-500">
          <span className="inline-block h-2 w-2 rounded-full bg-emerald-500
                           shadow-sm shadow-emerald-500/60" />
          System online
        </div>
      </header>

      {/* ── Main layout ── */}
      <main className="flex-1 max-w-[1400px] mx-auto w-full p-4 flex flex-col gap-4">

        {/* Goal input */}
        <div className="rounded-xl border border-white/8 bg-white/3 p-4">
          <p className="text-xs font-semibold uppercase tracking-widest text-gray-400 mb-3">
            Autonomous Engineering Goal
          </p>
          <div className="flex gap-3">
            <textarea
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="e.g. Fix the login crash on mobile, Add JWT refresh token support, Refactor the payment module…"
              rows={2}
              className="flex-1 resize-none rounded-lg border border-white/10 bg-white/5
                         px-3 py-2 text-sm text-gray-100 placeholder-gray-600
                         focus:border-brand-500/50 focus:outline-none focus:ring-1
                         focus:ring-brand-500/30 transition-colors"
            />
            <button
              onClick={handleSubmit}
              disabled={!goal.trim() || submitting}
              className="shrink-0 rounded-lg bg-brand-600 px-5 py-2 text-sm font-semibold
                         text-white shadow-lg shadow-brand-600/20 transition-all
                         hover:bg-brand-500 disabled:opacity-40 disabled:cursor-not-allowed
                         active:scale-95"
            >
              {submitting ? "Starting…" : "Run"}
            </button>
          </div>
          <p className="text-[10px] text-gray-600 mt-2">⌘+Enter to submit</p>
          {error && (
            <p className="mt-2 text-xs text-red-400 bg-red-500/10 rounded px-3 py-1.5">{error}</p>
          )}
        </div>

        {/* Two-column layout: list + detail */}
        <div className="flex gap-4 flex-1 min-h-0">

          {/* Session list */}
          <div className="w-80 shrink-0 flex flex-col gap-2">
            <p className="text-[10px] uppercase tracking-widest text-gray-500 px-1">
              Sessions ({sessions.length})
            </p>
            <div className="flex flex-col gap-1.5 overflow-y-auto max-h-[calc(100vh-260px)] pr-1">
              {sessions.length === 0 && (
                <p className="text-xs text-gray-600 text-center py-8">
                  No sessions yet. Submit a goal above.
                </p>
              )}
              {sessions.map((s) => (
                <SessionListItem
                  key={s.session_id}
                  item={s}
                  active={s.session_id === activeId}
                  onClick={() => selectSession(s.session_id)}
                />
              ))}
            </div>
          </div>

          {/* Detail panel */}
          <div className="flex-1 min-w-0">
            {detail ? (
              <SessionDetail
                session={detail}
                timeline={timeline}
                report={report}
                onClose={() => {
                  setActiveId(null);
                  setDetail(null);
                  setTimeline(null);
                  setReport(null);
                  if (detailRef.current) {
                    clearInterval(detailRef.current);
                    detailRef.current = null;
                  }
                }}
              />
            ) : (
              <div className="h-full flex items-center justify-center rounded-xl
                              border border-white/8 bg-white/3 text-gray-600 text-sm">
                Select a session to view details.
              </div>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
