export interface ApiErrorPayload {
  status: number;
  error: string;
  message: string;
  retryAfter?: number;
}

export class ApiError extends Error {
  status: number;
  retryAfter?: number;
  payload: any;

  constructor(status: number, message: string, retryAfter?: number, payload?: any) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.retryAfter = retryAfter;
    this.payload = payload;
  }
}

let onRateLimitCallback: ((seconds: number) => void) | null = null;
let onUnauthorizedCallback: (() => void) | null = null;

export function setRateLimitListener(cb: (seconds: number) => void) {
  onRateLimitCallback = cb;
}

export function setUnauthorizedListener(cb: () => void) {
  onUnauthorizedCallback = cb;
}

export async function apiClient<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const token = typeof localStorage !== 'undefined' ? localStorage.getItem('skyline_token') : null;

  const headers: Record<string, string> = {
    'Accept': 'application/json',
    ...(options.headers as Record<string, string>),
  };

  if (!(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }

  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const response = await fetch(endpoint, {
    cache: 'no-store',
    ...options,
    headers,
  });

  // Handle RFC 6585 429 Rate Limit Cooldown
  if (response.status === 429) {
    const retryAfterHeader = response.headers.get('Retry-After');
    const retrySeconds = retryAfterHeader ? parseInt(retryAfterHeader, 10) : 60;
    if (onRateLimitCallback) {
      onRateLimitCallback(retrySeconds);
    }
    const errBody = await response.json().catch(() => ({}));
    throw new ApiError(
      429,
      errBody.detail?.message || errBody.message || `Rate limit reached. Please wait ${retrySeconds}s.`,
      retrySeconds,
      errBody
    );
  }

  // Handle 401 Unauthorized (Token expired or invalid)
  if (response.status === 401) {
    if (typeof localStorage !== 'undefined') {
      localStorage.removeItem('skyline_token');
      localStorage.removeItem('skyline_customer');
    }
    if (onUnauthorizedCallback) {
      onUnauthorizedCallback();
    }
    const errBody = await response.json().catch(() => ({}));
    throw new ApiError(401, errBody.detail?.message || errBody.message || 'Unauthorized', undefined, errBody);
  }

  if (!response.ok) {
    const errBody = await response.json().catch(() => ({ message: response.statusText }));
    const errorMsg =
      errBody.detail?.message ||
      errBody.detail ||
      errBody.message ||
      `HTTP error ${response.status}`;
    throw new ApiError(response.status, errorMsg, undefined, errBody);
  }

  // Handle empty responses (e.g. 204 No Content)
  if (response.status === 204) {
    return {} as T;
  }

  return response.json();
}
