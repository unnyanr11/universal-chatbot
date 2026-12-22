import assert from "node:assert/strict";
import { test } from "node:test";
import {
  businessEntry,
  businessProblems,
  initialBusinessDraft,
} from "../src/features/businessDraft.ts";

test("calendar setup generates a scoped fixed-window entry without secrets", () => {
  const draft = {
    ...initialBusinessDraft("google_calendar"),
    calendar_id: "business@group.calendar.google.com",
    minutes: "60",
  };
  assert.deepEqual(businessProblems(draft, "project", []), []);
  assert.deepEqual(businessEntry(draft, "project", []), {
    id: "google-calendar",
    project_id: "project",
    name: "Google Calendar availability",
    kind: "google_calendar",
    calendar_id: "business@group.calendar.google.com",
    minutes: 60,
    credential_env: "CALENDAR_SERVICE_ACCOUNT_1",
  });
  for (const minutes of ["0", "1441", "30.5", "1e2"])
    assert.ok(businessProblems({ ...draft, minutes }, "project", []).length);
  assert.throws(() =>
    businessEntry({ ...draft, calendar_id: "primary" }, "project", []),
  );
  assert.throws(() =>
    businessEntry(
      { ...draft, credential_env: "SHEETS_SERVICE_ACCOUNT_1" },
      "project",
      [],
    ),
  );
});

test("store setup normalizes a base URL and accepts only a fixed safe product ID", () => {
  const draft = {
    ...initialBusinessDraft("woocommerce"),
    store_url: "https://shop.example.com/store/",
    product_id: "42",
  };
  assert.deepEqual(businessEntry(draft, "project", []), {
    id: "woocommerce-stock",
    project_id: "project",
    name: "WooCommerce inventory",
    kind: "woocommerce",
    store_url: "https://shop.example.com/store",
    product_id: 42,
  });
  for (const store_url of [
    "http://shop.example.com",
    "https://shop.example.com?key=x",
    "https://u:p@shop.example.com",
    "https://shop.example.com/a/../b",
    "https://127.0.0.1/",
    "https:///shop.example.com",
    "https://shop.example.com:8443",
    "https://shop.example.com/%2e%2e",
  ]) {
    assert.ok(
      businessProblems({ ...draft, store_url }, "project", []).length,
      store_url,
    );
  }
  for (const product_id of ["0", "-1", "1.5", "9007199254740992", "1e2"])
    assert.ok(businessProblems({ ...draft, product_id }, "project", []).length);
  assert.throws(() => businessEntry(draft, "project", [draft.id]));
});
