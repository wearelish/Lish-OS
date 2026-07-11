import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "404 — Page Not Found",
};

export default function NotFound() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center px-4 text-center">
      <p className="mb-2 text-5xl font-bold text-gray-200 dark:text-gray-800" aria-hidden="true">
        404
      </p>
      <h1 className="mb-3 text-2xl font-semibold text-gray-900 dark:text-white">
        Page not found
      </h1>
      <p className="mb-8 text-gray-500 dark:text-gray-400">
        The page you&apos;re looking for doesn&apos;t exist.
      </p>
      <Link
        href="/"
        className="rounded-lg bg-brand-600 px-5 py-2.5 text-sm font-medium text-white transition-colors hover:bg-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-500 focus:ring-offset-2"
      >
        Back to home
      </Link>
    </main>
  );
}
