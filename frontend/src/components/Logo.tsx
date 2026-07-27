export function Logo() {
  return (
    <div className="flex items-center gap-3">
      <div
        className="flex h-9 w-9 items-center justify-center rounded-xl
                   bg-gradient-to-br from-brand-500 to-brand-700
                   text-white text-base font-black shadow-lg
                   shadow-brand-500/30 select-none"
        aria-hidden="true"
      >
        L
      </div>
      <div className="leading-tight">
        <span className="text-lg font-bold tracking-tight text-white">Lish OS</span>
        <span className="ml-2 rounded-full bg-brand-600/20 px-2 py-0.5 text-[10px]
                         font-semibold uppercase tracking-widest text-brand-400">
          AI Workforce
        </span>
      </div>
    </div>
  );
}
