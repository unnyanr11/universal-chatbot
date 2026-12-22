import { useState } from "react";
import {
  checkSample,
  connectionEntry,
  draftFor,
  recipes,
  validateDraft,
  type ConnectionDraft,
  type Recipe,
} from "./integrationRecipes";
import { downloadJson } from "./shared";
import { GoogleSheetsSetup } from "./GoogleSheetsSetup";
import { NativeBusinessSetup } from "./NativeBusinessSetup";
import type { BusinessKind } from "./businessDraft";

export function IntegrationMarketplace({
  project,
  usedIds,
}: {
  project: string;
  usedIds: readonly string[];
}) {
  const [recipe, setRecipe] = useState<Recipe>();
  const [native, setNative] = useState<"google_sheets" | BusinessKind>();
  const [draft, setDraft] = useState<ConnectionDraft>();
  const [sample, setSample] = useState("");
  const [showErrors, setShowErrors] = useState(false);
  const [exported, setExported] = useState(false);
  const [sampleChecked, setSampleChecked] = useState(false);
  function select(next: Recipe) {
    setNative(undefined);
    setRecipe(next);
    setDraft(draftFor(next));
    setSample(JSON.stringify({ [next.field]: next.example }, null, 2));
    setShowErrors(false);
    setExported(false);
    setSampleChecked(false);
  }
  function change(key: keyof ConnectionDraft, value: string) {
    setDraft((current) => current && { ...current, [key]: value });
    setExported(false);
    setSampleChecked(false);
  }
  const errors = draft ? validateDraft(draft, project, usedIds) : [];
  const checked =
    draft && sampleChecked
      ? checkSample(sample, draft.field.trim())
      : undefined;
  return (
    <section className="panel" aria-label="Integration marketplace">
      <h2>Integration marketplace</h2>
      <p>
        Connect a native data source or choose a starter for your own read-only
        API. Your runtime administrator approves connections.
      </p>
      <div className="integration-recipes">
        {(
          [
            [
              "google_sheets",
              "Google Sheets (native)",
              "Direct read-only cell access with a customer service account.",
            ],
            [
              "google_calendar",
              "Google Calendar (native)",
              "Check one approved calendar's free/busy availability.",
            ],
            [
              "woocommerce",
              "WooCommerce (native)",
              "Read one public product's stock status.",
            ],
          ] as const
        ).map(([kind, title, description]) => (
          <button
            type="button"
            key={kind}
            aria-pressed={native === kind}
            onClick={() => {
              setNative(kind);
              setRecipe(undefined);
              setDraft(undefined);
            }}
          >
            <strong>{title}</strong>
            <small>{description}</small>
          </button>
        ))}
        {recipes.map((item) => (
          <button
            type="button"
            key={item.id}
            aria-pressed={recipe?.id === item.id}
            onClick={() => select(item)}
          >
            <strong>{item.title}</strong>
            <small>{item.description}</small>
          </button>
        ))}
      </div>
      {native === "google_sheets" && (
        <GoogleSheetsSetup project={project} usedIds={usedIds} />
      )}
      {(native === "google_calendar" || native === "woocommerce") && (
        <NativeBusinessSetup
          key={native}
          kind={native}
          project={project}
          usedIds={usedIds}
        />
      )}
      {recipe && draft && (
        <div className="integration-setup">
          <h3>Set up {recipe.title}</h3>
          <p>
            {recipe.endpoint} An administrator must arrange access to the source
            system and approve the endpoint.
          </p>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              setShowErrors(true);
              if (errors.length) return;
              downloadJson(
                "rest-connection-" + draft.id + ".json",
                connectionEntry(draft, project, usedIds),
              );
              setExported(true);
            }}
          >
            <div className="integration-fields">
              <label>
                Connection name
                <input
                  value={draft.name}
                  maxLength={100}
                  onChange={(event) => change("name", event.target.value)}
                />
              </label>
              <label>
                Connection ID
                <input
                  value={draft.id}
                  maxLength={40}
                  onChange={(event) => change("id", event.target.value)}
                />
              </label>
              <label className="integration-url">
                Approved HTTPS endpoint
                <input
                  type="url"
                  placeholder="https://your-service.example/status"
                  value={draft.url}
                  maxLength={1000}
                  onChange={(event) => change("url", event.target.value)}
                />
              </label>
              <label>
                JSON response field
                <input
                  value={draft.field}
                  maxLength={80}
                  onChange={(event) => change("field", event.target.value)}
                />
              </label>
              <label>
                Credential slot
                <select
                  value={draft.token_env}
                  onChange={(event) => change("token_env", event.target.value)}
                >
                  <option value="">No credential</option>
                  {[1, 2, 3, 4, 5].map((slot) => (
                    <option key={slot} value={"REST_TOKEN_" + slot}>
                      REST_TOKEN_{slot}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <p className="fine">
              Never enter an API key here. The administrator sets the selected
              credential on the customer runtime.
            </p>
            <label>
              Synthetic example response
              <textarea
                rows={4}
                value={sample}
                maxLength={65536}
                onChange={(event) => {
                  setSample(event.target.value);
                  setSampleChecked(false);
                }}
              />
            </label>
            <button type="button" onClick={() => setSampleChecked(true)}>
              Check sample locally
            </button>
            {checked && (
              <p role="status" className={checked.ok ? "fine" : "error"}>
                {checked.ok
                  ? "Valid sample value: " + JSON.stringify(checked.value)
                  : checked.reason}
              </p>
            )}
            <p className="fine">
              Use fictional, non-sensitive values only. This check does not
              contact the endpoint or verify credentials.
            </p>
            {showErrors && !!errors.length && (
              <ul className="error" role="alert">
                {errors.map((error) => (
                  <li key={error}>{error}</li>
                ))}
              </ul>
            )}
            <button className="primary" type="submit">
              Download connection configuration
            </button>
            {exported && (
              <p role="status">
                Configuration downloaded. It has not been installed.
              </p>
            )}
          </form>
          <h4>Finish on your runtime</h4>
          <ol>
            <li>
              Ask your runtime administrator to append the downloaded JSON
              object to the existing <code>REST_CONNECTIONS</code> array.
              Preserve other connections.
            </li>
            <li>
              If you selected a credential slot, configure a dedicated read-only
              bearer token there. Check that the slot is not used by an
              unrelated connection.
            </li>
            <li>
              Recreate the API container (Compose) or restart the native API
              process with the updated environment.
            </li>
            <li>
              Refresh approved connections below, select your new connection and
              explicitly test it.
            </li>
            <li>
              In Workflows, add a Read external API step and choose the
              connection.
            </li>
          </ol>
          <p className="fine">
            Project: <code>{project}</code>. Configuration stays in this browser
            until you download it; it is not sent to the platform.
          </p>
        </div>
      )}
    </section>
  );
}
