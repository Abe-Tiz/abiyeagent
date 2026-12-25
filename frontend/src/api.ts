const TOKEN_STORAGE_KEY = "abiye_agent_access_key";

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
  const res = await fetch(input, { ...init, headers });
  if (res.status === 401) {
    throw new UnauthorizedError();
  }
  return res;
}
