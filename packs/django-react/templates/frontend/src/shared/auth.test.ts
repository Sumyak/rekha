import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import { server } from "../test/msw";
import { AuthError, csrfToken, session, signIn, signOut } from "./auth";

const LOGIN = "*/_allauth/browser/v1/auth/login";

function setCookie(value: string) {
  document.cookie = `csrftoken=${value}; path=/`;
}

describe("signIn", () => {
  it("posts the email and password to allauth with the CSRF header from the cookie", async () => {
    setCookie("abc123");
    let seen: { token: string | null; body: unknown } | undefined;
    server.use(
      http.post(LOGIN, async ({ request }) => {
        seen = { token: request.headers.get("X-CSRFToken"), body: await request.json() };
        return HttpResponse.json({ status: 200 });
      }),
    );
    await signIn("a@example.test", "pw");
    expect(seen).toEqual({ token: "abc123", body: { email: "a@example.test", password: "pw" } });
  });

  it("gets the first CSRF cookie from the config endpoint when there is none", async () => {
    const order: string[] = [];
    server.use(
      http.get("*/_allauth/browser/v1/config", () => {
        order.push("config");
        setCookie("fresh");
        return HttpResponse.json({ status: 200 });
      }),
      http.post(LOGIN, ({ request }) => {
        order.push(`login:${request.headers.get("X-CSRFToken") ?? "none"}`);
        return HttpResponse.json({ status: 200 });
      }),
    );
    await signIn("a@example.test", "pw");
    expect(order).toEqual(["config", "login:fresh"]);
  });

  it("reads the cookie again on every request, because it changes at sign-in", async () => {
    const tokens: (string | null)[] = [];
    server.use(
      http.post(LOGIN, ({ request }) => {
        tokens.push(request.headers.get("X-CSRFToken"));
        return HttpResponse.json({ status: 200 });
      }),
    );
    setCookie("one");
    await signIn("a@example.test", "pw");
    setCookie("two");
    await signIn("a@example.test", "pw");
    expect(tokens).toEqual(["one", "two"]);
    expect(csrfToken()).toBe("two");
  });

  it.each([400, 401, 403])("a %i is a typed 'invalid' error", async (status) => {
    setCookie("t");
    server.use(http.post(LOGIN, () => HttpResponse.json({ status }, { status })));
    const failure = await signIn("a@example.test", "wrong").catch((error: unknown) => error);
    expect(failure).toBeInstanceOf(AuthError);
    expect(failure).toMatchObject({ kind: "invalid", status });
  });

  it("too many wrong tries says to wait, not that the password is wrong", async () => {
    setCookie("t");
    // What allauth answers once a login is locked out, even to the right password.
    const lockedOut = {
      status: 400,
      errors: [
        {
          message: "Too many failed login attempts. Try again later.",
          code: "too_many_login_attempts",
        },
      ],
    };
    server.use(http.post(LOGIN, () => HttpResponse.json(lockedOut, { status: 400 })));
    const failure = await signIn("a@example.test", "right").catch((error: unknown) => error);
    expect(failure).toBeInstanceOf(AuthError);
    expect(failure).toMatchObject({ kind: "throttled", status: 400 });
    expect((failure as AuthError).message).toBe(
      "Too many tries. Wait a few minutes, then try again.",
    );
    server.use(http.post(LOGIN, () => HttpResponse.json({ status: 429 }, { status: 429 })));
    await expect(signIn("a@example.test", "right")).rejects.toMatchObject({ kind: "throttled" });
  });

  it("a 400 with another error code, or with no readable body, is still 'invalid'", async () => {
    setCookie("t");
    const wrong = {
      status: 400,
      errors: [{ message: "No match.", code: "email_password_mismatch" }],
    };
    server.use(http.post(LOGIN, () => HttpResponse.json(wrong, { status: 400 })));
    await expect(signIn("a@example.test", "wrong")).rejects.toMatchObject({ kind: "invalid" });
    server.use(http.post(LOGIN, () => new HttpResponse("not json", { status: 400 })));
    await expect(signIn("a@example.test", "wrong")).rejects.toMatchObject({ kind: "invalid" });
  });

  it("a server error is a 'server' error and an unreachable server is a 'network' error", async () => {
    setCookie("t");
    server.use(http.post(LOGIN, () => HttpResponse.json({}, { status: 500 })));
    await expect(signIn("a@example.test", "pw")).rejects.toMatchObject({ kind: "server" });
    server.use(http.post(LOGIN, () => HttpResponse.error()));
    await expect(signIn("a@example.test", "pw")).rejects.toMatchObject({ kind: "network" });
  });

  it("keeps nothing in the browser's storage", async () => {
    setCookie("t");
    server.use(http.post(LOGIN, () => HttpResponse.json({ status: 200 })));
    await signIn("a@example.test", "pw");
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });
});

describe("signOut and session", () => {
  it("signOut counts allauth's 401 as done", async () => {
    setCookie("t");
    server.use(
      http.delete("*/_allauth/browser/v1/auth/session", () =>
        HttpResponse.json({ status: 401 }, { status: 401 }),
      ),
    );
    await expect(signOut()).resolves.toBeUndefined();
  });

  it("session says whether anyone is signed in", async () => {
    await expect(session()).resolves.toEqual({ isAuthenticated: false });
    server.use(
      http.get("*/_allauth/browser/v1/auth/session", () => HttpResponse.json({ status: 200 })),
    );
    await expect(session()).resolves.toEqual({ isAuthenticated: true });
  });
});
