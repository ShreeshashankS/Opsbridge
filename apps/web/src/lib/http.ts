/** Token persistence and the authenticated fetch wrapper. */

const ACCESS_KEY = "opsbridge.access";
const REFRESH_KEY = "opsbridge.refresh";

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000"
).replace(/\/+$/, "");

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly detail?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export const tokens = {
  get access(): string | null {
    return safeGet(ACCESS_KEY);
  },
  get refresh(): string | null {
    return safeGet(REFRESH_KEY);
  },
  set(access: string, refresh: string): void {
    safeSet(ACCESS_KEY, access);
    safeSet(REFRESH_KEY, refresh);
  },
  clear(): void {
    try {
      localStorage.removeItem(ACCESS_KEY);
      localStorage.removeItem(REFRESH_KEY);
    } catch {
      /* storage unavailable — nothing to clear */
    }
  },
};

function safeGet(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* private mode or quota — the session just will not survive a reload */
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  auth?: boolean;
  signal?: AbortSignal;
}

let refreshInFlight: Promise<boolean> | null = null;

/** Exchange the refresh token for a new access token, once, for concurrent 401s. */
async function refreshAccessToken(): Promise<boolean> {
  if (refreshInFlight) {
    return refreshInFlight;
  }

  const refreshToken = tokens.refresh;
  if (!refreshToken) {
    return false;
  }

  refreshInFlight = (async () => {
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });

      if (!response.ok) {
        tokens.clear();
        return false;
      }

      const data = (await response.json()) as {
        access_token: string;
        refresh_token: string;
      };
      tokens.set(data.access_token, data.refresh_token);
      return true;
    } catch {
      return false;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

async function rawRequest<T>(path: string, options: RequestOptions): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.body !== undefined) {
    headers["content-type"] = "application/json";
  }
  if (options.auth !== false && tokens.access) {
    headers.authorization = `Bearer ${tokens.access}`;
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    signal: options.signal,
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  const parsed: unknown = text ? JSON.parse(text) : null;

  if (!response.ok) {
    const detail = (parsed as { detail?: unknown } | null)?.detail;
    throw new ApiError(
      typeof detail === "string" ? detail : `Request failed (${response.status})`,
      response.status,
      detail,
    );
  }

  return parsed as T;
}

/**
 * Download a binary resource with the bearer token attached.
 *
 * A plain `<a href>` cannot authenticate, and putting a token in a query string
 * would leak it into logs and history. So the bytes are fetched and handed to
 * the browser as a temporary object URL.
 */
export async function download(path: string): Promise<Blob> {
  const headers: Record<string, string> = {};
  if (tokens.access) {
    headers.authorization = `Bearer ${tokens.access}`;
  }

  const response = await fetch(`${API_BASE_URL}${path}`, { headers });
  if (!response.ok) {
    throw new ApiError(`Download failed (${response.status})`, response.status);
  }
  return response.blob();
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  try {
    return await rawRequest<T>(path, options);
  } catch (error) {
    // One retry after refreshing. A second 401 means the refresh token itself
    // is dead, so the caller is told to sign in again.
    if (error instanceof ApiError && error.status === 401 && options.auth !== false) {
      const refreshed = await refreshAccessToken();
      if (refreshed) {
        return rawRequest<T>(path, options);
      }
    }
    throw error;
  }
}

/**
 * Multipart upload.
 *
 * Separate from `request` because the body must not be JSON-encoded and the
 * browser has to set the multipart boundary itself — setting Content-Type here
 * would break the upload.
 */
export async function upload<T>(path: string, file: File): Promise<T> {
  async function send(): Promise<T> {
    const form = new FormData();
    form.append("file", file);

    const headers: Record<string, string> = {};
    if (tokens.access) {
      headers.authorization = `Bearer ${tokens.access}`;
    }

    const response = await fetch(`${API_BASE_URL}${path}`, {
      method: "POST",
      headers,
      body: form,
    });

    const text = await response.text();
    const parsed: unknown = text ? JSON.parse(text) : null;

    if (!response.ok) {
      const detail = (parsed as { detail?: unknown } | null)?.detail;
      throw new ApiError(
        typeof detail === "string" ? detail : `Upload failed (${response.status})`,
        response.status,
        detail,
      );
    }

    return parsed as T;
  }

  try {
    return await send();
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      const refreshed = await refreshAccessToken();
      if (refreshed) {
        return send();
      }
    }
    throw error;
  }
}
