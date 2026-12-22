import { useEffect, useState } from "react";
import { client } from "../model";
import { LanguageSettings } from "./Languages";
import { WorkflowTriggers, type WorkflowTrigger } from "./WorkflowTriggers";
import { ErrorNotice, useResource, useTask, downloadJson } from "./shared";
export type Config = {
  name: string;
  welcome_message: string;
  description: string;
  color: string;
  font_family?: string;
  tone: string;
  reuse_answers?: boolean;
  routing_policy?: "primary_first" | "economy";
  timezone: string;
  languages: string[];
  suggested_questions: string[];
  allowed_domains: string[];
  workflow_triggers?: WorkflowTrigger[];
};
export type SettingsRecord = {
  revision: number;
  published_version: number;
  configuration: Config;
};
type Version = {
  number: number;
  published_at: number;
  manifest: { configuration: Config };
};
export function Settings({
  assistant,
  project,
  onChanged,
}: {
  assistant: string;
  project: string;
  onChanged?: () => void;
}) {
  const root = `/v1/assistants/${assistant}`;
  const [tick, setTick] = useState(0),
    [draft, setDraft] = useState<Config>();
  const [notice, setNotice] = useState("");
  const { data, error } = useResource<SettingsRecord>(
    root + "/configuration",
    tick,
  );
  const versions = useResource<{ items: Version[] }>(root + "/versions", tick);
  const job = useTask();
  useEffect(() => {
    setDraft(data?.configuration);
    if (data) onChanged?.();
  }, [data]);
  async function save() {
    if (!draft || !data) return;
    await job.task(async () => {
      await client.request(root + "/configuration", {
        method: "PUT",
        body: JSON.stringify({ revision: data.revision, configuration: draft }),
      });
      setNotice(
        "Draft saved. Test your assistant, then publish when you’re happy with it.",
      );
      setTick((v) => v + 1);
    });
  }
  if (!draft || !data)
    return error ? (
      <ErrorNotice error={error} />
    ) : (
      <p role="status">Loading assistant settings…</p>
    );
  const dirty = JSON.stringify(draft) !== JSON.stringify(data.configuration);
  const phrases = (draft.workflow_triggers ?? [])
    .flatMap((t) => [t.phrase, ...(t.aliases ?? []).filter((a) => a.trim())])
    .map((phrase) =>
      phrase.trim().normalize("NFKC").toLowerCase().replace(/\s+/g, " "),
    );
  const triggerProblem = phrases.some((p) => !p || p === "/cancel")
    ? "Enter a starting phrase for each workflow (other than /cancel)."
    : phrases.some((p) => p.length > 120)
      ? "Use at most 120 characters per phrase."
      : new Set(phrases).size !== phrases.length
        ? "Starting phrases must be unique."
        : "";
  return (
    <section className="panel">
      <h2>Assistant configuration</h2>
      <p className="muted">
        Make your assistant feel like your business. Save changes as a draft;
        publish only when you want visitors to see them.
      </p>
      <ErrorNotice error={job.error || error} />
      <div className="form-grid">
        <label>
          Name
          <input
            value={draft.name}
            onChange={(e) => setDraft({ ...draft, name: e.target.value })}
          />
        </label>
        <label>
          Timezone
          <input
            value={draft.timezone}
            onChange={(e) => setDraft({ ...draft, timezone: e.target.value })}
          />
        </label>
        <label>
          Welcome message
          <input
            value={draft.welcome_message}
            onChange={(e) =>
              setDraft({ ...draft, welcome_message: e.target.value })
            }
          />
        </label>
        <label>
          Tone
          <select
            value={draft.tone}
            onChange={(e) => setDraft({ ...draft, tone: e.target.value })}
          >
            <option>friendly</option>
            <option>formal</option>
            <option>concise</option>
          </select>
        </label>
        <label>
          Description
          <textarea
            value={draft.description}
            onChange={(e) =>
              setDraft({ ...draft, description: e.target.value })
            }
          />
        </label>
        <label>
          Brand color
          <input
            type="color"
            value={draft.color}
            onChange={(e) => setDraft({ ...draft, color: e.target.value })}
          />
        </label>
        <label>
          Font family
          <select
            value={draft.font_family || "system-ui"}
            onChange={(event) =>
              setDraft({ ...draft, font_family: event.target.value })
            }
          >
            <option>system-ui</option>
            <option>arial</option>
            <option>georgia</option>
            <option>verdana</option>
          </select>
        </label>
        <label>
          Suggested questions (one per line)
          <textarea
            value={draft.suggested_questions.join("\n")}
            onChange={(e) =>
              setDraft({
                ...draft,
                suggested_questions: e.target.value.split("\n").filter(Boolean),
              })
            }
          />
        </label>
        <label>
          Website domains allowed to show your chatbot
          <textarea
            value={draft.allowed_domains.join("\n")}
            onChange={(e) =>
              setDraft({
                ...draft,
                allowed_domains: e.target.value.split("\n").filter(Boolean),
              })
            }
          />
          <small>
            One hostname per line, such as www.yourbusiness.com. Leave out
            https:// and page paths.
          </small>
        </label>
      </div>
      <label>
        <input
          type="checkbox"
          checked={draft.reuse_answers ?? true}
          onChange={(event) =>
            setDraft({ ...draft, reuse_answers: event.target.checked })
          }
        />{" "}
        Reuse matching AI answers to save requests
      </label>
      <p className="fine">
        Automatic mode can reuse a recent answer for the same visitor, exact
        question and published sources. Conversation history and personal
        preferences are never cached. Publish changes to apply this setting.
      </p>
      <LanguageSettings
        values={draft.languages}
        onChange={(languages) => setDraft({ ...draft, languages })}
      />
      <label>
        AI model routing
        <select
          value={draft.routing_policy ?? "primary_first"}
          onChange={(event) =>
            setDraft({
              ...draft,
              routing_policy:
                event.target.value === "economy" ? "economy" : "primary_first",
            })
          }
        >
          <option value="primary_first">Primary first (recommended)</option>
          <option value="economy">
            Prefer lower rates for simple questions
          </option>
        </select>
      </label>
      <p className="fine">
        Economy mode uses your connected backup model for certain short, simple
        questions when both connections have matching saved token rates and the
        backup has lower rates. Other questions use the primary model. Actual
        costs and answer quality can vary. Save and publish to apply.
      </p>
      <WorkflowTriggers
        project={project}
        values={draft.workflow_triggers ?? []}
        onChange={(workflow_triggers) =>
          setDraft({ ...draft, workflow_triggers })
        }
      />
      {triggerProblem && (
        <p role="alert" className="error">
          {triggerProblem}
        </p>
      )}
      <div className="button-row">
        <button
          disabled={job.busy || !dirty || !!triggerProblem}
          onClick={save}
        >
          Save draft
        </button>
        <button
          className="primary"
          disabled={job.busy || dirty || data.revision === 0}
          onClick={() =>
            job.task(async () => {
              await client.request(root + "/publish", {
                method: "POST",
                body: JSON.stringify({ revision: data.revision }),
              });
              setNotice(
                "Published. Your enabled website chat will now use this saved version.",
              );
              setTick((v) => v + 1);
            })
          }
        >
          Publish saved draft
        </button>
        <button
          onClick={() => downloadJson("assistant-configuration.json", draft)}
        >
          Export configuration
        </button>
        <label className="upload">
          Import draft
          <input
            type="file"
            accept=".json"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file)
                void job.task(async () => {
                  if (file.size > 50000)
                    throw new Error("Configuration exceeds 50 KB");
                  await client.request(root + "/configuration", {
                    method: "PUT",
                    body: JSON.stringify({
                      revision: data.revision,
                      configuration: JSON.parse(await file.text()),
                    }),
                  });
                  setTick((v) => v + 1);
                });
            }}
          />
        </label>
      </div>
      {dirty && (
        <p className="fine">
          You have unsaved changes. Save your draft before publishing or leaving
          this page.
        </p>
      )}
      {notice && !dirty && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      <p className="fine">
        Revision {data.revision} · Published version{" "}
        {data.published_version || "none"} · Publishing updates chatbot content.
        Enable guest chat in Integrate to share it on your website.
      </p>
      <h3>Version history</h3>
      {versions.data?.items.map((v) => (
        <article className="tool-row" key={v.number}>
          <div className="grow">
            <strong>
              Version {v.number} · {v.manifest.configuration.name}
            </strong>
            <small>{new Date(v.published_at * 1000).toLocaleString()}</small>
          </div>
          <button
            disabled={job.busy}
            onClick={() =>
              job.task(async () => {
                await client.request(root + `/versions/${v.number}/restore`, {
                  method: "POST",
                  body: JSON.stringify({ revision: data.revision }),
                });
                setTick((t) => t + 1);
              })
            }
          >
            Restore version {v.number}
          </button>
        </article>
      ))}
    </section>
  );
}
