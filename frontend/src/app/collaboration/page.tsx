"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import {
  api,
  type CollaborationStatusResponse,
  type CollaborationResultResponse,
  type CollaborationTimelineResponse,
  type CollaborationWorkspaceResponse,
  type CollaborationListItem,
  type CollaborationTaskItem,
} from "@/lib/api";

// ── Constants ─────────────────────────────────────────────────────────────────

const TERMINAL = new Set(["COMPLETED", "FAILED"]);

const EMPLOYEE_COLOR: Record<string, string> = {
  researcher: "bg-violet-500/20 text-violet-300 border-violet-500/30",
  developer:  "bg-brand-500/20  text-brand-300  border-brand-500/30",
  designer:   "bg-pink-500/20   text-pink-300   border-pink-500/30",
  marketing:  "bg-amber-500/20  text-amber-300  border-amber-500/30",
  ceo:        "bg-emerald-500/20 text-emerald-300 border-emerald-500/30",
};

const STATUS_COLOR: Record<string, string> = {
  SUCCESS:   "text-emerald-400",
  FAILED:    "text-red-400",
  SKIPPED:   "text-gray-500",
  RUNNING:   "text-brand-400",
  PENDING:   "text-gray-500",
  WAITING:   "text-amber-400",
};

const SESSION_STATUS_COLOR: Record<string, string> = {
  COMPLETED:           "text-emerald-400",
  FAILED:              "text-red-400",
  RUNNING:             "text-brand-400",
  PLANNING:            "text-amber-400",
  RESOLVING_CONFLICTS: "text-orange-400",
  MERGING:             "text-violet-400",
  PENDING:             "text-gray-400",
};

// ── Sub-components ────────────────────────────────────────────────────────────

function EmployeeBadge({ type }: { type: string }) {
  const cls = EMPLOYEE_COLOR[type] ?? "bg-white/10 text-gray-300 border-white/15";
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5
                      text-[10px] font-semibold uppercase tracking-wide ${cls}`}>
      {type}
    </span>
  );
}

function StatusDot({ status }: { status: string }) {
  const color =
    status === "SUCCESS"  ? "bg-emerald-500" :
    status === "FAILED"   ? "bg-red-500" :
    status === "RUNNING"  ? "bg-brand-500 animate-pulse" :
    status === "WAITING"  ? "bg-amber-500" : "bg-gray-600";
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

function TaskCard({ task }: { task: CollaborationTaskItem }) {
  const [expanded, setExpanded] = useState(false);
  return (
    <div className="rounded-xl border border-white/8 bg-white/3 p-3.5
                    hover:border-white/15 transition-colors">
      <div className="flex items-start gap-2.5">
        <StatusDot status={task.status} />
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <p className="text-sm font-medium text-gray-100 truncate">{task.title}</p>
            <EmployeeBadge type={task.employee_type} />
          </div>
          {task.dependencies.length > 0 && (
            <p className="text-[10px] text-gray-600 mt-0.5">
              depends on {task.dependencies.length} task{task.dependencies.length > 1 ? "s" : ""}
            </p>
          )}
          <div className="flex items-center gap-3 mt-1.5">
            <span className={`text-[10px] font-semibold ${STATUS_COLOR[task.status] ?? "text-gray-400"}`}>
              {task.status}
            </span>
            {task.duration_ms > 0 && (
              <span className="text-[10px] text-gray-600 font-mono">
                {(task.duration_ms / 1000).toFixed(1)}s
              </span>
            )}
          </div>
          {task.output && (
            <div className="mt-2">
              <button
                onClick={() => setExpanded(e => !e)}
                className="text-[10px] text-brand-400 hover:text-brand-300 transition-colors">
                {expanded ? "Hide output" : "Show output"}
              </button>
              {expanded && (
                <p className="mt-1.5 text-xs text-gray-400 leading-relaxed
                               bg-white/3 rounded-lg p-2.5 max-h-40 overflow-y-auto
                               whitespace-pre-wrap">
                  {task.output}
                </p>
              )}
            </div>
          )}
          {task.error && (
            <p className="mt-1.5 text-[10px] text-red-400 bg-red-500/10
                           rounded px-2 py-1">
              {task.error}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

function TimelinePanel({ events }: { events: CollaborationTimelineResponse["events"] }) {
  if (events.length === 0) return (
    <p className="text-xs text-gray-600 py-4 text-center">No events yet.</p>
  );
  return (
    <div className="flex flex-col gap-1 max-h-64 overflow-y-auto pr-1">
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
          <span className="text-gray-500 truncate">
            {typeof ev.data.task_ids === "object" && ev.data.task_ids !== null
              ? `${(ev.data.task_ids as string[]).length} tasks`
              : String(ev.data.title ?? ev.data.collaboration_id ?? "")}
          </span>
        </div>
      ))}
    </div>
  );
}

function WorkspacePanel({ workspace }: { workspace: CollaborationWorkspaceResponse }) {
  if (workspace.entries.length === 0 && workspace.activity.length === 0) return (
    <p className="text-xs text-gray-600 py-4 text-center">Workspace empty.</p>
  );
  return (
    <div className="flex flex-col gap-3">
      {Object.keys(workspace.resource_claims).length > 0 && (
        <div>
          <p className="text-[10px] uppercase tracking-widest text-gray-500 mb-1.5">
            Resource Claims
          </p>
          <div className="flex flex-wrap gap-2">
            {Object.entries(workspace.resource_claims).map(([res, owner]) => (
              <span key={res}
                    className="rounded-full border border-amber-500/30 bg-amber-500/10
                               px-2 py-0.5 text-[10px] text-amber-300">
                {res} → {owner.slice(0, 8)}
              </span>
            ))}
          </div>
        </div>
      )}
      {workspace.entries.length > 0 && (
        <div>
          <p className="text-[10px] uppercase tracking-widest text-gray-500 mb-1.5">
            Published Outputs ({workspace.entries.length})
          </p>
          <div className="flex flex-col gap-1.5 max-h-48 overflow-y-auto">
            {workspace.entries.map(e => (
              <div key={e.key}
                   className="rounded-lg border border-white/8 bg-white/3 px-3 py-2">
                <div className="flex items-center gap-2 mb-1">
                  <span className="text-[10px] font-mono text-brand-400">{e.key}</span>
                  <EmployeeBadge type={e.worker_type} />
                  {e.revision > 1 && (
                    <span className="text-[10px] text-amber-400">rev {e.revision}</span>
                  )}
                </div>
                <p className="text-xs text-gray-400 line-clamp-2">{e.content}</p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function DependencyGraph({ tasks }: { tasks: CollaborationTaskItem[] }) {
  if (tasks.length === 0) return null;
  const hasDeps = tasks.some(t => t.dependencies.length > 0);
  return (
    <div className="rounded-xl border border-white/8 bg-white/3 p-4">
      <p className="text-xs font-semibold text-gray-300 mb-3 uppercase tracking-widest">
        Dependency Graph
      </p>
      <div className="flex flex-col gap-2">
        {tasks.map((task, i) => (
          <div key={task.id} className="flex items-center gap-2 text-xs">
            <span className="shrink-0 font-mono text-gray-600 w-4">{i + 1}</span>
            <StatusDot status={task.status} />
            <span className="text-gray-300 truncate flex-1">{task.title}</span>
            <EmployeeBadge type={task.employee_type} />
            {task.dependencies.length > 0 && hasDeps && (
              <span className="text-[10px] text-gray-600 shrink-0">
                ← {task.dependencies.length}
              </span>
            )}
          </div>
        ))}
      </div>
      {!hasDeps && (
        <p className="text-[10px] text-gray-600 mt-2">All tasks run in parallel.</p>
      )}
    </div>
  );
}

function ResultPanel({ result }: { result: CollaborationResultResponse }) {
  const [tab, setTab] = useState<"narrative" | "conflicts">("narrative");
  return (
    <div className="rounded-xl border border-white/8 bg-white/3 p-4">
      <div className="flex items-center gap-3 mb-4">
        <p className="text-xs font-semibold text-gray-300 uppercase tracking-widest flex-1">
          Merged Result
        </p>
        <div className="flex gap-1">
          {(["narrative", "conflicts"] as const).map(t => (
            <button key={t} onClick={() => setTab(t)}
                    className={`px-3 py-1 rounded-lg text-[10px] font-semibold uppercase
                               tracking-wide transition-colors
                               ${tab === t
                                 ? "bg-brand-600 text-white"
                                 : "text-gray-500 hover:text-white"}`}>
              {t === "conflicts"
                ? `Conflicts (${result.conflicts.length})`
                : "Narrative"}
            </button>
          ))}
        </div>
      </div>

      {tab === "narrative" && (
        <div className="prose prose-invert prose-sm max-w-none">
          <div className="text-sm text-gray-300 leading-relaxed whitespace-pre-wrap
                           max-h-96 overflow-y-auto">
            {result.narrative || "No narrative produced."}
          </div>
          {result.duplicates_removed > 0 && (
            <p className="mt-2 text-[10px] text-gray-600">
              {result.duplicates_removed} duplicate sentence{result.duplicates_removed !== 1 ? "s" : ""} removed during merge.
            </p>
          )}
        </div>
      )}

      {tab === "conflicts" && (
        <div className="flex flex-col gap-2">
          {result.conflicts.length === 0 ? (
            <p className="text-xs text-gray-600 py-4 text-center">No conflicts detected.</p>
          ) : result.conflicts.map(c => (
            <div key={c.conflict_id}
                 className="rounded-lg border border-white/8 bg-white/3 p-3">
              <div className="flex items-center gap-2 mb-1.5 flex-wrap">
                <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold
                                  uppercase tracking-wide border
                                  ${c.resolved
                                    ? "bg-emerald-500/15 text-emerald-400 border-emerald-500/30"
                                    : "bg-red-500/15 text-red-400 border-red-500/30"}`}>
                  {c.conflict_type.replace(/_/g, " ")}
                </span>
                <span className="text-[10px] text-gray-500">
                  {c.resolution.replace(/_/g, " ")}
                </span>
              </div>
              <p className="text-xs text-gray-400">{c.description}</p>
              {c.resolution_detail && (
                <p className="mt-1 text-[10px] text-gray-600 italic">{c.resolution_detail}</p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function SessionListItem({ session, onSelect, active }: {
  session: CollaborationListItem;
  onSelect: () => void;
  active: boolean;
}) {
  return (
    <button onClick={onSelect}
            className={`w-full text-left rounded-xl border p-3 transition-colors
                        ${active
                          ? "border-brand-500/50 bg-brand-600/10"
                          : "border-white/8 bg-white/3 hover:border-white/15"}`}>
      <div className="flex items-center gap-2 mb-1">
        <span className={`text-[10px] font-semibold uppercase
                          ${SESSION_STATUS_COLOR[session.status] ?? "text-gray-400"}`}>
          {session.status}
        </span>
        <span className="text-[10px] text-gray-600 font-mono">
          {session.total_tasks} task{session.total_tasks !== 1 ? "s" : ""}
        </span>
        {session.wall_duration_ms > 0 && (
          <span className="text-[10px] text-gray-700 font-mono ml-auto">
            {(session.wall_duration_ms / 1000).toFixed(1)}s
          </span>
        )}
      </div>
      <p className="text-xs text-gray-300 line-clamp-2 leading-relaxed">
        {session.goal}
      </p>
    </button>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

const NAV_ITEMS = [
  { href: "/",              label: "Workspace"                     },
  { href: "/repository",    label: "Repository"                    },
  { href: "/memory",        label: "Memory"                        },
  { href: "/collaboration", label: "Collaboration", active: true   },
  { href: "/engineering",   label: "Engineering"                   },
];

export default function CollaborationPage() {
  const [goal,       setGoal]       = useState("");
  const [loading,    setLoading]    = useState(false);
  const [sessions,   setSessions]   = useState<CollaborationListItem[]>([]);
  const [activeId,   setActiveId]   = useState<string | null>(null);
  const [session,    setSession]    = useState<CollaborationStatusResponse | null>(null);
  const [timeline,   setTimeline]   = useState<CollaborationTimelineResponse | null>(null);
  const [workspace,  setWorkspace]  = useState<CollaborationWorkspaceResponse | null>(null);
  const [result,     setResult]     = useState<CollaborationResultResponse | null>(null);
  const [activeTab,  setActiveTab]  = useState<"tasks" | "timeline" | "workspace">("tasks");

  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopPoll = useCallback(() => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
  }, []);

  // Load session list on mount
  const loadSessions = useCallback(async () => {
    try {
      const list = await api.collaboration.list();
      setSessions(list);
    } catch { /* ignore — kernel may not be ready */ }
  }, []);

  useEffect(() => {
    loadSessions();
    return () => stopPoll();
  }, [loadSessions, stopPoll]);

  // Poll active session
  const pollSession = useCallback(async (id: string) => {
    try {
      const [s, tl, ws] = await Promise.all([
        api.collaboration.get(id),
        api.collaboration.timeline(id),
        api.collaboration.workspace(id),
      ]);
      setSession(s);
      setTimeline(tl);
      setWorkspace(ws);

      if (TERMINAL.has(s.status)) {
        stopPoll();
        // Fetch final result
        try {
          const r = await api.collaboration.results(id);
          setResult(r);
        } catch { /* session failed before producing a result */ }
        loadSessions();
      }
    } catch { /* ignore transient errors */ }
  }, [stopPoll, loadSessions]);

  const selectSession = useCallback(async (id: string) => {
    stopPoll();
    setActiveId(id);
    setSession(null);
    setTimeline(null);
    setWorkspace(null);
    setResult(null);
    setActiveTab("tasks");

    await pollSession(id);

    // Start polling if not terminal
    const s = await api.collaboration.get(id).catch(() => null);
    if (s && !TERMINAL.has(s.status)) {
      pollRef.current = setInterval(() => pollSession(id), 2000);
    }
  }, [pollSession, stopPoll]);

  const handleStart = useCallback(async () => {
    if (!goal.trim() || loading) return;
    setLoading(true);
    try {
      const s = await api.collaboration.start(goal.trim());
      setGoal("");
      await loadSessions();
      await selectSession(s.collaboration_id);
    } catch { /* ignore */ }
    finally { setLoading(false); }
  }, [goal, loading, loadSessions, selectSession]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); handleStart(); }
  };

  return (
    <div className="min-h-screen flex flex-col bg-gray-950 text-white">

      {/* Header */}
      <header className="shrink-0 border-b border-white/8 px-6 py-3
                         flex items-center justify-between backdrop-blur-sm
                         bg-gray-950/80 sticky top-0 z-20">
        <div className="flex items-center gap-6">
          <Logo />
          <nav className="flex items-center gap-1">
            {NAV_ITEMS.map(({ href, label, active }) => (
              <Link key={href} href={href}
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors
                               ${active
                                 ? "bg-white/8 text-white"
                                 : "text-gray-400 hover:text-white hover:bg-white/8"}`}>
                {label}
              </Link>
            ))}
          </nav>
        </div>
        <div className="flex items-center gap-2 text-xs text-gray-500">
          <span className="inline-block h-2 w-2 rounded-full bg-brand-500
                           shadow-sm shadow-brand-500/60" />
          Collaboration Engine
        </div>
      </header>

      <main className="flex-1 grid grid-cols-1 lg:grid-cols-[320px_1fr] gap-0
                        divide-x divide-white/8 max-h-[calc(100vh-53px)] overflow-hidden">

        {/* ── Left panel: session list + new session ── */}
        <aside className="flex flex-col overflow-hidden">
          <div className="shrink-0 p-4 border-b border-white/8">
            <p className="text-xs font-semibold text-gray-400 uppercase tracking-widest mb-3">
              New Collaboration
            </p>
            <textarea
              value={goal}
              onChange={e => setGoal(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Describe the goal for your AI team…"
              rows={3}
              aria-label="Collaboration goal"
              className="w-full rounded-xl border border-white/10 bg-white/5 px-3 py-2.5
                         text-sm text-white placeholder-gray-600 resize-none
                         focus:outline-none focus:border-brand-500/50 focus:ring-1
                         focus:ring-brand-500/30 transition"
            />
            <button
              onClick={handleStart}
              disabled={loading || !goal.trim()}
              className="mt-2 w-full rounded-xl bg-brand-600 hover:bg-brand-500
                         disabled:opacity-40 disabled:cursor-not-allowed
                         px-4 py-2 text-sm font-semibold text-white transition-colors">
              {loading ? "Starting…" : "Start Collaboration"}
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-4">
            <p className="text-[10px] uppercase tracking-widest text-gray-600 mb-3">
              Sessions ({sessions.length})
            </p>
            {sessions.length === 0 ? (
              <p className="text-xs text-gray-700 text-center py-8">
                No sessions yet. Start one above.
              </p>
            ) : (
              <div className="flex flex-col gap-2">
                {sessions.map(s => (
                  <SessionListItem
                    key={s.collaboration_id}
                    session={s}
                    onSelect={() => selectSession(s.collaboration_id)}
                    active={activeId === s.collaboration_id}
                  />
                ))}
              </div>
            )}
          </div>
        </aside>

        {/* ── Right panel: session detail ── */}
        <section className="flex flex-col overflow-hidden">
          {!activeId ? (
            <div className="flex-1 flex flex-col items-center justify-center
                            text-center px-8">
              <div className="h-20 w-20 rounded-3xl border border-white/8 bg-white/3
                              flex items-center justify-center text-4xl mb-5 select-none">
                🤝
              </div>
              <p className="text-base font-semibold text-gray-300">
                Multi-Agent Collaboration
              </p>
              <p className="mt-2 text-sm text-gray-600 max-w-xs">
                Start a collaboration to watch multiple AI employees work in
                parallel on a shared goal.
              </p>
            </div>
          ) : !session ? (
            <div className="flex-1 flex items-center justify-center">
              <div className="h-6 w-6 rounded-full border-2 border-brand-500
                              border-t-transparent animate-spin" />
            </div>
          ) : (
            <div className="flex-1 flex flex-col overflow-hidden">

              {/* Session header */}
              <div className="shrink-0 border-b border-white/8 px-6 py-4">
                <div className="flex items-start gap-3">
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-semibold text-white line-clamp-2">
                      {session.goal}
                    </p>
                    <div className="flex items-center gap-3 mt-1.5 flex-wrap">
                      <span className={`text-xs font-semibold
                                        ${SESSION_STATUS_COLOR[session.status] ?? "text-gray-400"}`}>
                        {session.status}
                      </span>
                      {session.wall_duration_ms > 0 && (
                        <span className="text-xs text-gray-600 font-mono">
                          {(session.wall_duration_ms / 1000).toFixed(1)}s
                        </span>
                      )}
                      {session.error && (
                        <span className="text-xs text-red-400">{session.error}</span>
                      )}
                    </div>
                  </div>
                </div>

                {/* Stats row */}
                <div className="mt-3 grid grid-cols-4 gap-2">
                  <StatCard label="Total" value={session.total_tasks} />
                  <StatCard label="Done"  value={session.successful_tasks}
                            sub={session.total_tasks > 0
                              ? `${Math.round(session.successful_tasks / session.total_tasks * 100)}%`
                              : undefined} />
                  <StatCard label="Failed"  value={session.failed_tasks} />
                  <StatCard label="Skipped" value={session.skipped_tasks} />
                </div>
              </div>

              {/* Tabs */}
              <div className="shrink-0 border-b border-white/8 px-6 flex gap-1 py-2">
                {(["tasks", "timeline", "workspace"] as const).map(tab => (
                  <button key={tab} onClick={() => setActiveTab(tab)}
                          className={`px-3 py-1.5 rounded-lg text-xs font-medium
                                     uppercase tracking-wide transition-colors
                                     ${activeTab === tab
                                       ? "bg-white/8 text-white"
                                       : "text-gray-500 hover:text-white"}`}>
                    {tab}
                  </button>
                ))}
              </div>

              {/* Tab content */}
              <div className="flex-1 overflow-y-auto p-4">
                {activeTab === "tasks" && (
                  <div className="flex flex-col gap-3">
                    <DependencyGraph tasks={session.tasks} />
                    {session.tasks.map(t => (
                      <TaskCard key={t.id} task={t} />
                    ))}
                    {session.tasks.length === 0 && (
                      <p className="text-xs text-gray-600 text-center py-8">
                        {TERMINAL.has(session.status)
                          ? "No tasks were produced."
                          : "Waiting for planning to complete…"}
                      </p>
                    )}
                    {result && <ResultPanel result={result} />}
                  </div>
                )}

                {activeTab === "timeline" && (
                  <div>
                    <p className="text-[10px] uppercase tracking-widest text-gray-600 mb-3">
                      {timeline?.total_events ?? 0} events
                    </p>
                    <TimelinePanel events={timeline?.events ?? []} />
                  </div>
                )}

                {activeTab === "workspace" && (
                  <WorkspacePanel workspace={workspace ?? {
                    collaboration_id: activeId,
                    entries: [], resource_claims: {}, activity: [], progress_notes: [],
                  }} />
                )}
              </div>

            </div>
          )}
        </section>

      </main>
    </div>
  );
}
