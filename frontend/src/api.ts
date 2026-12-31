import type { Tokens } from './types';

const BASE = import.meta.env.VITE_API_URL || '';
const TOKEN_KEY = 'isp_rh_tokens';

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function loadTokens(): Tokens | null {
  try {
    const raw = localStorage.getItem(TOKEN_KEY);
    return raw ? (JSON.parse(raw) as Tokens) : null;
  } catch {
    return null;
  }
}

export function saveTokens(tokens: Tokens | null): void {
  if (tokens) localStorage.setItem(TOKEN_KEY, JSON.stringify(tokens));
  else localStorage.removeItem(TOKEN_KEY);
}

let refreshing: Promise<Tokens | null> | null = null;

async function refreshTokens(): Promise<Tokens | null> {
  const current = loadTokens();
  if (!current) return null;
  if (!refreshing) {
    refreshing = (async () => {
      const res = await fetch(`${BASE}/api/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: current.refresh_token }),
      });
      if (!res.ok) {
        saveTokens(null);
        return null;
      }
      const data = (await res.json()) as Tokens;
      saveTokens(data);
      return data;
    })().finally(() => { refreshing = null; });
  }
  return refreshing;
}

export async function apiFetch<T = unknown>(
  path: string,
  options: RequestInit = {},
  retry = true,
): Promise<T> {
  const tokens = loadTokens();
  const headers = new Headers(options.headers);
  if (tokens?.access_token) headers.set('Authorization', `Bearer ${tokens.access_token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const res = await fetch(`${BASE}${path}`, { ...options, headers });
  if (res.status === 401 && retry && tokens?.refresh_token) {
    const fresh = await refreshTokens();
    if (fresh) return apiFetch<T>(path, options, false);
  }
  if (!res.ok) {
    let detail = `Erro HTTP ${res.status}`;
    try {
      const body = await res.json();
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail);
    } catch { /* manter mensagem genérica */ }
    if (res.status === 403 && typeof window !== 'undefined') {
      // Pode ter sido uma permissão revogada noutra sessão: pedir recarga de /me.
      window.dispatchEvent(new Event('isp-rh-permissions-refresh'));
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  get: <T = unknown>(path: string) => apiFetch<T>(path),
  post: <T = unknown>(path: string, body: unknown) =>
    apiFetch<T>(path, { method: 'POST', body: body instanceof FormData ? body : JSON.stringify(body) }),
  patch: <T = unknown>(path: string, body: unknown) =>
    apiFetch<T>(path, { method: 'PATCH', body: JSON.stringify(body) }),
  delete: <T = unknown>(path: string, body?: unknown) =>
    apiFetch<T>(path, { method: 'DELETE', body: body ? JSON.stringify(body) : undefined }),
};
