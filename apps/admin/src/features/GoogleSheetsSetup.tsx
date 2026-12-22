import { useState } from "react";
import {
  initialSheetsDraft,
  sheetsEntry,
  sheetsProblems,
  type SheetsDraft,
} from "./sheetsDraft";
import { downloadJson } from "./shared";
import { PublicReadOptions } from "./PublicReadOptions";
import {
  initialPublicRead,
  publicReadEntry,
  publicReadProblems,
} from "./publicReadDraft";

export function GoogleSheetsSetup({
  project,
  usedIds,
}: {
  project: string;
  usedIds: readonly string[];
}) {
  const [draft, setDraft] = useState(initialSheetsDraft);
  const [submitted, setSubmitted] = useState(false);
  const [exported, setExported] = useState(false);
  const [publicRead, setPublicRead] = useState(initialPublicRead);
  const errors = [
    ...sheetsProblems(draft, project, usedIds),
    ...publicReadProblems(publicRead),
  ];
  function change(key: keyof SheetsDraft, value: string) {
    setDraft((old) => ({ ...old, [key]: value }));
    setExported(false);
  }
  return (
    <div className="integration-setup">
      <h3>Set up native Google Sheets</h3>
      <p>
        Read one approved cell directly from Google Sheets. No custom API bridge
        or public spreadsheet is required.
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          setSubmitted(true);
          if (errors.length) return;
          downloadJson("sheets-connection-" + draft.id + ".json", {
            ...sheetsEntry(draft, project, usedIds),
            ...publicReadEntry(publicRead),
          });
          setExported(true);
        }}
      >
        <div className="integration-fields">
          <label>
            Connection name
            <input
              value={draft.name}
              maxLength={100}
              onChange={(e) => change("name", e.target.value)}
            />
          </label>
          <label>
            Connection ID
            <input
              value={draft.id}
              maxLength={40}
              onChange={(e) => change("id", e.target.value)}
            />
          </label>
          <label className="integration-url">
            Spreadsheet link or ID
            <input
              value={draft.spreadsheet}
              maxLength={1000}
              placeholder="https://docs.google.com/spreadsheets/d/…"
              onChange={(e) => change("spreadsheet", e.target.value)}
            />
          </label>
          <label>
            Sheet tab name
            <input
              value={draft.sheet_name}
              maxLength={100}
              onChange={(e) => change("sheet_name", e.target.value)}
            />
          </label>
          <label>
            Single cell
            <input
              value={draft.cell}
              maxLength={10}
              onChange={(e) => change("cell", e.target.value)}
            />
          </label>
          <label>
            Service account slot
            <select
              value={draft.credential_env}
              onChange={(e) => change("credential_env", e.target.value)}
            >
              {[1, 2, 3, 4, 5].map((slot) => (
                <option key={slot} value={"SHEETS_SERVICE_ACCOUNT_" + slot}>
                  Service account {slot}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="fine">
          Use a dedicated spreadsheet with non-sensitive values. A cell can
          return text, a safe whole number or yes/no. Blank cells and decimal
          values are not supported.
        </p>
        <PublicReadOptions
          value={publicRead}
          onChange={(value) => {
            setPublicRead(value);
            setExported(false);
          }}
        />
        {submitted && !!errors.length && (
          <ul className="error" role="alert">
            {errors.map((error) => (
              <li key={error}>{error}</li>
            ))}
          </ul>
        )}
        <button className="primary" type="submit">
          Download Sheets configuration
        </button>
        {exported && (
          <p role="status">
            Configuration downloaded. Authorization is still required.
          </p>
        )}
      </form>
      <h4>Authorize on your customer runtime</h4>
      <ol>
        <li>
          Have your administrator enable the Google Sheets API in a
          customer-owned Google Cloud project and create a dedicated service
          account.
        </li>
        <li>
          Share only the intended spreadsheet with that service account as a
          Viewer. Do not grant domain-wide delegation or edit access.
        </li>
        <li>
          Configure the service account JSON securely in{" "}
          <code>{draft.credential_env}</code> on the API runtime. Never upload
          the key into Studio.
        </li>
        <li>
          Append the downloaded JSON object to the existing{" "}
          <code>REST_CONNECTIONS</code> array, preserving other entries, then
          recreate the API container or restart the native API process.
        </li>
        <li>
          Refresh approved connections below and explicitly test the connection.
          Then add a Read external API step in Workflows.
        </li>
      </ol>
      <p className="fine">
        Google credentials and cell reads stay on the customer runtime. The form
        prepares the configuration locally; it does not sign in or grant access.
      </p>
    </div>
  );
}
