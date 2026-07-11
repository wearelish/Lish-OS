/**
 * Thin API client — wraps fetch with base URL resolution and error handling.
 * All requests go through Nginx → backend, so the base URL is always /api.
 */

const API_BASE =
  typeof window === "undefined"
    ? // Server-side: call the backend container directly
      (process.env.INTERNAL_API_BASE_URL ?? "http://backend:8000/api")
    : // Client-side: relative path, proxied by Nginx
      "/api";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const url = `${API_BASE}${path}`;
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
    ...init,
  });

  if (!response.ok) {
    const text = await response.text().catch(() => response.statusText);
    throw new ApiError(response.status, text);
  }

  return response.json() as Promise<T>;
}

// ── Typed helpers ──────────────────────────────────────────────

export interface HealthResponse {
  status: "healthy" | "degraded" | "unhealthy";
  version: string;
  environment: string;
  services: {
    database: string;
    cache: string;
  };
}

export const api = {
  health: {
    get: () => request<HealthResponse>("/v1/health"),
  },
};
