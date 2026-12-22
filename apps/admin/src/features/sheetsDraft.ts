export type SheetsDraft = {
  id: string;
  name: string;
  spreadsheet: string;
  sheet_name: string;
  cell: string;
  credential_env: string;
};

export const initialSheetsDraft: SheetsDraft = {
  id: "google-sheets",
  name: "Google Sheets",
  spreadsheet: "",
  sheet_name: "Sheet1",
  cell: "A1",
  credential_env: "SHEETS_SERVICE_ACCOUNT_1",
};

export function spreadsheetId(input: string): string {
  const value = input.trim();
  if (/^[A-Za-z0-9_-]{10,128}$/.test(value)) return value;
  try {
    const url = new URL(value);
    if (
      url.origin !== "https://docs.google.com" ||
      url.username ||
      url.password
    )
      return "";
    return (
      /^\/spreadsheets\/d\/([A-Za-z0-9_-]{10,128})(?:\/edit|\/view|\/preview)?\/?$/.exec(
        url.pathname,
      )?.[1] ?? ""
    );
  } catch {
    return "";
  }
}

export function sheetsProblems(
  draft: SheetsDraft,
  project: string,
  usedIds: readonly string[],
): string[] {
  const errors: string[] = [];
  if (!/^[a-z][a-z0-9_-]{0,39}$/.test(draft.id) || usedIds.includes(draft.id))
    errors.push(
      "Choose a unique connection ID (lowercase letters, digits, dash or underscore; start with a letter).",
    );
  if (!draft.name.trim() || [...draft.name.trim()].length > 100)
    errors.push("Enter a connection name up to 100 characters.");
  if (!project || [...project].length > 128) errors.push("Choose a project.");
  if (!spreadsheetId(draft.spreadsheet))
    errors.push("Enter a Google Sheets link or its spreadsheet ID.");
  if (
    !draft.sheet_name.trim() ||
    [...draft.sheet_name.trim()].length > 100 ||
    /[\u0000-\u001f\u007f]/.test(draft.sheet_name)
  )
    errors.push("Enter the exact sheet tab name.");
  if (!/^[A-Z]{1,3}[1-9][0-9]{0,6}$/.test(draft.cell.trim().toUpperCase()))
    errors.push("Enter one cell, such as B2. Ranges are not supported.");
  if (!/^SHEETS_SERVICE_ACCOUNT_[1-5]$/.test(draft.credential_env))
    errors.push("Choose a service account slot.");
  return errors;
}

export function sheetsEntry(
  draft: SheetsDraft,
  project: string,
  usedIds: readonly string[],
) {
  if (sheetsProblems(draft, project, usedIds).length)
    throw new Error("Fix the connection details first.");
  return {
    kind: "google_sheets",
    id: draft.id,
    project_id: project,
    name: draft.name.trim(),
    spreadsheet_id: spreadsheetId(draft.spreadsheet),
    sheet_name: draft.sheet_name.trim(),
    cell: draft.cell.trim().toUpperCase(),
    credential_env: draft.credential_env,
  };
}
