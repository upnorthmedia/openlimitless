import assert from "node:assert/strict";
import { test } from "node:test";
import { withNewest } from "./page.ts";
import type { Recording } from "./server.ts";

function page(ids: string, next_before: string | null) {
  return { recordings: [...ids].map((id) => ({ id }) as Recording), next_before };
}

// The web app's brief: "shows a timeline of recordings by day". Nobody may find a gap in it.
test("a new first page keeps the older ones that follow it, and never hides a gap", () => {
  assert.deepEqual(withNewest(null, page("cba", "a")), page("cba", "a"));
  assert.deepEqual(withNewest(page("cba", "a"), page("dcb", "b")), page("dcba", "a"));
  assert.deepEqual(withNewest(page("cba", null), page("cb", "b")), page("cba", null));
  // Three new ones arrived while the computer slept, and there may be more between them and the old ones.
  assert.deepEqual(withNewest(page("cba", "a"), page("gfe", "e")), page("gfe", "e"));
});
