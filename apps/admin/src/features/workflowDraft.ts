export type Node = {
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
export type Definition = { name: string; nodes: Node[] };

export const template: Definition = {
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
export const labels: Record<string, string> = {
  collect: "Ask a question",
  validate: "Check a value",
  branch: "If / otherwise",
  knowledge: "Search knowledge",
  rest_lookup: "Read external API",
  services: "List services",
  slots: "Find slots",
  propose_booking: "Prepare booking",
  confirmation: "Confirm action",
  message: "Show a message",
  set_variable: "Set a value",
  end: "End",
};
export const templates: Record<string, Definition> = {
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
  consent: {
    name: "Permission before collecting a request",
    nodes: [
      {
        type: "collect",
        key: "permission",
        label: "May we ask for a brief description of your request?",
        value_type: "boolean",
      },
      {
        type: "branch",
        key: "permission",
        equals: true,
        target: 2,
        else_target: 4,
      },
      {
        type: "collect",
        key: "request",
        label:
          "Describe your request without personal or sensitive information.",
      },
      {
        type: "message",
        key: "thanks",
        arguments: {
          value:
            "Thank you. Your request has been recorded in this conversation.",
        },
        next_target: 5,
      },
      {
        type: "message",
        key: "declined",
        arguments: {
          value: "No problem. You can still ask a general question.",
        },
      },
      { type: "end" },
    ],
  },
  triage: {
    name: "Support request triage",
    nodes: [
      {
        type: "collect",
        key: "urgent",
        label: "Does this issue stop you from using the service?",
        value_type: "boolean",
      },
      {
        type: "branch",
        key: "urgent",
        equals: true,
        target: 2,
        else_target: 3,
      },
      {
        type: "message",
        key: "next",
        arguments: {
          value:
            "Please use the business's posted support contact for assistance.",
        },
        next_target: 4,
      },
      {
        type: "message",
        key: "next",
        arguments: {
          value:
            "You can describe your question in the chatbot or use the support contact.",
        },
      },
      { type: "end" },
    ],
  },
  feedback: {
    name: "Collect feedback",
    nodes: [
      {
        type: "collect",
        key: "helpful",
        label: "Was your experience helpful?",
        value_type: "boolean",
      },
      {
        type: "branch",
        key: "helpful",
        equals: true,
        target: 2,
        else_target: 3,
      },
      {
        type: "message",
        key: "thanks",
        arguments: { value: "Thank you for your feedback!" },
        next_target: 5,
      },
      {
        type: "collect",
        key: "feedback",
        label:
          "What could we improve? Please do not include personal information.",
      },
      {
        type: "message",
        key: "thanks",
        arguments: {
          value: "Thank you for telling us what could be improved.",
        },
      },
      { type: "end" },
    ],
  },
  blank: { name: "New workflow", nodes: [{ type: "end" }] },
};
export const edgeFields = ["target", "next_target", "else_target"] as const;
export function remap(node: Node, map: (index: number) => number): Node {
  const next = { ...node };
  for (const field of edgeFields) {
    if (node[field] != null) next[field] = map(node[field]!);
  }
  return next;
}
export function connections(node: Node, index: number): number[] {
  if (node.type === "end") return [];
  return node.type === "branch"
    ? [node.target ?? index + 1, node.else_target ?? index + 1]
    : [node.next_target ?? index + 1];
}
export function analyzeGraph(definition: Definition) {
  const issues: string[] = [];
  const incoming = new Map<number, Set<string>[]>([[0, [new Set<string>()]]]);
  const keys = new Set<string>();
  const variables: string[][] = [];
  if (definition.nodes.filter((node) => node.type === "rest_lookup").length > 1)
    issues.push("Only one REST lookup is allowed per workflow.");
  if (definition.nodes.length < 1 || definition.nodes.length > 30)
    issues.push("Use between 1 and 30 steps.");
  if (definition.nodes.at(-1)?.type !== "end")
    issues.push("The final step must be End.");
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
    variables[index] = [...available].filter((key) => key !== "_operation");
    if (!(node.type in labels))
      issues.push(name + " has an unsupported step type.");
    if ((node.label ?? "").length > 200)
      issues.push(name + " label exceeds 200 characters.");
    if (node.type === "branch" && node.next_target != null)
      issues.push(name + " must use match and otherwise connections.");
    if (
      node.type !== "branch" &&
      (node.target != null || node.else_target != null)
    )
      issues.push(name + " cannot have branch connections.");
    if (node.type === "end" && node.next_target != null)
      issues.push(name + " cannot have an outgoing connection.");
    const values = [...Object.values(node.arguments ?? {}), node.equals ?? ""];
    if (
      Object.keys(node.arguments ?? {}).length > 8 ||
      values.some(
        (v) =>
          String(v).length > 4000 ||
          (typeof v === "number" && !Number.isSafeInteger(v)),
      )
    )
      issues.push(name + " has an invalid or oversized value.");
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
      if (
        !Number.isInteger(dest) ||
        dest <= index ||
        dest >= definition.nodes.length
      )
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
    if (
      node.type === "rest_lookup" &&
      (Object.keys(node.arguments ?? {}).length !== 1 ||
        typeof node.arguments?.connection_id !== "string" ||
        !/^[a-z][a-z0-9_-]{0,39}$/.test(node.arguments.connection_id))
    )
      issues.push(name + " must select a fixed REST connection.");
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
  return { issues: [...new Set(issues)], variables };
}

export function graphProblems(definition: Definition): string[] {
  return analyzeGraph(definition).issues;
}
