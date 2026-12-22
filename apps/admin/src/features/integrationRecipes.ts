/** Local configuration helpers: no requests, persistence or credentials. */
export type Scalar = string | number | boolean;
export type Recipe = {
  id: string;
  title: string;
  description: string;
  field: string;
  example: Scalar;
  endpoint: string;
};

export const recipes: readonly Recipe[] = [
  {
    id: "spreadsheet",
    title: "Spreadsheets",
    description:
      "Google Sheets or Excel · published stock counts, hours or prices.",
    field: "stock_count",
    example: 12,
    endpoint:
      "Expose a single approved spreadsheet value through your own HTTPS JSON endpoint.",
  },
  {
    id: "crm",
    title: "CRM",
    description:
      "HubSpot or Salesforce · general service or account availability.",
    field: "service_available",
    example: true,
    endpoint:
      "Expose a non-personal service availability flag through a read-only endpoint on your infrastructure.",
  },
  {
    id: "commerce",
    title: "E-commerce",
    description: "Shopify or WooCommerce · product availability.",
    field: "in_stock",
    example: true,
    endpoint:
      "Expose a public product availability flag through your own store backend or bridge.",
  },
  {
    id: "calendar",
    title: "Calendars",
    description: "Google Calendar or Outlook · general availability.",
    field: "available",
    example: true,
    endpoint:
      "Expose a general availability flag without event titles, attendees or private calendar details.",
  },
  {
    id: "support",
    title: "Customer support",
    description: "Zendesk or Freshdesk · support channel status.",
    field: "support_open",
    example: true,
    endpoint:
      "Expose a non-sensitive support status through your own service, not ticket or customer records.",
  },
  {
    id: "custom",
    title: "Custom REST API",
    description: "Any compatible customer-owned HTTPS JSON service.",
    field: "status",
    example: "available",
    endpoint:
      "Provide a fixed, read-only HTTPS endpoint returning one scalar field in a JSON object.",
  },
];

export type ConnectionDraft = {
  id: string;
  name: string;
  url: string;
  field: string;
  token_env: string;
};
export type ConnectionEntry = ConnectionDraft & { project_id: string };

export function draftFor(recipe: Recipe): ConnectionDraft {
  return {
    id: recipe.id,
    name: recipe.title,
    url: "",
    field: recipe.field,
    token_env: "",
  };
}

export function validateDraft(
  draft: ConnectionDraft,
  project: string,
  usedIds: readonly string[],
): string[] {
  const errors: string[] = [];
  if (!/^[a-z][a-z0-9_-]{0,39}$/.test(draft.id))
    errors.push(
      "Connection ID must begin with a lowercase letter and contain at most 40 lowercase letters, digits, dashes or underscores.",
    );
  else if (usedIds.includes(draft.id))
    errors.push(
      "This connection ID is already approved for the project. Choose a different ID.",
    );
  if (!draft.name.trim() || [...draft.name.trim()].length > 100)
    errors.push("Enter a connection name of up to 100 characters.");
  if (!draft.field.trim() || [...draft.field.trim()].length > 80)
    errors.push("Enter an exact JSON field of up to 80 characters.");
  if (!project || [...project].length > 128) errors.push("Choose a project.");
  if (!/^(REST_TOKEN_[A-Z0-9_]{1,60})?$/.test(draft.token_env))
    errors.push(
      "Use a REST_TOKEN_* environment variable name, never the credential itself.",
    );
  try {
    const raw = draft.url.trim();
    const url = new URL(raw);
    const authority = raw.slice(8).split("/")[0];
    if (
      !raw.startsWith("https://") ||
      raw.length > 1000 ||
      /[?#\\\s\u0000-\u001f]/.test(raw) ||
      url.username ||
      url.password ||
      !authority ||
      !url.hostname ||
      /^\d+(?:\.\d+){3}$/.test(url.hostname) ||
      url.port ||
      !url.hostname.includes(".") ||
      url.hostname.endsWith(".localhost") ||
      url.hostname === "localhost" ||
      authority.includes("@") ||
      authority.includes("%")
    )
      throw new Error();
  } catch {
    errors.push(
      "Enter a fixed public HTTPS hostname without credentials, query parameters, fragments or a custom port.",
    );
  }
  return errors;
}

export function connectionEntry(
  draft: ConnectionDraft,
  project: string,
  usedIds: readonly string[],
): ConnectionEntry {
  if (validateDraft(draft, project, usedIds).length)
    throw new Error("Fix the connection details before exporting.");
  return {
    id: draft.id,
    project_id: project,
    name: draft.name.trim(),
    url: draft.url.trim(),
    field: draft.field.trim(),
    token_env: draft.token_env,
  };
}

/** The runtime remains authoritative; this only checks synthetic sample shapes. */
export function checkSample(
  text: string,
  field: string,
): { ok: true; value: Scalar } | { ok: false; reason: string } {
  if (new TextEncoder().encode(text).length > 65536)
    return { ok: false, reason: "Sample exceeds the 64 KiB response limit." };
  try {
    const sample: unknown = JSON.parse(text);
    if (
      sample === null ||
      typeof sample !== "object" ||
      Array.isArray(sample) ||
      !Object.hasOwn(sample, field)
    )
      return {
        ok: false,
        reason:
          "The sample must be a JSON object containing the exact selected field.",
      };
    const value = (sample as Record<string, unknown>)[field];
    if (
      (typeof value === "string" && [...value].length <= 1000) ||
      typeof value === "boolean" ||
      (typeof value === "number" && Number.isSafeInteger(value))
    )
      return { ok: true, value };
    return {
      ok: false,
      reason:
        "The selected field must be a string up to 1,000 characters, a safe whole number or a boolean.",
    };
  } catch {
    return { ok: false, reason: "Enter valid JSON." };
  }
}
