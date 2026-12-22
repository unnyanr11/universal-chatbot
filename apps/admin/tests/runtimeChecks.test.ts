import assert from "node:assert/strict";
import { test } from "node:test";
import { setupChecks, type Snapshot } from "../src/features/runtimeChecks.ts";

const base: Snapshot = {
  checked_at: 0,
  guard_enabled: false,
  resources: {
    available_memory_mib: null,
    memory_limit_mib: null,
    cpu_pressure_percent: null,
    busy: false,
    reasons: [],
  },
  indexing: {
    total: 0,
    ready: 0,
    failed: 0,
    processing: 0,
    queued: 0,
    awaiting_retry: 0,
    unknown: 0,
    ready_with_warning: 0,
  },
  optimizations: {
    query_embedding_cache: false,
    shared_embeddings: false,
    sql_semantic_ranking: false,
    hnsw_requested: false,
    embedding_model_configured: false,
  },
};
test("missing readings, untested connections and empty knowledge are not considered ready", () => {
  assert.deepEqual(
    setupChecks(base).map((x) => x.state),
    ["unknown", "action", "unknown", "unknown", "unknown"],
  );
});
test("intentional source-only, zero budget, private publishing and partial failures remain distinct", () => {
  const checks = setupChecks(base, {
    provider: { status: "unconfigured" },
    budget: { daily_limit: 0, remaining_today: 0, reset_at: 0 },
    integration: null,
  });
  assert.equal(checks[2].state, "review");
  assert.match(checks[2].detail, /optional/);
  assert.equal(checks[3].state, "review");
  assert.match(checks[3].detail, /paused/);
  assert.equal(checks[4].state, "unknown");
});
test("pressure, source warnings and configured cloud cannot create a false ready status", () => {
  const checks = setupChecks(
    {
      ...base,
      resources: { ...base.resources, busy: true },
      indexing: { ...base.indexing, ready: 1, total: 1, ready_with_warning: 1 },
    },
    {
      provider: { status: "configured" },
      budget: { daily_limit: 4, remaining_today: 0, reset_at: 0 },
      integration: { published: true, enabled: true, daily_limit: 100 },
    },
  );
  assert.deepEqual(
    checks.map((x) => x.state),
    ["action", "action", "review", "review", "review"],
  );
  assert.equal(checks[4].destination, "Integrate");
});
