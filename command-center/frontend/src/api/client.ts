/**
 * API client for the ORACLE Command Center.
 *
 * All paths are root-relative (e.g. /api/system/metrics) so Vite's
 * dev-server proxy can forward them to the backend (localhost:8010).
 */

export class ApiError extends Error {
  constructor(msg: string) {
    super(msg);
    this.name = 'ApiError';
  }
}

async function apiFetch<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const url = path.startsWith('/') ? path : `/${path}`;
  const res = await fetch(url, {
    ...opts,
    headers: {
      'Content-Type': 'application/json',
      ...(opts.headers as Record<string, string>),
    },
  });
  if (!res.ok) throw new ApiError(`API ${res.status}: ${res.statusText}`);
  if (res.status === 204) return undefined as T;
  return res.json();
}

export const api = {
  get: <T>(path: string) => apiFetch<T>(path),
  post: <T>(path: string, body: unknown): Promise<T> => apiFetch(path, {
    method: 'POST',
    body: JSON.stringify(body),
  }),
};
