import { expect, test, vi } from "vitest";

import { Adapter, dayOf, mask, NotSent, now, today } from "#modules/core/api.ts";

test("the clock can be moved, and a day is a day in the product's time zone", () => {
  vi.setSystemTime("2027-01-31T10:00:00Z");
  expect(now().toISOString()).toBe("2027-01-31T10:00:00.000Z");
  expect(today()).toBe(dayOf(now()));
  expect(today()).toMatch(/^2027-01-31$/);
});

class Post extends Adapter {
  static override readonly fake = (): Post => new FakePost();
  override timeoutMs = 200;
  send(url: string): Promise<Response> {
    return this.fetch(url);
  }
}
class FakePost extends Post {}

test("a test gets an adapter's fake, and an adapter without one is refused", () => {
  expect(Post.build()).toBeInstanceOf(FakePost);
  class Bare extends Adapter {}
  expect(() => (Bare as unknown as typeof Post).build()).toThrow("has no fake");
});

test("an adapter says when its request never left", async () => {
  await expect(new Post().send("http://127.0.0.1:49151/")).rejects.toThrow(NotSent);
});

test.each([
  ["write to ann.lee@example.test", "write to [email]"],
  ["at /r/ann%40example.test/x", "at /r/[email]/x"],
  ["call +44 20 7946 0958 now", "call [phone] now"],
  ["order 12345 at 2027-01-31 10:00:00 from 192.168.100.200", "order 12345 at 2027-01-31 10:00:00 from 192.168.100.200"],
])("the log masks people's details: %s", (text, masked) => {
  expect(mask(text)).toBe(masked);
});
