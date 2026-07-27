"use client";

import { useEffect, useRef } from "react";
import type { LogEntry, EventType } from "@/lib/api";

interface LogPanelProps {
  logs: LogEntry[];
}

export function LogPanel({ logs }: LogPanelProps) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [logs.length]);

  return (
    <div className="glass-panel flex flex-col h-full overflow-hidden">
      <p className="shrink-0 px-4 pt-4 pb-2 text-xs font-semibold uppercase
                    tracking-widest text-gray-400 flex items-center gap-2">
        Live Logs
        {logs.length > 0 && (
          <span className="rounded-full bg-brand-600/20 px-1.5 py-0.5
                           text-[10px] font-bold text-brand-400">
            {logs.length}
          </span>
        )}
      </p>
      <div
        className="flex-1 overflow-y-auto px-3 pb-4 space-y-0.5
                    scrollbar-thin scrollbar-track-transparent
                    scrollbar-thumb-white/10"
        role="log"
        aria-live="polite"
        aria-label="Task execution logs"
      >
        {logs.length === 0 ? (
          <p className="px-1 pt-2 text-xs text-gray-600 italic">
            Waiting for task…
          </p>
        ) : (
          logs.map((entry, i) => <LogLine key={i} entry={entry} />)
        )}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}

// ── Styling maps ──────────────────────────────────────────────────────────────

const TYPE_ROW_STYLE: Partial<Record<EventType, string>> = {
  task_created:         "text-gray-300",
  planning_started:     "text-yellow-300/80",
  planning_finished:    "text-brand-300",
  workflow_built:       "text-brand-400",
  employee_assigned:    "text-violet-300",
  tool_selected:        "text-sky-300",
  tool_started:         "text-orange-300",
  tool_finished:        "text-emerald-300",
  aggregation_started:  "text-purple-300",
  aggregation_finished: "text-emerald-400",
  task_completed:       "text-emerald-300",
  task_failed:          "text-red-300",
};

const TYPE_BADGE_STYLE: Partial<Record<EventType, string>> = {
  task_created:         "bg-gray-500/20 text-gray-400",
  planning_started:     "bg-yellow-500/20 text-yellow-400",
  planning_finished:    "bg-brand-500/20 text-brand-400",
  workflow_built:       "bg-brand-500/20 text-brand-400",
  employee_assigned:    "bg-violet-500/20 text-violet-400",
  tool_selected:        "bg-sky-500/20 text-sky-400",
  tool_started:         "bg-orange-500/20 text-orange-400",
  tool_finished:        "bg-emerald-500/20 text-emerald-400",
  aggregation_started:  "bg-purple-500/20 text-purple-400",
  aggregation_finished: "bg-emerald-500/20 text-emerald-400",
  task_completed:       "bg-emerald-500/15 text-emerald-300",
  task_failed:          "bg-red-500/15 text-red-300",
};

function LogLine({ entry }: { entry: LogEntry }) {
  const time = new Date(entry.ts).toLocaleTimeString("en-US", {
    hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
  });

  const rowStyle  = TYPE_ROW_STYLE[entry.type]  ?? "text-gray-400";
  const badgeStyle = TYPE_BADGE_STYLE[entry.type] ?? "bg-white/10 text-gray-400";

  return (
    <div className={`flex gap-1.5 items-baseline rounded px-2 py-1
                      font-mono text-[11px] transition-all ${rowStyle}`}>
      {/* Timestamp */}
      <span className="shrink-0 text-gray-600 tabular-nums w-[52px]">
        {time}
      </span>

      {/* Event badge */}
      <span
        className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold
                     leading-none ${badgeStyle}`}
      >
        {entry.event}
      </span>

      {/* Detail */}
      {entry.detail && (
        <span className="text-gray-400 break-all leading-relaxed">
          {entry.detail}
        </span>
      )}
    </div>
  );
}
