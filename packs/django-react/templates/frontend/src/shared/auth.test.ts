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
