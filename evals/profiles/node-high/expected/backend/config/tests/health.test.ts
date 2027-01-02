import { expect, test } from "vitest";

import { databaseAnswers, statement } from "#modules/core/db.ts";
import { client, commits } from "#tests/setup.ts";

// First here: once the release step is seen to have run, nobody asks again.
test("a version whose release step has not run is not up", async () => {
  commits();
  await databaseAnswers();
  await statement("delete from app_migrations");
  const answer = { status: 503, body: { status: "the release step has not run" } };
  expect(await client().get("/api/health")).toMatchObject(answer);
});

test("the health page says ok", async () => {
  expect(await client().get("/api/health")).toMatchObject({ status: 200, body: { status: "ok" } });
});

test("the jobs' health page says when no worker runs", async () => {
  expect(await client().get("/api/health/jobs")).toMatchObject({ status: 503, body: { status: "no worker" } });
});

test("the API describes itself", async () => {
  const { body } = await client().get("/api/openapi.json");
  expect(body.paths["/api/accounts/me"].get.operationId).toBe("getMe");
  expect(body.components.schemas.Me.required).toEqual(["id", "role", "screens"]);
});

test("an address that isn't there says so", async () => {
  expect(await client().get("/nowhere")).toMatchObject({ status: 404, body: { detail: "There is nothing here." } });
});

test("a text that Postgres can't keep is the caller's mistake, not a failure of ours", async () => {
  const body = { email: "a\u0000b@example.test", password: "whatever it is" };
  expect(await client().post("/_auth/auth/login", body)).toMatchObject({ status: 422 });
});
