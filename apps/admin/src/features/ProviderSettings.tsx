import { useEffect, useState } from "react";
import { client } from "../model";
import { UsageBudget } from "./UsageBudget";
import { ErrorNotice, useResource, useTask } from "./shared";

type Provider = { id: string; name: string; base_url: string };
type Configuration = {
  provider: string;
  model: string;
  base_url: string;
  max_tokens: number;
  token_parameter: string;
  has_key: boolean;
  revision: number;
  inherited: boolean;
  can_manage: boolean;
  requires_own_key?: boolean;
};

export function ProviderSettings({
  assistant,
  onChanged,
}: {
  assistant: string;
  onChanged: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  return (
    <>
      <ProviderConnection assistant={assistant} onChanged={onChanged} />
      <details
        className="panel"
        onToggle={(event) => setExpanded(event.currentTarget.open)}
      >
        <summary>Optional backup AI model</summary>
        {expanded && (
          <ProviderConnection
            assistant={assistant}
            onChanged={onChanged}
            backup
          />
        )}
      </details>
    </>
  );
}

function ProviderConnection({
  assistant,
  onChanged,
  backup = false,
}: {
  assistant: string;
  onChanged: () => void;
  backup?: boolean;
}) {
  const root = `/v1/assistants/${assistant}/provider${backup ? "/backup" : ""}`;
  const [tick, setTick] = useState(0);
  const saved = useResource<Configuration>(root, tick);
  const catalog = useResource<{
    items: Provider[];
    custom_endpoints: string[];
  }>("/v1/providers");
  const [draft, setDraft] = useState<Configuration>();
  const [key, setKey] = useState("");
  const [consent, setConsent] = useState(false);
  const [result, setResult] = useState("");
  const job = useTask();
  useEffect(() => {
    setDraft(saved.data);
    setKey("");
    setConsent(
      Boolean(
        saved.data &&
          saved.data.revision > 0 &&
          saved.data.provider !== "ollama",
      ),
    );
  }, [saved.data]);
  if (!draft || !catalog.data)
    return saved.error || catalog.error ? (
      <ErrorNotice error={saved.error || catalog.error} />
    ) : (
      <p role="status">Loading AI connection…</p>
    );
  const disabled = job.busy || !draft.can_manage;
  const invalid =
    !draft.model.trim() ||
    (draft.provider === "custom" && !draft.base_url) ||
    (draft.provider !== "ollama" &&
      (!consent ||
        !Number.isInteger(draft.max_tokens) ||
        draft.max_tokens < 256 ||
        draft.max_tokens > 8192 ||
        (!key.trim() && (!draft.has_key || draft.inherited))));
  const unsaved =
    Boolean(key) || JSON.stringify(draft) !== JSON.stringify(saved.data);
  async function save() {
    if (!draft) return;
    setResult("");
    await job.task(async () => {
      await client.request(root, {
        method: "PUT",
        body: JSON.stringify({
          revision: draft.revision,
          provider: draft.provider,
          model: draft.model,
          base_url: draft.provider === "ollama" ? "" : draft.base_url,
          api_key: key || null,
          max_tokens: draft.max_tokens,
          token_parameter: draft.token_parameter,
          allow_external: consent,
        }),
      });
      setKey("");
      setTick((value) => value + 1);
      setResult(
        "Provider saved. Test the saved connection before using AI answers.",
      );
      onChanged();
    });
  }
  return (
    <section className={backup ? "" : "panel"}>
      <h2>{backup ? "Backup AI connection" : "Connect your AI service"}</h2>
      {backup ? (
        <p className="muted">
          Save a separate model to try once when the primary is unavailable,
          rate limited or too slow in Automatic mode. Both attempts use your
          daily AI allowance and may incur charges. Saving activates the backup
          immediately; disconnect it to turn failover off. With a backup, the
          first model gets up to 35 seconds within a 65-second total deadline.
          You can optionally enable lower-rate routing for simple questions in
          assistant configuration.
        </p>
      ) : (
        <>
          <p className="muted">
            Choose a service, enter the model name and API key from that
            account, then save and test the connection. Your API key stays
            private on the server.
          </p>
          <ol>
            <li>
              Choose the AI service you already use, or skip this step to answer
              from uploaded sources only.
            </li>
            <li>
              In that service's developer dashboard, create an API key and copy
              the exact model ID.
            </li>
            <li>
              Paste both below, allow the service to receive the relevant chat
              context, then save and test.
            </li>
          </ol>
        </>
      )}
      <ErrorNotice error={job.error || saved.error} />
      {!draft.can_manage && (
        <p>
          Only workspace owners and administrators can change provider
          credentials.
        </p>
      )}
      <div className="form-grid">
        <label>
          Provider
          <select
            aria-label={backup ? "Backup AI provider" : "AI provider"}
            disabled={disabled}
            value={draft.provider}
            onChange={(e) => {
              const provider = e.target.value;
              setDraft({
                ...draft,
                provider,
                has_key: false,
                model: "",
                base_url:
                  catalog.data!.items.find((item) => item.id === provider)
                    ?.base_url || "",
                token_parameter:
                  provider === "openai"
                    ? "max_completion_tokens"
                    : "max_tokens",
              });
              setKey("");
              setConsent(false);
              setResult("");
            }}
          >
            {draft.requires_own_key && draft.provider === "ollama" && (
              <option value="ollama">Choose your AI service</option>
            )}
            {catalog.data.items
              .filter((item) => !draft.requires_own_key || item.id !== "ollama")
              .map((item) => (
                <option value={item.id} key={item.id}>
                  {item.name}
                </option>
              ))}
          </select>
        </label>
        <label>
          Model ID
          <input
            aria-label={backup ? "Backup model ID" : "Provider model ID"}
            value={draft.model}
            disabled={disabled}
            placeholder="Exact model ID from your provider account"
            onChange={(e) => setDraft({ ...draft, model: e.target.value })}
          />
        </label>
        {draft.provider === "custom" && (
          <>
            <label>
              Approved endpoint
              <select
                aria-label={
                  backup ? "Backup provider endpoint" : "Provider endpoint"
                }
                value={draft.base_url}
                disabled={disabled}
                onChange={(e) =>
                  setDraft({ ...draft, base_url: e.target.value })
                }
              >
                <option value="">Choose an approved endpoint</option>
                {catalog.data.custom_endpoints.map((url) => (
                  <option key={url}>{url}</option>
                ))}
              </select>
            </label>
            <label>
              Output token parameter
              <select
                value={draft.token_parameter}
                disabled={disabled}
                onChange={(e) =>
                  setDraft({ ...draft, token_parameter: e.target.value })
                }
              >
                <option>max_tokens</option>
                <option>max_completion_tokens</option>
              </select>
            </label>
            {!catalog.data.custom_endpoints.length && (
              <p>
                The server operator must approve your endpoint with
                AI_CUSTOM_BASE_URLS first.
              </p>
            )}
          </>
        )}
        {draft.provider !== "ollama" && (
          <>
            <label>
              API key
              <input
                aria-label={
                  backup ? "Backup provider API key" : "Provider API key"
                }
                type="password"
                autoComplete="new-password"
                value={key}
                disabled={disabled}
                placeholder={
                  draft.has_key && !draft.inherited
                    ? "Stored securely; leave blank to keep the same provider key"
                    : "Enter this assistant's API key"
                }
                onChange={(e) => setKey(e.target.value)}
              />
            </label>
            <label>
              Maximum output tokens
              <input
                type="number"
                min={256}
                max={8192}
                value={draft.max_tokens}
                disabled={disabled}
                onChange={(e) =>
                  setDraft({ ...draft, max_tokens: Number(e.target.value) })
                }
              />
            </label>
          </>
        )}
      </div>
      {draft.provider !== "ollama" && (
        <label>
          <input
            type="checkbox"
            checked={consent}
            disabled={disabled}
            onChange={(e) => setConsent(e.target.checked)}
          />{" "}
          Allow this service to receive questions, relevant source excerpts and
          conversation context. Provider charges may apply.
        </label>
      )}
      <p className="fine">
        {backup
          ? draft.inherited
            ? "No backup connected. Automatic mode uses the primary model or source passages."
            : "Backup connected. This separate connection never inherits the deployment AI key."
          : draft.requires_own_key
            ? "This workspace uses your own AI account. Connect a service to generate AI answers; source-based answers work without one."
            : draft.inherited
              ? "Using the deployment default. Save a separate key to override it for this assistant."
              : "Assistant override active. These operational credentials are separate from published content versions."}
      </p>
      {!backup && !draft.requires_own_key && (
        <p className="fine">
          Already using a working hosting default? You don’t need to enter
          another key. Use “Test saved provider” to check it. A test sends a
          small request and provider charges may apply.
        </p>
      )}
      {draft.can_manage && invalid && (
        <p className="fine">
          To save a custom connection, enter a model, add a key for cloud
          services and allow the service to receive chat context.
        </p>
      )}
      <div className="button-row">
        <button disabled={disabled || invalid} onClick={save}>
          {backup ? "Save backup provider" : "Save AI provider"}
        </button>
        <button
          disabled={disabled || unsaved || (backup && draft.inherited)}
          onClick={() =>
            job.task(async () => {
              setResult("");
              await client.request(root + "/test", { method: "POST" });
              setResult(
                "Saved connection passed a small real completion request.",
              );
              onChanged();
            })
          }
        >
          {backup ? "Test saved backup" : "Test saved provider"}
        </button>
        <button
          disabled={disabled || draft.inherited}
          onClick={() =>
            job.task(async () => {
              await client.request(root + `?revision=${draft.revision}`, {
                method: "DELETE",
              });
              setTick((value) => value + 1);
              setKey("");
              setResult(
                backup
                  ? "Backup disconnected."
                  : "Deployment default restored.",
              );
              onChanged();
            })
          }
        >
          {backup
            ? "Disconnect backup"
            : draft.requires_own_key
              ? "Disconnect AI service"
              : "Use deployment default"}
        </button>
      </div>
      {unsaved && (
        <p className="fine">
          Save your changes before testing. The test always uses the saved
          connection.
        </p>
      )}
      {result && <p role="status">{result}</p>}
      {!backup && <UsageBudget key={assistant} assistant={assistant} />}
    </section>
  );
}
