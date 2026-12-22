import { graphProblems, type Definition, type Node } from "./workflowDraft.ts";

export type Scalar = string | number | boolean;
export const chatSteps = new Set([
  "collect",
  "validate",
  "branch",
  "message",
  "set_variable",
  "end",
]);
export type PreviewTrace = { step: number; type: string; detail: string };
export type Preview = {
  state: "complete" | "waiting" | "condition_failed" | "invalid";
  trace: PreviewTrace[];
  detail?: string;
};

function validInput(node: Node, value: Scalar | undefined): value is Scalar {
  switch (node.value_type ?? "string") {
    case "boolean":
      return typeof value === "boolean";
    case "integer":
      return typeof value === "number" && Number.isSafeInteger(value);
    default:
      return (
        typeof value === "string" &&
        value.trim().length > 0 &&
        value.length <= 4000
      );
  }
}

export function previewWorkflow(
  definition: Definition,
  inputs: ReadonlyMap<string, Scalar>,
): Preview {
  const issues = graphProblems(definition);
  if (issues.length || definition.nodes.some((n) => !chatSteps.has(n.type)))
    return {
      state: "invalid",
      trace: [],
      detail:
        issues[0] ?? "Only conversational steps can be previewed locally.",
    };
  const variables = new Map<string, Scalar>();
  const trace: PreviewTrace[] = [];
  let cursor = 0;
  for (let count = 0; count < 30; count++) {
    const node = definition.nodes[cursor];
    const key = node.key ?? "input";
    const step = cursor + 1;
    let detail = "";
    if (node.type === "end") {
      trace.push({ step, type: node.type, detail: "Workflow ended" });
      return { state: "complete", trace };
    }
    if (node.type === "collect") {
      const value = inputs.get(key);
      if (!validInput(node, value))
        return {
          state: "waiting",
          trace,
          detail: `Step ${step}: ${node.label || key} — enter a valid test value.`,
        };
      variables.set(key, value);
      detail = "Accepted test value";
    } else if (node.type === "branch" || node.type === "validate") {
      const matched = variables.get(key) === (node.equals ?? "");
      if (node.type === "validate" && !matched) {
        trace.push({
          step,
          type: node.type,
          detail: "Required condition not met",
        });
        return { state: "condition_failed", trace };
      }
      if (node.type === "branch") {
        const destination =
          (matched ? node.target : node.else_target) ?? cursor + 1;
        trace.push({
          step,
          type: node.type,
          detail: `${matched ? "Matched" : "Otherwise"} → step ${destination + 1}`,
        });
        cursor = destination;
        continue;
      }
      detail = "Condition passed";
    } else {
      const arg = node.arguments?.value;
      const value =
        typeof arg === "string" && arg.startsWith("$")
          ? variables.get(arg.slice(1))
          : arg;
      if (value === undefined)
        return {
          state: "invalid",
          trace,
          detail: "A required value was missing.",
        };
      variables.set(key, value);
      detail =
        node.type === "message"
          ? typeof value === "boolean"
            ? value
              ? "True"
              : "False"
            : String(value)
          : "Saved value";
    }
    trace.push({ step, type: node.type, detail });
    cursor = node.next_target ?? cursor + 1;
  }
  return { state: "invalid", trace, detail: "Step limit reached." };
}
