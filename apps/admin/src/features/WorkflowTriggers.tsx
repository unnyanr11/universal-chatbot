import { useResource } from "./shared";

export type WorkflowTrigger = {
  phrase: string;
  workflow_id: string;
  version: number;
};
type Workflow = {
  id: string;
  name: string;
  versions: {
    number: number;
    definition: { name: string; nodes: { type: string }[] };
  }[];
};
const chatTypes = new Set([
  "collect",
  "validate",
  "branch",
  "message",
  "set_variable",
  "end",
]);

export function WorkflowTriggers({
  project,
  values,
  onChange,
}: {
  project: string;
  values: WorkflowTrigger[];
  onChange: (values: WorkflowTrigger[]) => void;
}) {
  const { data, error } = useResource<{ items: Workflow[] }>(
    `/v1/projects/${project}/workflows`,
  );
  const choices = (data?.items ?? []).flatMap((workflow) =>
    workflow.versions
      .filter((version) =>
        version.definition.nodes.every((node) => chatTypes.has(node.type)),
      )
      .map((version) => ({
        id: workflow.id,
        number: version.number,
        name: version.definition.name,
      })),
  );
  const key = (id: string, version: number) => id + ":" + version;
  function update(index: number, patch: Partial<WorkflowTrigger>) {
    onChange(values.map((v, i) => (i === index ? { ...v, ...patch } : v)));
  }
  return (
    <section className="workflow-triggers">
      <h3>Conversation workflows</h3>
      <p className="muted">
        Start a saved workflow when a visitor sends an exact phrase. Matching
        ignores capitalization and extra spaces. Save and publish to activate
        it; visitors can type /cancel to return to normal chat.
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
          public chat.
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
                </option>
              ))}
            </select>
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
      <p className="fine">
        {values.length} / 10 triggers. Suggested questions can use these phrases
        as clickable shortcuts.
      </p>
    </section>
  );
}
