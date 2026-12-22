import assert from "node:assert/strict";
import { test } from "node:test";
import {
  analyzeGraph,
  graphProblems,
  templates,
  type Definition,
} from "../src/features/workflowDraft.ts";
import { previewWorkflow } from "../src/features/workflowPreview.ts";

test("all starter templates are valid forward graphs", () => {
  for (const [key, template] of Object.entries(templates))
    assert.deepEqual(graphProblems(template), [], key);
});
test("consent preview follows yes/no, never asks the declined path for information", () => {
  assert.equal(
    previewWorkflow(templates.consent, new Map([["permission", true]])).state,
    "waiting",
  );
  const declined = previewWorkflow(
    templates.consent,
    new Map([["permission", false]]),
  );
  assert.equal(declined.state, "complete");
  assert.deepEqual(
    declined.trace.map((t) => t.step),
    [1, 2, 5, 6],
  );
  const accepted = previewWorkflow(
    templates.consent,
    new Map<string, string | boolean>([
      ["permission", true],
      ["request", "Example request"],
    ]),
  );
  assert.equal(accepted.state, "complete");
  assert.deepEqual(
    accepted.trace.map((t) => t.step),
    [1, 2, 3, 4, 6],
  );
  assert.equal(
    previewWorkflow(templates.consent, new Map([["permission", "yes"]])).state,
    "waiting",
  );
});
test("browser preview never executes booking tools and rejects invalid graph", () => {
  assert.equal(previewWorkflow(templates.booking, new Map()).state, "invalid");
  const bad = structuredClone(templates.routing);
  bad.nodes[1].target = 0;
  assert.equal(previewWorkflow(bad, new Map()).state, "invalid");
  assert.ok(
    graphProblems({ name: "Bad", nodes: [{ type: "collect" }] }).some((x) =>
      x.includes("final"),
    ),
  );
});
test("all-path variables exclude fields set in only one branch", () => {
  const draft: Definition = {
    name: "Merge",
    nodes: [
      { type: "collect", key: "flag", value_type: "boolean" },
      { type: "branch", key: "flag", equals: true, target: 2, else_target: 3 },
      {
        type: "set_variable",
        key: "onlyYes",
        arguments: { value: "yes" },
        next_target: 4,
      },
      { type: "set_variable", key: "onlyNo", arguments: { value: "no" } },
      { type: "message", key: "reply", arguments: { value: "$onlyYes" } },
      { type: "end" },
    ],
  };
  const { issues, variables } = analyzeGraph(draft);
  assert.deepEqual(variables[4], ["flag"]);
  assert.ok(issues.some((x) => x.includes("every incoming path")));
});
test("exact typed equality and failed validation", () => {
  const draft: Definition = {
    name: "Validate",
    nodes: [
      { type: "collect", key: "count", value_type: "integer" },
      { type: "validate", key: "count", equals: 1 },
      { type: "end" },
    ],
  };
  assert.equal(
    previewWorkflow(draft, new Map([["count", 1]])).state,
    "complete",
  );
  assert.equal(
    previewWorkflow(draft, new Map([["count", 2]])).state,
    "condition_failed",
  );
  assert.equal(
    previewWorkflow(draft, new Map([["count", true]])).state,
    "waiting",
  );
});
