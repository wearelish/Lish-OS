"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import {
  api,
  type RepositoryAnalysis,
  type ProjectSummary,
  type AnalysisStatus,
} from "@/lib/api";

// ── Health score ring ─────────────────────────────────────────────────────────

function HealthRing({ score }: { score: number }) {
  const r = 28;
  const circ = 2 * Math.PI * r;
  const fill = (score / 100) * circ;
  const color =
    score >= 80 ? "#34d399"   // emerald
    : score >= 60 ? "#60a5fa" // blue
    : score >= 40 ? "#fbbf24" // amber
    : "#f87171";              // red

  return (
    <div className="relative flex items-center justify-center h-20 w-20">
      <svg className="absolute inset-0 -rotate-90" width="80" height="80">
        <circle cx="40" cy="40" r={r} fill="none"
                stroke="rgba(255,255,255,0.06)" strokeWidth="6" />
        <circle cx="40" cy="40" r={r} fill="none"
                stroke={color} strokeWidth="6"
                strokeDasharray={`${fill} ${circ}`}
                strokeLinecap="round"
                style={{ transition: "stroke-dasharray 0.6s ease" }} />
      </svg>
      <span className="text-xl font-bold text-white tabular-nums">{score}</span>
    </div>
  );
}

// ── Badge ─────────────────────────────────────────────────────────────────────

function Badge({
  label, color = "gray",
}: { label: string; color?: "gray"|"emerald"|"blue"|"amber"|"red"|"violet"|"sky" }) {
  const cls: Record<string, string> = {
    gray:    "bg-white/8 text-gray-300",
    emerald: "bg-emerald-500/15 text-emerald-300",
    blue:    "bg-blue-500/15 text-blue-300",
    amber:   "bg-amber-500/15 text-amber-300",
    red:     "bg-red-500/15 text-red-300",
    violet:  "bg-violet-500/15 text-violet-300",
    sky:     "bg-sky-500/15 text-sky-300",
  };
  return (
    <span className={`inline-block rounded-full px-2.5 py-0.5 text-[11px]
                      font-semibold ${cls[color]}`}>
      {label}
    </span>
  );
}

// ── Section card ──────────────────────────────────────────────────────────────

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-white/8 bg-white/3 p-4">
      <p className="text-[10px] font-semibold uppercase tracking-widest
                    text-gray-500 mb-3">{title}</p>
      {children}
    </div>
  );
}

// ── Status badge ──────────────────────────────────────────────────────────────

function StatusBadge({ status }: { status: AnalysisStatus }) {
  const styles: Record<AnalysisStatus, string> = {
    PENDING:   "bg-gray-500/20 text-gray-400",
    RUNNING:   "bg-brand-500/20 text-brand-300 animate-pulse",
    COMPLETED: "bg-emerald-500/20 text-emerald-400",
    FAILED:    "bg-red-500/20 text-red-400",
  };
  return (
    <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold
                       uppercase tracking-wider ${styles[status]}`}>
      {status}
    </span>
  );
}

// ── Severity colour ───────────────────────────────────────────────────────────

const SEV_COLOR: Record<string, "red"|"amber"|"sky"|"gray"> = {
  critical: "red",
  high:     "red",
  medium:   "amber",
  low:      "sky",
};

// ── Main page ─────────────────────────────────────────────────────────────────

export default function RepositoryPage() {
  const [repoPath, setRepoPath]   = useState("");
  const [loading, setLoading]     = useState(false);
  const [analysis, setAnalysis]   = useState<RepositoryAnalysis | null>(null);
  const [summary,  setSummary]    = useState<ProjectSummary | null>(null);
  const [error,    setError]      = useState<string | null>(null);

  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopPoll = useCallback(() => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
  }, []);

  useEffect(() => () => stopPoll(), [stopPoll]);

  const handleAnalyze = useCallback(async () => {
    if (!repoPath.trim() || loading) return;
    stopPoll();
    setLoading(true);
    setAnalysis(null);
    setSummary(null);
    setError(null);

    try {
      const initial = await api.repository.analyze(repoPath.trim());
      setAnalysis(initial);

      // Poll until terminal
      const id = setInterval(async () => {
        try {
          const r = await api.repository.get(initial.analysis_id);
          setAnalysis(r);
          if (r.status === "COMPLETED" || r.status === "FAILED") {
            clearInterval(id);
            setLoading(false);
            if (r.status === "COMPLETED") {
              try {
                const s = await api.repository.summary(initial.analysis_id);
                setSummary(s);
              } catch { /* ignore */ }
            }
          }
        } catch { clearInterval(id); setLoading(false); }
      }, 800);
      pollRef.current = id;

    } catch (err: unknown) {
      setLoading(false);
      setError(err instanceof Error ? err.message : String(err));
    }
  }, [repoPath, loading, stopPoll]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") handleAnalyze();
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
            <Link href="/"
                  className="px-3 py-1.5 rounded-lg text-xs font-medium
                             text-gray-400 hover:text-white hover:bg-white/8
                             transition-colors">
              Workspace
            </Link>
            <span className="px-3 py-1.5 rounded-lg text-xs font-medium
                             bg-white/8 text-white">
              Repository Intelligence
            </span>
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
        </div>
        <div className="flex items-center gap-2 text-xs text-gray-500">
          <span className="inline-block h-2 w-2 rounded-full bg-emerald-500
                           shadow-sm shadow-emerald-500/60" />
          System online
        </div>
      </header>

      <main className="flex-1 max-w-[1400px] mx-auto w-full p-4 flex flex-col gap-4">

        {/* Input panel */}
        <div className="rounded-xl border border-white/8 bg-white/3 p-4">
          <p className="text-xs font-semibold uppercase tracking-widest
                        text-gray-400 mb-3">
            Analyze Repository
          </p>
          <div className="flex gap-3">
            <input
              type="text"
              value={repoPath}
              onChange={e => setRepoPath(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="/path/to/repository"
              aria-label="Repository path"
              className="flex-1 rounded-xl border border-white/10 bg-white/5
                         px-4 py-2.5 text-sm text-white placeholder-gray-600
                         focus:outline-none focus:border-brand-500/50
                         focus:ring-1 focus:ring-brand-500/30 transition"
            />
            <button
              onClick={handleAnalyze}
              disabled={loading || !repoPath.trim()}
              className="shrink-0 rounded-xl bg-brand-600 hover:bg-brand-500
                         disabled:opacity-40 disabled:cursor-not-allowed
                         px-6 py-2.5 text-sm font-semibold text-white
                         transition-colors flex items-center gap-2"
            >
              {loading ? (
                <>
                  <svg className="h-3.5 w-3.5 animate-spin" viewBox="0 0 24 24" fill="none">
                    <circle className="opacity-25" cx="12" cy="12" r="10"
                            stroke="currentColor" strokeWidth="4" />
                    <path className="opacity-75" fill="currentColor"
                          d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                  </svg>
                  Analyzing…
                </>
              ) : "Analyze"}
            </button>
          </div>
          {error && (
            <p className="mt-2 text-xs text-red-400 font-mono">{error}</p>
          )}
        </div>

        {/* Running state */}
        {analysis && analysis.status === "RUNNING" && (
          <div className="rounded-xl border border-brand-500/20 bg-brand-500/8
                          p-6 flex items-center gap-4">
            <svg className="h-5 w-5 animate-spin text-brand-400 shrink-0"
                 viewBox="0 0 24 24" fill="none">
              <circle className="opacity-25" cx="12" cy="12" r="10"
                      stroke="currentColor" strokeWidth="4" />
              <path className="opacity-75" fill="currentColor"
                    d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
            </svg>
            <div>
              <p className="text-sm font-medium text-brand-300">
                Analyzing <span className="font-mono text-white">{analysis.project_name}</span>…
              </p>
              <p className="text-xs text-gray-500 mt-0.5">
                Scanning files, detecting languages and frameworks.
              </p>
            </div>
          </div>
        )}

        {/* Results */}
        {analysis && analysis.status === "COMPLETED" && (
          <div className="grid gap-4">

            {/* Overview row */}
            <div className="grid grid-cols-1 sm:grid-cols-[1fr_auto] gap-4">
              {/* Project card */}
              <div className="rounded-xl border border-white/8 bg-white/3 p-5">
                <div className="flex items-start justify-between gap-4 flex-wrap">
                  <div>
                    <p className="text-xl font-bold text-white">
                      {analysis.project_name}
                    </p>
                    <p className="text-sm text-gray-400 mt-0.5">
                      {analysis.path}
                    </p>
                    <div className="mt-2 flex flex-wrap gap-2">
                      <Badge label={analysis.project_type} color="blue" />
                      {analysis.primary_language && (
                        <Badge label={analysis.primary_language} color="violet" />
                      )}
                      <StatusBadge status={analysis.status} />
                    </div>
                  </div>
                  <HealthRing score={analysis.health_score} />
                </div>

                {summary?.overview && (
                  <p className="mt-4 text-sm text-gray-300 leading-relaxed border-t
                                border-white/8 pt-4">
                    {summary.overview}
                  </p>
                )}

                <div className="mt-3 grid grid-cols-3 gap-3 text-center">
                  {[
                    { label: "Files",   value: analysis.total_files },
                    { label: "Lines",   value: analysis.total_lines.toLocaleString() },
                    { label: "Dirs",    value: analysis.total_dirs },
                  ].map(s => (
                    <div key={s.label} className="rounded-lg bg-white/5 px-3 py-2">
                      <p className="text-lg font-bold text-brand-300">{s.value}</p>
                      <p className="text-[10px] uppercase tracking-widest text-gray-500">
                        {s.label}
                      </p>
                    </div>
                  ))}
                </div>
              </div>

              {/* Health breakdown */}
              {Object.keys(analysis.health_breakdown).length > 0 && (
                <div className="rounded-xl border border-white/8 bg-white/3 p-4
                                min-w-[200px]">
                  <p className="text-[10px] font-semibold uppercase tracking-widest
                                text-gray-500 mb-3">Health Breakdown</p>
                  <div className="space-y-1.5">
                    {Object.entries(analysis.health_breakdown)
                      .sort((a, b) => b[1] - a[1])
                      .map(([key, val]) => (
                        <div key={key} className="flex items-center justify-between gap-4">
                          <span className="text-[11px] text-gray-400 capitalize">
                            {key.replace(/_/g, " ")}
                          </span>
                          <span className={`text-[11px] font-semibold tabular-nums
                                           ${val > 0 ? "text-emerald-400" : "text-gray-600"}`}>
                            {val > 0 ? `+${val}` : "—"}
                          </span>
                        </div>
                      ))}
                  </div>
                </div>
              )}
            </div>

            {/* Main grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">

              {/* Languages */}
              {analysis.languages.length > 0 && (
                <Section title="Languages">
                  <div className="space-y-2">
                    {analysis.languages.map(l => (
                      <div key={l.name} className="flex items-center gap-2">
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center justify-between mb-0.5">
                            <span className="text-xs font-medium text-gray-200 truncate">
                              {l.name}
                            </span>
                            <span className="text-[10px] text-gray-500 tabular-nums ml-2">
                              {l.percentage.toFixed(1)}%
                            </span>
                          </div>
                          <div className="h-1 rounded-full bg-white/5">
                            <div
                              className="h-1 rounded-full bg-brand-500 transition-all"
                              style={{ width: `${Math.min(l.percentage, 100)}%` }}
                            />
                          </div>
                        </div>
                        <span className="text-[10px] text-gray-600 tabular-nums w-16
                                         text-right shrink-0">
                          {l.file_count} files
                        </span>
                      </div>
                    ))}
                  </div>
                </Section>
              )}

              {/* Frameworks */}
              {analysis.frameworks.length > 0 && (
                <Section title="Frameworks & Libraries">
                  <div className="flex flex-wrap gap-1.5">
                    {analysis.frameworks.map(f => (
                      <div key={f.name}
                           className="rounded-lg border border-white/8 bg-white/5
                                      px-2.5 py-1.5">
                        <p className="text-xs font-medium text-gray-200">{f.name}</p>
                        <p className="text-[10px] text-gray-500">{f.category}</p>
                      </div>
                    ))}
                  </div>
                </Section>
              )}

              {/* Architecture */}
              {analysis.architecture_layers.length > 0 && (
                <Section title="Architecture Layers">
                  <div className="space-y-1">
                    {analysis.architecture_layers.map(l => (
                      <div key={l.name}
                           className="flex items-center justify-between rounded-lg
                                      bg-white/5 px-3 py-2">
                        <span className="text-xs font-medium text-gray-200 capitalize">
                          {l.name}
                        </span>
                        <span className="text-[10px] text-gray-500 tabular-nums">
                          {l.file_paths.length} files
                        </span>
                      </div>
                    ))}
                  </div>
                </Section>
              )}

              {/* Databases */}
              {analysis.databases.length > 0 && (
                <Section title="Databases & Data Stores">
                  <div className="flex flex-wrap gap-1.5">
                    {analysis.databases.map(d => (
                      <div key={d.name}
                           className="rounded-lg border border-white/8 bg-white/5
                                      px-2.5 py-1.5">
                        <p className="text-xs font-medium text-gray-200">{d.name}</p>
                        <p className="text-[10px] text-gray-500">{d.db_type}</p>
                      </div>
                    ))}
                  </div>
                </Section>
              )}

              {/* Entry points */}
              {analysis.entry_points.length > 0 && (
                <Section title="Entry Points">
                  <div className="space-y-1">
                    {analysis.entry_points.map(e => (
                      <div key={e.file_path}
                           className="flex items-center justify-between rounded-lg
                                      bg-white/5 px-3 py-2">
                        <span className="text-xs font-mono text-brand-300 truncate">
                          {e.file_path}
                        </span>
                        <Badge label={e.entry_type} color="sky" />
                      </div>
                    ))}
                  </div>
                </Section>
              )}

              {/* API Routes */}
              {analysis.api_routes.length > 0 && (
                <Section title={`API Routes (${analysis.api_routes.length})`}>
                  <div className="space-y-1 max-h-48 overflow-y-auto
                                  scrollbar-thin scrollbar-track-transparent
                                  scrollbar-thumb-white/10">
                    {analysis.api_routes.slice(0, 20).map((r, i) => (
                      <div key={i}
                           className="flex items-center gap-2 rounded-lg
                                      bg-white/5 px-2.5 py-1.5">
                        <span className={`shrink-0 rounded px-1.5 py-0.5
                                         text-[10px] font-bold font-mono
                                         ${r.method === "GET"    ? "bg-emerald-500/20 text-emerald-300"
                                           : r.method === "POST"  ? "bg-blue-500/20 text-blue-300"
                                           : r.method === "PUT" || r.method === "PATCH"
                                                                  ? "bg-amber-500/20 text-amber-300"
                                           : r.method === "DELETE"? "bg-red-500/20 text-red-300"
                                           :                        "bg-white/10 text-gray-300"}`}>
                          {r.method}
                        </span>
                        <span className="text-xs font-mono text-gray-300 truncate">
                          {r.path}
                        </span>
                      </div>
                    ))}
                    {analysis.api_routes.length > 20 && (
                      <p className="text-[10px] text-gray-600 pt-1 pl-1">
                        + {analysis.api_routes.length - 20} more
                      </p>
                    )}
                  </div>
                </Section>
              )}

              {/* Testing */}
              {analysis.testing.length > 0 && (
                <Section title="Testing">
                  {analysis.testing.map(t => (
                    <div key={t.framework}
                         className="rounded-lg bg-white/5 px-3 py-2 space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-medium text-gray-200">
                          {t.framework}
                        </span>
                        <Badge label={`${t.test_file_count} files`} color="emerald" />
                      </div>
                      {t.test_directories.slice(0, 2).map(d => (
                        <p key={d} className="text-[11px] font-mono text-gray-500">
                          {d}
                        </p>
                      ))}
                    </div>
                  ))}
                </Section>
              )}

              {/* CI/CD */}
              {analysis.ci_cd.length > 0 && (
                <Section title="CI/CD">
                  {analysis.ci_cd.map(c => (
                    <div key={c.system}
                         className="flex items-center justify-between rounded-lg
                                    bg-white/5 px-3 py-2">
                      <span className="text-xs font-medium text-gray-200">{c.system}</span>
                      <span className="text-[10px] font-mono text-gray-500 truncate ml-2">
                        {c.file_path}
                      </span>
                    </div>
                  ))}
                </Section>
              )}

              {/* Dependency graph summary */}
              {analysis.dependency_graph.length > 0 && (
                <Section title={`Dependency Graph (${analysis.dependency_graph.length} modules)`}>
                  <div className="space-y-1 max-h-40 overflow-y-auto
                                  scrollbar-thin scrollbar-track-transparent
                                  scrollbar-thumb-white/10">
                    {analysis.dependency_graph
                      .sort((a, b) => b.imported_by.length - a.imported_by.length)
                      .slice(0, 10)
                      .map(n => (
                        <div key={n.file_path}
                             className="flex items-center justify-between rounded
                                        bg-white/5 px-2.5 py-1.5">
                          <span className="text-[11px] font-mono text-gray-300 truncate">
                            {n.file_path}
                          </span>
                          <span className="text-[10px] text-gray-600 shrink-0 ml-2">
                            {n.imports.length} deps · {n.imported_by.length} refs
                          </span>
                        </div>
                      ))}
                  </div>
                </Section>
              )}

              {/* Risks */}
              {analysis.risks.length > 0 && (
                <Section title="Risks">
                  <div className="space-y-1.5">
                    {analysis.risks.map((r, i) => (
                      <div key={i}
                           className="flex items-start gap-2 rounded-lg
                                      bg-white/5 px-3 py-2">
                        <Badge
                          label={r.severity}
                          color={SEV_COLOR[r.severity.toLowerCase()] ?? "gray"}
                        />
                        <p className="text-xs text-gray-300 leading-snug flex-1">
                          {r.message}
                        </p>
                      </div>
                    ))}
                  </div>
                </Section>
              )}

              {/* Missing docs */}
              {summary && summary.missing_documentation.length > 0 && (
                <Section title="Missing Documentation">
                  <div className="flex flex-wrap gap-1.5">
                    {summary.missing_documentation.map(m => (
                      <Badge key={m} label={m} color="amber" />
                    ))}
                  </div>
                </Section>
              )}

            </div>
          </div>
        )}

        {/* Failed state */}
        {analysis && analysis.status === "FAILED" && (
          <div className="rounded-xl border border-red-500/20 bg-red-500/8 p-6">
            <p className="text-sm font-semibold text-red-400 mb-1">Analysis Failed</p>
            <p className="text-xs text-red-400/80 font-mono">
              {analysis.error ?? "Unknown error"}
            </p>
          </div>
        )}

        {/* Empty state */}
        {!analysis && !loading && !error && (
          <div className="flex-1 flex flex-col items-center justify-center
                          py-24 text-center">
            <div className="mb-4 h-16 w-16 rounded-2xl border border-white/8
                            bg-white/3 flex items-center justify-center
                            text-3xl select-none">
              🔍
            </div>
            <p className="text-base font-medium text-gray-300">
              Repository Intelligence
            </p>
            <p className="mt-1 text-sm text-gray-600 max-w-md">
              Enter a local repository path above and press Analyze. Lish OS will
              automatically detect languages, frameworks, architecture, databases,
              entry points, and produce a health score.
            </p>
          </div>
        )}

      </main>
    </div>
  );
}
