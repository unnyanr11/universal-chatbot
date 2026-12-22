import { useState } from "react";
import {
  businessEntry,
  businessProblems,
  initialBusinessDraft,
  type BusinessDraft,
  type BusinessKind,
} from "./businessDraft";
import { downloadJson } from "./shared";
import { PublicReadOptions } from "./PublicReadOptions";
import {
  initialPublicRead,
  publicReadEntry,
  publicReadProblems,
} from "./publicReadDraft";

export function NativeBusinessSetup({
  kind,
  project,
  usedIds,
}: {
  kind: BusinessKind;
  project: string;
  usedIds: readonly string[];
}) {
  const [draft, setDraft] = useState(() => initialBusinessDraft(kind));
  const [submitted, setSubmitted] = useState(false);
  const [exported, setExported] = useState(false);
  const [publicRead, setPublicRead] = useState(initialPublicRead);
  const errors = [
    ...businessProblems(draft, project, usedIds),
    ...publicReadProblems(publicRead),
  ];
  const calendar = kind === "google_calendar";
  function change(key: keyof BusinessDraft, value: string) {
    setDraft((old) => ({ ...old, [key]: value }));
    setExported(false);
  }
  return (
    <div className="integration-setup">
      <h3>
        {calendar
          ? "Set up native Google Calendar"
          : "Set up native WooCommerce"}
      </h3>
      <p>
        {calendar
          ? "Check whether an approved calendar is completely free from now for the selected window. No event details or bookings are returned."
          : "Read the public stock flag for one published product. No store credentials, shopping cart, checkout or order access is needed."}
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          setSubmitted(true);
          if (errors.length) return;
          downloadJson(draft.id + "-connection.json", {
            ...businessEntry(draft, project, usedIds),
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
          {calendar ? (
            <>
              <label className="integration-url">
                Calendar ID
                <input
                  value={draft.calendar_id}
                  maxLength={254}
                  placeholder="calendar-id@group.calendar.google.com"
                  onChange={(e) => change("calendar_id", e.target.value)}
                />
              </label>
              <label>
                Availability window (minutes)
                <input
                  type="number"
                  min={5}
                  max={1440}
                  step={1}
                  value={draft.minutes}
                  onChange={(e) => change("minutes", e.target.value)}
                />
              </label>
              <label>
                Calendar service account slot
                <select
                  value={draft.credential_env}
                  onChange={(e) => change("credential_env", e.target.value)}
                >
                  {[1, 2, 3, 4, 5].map((slot) => (
                    <option
                      key={slot}
                      value={"CALENDAR_SERVICE_ACCOUNT_" + slot}
                    >
                      Service account {slot}
                    </option>
                  ))}
                </select>
              </label>
            </>
          ) : (
            <>
              <label className="integration-url">
                Public store URL
                <input
                  value={draft.store_url}
                  maxLength={500}
                  placeholder="https://shop.example.com"
                  onChange={(e) => change("store_url", e.target.value)}
                />
              </label>
              <label>
                Published product ID
                <input
                  inputMode="numeric"
                  value={draft.product_id}
                  maxLength={16}
                  onChange={(e) => change("product_id", e.target.value)}
                />
              </label>
            </>
          )}
        </div>
        <p className="fine">
          {calendar
            ? "True means no busy interval was reported for this window, not that a business is open or a booking is guaranteed. Use a dedicated shared business calendar."
            : "True reflects the store's public is_in_stock flag, not an exact quantity, delivery promise or purchase guarantee."}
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
          {calendar
            ? "Download Calendar configuration"
            : "Download WooCommerce configuration"}
        </button>
        {exported && (
          <p role="status">
            Configuration downloaded. It has not been installed.
          </p>
        )}
      </form>
      <h4>Finish on your runtime</h4>
      <ol>
        {calendar ? (
          <>
            <li>
              Ask your administrator to enable Google Calendar API in the
              customer's Google Cloud project and create a dedicated service
              account.
            </li>
            <li>
              Share only the approved business calendar with that account using
              the free/busy viewing permission. Do not grant event access or
              domain-wide delegation.
            </li>
            <li>
              Configure the service account JSON securely in{" "}
              <code>{draft.credential_env}</code> on the customer API runtime.
              Never upload the key into Studio.
            </li>
          </>
        ) : (
          <li>
            Ask the store operator to confirm the WooCommerce Store API is
            enabled and the selected product is published and publicly visible.
            No API key is required.
          </li>
        )}
        <li>
          Append the downloaded object to the existing{" "}
          <code>REST_CONNECTIONS</code> array, preserving other entries, and
          recreate or restart the customer API process.
        </li>
        <li>
          Refresh approved connections, explicitly test the connection, then use
          a Read external API step in Workflows.
        </li>
      </ol>
      <p className="fine">
        Configuration is generated locally in your browser. Provider requests
        only run on the customer runtime after approval.
      </p>
    </div>
  );
}
