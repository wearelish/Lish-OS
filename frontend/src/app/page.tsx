import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Lish OS — AI Workforce Operating System",
};

export default function HomePage() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center px-4">
      <div className="mx-auto max-w-2xl text-center">
        {/* Logo mark */}
        <div className="mb-8 flex justify-center">
          <div
            className="flex h-16 w-16 items-center justify-center rounded-2xl bg-brand-600 text-white text-2xl font-bold shadow-lg"
            aria-hidden="true"
          >
            L
          </div>
        </div>

        {/* Heading */}
        <h1 className="mb-3 text-4xl font-bold tracking-tight text-gray-900 dark:text-white sm:text-5xl">
          Lish OS
        </h1>
        <p className="mb-10 text-lg text-gray-500 dark:text-gray-400">
          AI Workforce Operating System
        </p>

        {/* Status card */}
        <StatusCard />

        {/* Links */}
        <nav
          className="mt-10 flex flex-wrap justify-center gap-4 text-sm"
          aria-label="Quick links"
        >
          <a
            href="/api/docs"
            className="rounded-lg border border-gray-200 px-4 py-2 font-medium text-gray-700 transition-colors hover:bg-gray-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
          >
            API Docs
          </a>
          <a
            href="/api/redoc"
            className="rounded-lg border border-gray-200 px-4 py-2 font-medium text-gray-700 transition-colors hover:bg-gray-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
          >
            ReDoc
          </a>
          <a
            href="/api/v1/health"
            className="rounded-lg border border-gray-200 px-4 py-2 font-medium text-gray-700 transition-colors hover:bg-gray-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
          >
            Health Check
          </a>
        </nav>
      </div>
    </main>
  );
}

function StatusCard() {
  return (
    <div className="rounded-2xl border border-gray-100 bg-gray-50 p-6 text-left dark:border-gray-800 dark:bg-gray-900">
      <div className="flex items-center gap-3 mb-4">
        <span
          className="inline-block h-2.5 w-2.5 rounded-full bg-green-500"
          aria-hidden="true"
        />
        <span className="text-sm font-semibold text-gray-700 dark:text-gray-300">
          System online
        </span>
      </div>
      <p className="text-sm text-gray-500 dark:text-gray-400 leading-relaxed">
        The foundation is running. Add features, connect services, and build
        your AI workforce on top of this clean foundation.
      </p>
    </div>
  );
}
