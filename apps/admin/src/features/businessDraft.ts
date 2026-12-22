export type BusinessKind = "google_calendar" | "woocommerce";

export type BusinessDraft = {
  kind: BusinessKind;
  id: string;
  name: string;
  calendar_id: string;
  minutes: string;
  credential_env: string;
  store_url: string;
  product_id: string;
};

export function initialBusinessDraft(kind: BusinessKind): BusinessDraft {
  return {
    kind,
    id: kind === "google_calendar" ? "google-calendar" : "woocommerce-stock",
    name:
      kind === "google_calendar"
        ? "Google Calendar availability"
        : "WooCommerce inventory",
    calendar_id: "",
    minutes: "30",
    credential_env: "CALENDAR_SERVICE_ACCOUNT_1",
    store_url: "",
    product_id: "",
  };
}

function storeBase(raw: string): string {
  const value = raw.trim();
  try {
    const url = new URL(value);
    const path = value.slice(8).split("/").slice(1).join("/");
    if (
      !value.startsWith("https://") ||
      value.length > 500 ||
      /[?#\\\s\u0000-\u001f]/.test(value) ||
      !value.slice(8).split("/")[0] ||
      url.username ||
      url.password ||
      url.port ||
      !url.hostname.includes(".") ||
      url.hostname.endsWith(".localhost") ||
      /^\d+(?:\.\d+){3}$/.test(url.hostname) ||
      !/^(?:[A-Za-z0-9_-]+\/)*[A-Za-z0-9_-]*\/?$/.test(path)
    )
      return "";
    return url.origin + url.pathname.replace(/\/$/, "");
  } catch {
    return "";
  }
}

function validInt(value: string, min: number, max: number): boolean {
  return (
    /^\d+$/.test(value) &&
    Number.isSafeInteger(Number(value)) &&
    Number(value) >= min &&
    Number(value) <= max
  );
}

export function businessProblems(
  draft: BusinessDraft,
  project: string,
  usedIds: readonly string[],
): string[] {
  const errors: string[] = [];
  if (!/^[a-z][a-z0-9_-]{0,39}$/.test(draft.id) || usedIds.includes(draft.id))
    errors.push("Choose a unique lowercase connection ID.");
  if (!draft.name.trim() || [...draft.name.trim()].length > 100)
    errors.push("Enter a name of up to 100 characters.");
  if (!project || [...project].length > 128) errors.push("Choose a project.");
  if (draft.kind === "google_calendar") {
    const id = draft.calendar_id.trim();
    if (!/^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+$/.test(id) || id.length > 254)
      errors.push("Enter the calendar's explicit email-style ID.");
    if (!validInt(draft.minutes, 5, 1440))
      errors.push("Choose a whole-number window of 5 to 1,440 minutes.");
    if (!/^CALENDAR_SERVICE_ACCOUNT_[1-5]$/.test(draft.credential_env))
      errors.push("Choose a calendar service account slot.");
  } else {
    if (!storeBase(draft.store_url))
      errors.push(
        "Enter the public HTTPS store base URL without credentials or query parameters.",
      );
    if (!validInt(draft.product_id, 1, Number.MAX_SAFE_INTEGER))
      errors.push("Enter one positive whole-number product ID.");
  }
  return errors;
}

export function businessEntry(
  draft: BusinessDraft,
  project: string,
  usedIds: readonly string[],
) {
  if (businessProblems(draft, project, usedIds).length)
    throw new Error("Fix the connection details first.");
  const base = { id: draft.id, project_id: project, name: draft.name.trim() };
  if (draft.kind === "google_calendar") {
    return {
      ...base,
      kind: draft.kind,
      calendar_id: draft.calendar_id.trim(),
      minutes: Number(draft.minutes),
      credential_env: draft.credential_env,
    };
  }
  return {
    ...base,
    kind: draft.kind,
    store_url: storeBase(draft.store_url),
    product_id: Number(draft.product_id),
  };
}
