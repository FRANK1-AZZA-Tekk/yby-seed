/** Token opcional do cockpit — só storage local (PRIVACY). Nunca envia a terceiros. */

const KEY = "yby.cockpit.token";

export function readToken(): string {
  try {
    return sessionStorage.getItem(KEY)?.trim() ?? "";
  } catch {
    return "";
  }
}

export function writeToken(token: string): void {
  const value = token.trim();
  try {
    if (!value) {
      sessionStorage.removeItem(KEY);
      return;
    }
    sessionStorage.setItem(KEY, value);
  } catch {
    /* storage indisponível — ignore */
  }
}

export function authHeaders(token: string): HeadersInit {
  const t = token.trim();
  if (!t) return {};
  return { Authorization: `Bearer ${t}` };
}
