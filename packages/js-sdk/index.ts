/** Application API client. Tokens remain in caller memory; never put privileged keys in bundles. */
export interface Citation {
  chunk_id: string;
  document_id: string;
  title: string;
  page: number;
  text: string;
}
export interface ChatActionReference {
  id: string;
  kind: "book" | "reschedule" | "cancel";
  project_id: string;
  type: "appointment_form";
}
export interface ChatResult {
  message_id?: string;
  action?: ChatActionReference;
  conversation_id: string;
  text: string;
  citations: Citation[];
  mode: string;
  generation_streaming: boolean;
}
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
  ) {
    const messages: Record<string, string> = {
      EMAIL_CONFIRMATION_REQUIRED:
        "Confirm your email using the link in your inbox, then sign in again.",
      SIGNUP_RATE_LIMITED:
        "Too many account requests. Please wait a minute and try again.",
      AUTH_SERVICE_UNAVAILABLE:
        "Account services are temporarily unavailable. Please try again later.",
      SIGNUP_FAILED:
        "We couldn’t create your account. Check your details or try signing in if you already registered.",
      PUBLIC_INVITE_SIGN_UP_FIRST:
        "Create and confirm your public account first, then sign in and accept the invitation.",
      USER_RUNTIME_REQUIRED:
        "This workspace uses your own chatbot server. Open your runtime to perform this action.",
      AI_DAILY_LIMIT_REACHED:
        "The daily AI request limit has been reached. Try source-based answers or wait until the limit resets.",
      USAGE_REVISION_CHANGED:
        "The AI request limit changed in another window. Refresh before saving.",
      OWN_AI_KEY_REQUIRED:
        "Connect your own AI service in Settings to use AI answers.",
      UPLOAD_LIMIT_2MB: "Choose a file smaller than 2 MB.",
      SOURCE_LIMIT_REACHED:
        "This assistant has reached its source limit. Remove an unused source before adding more.",
      RESPONSE_LANGUAGE_NOT_ENABLED:
        "Choose a response language enabled by the assistant owner.",
      SOURCE_NOT_FAILED:
        "This source is not waiting for a retry. Refresh the source list.",
      SUPPORTED_TYPES_TXT_MD_PDF_CSV_DOCX:
        "Choose a TXT, Markdown, CSV, DOCX or text PDF file.",
      LOCAL_EMBEDDINGS_UNAVAILABLE:
        "Semantic search is not available. Try keyword search or ask your administrator to configure embeddings.",
      SEMANTIC_INDEX_NOT_READY:
        "Semantic search is still unavailable for these sources. Try keyword search.",
      KNOWLEDGE_CHANGED_REVIEW_AGAIN:
        "Your ready sources changed. Refresh the source list and review it again before publishing.",
      CONFIGURATION_CHANGED_REFRESH:
        "The saved settings changed in another window. Reload the saved draft before making further edits.",
      SAVE_CURRENT_CONFIGURATION_FIRST:
        "Save or reload the current draft before publishing.",
      OCR_NOT_ENABLED:
        "Image OCR is not enabled on this server. Upload a text document instead.",
      SUPPORTED_DOCUMENT_TYPES:
        "Choose TXT, Markdown, CSV, DOCX, XLSX, PDF, PNG or JPEG.",
      SITEMAP_FETCH_FAILED: "Could not read that public HTTPS sitemap.",
      SIGNUP_DISABLED: "New registrations are currently closed.",
    };
    super(
      messages[code] ??
        (code === "DATABASE_UNAVAILABLE"
          ? "The workspace database is unavailable. Ask the administrator to check its connection settings."
          : code.replaceAll("_", " ").toLowerCase()),
    );
  }
}
export class AssistantClient {
  private accessToken: string;
  private configCache = new Map<string, { etag: string; json: string }>();
  constructor(
    token = "",
    public baseUrl = "",
  ) {
    this.accessToken = token;
  }
  get token() {
    return this.accessToken;
  }
  set token(value: string) {
    if (value !== this.accessToken) this.configCache.clear();
    this.accessToken = value;
  }
  async request<T>(path: string, options: RequestInit = {}): Promise<T> {
    const headers = new Headers(options.headers);
    const token = this.token;
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const key = this.baseUrl + path;
    // Allowlist only assistant configuration; never cache chats, credentials,
    // booking records or any other user-specific result.
    const conditional =
      !!token &&
      (options.method ?? "GET").toUpperCase() === "GET" &&
      !options.body &&
      !headers.has("If-None-Match") &&
      /^\/v1\/assistants\/[^/?#]+\/configuration$/.test(path);
    const cached = conditional ? this.configCache.get(key) : undefined;
    if (cached) headers.set("If-None-Match", cached.etag);
    if (options.body && !(options.body instanceof FormData))
      headers.set("Content-Type", "application/json");
    const response = await fetch(this.baseUrl + path, {
      ...options,
      headers,
      credentials: "omit",
    });
    if (conditional && this.token !== token)
      throw new ApiError(401, "SESSION_CHANGED");
    if (conditional && response.status === 304 && cached) {
      this.configCache.delete(key);
      this.configCache.set(key, cached);
      return JSON.parse(cached.json) as T;
    }
    if (!response.ok) {
      if (conditional) this.configCache.delete(key);
      const body = await response.json().catch(() => ({}));
      throw new ApiError(
        response.status,
        body.error?.code ?? `HTTP_${response.status}`,
      );
    }
    if (response.status === 204) return undefined as T;
    const data = (await response.json()) as T;
    const etag = response.headers.get("ETag");
    if (conditional && etag && this.token === token) {
      this.configCache.delete(key);
      this.configCache.set(key, { etag, json: JSON.stringify(data) });
      if (this.configCache.size > 16)
        this.configCache.delete(this.configCache.keys().next().value!);
    }
    return data;
  }
  async chat(
    assistantId: string,
    text: string,
    conversationId: string | undefined,
    mode: string,
    signal?: AbortSignal,
    retrieval = "lexical",
    shareForImprovement = false,
    responseLanguage = "auto",
  ) {
    return this.request<ChatResult>(
      `/v1/assistants/${encodeURIComponent(assistantId)}/chat`,
      {
        method: "POST",
        body: JSON.stringify({
          text,
          conversation_id: conversationId,
          mode,
          retrieval,
          ...(shareForImprovement ? { share_for_improvement: true } : {}),
          ...(responseLanguage !== "auto"
            ? { response_language: responseLanguage }
            : {}),
        }),
        signal,
      },
    );
  }
}

export interface StreamEvent {
  type: string;
  data: Record<string, unknown>;
}
/** SSE over authenticated POST, with cancellation and an incremental UTF-8 decoder. */
export async function* streamChat(
  client: AssistantClient,
  assistantId: string,
  body: Record<string, unknown>,
  signal?: AbortSignal,
): AsyncGenerator<StreamEvent> {
  const response = await fetch(
    `${client.baseUrl}/v1/assistants/${encodeURIComponent(assistantId)}/chat`,
    {
      method: "POST",
      credentials: "omit",
      signal,
      headers: {
        Authorization: `Bearer ${client.token}`,
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(body),
    },
  );
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new ApiError(
      response.status,
      result.error?.code ?? `HTTP_${response.status}`,
    );
  }
  if (!response.headers.get("content-type")?.includes("text/event-stream")) {
    yield { type: "result", data: await response.json() };
    return;
  }
  const reader = response.body?.getReader();
  if (!reader) throw new Error("Streaming unavailable");
  const decoder = new TextDecoder();
  let pending = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      pending += decoder.decode(value, { stream: !done });
      let boundary: number;
      while ((boundary = pending.indexOf("\n\n")) >= 0) {
        const block = pending.slice(0, boundary);
        pending = pending.slice(boundary + 2);
        const type =
          block
            .split("\n")
            .find((line) => line.startsWith("event: "))
            ?.slice(7) ?? "message";
        const data = block
          .split("\n")
          .filter((line) => line.startsWith("data: "))
          .map((line) => line.slice(6))
          .join("\n");
        if (data) yield { type, data: JSON.parse(data) };
      }
      if (done) break;
    }
  } finally {
    await reader.cancel();
    reader.releaseLock();
  }
}
