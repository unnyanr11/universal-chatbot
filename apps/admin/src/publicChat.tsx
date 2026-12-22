import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { streamChat, type ChatResult } from "../../../packages/js-sdk";
import { client, type ChatMessage } from "./model";
import { configuredLanguages, languageNames } from "./features/Languages";
import { InlineBooking } from "./features/InlineBooking";
import "./style.css";

type Info = {
  configuration: {
    name: string;
    welcome_message: string;
    color: string;
    font_family?: string;
    suggested_questions: string[];
    languages?: string[];
  };
  project_id: string;
  verified: boolean;
  lead_capture: boolean;
  support_enabled: boolean;
  bookings_enabled: boolean;
  preview?: boolean;
};
const assistant = new URLSearchParams(location.search).get("assistant") || "";
const initial = new URLSearchParams(location.hash.slice(1));
history.replaceState(null, "", location.pathname + location.search);

// One tab-local public appearance entry. Never store tokens, preview settings,
// identities, flags or conversation data. Reuse only after server validation.
const appearanceKey = "uc:public-appearance:v1";
type Appearance = {
  assistant: string;
  etag: string;
  configuration: Info["configuration"];
};
function readAppearance(): Appearance | undefined {
  try {
    const value = JSON.parse(
      sessionStorage.getItem(appearanceKey) ?? "null",
    ) as Appearance | null;
    const config = value?.configuration;
    if (
      value?.assistant === assistant &&
      typeof value.etag === "string" &&
      value.etag.startsWith("public-appearance-v1:") &&
      config &&
      typeof config.name === "string" &&
      typeof config.welcome_message === "string" &&
      typeof config.color === "string" &&
      Array.isArray(config.suggested_questions)
    )
      return value;
  } catch {
    /* Unavailable or malformed storage: request a fresh configuration. */
  }
}
function saveAppearance(value: Appearance) {
  try {
    sessionStorage.setItem(appearanceKey, JSON.stringify(value));
  } catch {
    /* Storage optional. */
  }
}

function PublicChat() {
  const [info, setInfo] = useState<Info>();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversation, setConversation] = useState<string>();
  const [input, setInput] = useState("");
  const [shareForImprovement, setShareForImprovement] = useState(false);
  const [mode, setMode] = useState("extractive");
  const [responseLanguage, setResponseLanguage] = useState("auto");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const controller = useRef<AbortController | null>(null);
  useEffect(() => {
    let active = true;
    async function start() {
      try {
        let data: Info;
        if (initial.get("session")) {
          client.token = initial.get("session")!;
          data = await client.request<Info>(
            `/v1/assistants/${assistant}/widget-info`,
          );
        } else {
          const cached = readAppearance();
          const result = await client.request<
            Omit<Info, "configuration"> & {
              configuration: Info["configuration"] | null;
              access_token: string;
              configuration_etag?: string;
              configuration_unchanged?: boolean;
            }
          >(`/v1/public/assistants/${assistant}/sessions`, {
            method: "POST",
            body: JSON.stringify({
              identity_token: initial.get("identity") || "",
              compact_configuration: true,
              configuration_etag: cached?.etag ?? "",
            }),
          });
          client.token = result.access_token;
          const appearance =
            result.configuration ??
            (result.configuration_unchanged &&
            result.configuration_etag === cached?.etag
              ? cached?.configuration
              : undefined);
          if (!appearance)
            throw new Error(
              "Chat configuration could not be loaded. Reload to try again.",
            );
          if (result.configuration_etag && result.configuration) {
            saveAppearance({
              assistant,
              etag: result.configuration_etag,
              configuration: result.configuration,
            });
          }
          data = { ...result, configuration: appearance };
        }
        const provider = await client.request<{ status: string }>(
          `/v1/assistants/${assistant}/provider/status`,
        );
        if (active) {
          setInfo(data);
          setMode(
            ["available", "configured"].includes(provider.status)
              ? "auto"
              : "extractive",
          );
        }
      } catch (failure) {
        if (active)
          setError(
            failure instanceof Error
              ? failure.message
              : "Chat could not start.",
          );
      }
    }
    if (assistant) void start();
    else setError("Assistant ID is missing.");
    return () => {
      active = false;
      controller.current?.abort();
    };
  }, []);
  async function send(text: string) {
    if (!text.trim() || busy || !info) return;
    setInput("");
    const share = shareForImprovement && !info.preview;
    setShareForImprovement(false);
    setBusy(true);
    setError("");
    setMessages((old) => [
      ...old,
      { role: "user", text },
      { role: "assistant", text: "", provisional: true },
    ]);
    controller.current = new AbortController();
    let complete = false;
    try {
      for await (const event of streamChat(
        client,
        assistant,
        {
          text,
          mode,
          retrieval: "auto",
          ...(responseLanguage !== "auto"
            ? { response_language: responseLanguage }
            : {}),
          conversation_id: conversation,
          ...(share ? { share_for_improvement: true } : {}),
        },
        controller.current.signal,
      )) {
        if (event.type === "token")
          setMessages((old) =>
            old.map((message, index) =>
              index === old.length - 1
                ? { ...message, text: message.text + String(event.data.text) }
                : message,
            ),
          );
        if (event.type === "error")
          throw new Error(
            String(event.data.code).replaceAll("_", " ").toLowerCase(),
          );
        if (event.type === "result") {
          const result = event.data as unknown as ChatResult;
          setConversation(result.conversation_id);
          setMessages((old) =>
            old.map((message, index) =>
              index === old.length - 1
                ? {
                    role: "assistant",
                    text: result.text,
                    messageId: result.message_id,
                    citations: result.citations,
                    action: result.action,
                  }
                : message,
            ),
          );
          complete = true;
        }
      }
      if (!complete) throw new Error("Response interrupted. Please retry.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Request failed.");
    } finally {
      if (!complete)
        setMessages((old) => old.filter((message) => !message.provisional));
      setBusy(false);
    }
  }
  const languages = configuredLanguages(info?.configuration.languages);
  return (
    <main
      className="public-chat"
      style={
        info
          ? ({
              "--green": info.configuration.color,
              fontFamily: info.configuration.font_family || "system-ui",
            } as React.CSSProperties)
          : undefined
      }
    >
      <header>
        <h1>{info?.configuration.name || "Business assistant"}</h1>
        {info?.preview && (
          <strong>Private draft preview · expires in 10 minutes</strong>
        )}
      </header>
      {info && <p>{info.configuration.welcome_message}</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      {!info && !error && <p>Starting secure chat…</p>}
      <div className="public-messages" role="log" aria-live="polite">
        {messages.map((message, index) => (
          <article key={index} className="panel">
            <strong>
              {message.role === "user" ? "You" : "Assistant"}
              {message.provisional ? " · provisional" : ""}
            </strong>
            <p dir="auto" style={{ whiteSpace: "pre-wrap" }}>
              {message.text}
            </p>
            {message.citations?.map((citation) => (
              <details key={citation.chunk_id}>
                <summary>
                  {citation.title} · page {citation.page}
                </summary>
                <p>{citation.text}</p>
              </details>
            ))}
            {message.messageId && !message.provisional && !info?.preview && (
              <div className="button-row feedback-row">
                {([true, false] as const).map((helpful) => (
                  <button
                    key={String(helpful)}
                    type="button"
                    disabled={busy}
                    aria-pressed={message.helpful === helpful}
                    onClick={async () => {
                      try {
                        await client.request(
                          `/v1/assistants/${assistant}/feedback`,
                          {
                            method: "POST",
                            body: JSON.stringify({
                              message_id: message.messageId,
                              helpful,
                            }),
                          },
                        );
                        setMessages((old) =>
                          old.map((item) =>
                            item.messageId === message.messageId
                              ? { ...item, helpful }
                              : item,
                          ),
                        );
                        setNotice(
                          "Feedback saved. Ratings are counted in aggregate. Questions are included in improvement reports only when you chose to share them.",
                        );
                      } catch (error) {
                        setError(
                          error instanceof Error
                            ? error.message
                            : "Could not save feedback.",
                        );
                      }
                    }}
                  >
                    {helpful ? "Helpful" : "Not helpful"}
                  </button>
                ))}
              </div>
            )}
            {message.action &&
              (info?.verified && !info.preview ? (
                <InlineBooking action={message.action} />
              ) : (
                <p>
                  Use this business's verified sign-in integration to book or
                  access appointments.
                </p>
              ))}
          </article>
        ))}
      </div>
      {info && (
        <>
          {!messages.length && (
            <div className="button-row">
              {info.configuration.suggested_questions.map((question) => (
                <button
                  key={question}
                  disabled={busy}
                  onClick={() => void send(question)}
                >
                  {question}
                </button>
              ))}
            </div>
          )}
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void send(input);
            }}
          >
            <label>
              Your question
              <input
                aria-label="Your question"
                maxLength={4000}
                value={input}
                onChange={(event) => setInput(event.target.value)}
                disabled={busy}
                required
              />
            </label>
            {languages.length > 1 && (
              <label>
                AI answer language
                <select
                  value={responseLanguage}
                  disabled={busy}
                  onChange={(event) => setResponseLanguage(event.target.value)}
                >
                  <option value="auto">Automatic</option>
                  {languages.map((code) => (
                    <option key={code} value={code}>
                      {languageNames[code]}
                    </option>
                  ))}
                </select>
                <small>
                  Source passages and exact FAQs stay in their original
                  language.
                </small>
              </label>
            )}
            {!info.preview && (
              <label className="fine">
                <input
                  type="checkbox"
                  checked={shareForImprovement}
                  disabled={busy}
                  onChange={(event) =>
                    setShareForImprovement(event.target.checked)
                  }
                />
                Share this question with the assistant owner if the answer needs
                improvement. Do not include personal details.
              </label>
            )}
            <div className="button-row">
              {info.preview && (
                <select
                  aria-label="Answer mode"
                  value={mode}
                  disabled={busy}
                  onChange={(event) => setMode(event.target.value)}
                >
                  <option value="extractive">Source passages</option>
                  <option value="auto">Automatic answers</option>
                  <option value="model">AI answers</option>
                </select>
              )}
              <button className="primary" disabled={busy || !input.trim()}>
                Send message
              </button>
              {busy && (
                <button
                  type="button"
                  onClick={() => controller.current?.abort()}
                >
                  Stop
                </button>
              )}
            </div>
          </form>
          <div className="button-row">
            <button
              disabled={busy || !conversation}
              onClick={async () => {
                try {
                  await client.request(
                    `/v1/assistants/${assistant}/conversations/${conversation}`,
                    { method: "DELETE" },
                  );
                  setConversation(undefined);
                  setMessages([]);
                  setNotice("Conversation deleted.");
                } catch (failure) {
                  setError(String(failure));
                }
              }}
            >
              Delete this conversation
            </button>
            {!info.preview && info.support_enabled && (
              <button
                disabled={busy || !conversation}
                onClick={async () => {
                  try {
                    await client.request(
                      `/v1/projects/${info.project_id}/tickets`,
                      {
                        method: "POST",
                        body: JSON.stringify({
                          conversation_id: conversation,
                          subject: "Website visitor requested support",
                        }),
                      },
                    );
                    setNotice(
                      "Your conversation is in the human support queue. Response time is not guaranteed.",
                    );
                  } catch (failure) {
                    setError(String(failure));
                  }
                }}
              >
                Request human support
              </button>
            )}
            <button
              disabled={busy || !conversation}
              onClick={async () => {
                try {
                  const result = await client.request<{ items: ChatMessage[] }>(
                    `/v1/assistants/${assistant}/conversations/${conversation}`,
                  );
                  setMessages(result.items);
                } catch (failure) {
                  setError(String(failure));
                }
              }}
            >
              Refresh replies
            </button>
          </div>
          {info.lead_capture && !info.preview && (
            <details>
              <summary>Leave an enquiry</summary>
              <form
                onSubmit={async (event) => {
                  event.preventDefault();
                  const form = event.currentTarget;
                  const fields = new FormData(form);
                  try {
                    await client.request(`/v1/assistants/${assistant}/leads`, {
                      method: "POST",
                      body: JSON.stringify({
                        name: fields.get("name"),
                        email: fields.get("email"),
                        message: fields.get("message"),
                        consent: fields.get("consent") === "on",
                      }),
                    });
                    form.reset();
                    setNotice("Your enquiry was received.");
                  } catch (failure) {
                    setError(String(failure));
                  }
                }}
              >
                <label>
                  Name
                  <input name="name" required maxLength={100} />
                </label>
                <label>
                  Email
                  <input type="email" name="email" required maxLength={254} />
                </label>
                <label>
                  Enquiry
                  <textarea name="message" required maxLength={2000} />
                </label>
                <label>
                  <input type="checkbox" name="consent" required /> I agree to
                  share these details with this business for a response.
                </label>
                <button>Submit enquiry</button>
              </form>
            </details>
          )}
          <p className="fine">
            AI answers can be wrong. Check the cited information. Sessions
            expire; reloading starts a new anonymous conversation unless the
            host provides verified identity.
          </p>
        </>
      )}
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<PublicChat />);
