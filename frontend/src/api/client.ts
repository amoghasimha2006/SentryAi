const API_BASE = '/api/v1';

export function getStoredToken(): string | null {
  return localStorage.getItem('sentryai_access_token') || sessionStorage.getItem('sentryai_access_token');
}

export function setStoredTokens(access: string, refresh: string, remember: boolean): void {
  const storage = remember ? localStorage : sessionStorage;
  const other = remember ? sessionStorage : localStorage;
  other.removeItem('sentryai_access_token');
  other.removeItem('sentryai_refresh_token');
  storage.setItem('sentryai_access_token', access);
  storage.setItem('sentryai_refresh_token', refresh);
}

export function clearStoredTokens(): void {
  localStorage.removeItem('sentryai_access_token');
  localStorage.removeItem('sentryai_refresh_token');
  sessionStorage.removeItem('sentryai_access_token');
  sessionStorage.removeItem('sentryai_refresh_token');
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function apiRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers || {});
  if (!(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (res.status === 204) {
    return undefined as T;
  }

  let data: any = null;
  try {
    data = await res.json();
  } catch (error) {
    if (options.signal?.aborted || (error instanceof Error && error.name === 'AbortError')) throw error;
    if (res.ok) throw new ApiError(res.status, 'The server returned an unreadable response.');
  }

  if (!res.ok) {
    const detail = data?.detail || res.statusText || 'Request failed';
    const message = typeof detail === 'string' ? detail : detail?.message
      ? [detail.message, detail.suggested_action].filter(Boolean).join(' ')
      : JSON.stringify(detail);
    throw new ApiError(res.status, message);
  }

  return data as T;
}
