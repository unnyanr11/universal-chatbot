import { useState } from "react";
import { client } from "../model";
import { useResource, useTask } from "./shared";

export type WorkflowTrigger = {
  phrase: string;
  workflow_id: string;
  version: number;
  matching?: "exact" | "intent";
  aliases?: string[];
};
type Choice = {
  id: string;
  name: string;
  number: number;
  public_lookup?: boolean;
};
export function WorkflowTriggers({
  project,
  values,
  onChange,
}: {
  project: string;
  values: WorkflowTrigger[];
  onChange: (values: WorkflowTrigger[]) => void;
}) {
  const { data, error } = useResource<{ items: Choice[]; truncated: boolean }>(
    `/v1/projects/${project}/workflow-choices`,
  );
  const choices = data?.items ?? [];
  const [sample, setSample] = useState("");
  const [testResult, setTestResult] = useState("");
  const job = useTask();
  const key = (id: string, version: number) => id + ":" + version;
  function update(index: number, patch: Partial<WorkflowTrigger>) {
    onChange(values.map((v, i) => (i === index ? { ...v, ...patch } : v)));
  }
  return (
    <section className="workflow-triggers">
      <h3>Conversation workflows</h3>
      <p className="muted">
        Start a saved workflow using exact phrases or flexible request matching.
        Add alternative phrases visitors might use. Uncertain or ambiguous
        requests continue to normal chat; no AI call is needed. Save and publish
        to activate.
      </p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {data && !choices.length && (
        <p className="fine">
          Create a workflow using the Welcome or Route a request template in
          Workflows first. Booking and other tool steps cannot be triggered from
          public chat. Approved native reads are available in single-turn
          workflows.
        </p>
      )}
      {values.map((value, index) => (
        <article className="workflow-trigger-row" key={index}>
          <label>
            Starting phrase {index + 1}
            <input
              value={value.phrase}
              maxLength={120}
              placeholder="e.g. Get support"
              onChange={(e) => update(index, { phrase: e.target.value })}
            />
          </label>
          <label>
            Workflow version {index + 1}
            <select
              value={key(value.workflow_id, value.version)}
              onChange={(e) => {
                const choice = choices.find(
                  (v) => key(v.id, v.number) === e.target.value,
                );
                if (choice)
                  update(index, {
                    workflow_id: choice.id,
                    version: choice.number,
                    ...(choice.public_lookup
                      ? { matching: "exact" as const }
                      : {}),
                  });
              }}
            >
              {!choices.some(
                (v) =>
                  key(v.id, v.number) === key(value.workflow_id, value.version),
              ) && (
                <option value={key(value.workflow_id, value.version)}>
                  Unavailable workflow version
                </option>
              )}
              {choices.map((v) => (
                <option key={key(v.id, v.number)} value={key(v.id, v.number)}>
                  {v.name} · v{v.number}
                  {v.public_lookup ? " · live read" : ""}
                </option>
              ))}
            </select>
          </label>
          <label>
            Matching mode {index + 1}
            <select
              value={value.matching ?? "exact"}
              onChange={(e) =>
                update(index, {
                  matching: e.target.value === "intent" ? "intent" : "exact",
                })
              }
            >
              <option value="exact">Exact phrase</option>
              <option
                value="intent"
                disabled={choices.some(
                  (c) =>
                    c.id === value.workflow_id &&
                    c.number === value.version &&
                    c.public_lookup,
                )}
              >
                Flexible request
              </option>
            </select>
          </label>
          <label className="workflow-aliases">
            Alternative phrases {index + 1} (one per line)
            <textarea
              value={(value.aliases ?? []).join("\n")}
              placeholder={"I need assistance\nHelp with my order"}
              rows={3}
              onChange={(e) =>
                update(index, {
                  aliases: e.target.value.split("\n").slice(0, 8),
                })
              }
            />
            <small>
              Up to 8 examples. Flexible matching also recognizes polite request
              wording.
            </small>
          </label>
          <button
            aria-label={`Remove trigger ${index + 1}`}
            onClick={() => onChange(values.filter((_, i) => i !== index))}
          >
            Remove
          </button>
        </article>
      ))}
      <button
        disabled={!choices.length || values.length >= 10}
        onClick={() => {
          const choice = choices[0];
          if (choice)
            onChange([
              ...values,
              { phrase: "", workflow_id: choice.id, version: choice.number },
            ]);
        }}
      >
        Add conversation trigger
      </button>
      {data?.truncated && (
        <p className="fine">
          Showing the most recent 500 compatible workflow versions.
        </p>
      )}
      <p className="fine">
        {values.length} / 10 triggers. Suggested questions can use these phrases
        as clickable shortcuts.
      </p>
      {values.length > 0 && (
        <div className="workflow-trigger-test">
          <label>
            Test a visitor message
            <input
              value={sample}
              maxLength={4000}
              onChange={(e) => {
                setSample(e.target.value);
                setTestResult("");
              }}
              placeholder="e.g. Could you please get support?"
            />
          </label>
          <button
            disabled={
              job.busy || !sample.trim() || values.some((v) => !v.phrase.trim())
            }
            onClick={() =>
              job.task(async () => {
                setTestResult("");
                const result = await client.request<{
                  matched: WorkflowTrigger | null;
                }>(`/v1/projects/${project}/workflow-trigger-test`, {
                  method: "POST",
                  body: JSON.stringify({
                    text: sample,
                    triggers: values.map((v) => ({
                      ...v,
                      aliases: (v.aliases ?? []).filter((a) => a.trim()),
                    })),
                  }),
                });
                setTestResult(
                  result.matched
                    ? `Matches: ${result.matched.phrase} (version ${result.matched.version})`
                    : "No unique match. Normal chat will handle this message.",
                );
              })
            }
          >
            Test matching
          </button>
          {testResult && <p role="status">{testResult}</p>}
          {job.error && (
            <p role="alert" className="error">
              {job.error}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
