import { useState } from "react";
import { client } from "../model";
import { ErrorNotice, useResource, useTask } from "./shared";
type Node = {
  type: string;
  key?: string;
  label?: string;
  value_type?: string;
  arguments?: Record<string, string | number | boolean>;
  equals?: string | number | boolean;
  target?: number | null;
  next_target?: number | null;
  else_target?: number | null;
};
type Definition = { name: string; nodes: Node[] };
type Workflow = {
  id: string;
  name: string;
  versions: { number: number; definition: Definition }[];
};
type Run = {
  id: string;
  state: string;
  revision: number;
  dry_run: boolean;
  cursor: number;
  lease_until?: number;
  next: Node | null;
  trace: {
    node: number;
    type: string;
    state: string;
    error?: string;
    matched?: boolean;
    destination?: number;
    message?: string;
  }[];
  variables?: Record<string, unknown>;
  approval?: {
    preview?: {
      service: string;
      start_at: string;
      timezone: string;
      location: string;
    };
    policy: string;
    state: string;
  };
};
const template: Definition = {
  name: "Book a consultation",
  nodes: [
    {
      type: "collect",
      key: "slot",
      label: "Choose an available slot",
      value_type: "string",
    },
    {
      type: "propose_booking",
      key: "proposal",
      arguments: { slot_id: "$slot" },
    },
    {
      type: "confirmation",
      key: "result",
      label: "Review and confirm booking",
    },
    { type: "end" },
  ],
};
const labels: Record<string, string> = {
  collect: "Ask a question",
  validate: "Check a value",
  branch: "If / otherwise",
  knowledge: "Search knowledge",
  services: "List services",
  slots: "Find slots",
  propose_booking: "Prepare booking",
  confirmation: "Confirm action",
  message: "Show a message",
  set_variable: "Set a value",
  end: "End",
};
const templates: Record<string, Definition> = {
  booking: template,
  welcome: {
    name: "Welcome and collect information",
    nodes: [
      {
        type: "message",
        key: "greeting",
        arguments: { value: "Welcome! How can we help?" },
      },
      { type: "collect", key: "request", label: "What do you need help with?" },
      {
        type: "message",
        key: "thanks",
        arguments: { value: "Thanks for sharing your request." },
      },
      { type: "end" },
    ],
  },
  routing: {
    name: "Route a request",
    nodes: [
      { type: "collect", key: "request", label: "Type support or sales" },
      {
        type: "branch",
        key: "request",
        equals: "support",
        target: 2,
        else_target: 3,
      },
      {
        type: "message",
        key: "support",
        arguments: { value: "You selected support." },
        next_target: 4,
      },
      {
        type: "message",
        key: "sales",
        arguments: { value: "You selected sales or another request." },
      },
      { type: "end" },
    ],
  },
  blank: { name: "New workflow", nodes: [{ type: "end" }] },
};
const edgeFields = ["target", "next_target", "else_target"] as const;
function remap(node: Node, map: (index: number) => number): Node {
  const next = { ...node };
  for (const field of edgeFields) {
    if (node[field] != null) next[field] = map(node[field]!);
  }
  return next;
}
function connections(node: Node, index: number): number[] {
  if (node.type === "end") return [];
  return node.type === "branch"
    ? [node.target ?? index + 1, node.else_target ?? index + 1]
    : [node.next_target ?? index + 1];
}
function graphProblems(definition: Definition): string[] {
  const issues: string[] = [];
  const incoming = new Map<number, Set<string>[]>([[0, [new Set<string>()]]]);
  const keys = new Set<string>();
  if (!definition.name.trim() || definition.name.length > 100)
    issues.push("Enter a workflow name (1–100 characters).");
  definition.nodes.forEach((node, index) => {
    const name = "Step " + (index + 1);
    const paths = incoming.get(index);
    if (!paths) issues.push(name + " is not reachable from Start.");
    const available = new Set(
      (paths?.[0] ? [...paths[0]] : []).filter((key) =>
        paths?.every((path) => path.has(key)),
      ),
    );
    const references = Object.values(node.arguments ?? {})
      .filter(
        (value): value is string =>
          typeof value === "string" && value.startsWith("$"),
      )
      .map((value) => value.slice(1));
    if (["branch", "validate"].includes(node.type))
      references.push(node.key ?? "input");
    if (references.some((key) => !available.has(key)))
      issues.push(
        name + " uses a variable that may not exist on every incoming path.",
      );
    if (node.type === "confirmation" && !available.has("_operation"))
      issues.push(name + " needs a booking proposal on every incoming path.");
    if (!["branch", "validate", "end"].includes(node.type))
      available.add(node.key ?? "input");
    if (node.type === "propose_booking") available.add("_operation");
    if (node.type === "confirmation") available.delete("_operation");
    for (const dest of connections(node, index)) {
      if (dest <= index || dest >= definition.nodes.length)
        issues.push(name + " must connect to a later step.");
      else if (paths)
        incoming.set(dest, [...(incoming.get(dest) ?? []), new Set(available)]);
    }
    if (node.type === "branch" && node.target == null)
      issues.push(name + " needs a match destination.");
    if (
      node.type !== "end" &&
      !/^[a-z][a-zA-Z0-9_]{0,39}$/.test(node.key ?? "input")
    )
      issues.push(
        name +
          " needs a variable name starting with a lowercase letter, without spaces.",
      );
    if (node.type === "collect") {
      if (keys.has(node.key ?? "input"))
        issues.push(name + " needs a unique question variable.");
      keys.add(node.key ?? "input");
    }
    const required =
      node.type === "knowledge"
        ? ["assistant_id", "query"]
        : node.type === "slots"
          ? ["service_id"]
          : node.type === "propose_booking"
            ? ["slot_id"]
            : ["message", "set_variable"].includes(node.type)
              ? ["value"]
              : [];
    for (const arg of required)
      if (node.arguments?.[arg] === undefined || node.arguments[arg] === "")
        issues.push(name + " needs " + arg.replaceAll("_", " ") + ".");
  });
  return issues;
}
function ScalarInput({
  value,
  onChange,
  variables = [],
  allowVariable = false,
}: {
  value: string | number | boolean | undefined;
  onChange: (value: string | number | boolean) => void;
  variables?: string[];
  allowVariable?: boolean;
}) {
  const variable = typeof value === "string" && value.startsWith("$");
  const kind =
    variable && allowVariable
      ? "variable"
      : typeof value === "boolean"
        ? "boolean"
        : typeof value === "number"
          ? "integer"
          : "string";
  return (
    <div className="workflow-value">
      <select
        aria-label="Value kind"
        value={kind}
        onChange={(e) =>
          onChange(
            e.target.value === "boolean"
              ? false
              : e.target.value === "integer"
                ? 0
                : e.target.value === "variable"
                  ? "$" + (variables[0] ?? "")
                  : "",
          )
        }
      >
        <option value="string">Text</option>
        <option value="integer">Number</option>
        <option value="boolean">Yes / no</option>
        {allowVariable && <option value="variable">Saved variable</option>}
      </select>
      {kind === "variable" ? (
        <select
          aria-label="Saved variable"
          value={String(value)}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="$">Choose a variable</option>
          {variables.map((key) => (
            <option key={key} value={"$" + key}>
              {key}
            </option>
          ))}
          {value &&
            !variables.includes(String(value).slice(1)) &&
            value !== "$" && (
              <option value={String(value)}>
                {String(value).slice(1)} (unavailable)
              </option>
            )}
        </select>
      ) : kind === "boolean" ? (
        <select
          aria-label="Value"
          value={String(value)}
          onChange={(e) => onChange(e.target.value === "true")}
        >
          <option value="true">Yes</option>
          <option value="false">No</option>
        </select>
      ) : (
        <input
          aria-label="Value"
          type={kind === "integer" ? "number" : "text"}
          value={String(value ?? "")}
          maxLength={4000}
          onChange={(e) =>
            onChange(
              kind === "integer" ? Number(e.target.value) : e.target.value,
            )
          }
        />
      )}
    </div>
  );
}
export function Workflows({ project }: { project: string }) {
  const [active, setActive] = useState(0);
  const [templateKey, setTemplateKey] = useState("booking");
  const [dragged, setDragged] = useState<number | null>(null);
  const [graphNotice, setGraphNotice] = useState("");
  const root = `/v1/projects/${project}`;
  const [tick, setTick] = useState(0),
    [draft, setDraft] = useState<Definition>(structuredClone(template)),
    [selected, setSelected] = useState(""),
    [version, setVersion] = useState(1),
    [dry, setDry] = useState(true),
    [run, setRun] = useState<Run>(),
    [value, setValue] = useState(""),
    [service, setService] = useState("");
  const { data, error } = useResource<{ items: Workflow[] }>(
    root + "/workflows",
    tick,
  );
  const runs = useResource<{ items: Pick<Run, "id" | "state" | "dry_run">[] }>(
    root + "/workflow-runs?summary=true",
    tick,
  );
  const services = useResource<{ items: { id: string; name: string }[] }>(
    root + "/services",
  );
  const slots = useResource<{
    items: { slot_id: string; start_at: string; timezone: string }[];
  }>(service ? root + `/services/${service}/slots` : "", tick);
  const assistants = useResource<{ items: { id: string; name: string }[] }>(
    root + "/assistants",
  );
  const job = useTask();
  const problems = graphProblems(draft);
  const selectedWorkflow = data?.items.find((w) => w.id === selected);
  const variables = Array.from(
    new Set(
      draft.nodes
        .slice(0, active)
        .filter((n) => !["end", "branch", "validate"].includes(n.type))
        .map((n) => n.key ?? "input"),
    ),
  );
  function load(definition: Definition) {
    setDraft(structuredClone(definition));
    setActive(0);
    setGraphNotice("");
  }
  function addStep(type: string) {
    if (draft.nodes.length >= 30) return;
    const index = draft.nodes.length - 1;
    const key = "field" + crypto.randomUUID().slice(0, 8);
    const node: Node = { type, key, label: labels[type] };
    if (type === "branch") {
      node.target = index + 1;
      node.key = variables[0] ?? "input";
    }
    if (type === "validate") node.key = variables[0] ?? "input";
    if (type === "message" || type === "set_variable")
      node.arguments = { value: "" };
    const nodes = draft.nodes.map((n) =>
      remap(n, (i) => (i >= index ? i + 1 : i)),
    );
    nodes.splice(index, 0, node);
    setDraft({ ...draft, nodes });
    setActive(index);
  }
  function nodeChange(index: number, patch: Partial<Node>) {
    setDraft((old) => ({
      ...old,
      nodes: old.nodes.map((n, i) => (i === index ? { ...n, ...patch } : n)),
    }));
  }
  function moveNode(from: number, to: number) {
    if (
      from === to ||
      from < 0 ||
      to < 0 ||
      from >= draft.nodes.length ||
      to >= draft.nodes.length
    )
      return;
    const order = draft.nodes.map((_, i) => i);
    order.splice(to, 0, order.splice(from, 1)[0]);
    const nodes = order.map((i) =>
      remap(draft.nodes[i], (target) => order.indexOf(target)),
    );
    if (
      nodes.at(-1)?.type !== "end" ||
      nodes.some((node, i) =>
        connections(node, i).some(
          (target) => target <= i || target >= nodes.length,
        ),
      )
    ) {
      setGraphNotice(
        "This move would break a forward connection or the final End step.",
      );
      return;
    }
    setGraphNotice("");
    setDraft({ ...draft, nodes });
    setActive(order.indexOf(active));
  }
  function removeNode(index: number) {
    if (
      index === draft.nodes.length - 1 ||
      draft.nodes.some((n) => edgeFields.some((field) => n[field] === index))
    ) {
      setGraphNotice(
        "Reconnect incoming links before removing this step. The final End step must remain.",
      );
      return;
    }
    setGraphNotice("");
    setDraft({
      ...draft,
      nodes: draft.nodes
        .filter((_, i) => i !== index)
        .map((n) =>
          remap(n, (target) => (target > index ? target - 1 : target)),
        ),
    });
    setActive(Math.min(index, draft.nodes.length - 2));
  }
  async function save() {
    if (problems.length) {
      setGraphNotice(problems[0]);
      return;
    }
    await job.task(async () => {
      if (selected) {
        const result = await client.request<{ version: number }>(
          root + `/workflows/${selected}/versions`,
          { method: "POST", body: JSON.stringify(draft) },
        );
        setVersion(result.version);
      } else {
        const result = await client.request<{ id: string; version: number }>(
          root + "/workflows",
          { method: "POST", body: JSON.stringify(draft) },
        );
        setSelected(result.id);
        setVersion(result.version);
      }
      setTick((v) => v + 1);
      setGraphNotice("Saved immutable workflow version.");
    });
  }
  async function resume(approve = false) {
    if (!run) return;
    await job.task(async () => {
      let input: string | number | boolean = value;
      if (run.next?.value_type === "integer") {
        input = Number(value);
        if (!Number.isSafeInteger(input) || !value.trim())
          throw new Error("Enter a whole number.");
      }
      if (run.next?.value_type === "boolean") input = value === "true";
      const result = await client.request<Run>(
        root + `/workflow-runs/${run.id}/resume`,
        {
          method: "POST",
          body: JSON.stringify({
            revision: run.revision,
            ...(approve ? { approve: true } : { value: input }),
          }),
        },
      );
      setRun(result);
      setValue("");
      setTick((v) => v + 1);
    });
  }
  return (
    <>
      <ErrorNotice error={job.error || error} />
      <div className="workflow-workspace">
        <section className="panel workflow-builder">
          <h2>Workflow builder</h2>
          <p className="muted">
            Build and connect steps without writing code. Workflows run on this
            runtime, with up to 30 steps and no loops.
          </p>
          <label>
            Saved workflow
            <select
              value={selected}
              onChange={(e) => {
                setSelected(e.target.value);
                setRun(undefined);
                setValue("");
                const workflow = data?.items.find(
                  (w) => w.id === e.target.value,
                );
                if (workflow) {
                  const latest = workflow.versions.at(-1)!;
                  load(latest.definition);
                  setVersion(latest.number);
                } else {
                  load(templates[templateKey]);
                  setVersion(1);
                }
              }}
            >
              <option value="">New workflow</option>
              {data?.items.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Workflow name
            <input
              value={draft.name}
              onChange={(e) => setDraft({ ...draft, name: e.target.value })}
            />
          </label>
          {selectedWorkflow ? (
            <label>
              Load saved version
              <select
                value={version}
                onChange={(e) => {
                  const entry = selectedWorkflow.versions.find(
                    (v) => v.number === Number(e.target.value),
                  );
                  if (entry) {
                    load(entry.definition);
                    setVersion(entry.number);
                  }
                }}
              >
                {selectedWorkflow.versions.map((v) => (
                  <option key={v.number} value={v.number}>
                    Version {v.number}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <div className="button-row">
              <label>
                Starting template
                <select
                  value={templateKey}
                  onChange={(e) => setTemplateKey(e.target.value)}
                >
                  <option value="booking">Appointment booking</option>
                  <option value="welcome">
                    Welcome and collect information
                  </option>
                  <option value="routing">Route a request</option>
                  <option value="blank">Start from scratch</option>
                </select>
              </label>
              <button
                disabled={job.busy}
                onClick={() => load(templates[templateKey])}
              >
                Use template
              </button>
            </div>
          )}
          <div className="workflow-authoring">
            <div className="workflow-map" aria-label="Visual workflow map">
              <div className="workflow-start">Start ↓</div>
              {draft.nodes.map((node, index) => (
                <div className="workflow-map-step" key={index}>
                  <button
                    type="button"
                    draggable
                    disabled={job.busy}
                    aria-pressed={active === index}
                    onDragStart={(event) => {
                      setDragged(index);
                      event.dataTransfer.effectAllowed = "move";
                      event.dataTransfer.setData("text/plain", String(index));
                    }}
                    onDragEnd={() => setDragged(null)}
                    onDragOver={(event) => {
                      if (dragged !== null) event.preventDefault();
                    }}
                    onDrop={(event) => {
                      event.preventDefault();
                      if (dragged !== null) moveNode(dragged, index);
                      setDragged(null);
                    }}
                    onClick={() => setActive(index)}
                  >
                    <strong>
                      {index + 1}. {labels[node.type]}
                    </strong>
                    <small>{node.label || node.key || ""}</small>
                  </button>
                  <div className="workflow-connections">
                    {connections(node, index).map((target, edge) => (
                      <button
                        type="button"
                        key={edge}
                        className={
                          node.type === "branch" && edge === 0
                            ? "match-edge"
                            : ""
                        }
                        disabled={!draft.nodes[target]}
                        onClick={() => setActive(target)}
                      >
                        {node.type === "branch"
                          ? edge === 0
                            ? "If matched"
                            : "Otherwise"
                          : "Next"}{" "}
                        → {target + 1}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
            <div className="workflow-inspector">
              <h3>Step settings</h3>
              {draft.nodes[active] &&
                (() => {
                  const node = draft.nodes[active],
                    index = active;
                  const patch = (value: Partial<Node>) =>
                    nodeChange(index, value);
                  const argument = (
                    key: string,
                    value: string | number | boolean,
                  ) =>
                    patch({ arguments: { ...node.arguments, [key]: value } });
                  const targetPicker = (
                    label: string,
                    field: (typeof edgeFields)[number],
                  ) => (
                    <label>
                      {label}
                      <select
                        value={node[field] ?? ""}
                        onChange={(e) =>
                          patch({
                            [field]:
                              e.target.value === ""
                                ? null
                                : Number(e.target.value),
                          })
                        }
                      >
                        <option value="">
                          {field === "target"
                            ? "Choose destination"
                            : "Next step"}
                        </option>
                        {draft.nodes.map((dest, i) =>
                          i > index ? (
                            <option key={i} value={i}>
                              {i + 1}. {labels[dest.type]}
                              {dest.label ? " — " + dest.label : ""}
                            </option>
                          ) : null,
                        )}
                      </select>
                    </label>
                  );
                  return (
                    <article className="workflow-node" data-step={index}>
                      <div className="section-heading">
                        <strong>
                          Step {index + 1} · {labels[node.type]}
                        </strong>
                      </div>
                      <div className="button-row">
                        <button
                          aria-label={`Move step ${index + 1} up`}
                          disabled={index === 0 || job.busy}
                          onClick={() => moveNode(index, index - 1)}
                        >
                          ↑
                        </button>
                        <button
                          aria-label={`Move step ${index + 1} down`}
                          disabled={
                            index === draft.nodes.length - 1 || job.busy
                          }
                          onClick={() => moveNode(index, index + 1)}
                        >
                          ↓
                        </button>
                        <button
                          aria-label={`Remove step ${index + 1}`}
                          disabled={
                            index === draft.nodes.length - 1 || job.busy
                          }
                          onClick={() => removeNode(index)}
                        >
                          Remove
                        </button>
                      </div>
                      {node.type !== "end" && (
                        <>
                          <label>
                            Step label
                            <input
                              maxLength={200}
                              value={node.label ?? ""}
                              onChange={(e) => patch({ label: e.target.value })}
                            />
                          </label>
                          {["branch", "validate"].includes(node.type) ? (
                            <label>
                              Compare variable
                              <select
                                value={node.key ?? "input"}
                                onChange={(e) => patch({ key: e.target.value })}
                              >
                                {!variables.includes(node.key ?? "input") && (
                                  <option value={node.key ?? "input"}>
                                    {node.key ?? "input"} (not defined earlier)
                                  </option>
                                )}
                                {variables.map((key) => (
                                  <option key={key}>{key}</option>
                                ))}
                              </select>
                            </label>
                          ) : (
                            <label>
                              Save result as
                              <input
                                value={node.key ?? "input"}
                                maxLength={40}
                                onChange={(e) => patch({ key: e.target.value })}
                              />
                            </label>
                          )}
                          {node.type === "collect" && (
                            <label>
                              Input type
                              <select
                                value={node.value_type ?? "string"}
                                onChange={(e) =>
                                  patch({ value_type: e.target.value })
                                }
                              >
                                <option value="string">Text</option>
                                <option value="integer">Whole number</option>
                                <option value="boolean">Yes / no</option>
                              </select>
                            </label>
                          )}
                          {["branch", "validate"].includes(node.type) && (
                            <div className="workflow-field">
                              <strong>Equals</strong>
                              <ScalarInput
                                value={node.equals}
                                onChange={(equals) => patch({ equals })}
                              />
                            </div>
                          )}
                          {node.type === "knowledge" && (
                            <>
                              <label>
                                Search assistant
                                <select
                                  value={String(
                                    node.arguments?.assistant_id ?? "",
                                  )}
                                  onChange={(e) =>
                                    argument("assistant_id", e.target.value)
                                  }
                                >
                                  <option value="">Choose assistant</option>
                                  {assistants.data?.items.map((a) => (
                                    <option key={a.id} value={a.id}>
                                      {a.name}
                                    </option>
                                  ))}
                                </select>
                              </label>
                              <div className="workflow-field">
                                <strong>Search question</strong>
                                <ScalarInput
                                  value={node.arguments?.query}
                                  allowVariable
                                  variables={variables}
                                  onChange={(v) => argument("query", v)}
                                />
                              </div>
                            </>
                          )}
                          {node.type === "slots" && (
                            <label>
                              Service
                              <select
                                value={String(node.arguments?.service_id ?? "")}
                                onChange={(e) =>
                                  argument("service_id", e.target.value)
                                }
                              >
                                <option value="">Choose service</option>
                                {services.data?.items.map((a) => (
                                  <option key={a.id} value={a.id}>
                                    {a.name}
                                  </option>
                                ))}
                                {variables.map((key) => (
                                  <option key={key} value={"$" + key}>
                                    Variable: {key}
                                  </option>
                                ))}
                              </select>
                            </label>
                          )}
                          {node.type === "propose_booking" && (
                            <div className="workflow-field">
                              <strong>Slot ID</strong>
                              <ScalarInput
                                value={node.arguments?.slot_id}
                                allowVariable
                                variables={variables}
                                onChange={(v) => argument("slot_id", v)}
                              />
                            </div>
                          )}
                          {["message", "set_variable"].includes(node.type) && (
                            <div className="workflow-field">
                              <strong>
                                {node.type === "message"
                                  ? "Message text"
                                  : "Value to save"}
                              </strong>
                              <ScalarInput
                                value={node.arguments?.value}
                                allowVariable
                                variables={variables}
                                onChange={(v) => argument("value", v)}
                              />
                            </div>
                          )}
                          {node.type === "branch" ? (
                            <>
                              {targetPicker("If matched, go to", "target")}
                              {targetPicker("Otherwise, go to", "else_target")}
                            </>
                          ) : (
                            targetPicker("Continue to", "next_target")
                          )}
                        </>
                      )}
                    </article>
                  );
                })()}
              <h3>Add a step</h3>
              <div className="workflow-palette">
                {Object.entries(labels).map(([type, label]) => (
                  <button
                    key={type}
                    disabled={draft.nodes.length >= 30 || job.busy}
                    onClick={() => addStep(type)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <p className="fine">
                {draft.nodes.length} / 30 steps. Add steps before the final End;
                drag or use arrows to reorder.
              </p>
            </div>
          </div>
          {graphNotice && (
            <p className="notice" role="status">
              {graphNotice}
            </p>
          )}
          {problems.length > 0 && (
            <ul className="workflow-problems" aria-label="Workflow checks">
              {problems.map((issue, i) => (
                <li key={i}>{issue}</li>
              ))}
            </ul>
          )}
          <div className="button-row">
            <button
              className="primary"
              disabled={job.busy || problems.length > 0}
              onClick={save}
            >
              {selected ? "Save new version" : "Save workflow"}
            </button>
          </div>
          <details>
            <summary>Validated JSON source</summary>
            <pre>{JSON.stringify(draft, null, 2)}</pre>
          </details>
        </section>
        <section className="panel">
          <h2>Run and inspect</h2>
          <p className="muted">
            Runs use a saved version, not unsaved edits. Messages appear in the
            run trace; previews never reserve slots.
          </p>
          <label>
            Version
            <input
              type="number"
              min={1}
              value={version}
              onChange={(e) => setVersion(Number(e.target.value))}
            />
          </label>
          <label className="check-label">
            <input
              type="checkbox"
              checked={dry}
              onChange={(e) => setDry(e.target.checked)}
            />
            Dry run — no booking actions are created
          </label>
          <button
            className="primary"
            disabled={!selected || job.busy}
            onClick={() =>
              job.task(async () => {
                setRun(
                  await client.request<Run>(
                    root + `/workflows/${selected}/runs`,
                    {
                      method: "POST",
                      body: JSON.stringify({
                        version,
                        dry_run: dry,
                        idempotency_key: crypto.randomUUID(),
                      }),
                    },
                  ),
                );
                setTick((v) => v + 1);
              })
            }
          >
            Start {dry ? "dry run" : "live run"}
          </button>
          {run && (
            <article className="receipt">
              <h3>
                {run.dry_run
                  ? "DRY RUN · SIMULATED WRITES"
                  : "LIVE LOCAL WORKFLOW"}
              </h3>
              <span className="badge">{run.state.replaceAll("_", " ")}</span>
              <p className="fine">
                Run {run.id} · Revision {run.revision}
              </p>
              {run.state === "waiting" && run.next?.type === "collect" && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    void resume();
                  }}
                >
                  <h3>{run.next.label || run.next.key}</h3>
                  {run.next.key === "slot" ? (
                    <>
                      <label>
                        Service
                        <select
                          aria-label="Service"
                          value={service}
                          onChange={(e) => setService(e.target.value)}
                        >
                          <option value="">Choose service</option>
                          {services.data?.items.map((s) => (
                            <option value={s.id} key={s.id}>
                              {s.name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Available slot
                        <select
                          aria-label="Available slot"
                          value={value}
                          required
                          onChange={(e) => setValue(e.target.value)}
                        >
                          <option value="">Choose slot</option>
                          {slots.data?.items.map((s) => (
                            <option value={s.slot_id} key={s.slot_id}>
                              {new Date(s.start_at).toLocaleString()} ·{" "}
                              {s.timezone}
                            </option>
                          ))}
                        </select>
                      </label>
                    </>
                  ) : (
                    <label>
                      Input value
                      {run.next.value_type === "boolean" ? (
                        <select
                          value={value}
                          required
                          onChange={(e) => setValue(e.target.value)}
                        >
                          <option value="">Choose</option>
                          <option value="true">Yes</option>
                          <option value="false">No</option>
                        </select>
                      ) : (
                        <input
                          type={
                            run.next.value_type === "integer"
                              ? "number"
                              : "text"
                          }
                          value={value}
                          maxLength={4000}
                          required
                          onChange={(e) => setValue(e.target.value)}
                        />
                      )}
                    </label>
                  )}
                  <button disabled={job.busy}>Continue workflow</button>
                </form>
              )}
              {run.state === "awaiting_confirmation" && (
                <>
                  <h3>Review required action</h3>
                  {run.approval?.preview ? (
                    <>
                      <strong>{run.approval.preview.service}</strong>
                      <p>
                        {new Intl.DateTimeFormat(undefined, {
                          dateStyle: "medium",
                          timeStyle: "short",
                          timeZone: run.approval.preview.timezone,
                        }).format(new Date(run.approval.preview.start_at))}{" "}
                        · {run.approval.preview.timezone}
                      </p>
                      <p>{run.approval.preview.location}</p>
                      <p className="fine">{run.approval.policy}</p>
                    </>
                  ) : (
                    <p>Dry run: confirmation records the simulation only.</p>
                  )}
                  <button
                    className="primary"
                    disabled={job.busy}
                    onClick={() => resume(true)}
                  >
                    {run.dry_run
                      ? "Confirm simulation"
                      : "Approve exact booking"}
                  </button>
                </>
              )}
              {["waiting", "awaiting_confirmation"].includes(run.state) && (
                <button
                  disabled={job.busy}
                  onClick={() =>
                    job.task(async () => {
                      setRun(
                        await client.request<Run>(
                          root + `/workflow-runs/${run.id}/cancel`,
                          {
                            method: "POST",
                            body: JSON.stringify({ revision: run.revision }),
                          },
                        ),
                      );
                      setTick((v) => v + 1);
                    })
                  }
                >
                  Cancel run
                </button>
              )}
              {run.state === "running" && (
                <>
                  <p className="muted">
                    Interrupted or active run. Recovery is available after its
                    lease expires.
                  </p>
                  <button
                    disabled={job.busy}
                    onClick={() =>
                      job.task(async () => {
                        setRun(
                          await client.request<Run>(
                            root + `/workflow-runs/${run.id}/resume`,
                            {
                              method: "POST",
                              body: JSON.stringify({
                                revision: run.revision,
                                recover: true,
                              }),
                            },
                          ),
                        );
                        setTick((v) => v + 1);
                      })
                    }
                  >
                    Recover interrupted run
                  </button>
                </>
              )}
              <h3>Execution trace</h3>
              {run.trace.map((step, i) => (
                <p className="passage" key={i}>
                  Step {step.node + 1} · {step.type} · {step.state}
                  {step.destination !== undefined && (
                    <span>
                      {" "}
                      · {step.matched ? "Matched" : "Otherwise"} → step{" "}
                      {step.destination + 1}
                    </span>
                  )}
                  {step.message !== undefined && (
                    <span className="workflow-message">{step.message}</span>
                  )}
                  {step.error && <span className="error">{step.error}</span>}
                </p>
              ))}
              {run.variables && (
                <details>
                  <summary>Saved run variables</summary>
                  <dl>
                    {Object.entries(run.variables)
                      .filter(([key]) => !key.startsWith("_"))
                      .map(([key, value]) => (
                        <div key={key}>
                          <dt>{key}</dt>
                          <dd>
                            {typeof value === "object" ? (
                              <pre>{JSON.stringify(value, null, 2)}</pre>
                            ) : (
                              String(value)
                            )}
                          </dd>
                        </div>
                      ))}
                  </dl>
                </details>
              )}
            </article>
          )}
          <h3>Saved runs</h3>
          {runs.data?.items.map((r) => (
            <button
              className="ticket-choice"
              key={r.id}
              disabled={job.busy}
              onClick={() =>
                job.task(async () => {
                  setRun(
                    await client.request<Run>(root + "/workflow-runs/" + r.id),
                  );
                  setValue("");
                })
              }
            >
              <strong>
                {r.id.slice(0, 8)} · {r.dry_run ? "dry run" : "live"}
              </strong>
              <span className="badge">{r.state}</span>
            </button>
          ))}
        </section>
      </div>
    </>
  );
}
