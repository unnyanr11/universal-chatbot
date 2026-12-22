import { useState } from "react";
import { labels, type Definition } from "./workflowDraft";
import {
  chatSteps,
  previewWorkflow,
  type Scalar,
  type Preview,
} from "./workflowPreview";

export function WorkflowDraftPreview({
  definition,
  problems,
}: {
  definition: Definition;
  problems: string[];
}) {
  const [open, setOpen] = useState(false);
  const [test, setTest] = useState<{
    draft: Definition;
    inputs: Map<string, Scalar>;
    result?: Preview;
  }>();
  const inputs =
    test?.draft === definition ? test.inputs : new Map<string, Scalar>();
  const result = test?.draft === definition ? test.result : undefined;
  const compatible = definition.nodes.every((node) => chatSteps.has(node.type));
  function change(key: string, value: Scalar | undefined) {
    const next = new Map(inputs);
    if (value === undefined) next.delete(key);
    else next.set(key, value);
    setTest({ draft: definition, inputs: next });
  }
  return (
    <section className="workflow-preview" aria-label="Draft path preview">
      <div className="section-heading">
        <h3>Draft path preview</h3>
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? "Close preview" : "Preview without saving"}
        </button>
      </div>
      {open && (
        <>
          <p className="muted">
            Try example inputs entirely in this browser. This checks
            conversational branches, not the live chatbot, response limits or
            installation. Do not enter real customer data.
          </p>
          {!compatible ? (
            <p>
              Booking and lookup steps require the saved dry run on this
              runtime. They cannot execute in this preview.
            </p>
          ) : (
            <>
              {problems.length > 0 && (
                <p>Fix workflow checks before running the draft preview.</p>
              )}
              {definition.nodes
                .filter((node) => node.type === "collect")
                .map((node, index) => {
                  const key = node.key ?? "input";
                  return (
                    <label key={index}>
                      {node.label || key} (test value)
                      {node.value_type === "boolean" ? (
                        <select
                          value={inputs.has(key) ? String(inputs.get(key)) : ""}
                          onChange={(e) =>
                            change(
                              key,
                              e.target.value === ""
                                ? undefined
                                : e.target.value === "true",
                            )
                          }
                        >
                          <option value="">Choose an answer</option>
                          <option value="true">Yes</option>
                          <option value="false">No</option>
                        </select>
                      ) : (
                        <input
                          type={
                            node.value_type === "integer" ? "number" : "text"
                          }
                          step={node.value_type === "integer" ? 1 : undefined}
                          maxLength={4000}
                          value={String(inputs.get(key) ?? "")}
                          onChange={(e) =>
                            change(
                              key,
                              e.target.value === ""
                                ? undefined
                                : node.value_type === "integer"
                                  ? Number(e.target.value)
                                  : e.target.value,
                            )
                          }
                        />
                      )}
                    </label>
                  );
                })}
              <div className="button-row">
                <button
                  disabled={problems.length > 0}
                  onClick={() =>
                    setTest({
                      draft: definition,
                      inputs,
                      result: previewWorkflow(definition, inputs),
                    })
                  }
                >
                  Run local preview
                </button>
                <button onClick={() => setTest(undefined)}>
                  Clear test values
                </button>
              </div>
              {result && (
                <div role="status">
                  <strong>
                    {
                      {
                        complete: "Path completed",
                        waiting: "Waiting for test input",
                        condition_failed: "Condition stopped the workflow",
                        invalid: "Preview unavailable",
                      }[result.state]
                    }
                  </strong>
                  {result.detail && <p>{result.detail}</p>}
                  <ol>
                    {result.trace.map((entry) => (
                      <li key={entry.step}>
                        Step {entry.step}: {labels[entry.type]} — {entry.detail}
                      </li>
                    ))}
                  </ol>
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
