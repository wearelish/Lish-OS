"use client";

interface TaskInputProps {
  value: string;
  onChange: (v: string) => void;
  onSubmit: () => void;
  loading: boolean;
}

export function TaskInput({ value, onChange, onSubmit, loading }: TaskInputProps) {
  function handleKey(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) onSubmit();
  }

  return (
    <div className="glass-panel p-4 flex flex-col gap-3">
      <label className="text-xs font-semibold uppercase tracking-widest text-gray-400">
        Task
      </label>
      <textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={handleKey}
        placeholder='e.g. "Create a Flask REST API with authentication"'
        rows={3}
        disabled={loading}
        className="w-full resize-none rounded-xl border border-white/10 bg-white/5
                   px-4 py-3 text-sm text-white placeholder-gray-500
                   focus:outline-none focus:ring-2 focus:ring-brand-500/60
                   disabled:opacity-50 transition-all"
      />
      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-600">⌘ Enter to run</span>
        <button
          onClick={onSubmit}
          disabled={loading || !value.trim()}
          className="flex items-center gap-2 rounded-xl bg-brand-600 px-5 py-2.5
                     text-sm font-semibold text-white shadow-lg shadow-brand-600/30
                     transition-all hover:bg-brand-500 hover:shadow-brand-500/40
                     active:scale-95 disabled:opacity-40 disabled:cursor-not-allowed
                     disabled:hover:bg-brand-600"
        >
          {loading ? (
            <>
              <Spinner />
              Running…
            </>
          ) : (
            <>
              <RunIcon />
              Run
            </>
          )}
        </button>
      </div>
    </div>
  );
}

function Spinner() {
  return (
    <svg className="h-4 w-4 animate-spin" viewBox="0 0 24 24" fill="none">
      <circle className="opacity-25" cx="12" cy="12" r="10"
              stroke="currentColor" strokeWidth="4" />
      <path className="opacity-75" fill="currentColor"
            d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
    </svg>
  );
}

function RunIcon() {
  return (
    <svg className="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
      <path fillRule="evenodd"
            d="M10 18a8 8 0 100-16 8 8 0 000 16zM9.555 7.168A1 1 0 008 8v4a1 1 0 001.555.832l3-2a1 1 0 000-1.664l-3-2z"
            clipRule="evenodd" />
    </svg>
  );
}
