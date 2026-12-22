import assert from "node:assert/strict";
import { test } from "node:test";
import {
  checkSample,
  connectionEntry,
  draftFor,
  recipes,
  validateDraft,
} from "../src/features/integrationRecipes.ts";

test("each recipe exports the runtime schema after endpoint approval details are supplied", () => {
  for (const recipe of recipes) {
    const draft = {
      ...draftFor(recipe),
      url: "https://api.example.com/status",
      token_env: "REST_TOKEN_1",
    };
    assert.deepEqual(validateDraft(draft, "project-1", []), []);
    assert.deepEqual(connectionEntry(draft, "project-1", []), {
      ...draft,
      project_id: "project-1",
    });
    assert.deepEqual(
      checkSample(
        JSON.stringify({ [recipe.field]: recipe.example }),
        recipe.field,
      ),
      { ok: true, value: recipe.example },
    );
  }
});

test("invalid or duplicate configuration is not exportable", () => {
  const valid = {
    ...draftFor(recipes[0]),
    url: "https://api.example.com/status",
  };
  for (const url of [
    "http://api.example.com",
    "https://user:secret@api.example.com/status",
    "https://api.example.com/status?key=secret",
    "https://api.example.com/status#fragment",
    "https://api.example.com:8080/status",
    "https://localhost/status",
    "https://127.0.0.1/status",
    "https:///api.example.com/status",
    "https://api.example.com/a b",
    "https://api.example.com/a\\b",
  ]) {
    assert.ok(validateDraft({ ...valid, url }, "project", []).length, url);
  }
  assert.ok(validateDraft(valid, "project", [valid.id]).length);
  assert.throws(() =>
    connectionEntry({ ...valid, token_env: "an-actual-secret" }, "project", []),
  );
  assert.throws(() => connectionEntry(valid, "", []));
});

test("samples require own safe scalar and bounded response size", () => {
  for (const sample of [
    "null",
    "[]",
    "{}",
    '{"status":null}',
    '{"status":{}}',
    '{"status":1.5}',
    '{"status":9007199254740992}',
    '{"status":' + JSON.stringify("x".repeat(1001)) + "}",
    '{"status":true,"unused":' + JSON.stringify("x".repeat(65536)) + "}",
  ]) {
    assert.equal(checkSample(sample, "status").ok, false, sample.slice(0, 100));
  }
  assert.deepEqual(checkSample('{"status":false}', "status"), {
    ok: true,
    value: false,
  });
  assert.deepEqual(checkSample('{"status":0}', "status"), {
    ok: true,
    value: 0,
  });
  assert.equal(checkSample("{}", "toString").ok, false);
  assert.deepEqual(checkSample('{"__proto__":true}', "__proto__"), {
    ok: true,
    value: true,
  });
});
