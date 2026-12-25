const TOKEN_STORAGE_KEY = "abiye_agent_access_key";
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");

export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  return `${API_BASE_URL}${path}`;
}

export function getAccessKey(): string {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

export function setAccessKey(key: string): void {
  try {
    if (key.trim()) {
      localStorage.setItem(TOKEN_STORAGE_KEY, key.trim());
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export class UnauthorizedError extends Error {
  constructor(message = "Access passphrase required") {
    super(message);
    this.name = "UnauthorizedError";
  }
}

export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const token = getAccessKey();
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const res = await fetch(apiUrl(input), { ...init, headers });
  if (res.status === 401) {
    throw new UnauthorizedError();
  }
  return res;
}
