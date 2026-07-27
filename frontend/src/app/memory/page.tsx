"use client";

import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import {
  api,
  type MemoryListItem,
  type MemorySearchResult,
  type MemoryStats,
  type MemoryType,
} from "@/lib/api";

// ── Type color map ────────────────────────────────────────────────────────────

const TYPE_COLOR: Record<MemoryType, string> = {
  conversation: "bg-violet-500/15 text-violet-300",
  repository:   "bg-brand-500/15 text-brand-300",
  knowledge:    "bg-emerald-500/15 text-emerald-300",
  decision:     "bg-amber-500/15 text-amber-300",
  task:         "bg-sky-500/15 text-sky-300",
  tool_usage:   "bg-orange-500/15 text-orange-300",
  error:        "bg-red-500/15 text-red-300",
};

const ALL_TYPES: MemoryType[] = [
  "conversation", "repository", "knowledge",
  "decision", "task", "tool_usage", "error",
];

// ── Helpers ───────────────────────────────────────────────────────────────────

function TypeBadge({ type }: { type: MemoryType }) {
  return (
    <span className={`inline-block rounded-full px-2 py-0.5 text-[10px]
                      font-semibold uppercase tracking-wide
                      ${TYPE_COLOR[type] ?? "bg-white/10 text-gray-400"}`}>
      {type.replace("_", " ")}
    </span>
  );
}

function ImportanceBar({ score }: { score: number }) {
  const pct = Math.round(score * 100);
  const color =
    score >= 0.8 ? "bg-emerald-500" :
    score >= 0.5 ? "bg-brand-500"   :
    score >= 0.3 ? "bg-amber-500"   : "bg-gray-600";
  return (
    <div className="flex items-center gap-1.5">
      <div className="h-1 w-16 rounded-full bg-white/8">
        <div className={`h-1 rounded-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-[10px] text-gray-500 tabular-nums">{pct}</span>
    </div>
  );
}

function MemoryCard({ record, score }: { record: MemoryListItem; score?: number }) {
  const ts = new Date(record.created_at).toLocaleDateString("en-US", {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
  });
  return (
    <div className="rounded-xl border border-white/8 bg-white/3 p-3.5
                    hover:border-white/15 transition-colors">
      <div className="flex items-start justify-between gap-2 mb-2">
        <div className="flex items-center gap-2 flex-wrap">
          <TypeBadge type={record.type} />
          {score !== undefined && (
            <span className="text-[10px] text-gray-500 font-mono">
              {(score * 100).toFixed(0)}% match
            </span>
          )}
        </div>
        <span className="text-[10px] text-gray-600 shrink-0">{ts}</span>
      </div>
      <p className="text-sm font-medium text-gray-200 mb-1">{record.title}</p>
      <p className="text-xs text-gray-500 leading-relaxed line-clamp-2">
        {record.summary}
      </p>
      <div className="mt-2.5 flex items-center justify-between gap-2">
        <ImportanceBar score={record.importance_score} />
        <div className="flex flex-wrap gap-1">
          {record.tags.slice(0, 3).map(tag => (
            <span key={tag}
                  className="rounded px-1.5 py-0.5 text-[10px] bg-white/5 text-gray-500">
              {tag}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

// ── Stats bar ─────────────────────────────────────────────────────────────────

function StatsBar({ stats }: { stats: MemoryStats }) {
  return (
    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
      <div className="rounded-xl border border-white/8 bg-white/3 px-4 py-3 text-center">
        <p className="text-2xl font-bold text-brand-300">{stats.total}</p>
        <p className="text-[10px] uppercase tracking-widest text-gray-500 mt-0.5">
          Total Memories
        </p>
      </div>
      <div className="rounded-xl border border-white/8 bg-white/3 px-4 py-3 text-center">
        <p className="text-2xl font-bold text-emerald-300">{stats.recent_count}</p>
        <p className="text-[10px] uppercase tracking-widest text-gray-500 mt-0.5">
          Last 24h
        </p>
      </div>
      {Object.entries(stats.by_type)
        .filter(([, v]) => v > 0)
        .sort(([, a], [, b]) => b - a)
        .slice(0, 2)
        .map(([t, v]) => (
          <div key={t}
               className="rounded-xl border border-white/8 bg-white/3 px-4 py-3 text-center">
            <p className="text-2xl font-bold text-gray-200">{v}</p>
            <p className="text-[10px] uppercase tracking-widest text-gray-500 mt-0.5">
              {t.replace("_", " ")}
            </p>
          </div>
        ))}
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function MemoryPage() {
  const [memories, setMemories]   = useState<MemoryListItem[]>([]);
  const [stats,    setStats]      = useState<MemoryStats | null>(null);
  const [results,  setResults]    = useState<MemorySearchResult[] | null>(null);
  const [query,    setQuery]      = useState("");
  const [typeFilter, setType]     = useState<MemoryType | "">("");
  const [loading,  setLoading]    = useState(false);
  const [searching, setSearching] = useState(false);
  const [consolidating, setConsolidating] = useState(false);
  const [consolidateResult, setConsolidateResult] = useState<{ merged: number; deleted: number } | null>(null);

  const loadMemories = useCallback(async () => {
    setLoading(true);
    try {
      const [mems, s] = await Promise.all([
        api.memory.list({ limit: 40, memory_type: typeFilter || undefined }),
        api.memory.stats(),
      ]);
      setMemories(mems);
      setStats(s);
    } catch { /* ignore */ }
    finally { setLoading(false); }
  }, [typeFilter]);

  useEffect(() => { loadMemories(); }, [loadMemories]);

  const handleSearch = async () => {
    if (!query.trim()) { setResults(null); return; }
    setSearching(true);
    try {
      const r = await api.memory.search(query, {
        memory_type: typeFilter || undefined,
        limit: 20,
      });
      setResults(r.results);
    } catch { setResults([]); }
    finally { setSearching(false); }
  };

  const handleConsolidate = async () => {
    setConsolidating(true);
    setConsolidateResult(null);
    try {
      const r = await api.memory.consolidate();
      setConsolidateResult(r);
      await loadMemories();
    } catch { /* ignore */ }
    finally { setConsolidating(false); }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") handleSearch();
  };

  const displayItems = results
    ? results.map(r => r.record)
    : memories;

  return (
    <div className="min-h-screen flex flex-col bg-gray-950 text-white">
      {/* Header */}
      <header className="shrink-0 border-b border-white/8 px-6 py-3
                         flex items-center justify-between backdrop-blur-sm
                         bg-gray-950/80 sticky top-0 z-20">
        <div className="flex items-center gap-6">
          <Logo />
          <nav className="flex items-center gap-1">
            {[
              { href: "/",              label: "Workspace"    },
              { href: "/repository",    label: "Repository"   },
              { href: "/memory",        label: "Memory",        active: true },
              { href: "/collaboration", label: "Collaboration" },
              { href: "/engineering",   label: "Engineering"  },
            ].map(({ href, label, active }) => (
              <Link key={href} href={href}
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium
                               transition-colors
                               ${active
                                 ? "bg-white/8 text-white"
                                 : "text-gray-400 hover:text-white hover:bg-white/8"}`}>
                {label}
              </Link>
            ))}
          </nav>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={handleConsolidate}
            disabled={consolidating}
            className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5
                       text-xs font-medium text-gray-400 hover:text-white
                       hover:bg-white/10 disabled:opacity-40 transition-colors">
            {consolidating ? "Consolidating…" : "Consolidate"}
          </button>
          {consolidateResult && (
            <span className="text-xs text-emerald-400">
              {consolidateResult.merged} merged · {consolidateResult.deleted} deleted
            </span>
          )}
          <div className="flex items-center gap-2 text-xs text-gray-500">
            <span className="inline-block h-2 w-2 rounded-full bg-emerald-500
                             shadow-sm shadow-emerald-500/60" />
            Memory online
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-[1400px] mx-auto w-full p-4 flex flex-col gap-4">

        {/* Stats */}
        {stats && <StatsBar stats={stats} />}

        {/* Search + filter bar */}
        <div className="flex gap-3 flex-wrap">
          <input
            type="text"
            value={query}
            onChange={e => { setQuery(e.target.value); if (!e.target.value) setResults(null); }}
            onKeyDown={handleKeyDown}
            placeholder="Search memories…"
            aria-label="Search memories"
            className="flex-1 min-w-[200px] rounded-xl border border-white/10 bg-white/5
                       px-4 py-2.5 text-sm text-white placeholder-gray-600
                       focus:outline-none focus:border-brand-500/50 focus:ring-1
                       focus:ring-brand-500/30 transition"
          />
          <select
            value={typeFilter}
            onChange={e => setType(e.target.value as MemoryType | "")}
            aria-label="Filter by memory type"
            className="rounded-xl border border-white/10 bg-gray-900 px-3 py-2.5
                       text-sm text-gray-300 focus:outline-none focus:border-brand-500/50">
            <option value="">All types</option>
            {ALL_TYPES.map(t => (
              <option key={t} value={t}>{t.replace("_", " ")}</option>
            ))}
          </select>
          <button
            onClick={handleSearch}
            disabled={searching || !query.trim()}
            className="rounded-xl bg-brand-600 hover:bg-brand-500
                       disabled:opacity-40 disabled:cursor-not-allowed
                       px-5 py-2.5 text-sm font-semibold text-white
                       transition-colors">
            {searching ? "Searching…" : "Search"}
          </button>
          {results && (
            <button
              onClick={() => { setResults(null); setQuery(""); }}
              className="rounded-xl border border-white/10 bg-white/5
                         px-4 py-2.5 text-sm text-gray-400 hover:text-white
                         hover:bg-white/10 transition-colors">
              Clear
            </button>
          )}
        </div>

        {/* Results header */}
        {results !== null && (
          <p className="text-xs text-gray-500">
            {results.length} result{results.length !== 1 ? "s" : ""} for{" "}
            <span className="text-white font-medium">&ldquo;{query}&rdquo;</span>
          </p>
        )}

        {/* Memory grid */}
        {loading ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
            {[...Array(6)].map((_, i) => (
              <div key={i} className="rounded-xl border border-white/8 bg-white/3
                                      h-32 animate-pulse" />
            ))}
          </div>
        ) : displayItems.length === 0 ? (
          <div className="flex-1 flex flex-col items-center justify-center
                          py-24 text-center">
            <div className="mb-4 h-16 w-16 rounded-2xl border border-white/8
                            bg-white/3 flex items-center justify-center
                            text-3xl select-none">
              🧠
            </div>
            <p className="text-base font-medium text-gray-300">
              {results !== null ? "No matching memories" : "No memories yet"}
            </p>
            <p className="mt-1 text-sm text-gray-600 max-w-sm">
              {results !== null
                ? "Try a different query or remove the type filter."
                : "Memories are stored automatically as you use Lish OS."}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
            {displayItems.map((item, i) => (
              <MemoryCard
                key={item.memory_id}
                record={item}
                score={results ? results[i]?.score : undefined}
              />
            ))}
          </div>
        )}

      </main>
    </div>
  );
}
