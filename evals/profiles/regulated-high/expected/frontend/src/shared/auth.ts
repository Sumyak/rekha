// Sign-in, sign-out and "am I signed in?" against allauth's browser endpoints. These aren't in
// the generated client (allauth isn't part of our API schema). No token is ever kept in the
// browser: the session is an HttpOnly cookie, and the CSRF token is read from its cookie on every
// request (it changes at sign-in, so it is never cached).
import { config } from "../lib/config";

const BASE = "/_allauth/browser/v1";
const CSRF_COOKIE = "csrftoken";
const CSRF_HEADER = "X-CSRFToken";

export type AuthErrorKind =
  /** Wrong email or password (or not allowed to sign in). */
  | "invalid"
  /** Too many wrong tries: the server makes this login wait, even with the right password. */
  | "throttled"
  /** The server could not be reached. */
  | "network"
  /** The server answered with something unexpected. */
  | "server";

export class AuthError extends Error {
  readonly kind: AuthErrorKind;
  readonly status: number | undefined;

  constructor(kind: AuthErrorKind, message: string, status?: number, cause?: unknown) {
    super(message, { cause });
    this.name = "AuthError";
    this.kind = kind;
    this.status = status;
  }
}

/** The current CSRF token, read from the cookie each time it is asked for. */
export function csrfToken(): string | null {
  for (const part of document.cookie.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === CSRF_COOKIE) return decodeURIComponent(rest.join("="));
  }
  return null;
}

async function send(method: string, path: string, body?: unknown): Promise<Response> {
  // The first CSRF cookie comes from the config endpoint.
  if (method !== "GET" && csrfToken() === null) {
    await fetchOrFail("GET", `${BASE}/config`);
  }
  return fetchOrFail(method, `${BASE}${path}`, body);
}

async function fetchOrFail(method: string, url: string, body?: unknown): Promise<Response> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = csrfToken();
  if (token !== null) headers[CSRF_HEADER] = token;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  try {
    return await fetch(`${config.apiBase}${url}`, {
      method,
      headers,
      credentials: "include",
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
  } catch (error) {
    throw new AuthError(
      "network",
      "Can't reach the server. Check your connection and try again.",
      undefined,
      error,
    );
  }
}

// Allauth's code for a login that is locked out after too many wrong passwords. It answers 400,
// like a wrong password, so the code is the only way to tell them apart.
const LOCKED_OUT = "too_many_login_attempts";

/** Does the response's body (allauth's `{ errors: [{ code }] }`) carry this error code? */
async function hasErrorCode(response: Response, code: string): Promise<boolean> {
  let body: unknown;
  try {
    body = await response.clone().json();
  } catch {
    return false;
  }
  if (typeof body !== "object" || body === null || !("errors" in body)) return false;
  const { errors } = body;
  return (
    Array.isArray(errors) &&
    errors.some(
      (error: unknown) =>
        typeof error === "object" && error !== null && "code" in error && error.code === code,
    )
  );
}

/** Sign in with email and password. Resolves when signed in; throws an `AuthError` otherwise. */
export async function signIn(email: string, password: string): Promise<void> {
  const response = await send("POST", "/auth/login", { email, password });
  // 409: this browser is already signed in, which is what the person wanted.
  if (response.ok || response.status === 409) return;
  if (response.status === 429 || (await hasErrorCode(response, LOCKED_OUT))) {
    throw new AuthError(
      "throttled",
      "Too many tries. Wait a few minutes, then try again.",
      response.status,
    );
  }
  if (response.status === 400 || response.status === 401 || response.status === 403) {
    throw new AuthError("invalid", "That email and password don't match.", response.status);
  }
  throw new AuthError(
    "server",
    "Something went wrong on our side. Try again in a moment.",
    response.status,
  );
}

/** Sign out. Allauth answers 401 once the session is gone, which is the success case. */
export async function signOut(): Promise<void> {
  const response = await send("DELETE", "/auth/session");
  if (response.ok || response.status === 401 || response.status === 410) return;
  throw new AuthError("server", "Couldn't sign out. Try again.", response.status);
}

/** Is this browser signed in right now? */
export async function session(): Promise<{ isAuthenticated: boolean }> {
  const response = await fetchOrFail("GET", `${BASE}/auth/session`);
  if (response.ok) return { isAuthenticated: true };
  if (response.status === 401 || response.status === 410) return { isAuthenticated: false };
  throw new AuthError("server", "Couldn't check the sign-in.", response.status);
}
