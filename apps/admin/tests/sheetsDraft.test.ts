import assert from "node:assert/strict";
import { test } from "node:test";
import {
  initialSheetsDraft,
  sheetsEntry,
  sheetsProblems,
  spreadsheetId,
} from "../src/features/sheetsDraft.ts";

test("Google Sheets URL or ID becomes a project-scoped configuration without credentials", () => {
  const id = "synthetic_sheet_id";
  const draft = {
    ...initialSheetsDraft,
    spreadsheet: `https://docs.google.com/spreadsheets/d/${id}/edit#gid=0`,
    cell: " b2 ",
  };
  assert.equal(spreadsheetId(id), id);
  assert.deepEqual(sheetsProblems(draft, "project-1", []), []);
  assert.deepEqual(sheetsEntry(draft, "project-1", []), {
    kind: "google_sheets",
    id: "google-sheets",
    project_id: "project-1",
    name: "Google Sheets",
    spreadsheet_id: id,
    sheet_name: "Sheet1",
    cell: "B2",
    credential_env: "SHEETS_SERVICE_ACCOUNT_1",
  });
});
test("reject wrong origins, ranges, credential values and duplicate IDs", () => {
  const valid = { ...initialSheetsDraft, spreadsheet: "synthetic_sheet_id" };
  for (const input of [
    "https://docs.google.com.evil.test/spreadsheets/d/synthetic_sheet_id/edit",
    "http://docs.google.com/spreadsheets/d/synthetic_sheet_id/edit",
    "https://u:p@docs.google.com/spreadsheets/d/synthetic_sheet_id/edit",
    "https://docs.google.com/document/d/synthetic_sheet_id/edit",
  ])
    assert.equal(spreadsheetId(input), "");
  for (const cell of ["A1:B50", "A0", "Sheet1!A1", "A1:A1"])
    assert.ok(sheetsProblems({ ...valid, cell }, "project", []).length);
  assert.ok(sheetsProblems(valid, "project", [valid.id]).length);
  assert.throws(() =>
    sheetsEntry(
      { ...valid, credential_env: '{"private_key":"secret"}' },
      "project",
      [],
    ),
  );
});
