import assert from "node:assert/strict";
import { test } from "node:test";
import {
  initialPublicRead,
  publicReadEntry,
  publicReadProblems,
} from "../src/features/publicReadDraft.ts";

test("public reads are disabled and omitted by default", () => {
  assert.deepEqual(publicReadEntry(initialPublicRead), {});
  assert.deepEqual(publicReadProblems(initialPublicRead), []);
});
test("opt-in exports only bounded budget and cache configuration", () => {
  const value = { enabled: true, dailyLimit: "20", cacheSeconds: "60" };
  assert.deepEqual(publicReadEntry(value), {
    public_read: { daily_limit: 20, cache_seconds: 60 },
  });
  for (const dailyLimit of ["0", "501", "2.5", "1e2"])
    assert.throws(() => publicReadEntry({ ...value, dailyLimit }));
  for (const cacheSeconds of ["0", "14", "301", ""])
    assert.throws(() => publicReadEntry({ ...value, cacheSeconds }));
});
