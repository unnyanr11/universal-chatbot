import React, { useEffect, useRef, useState } from "react";
import {
  streamChat,
  type ChatResult,
  type Citation,
} from "../../../packages/js-sdk/index";
import {
  client,
  widget,
  type Project,
  type Assistant,
  type Document,
  type Service,
  type Slot,
  type Booking,
  type Operation,
  type Tool,
  type ChatMessage,
} from "./model";
export function useStudio() {
  const [branding, setBranding] = useState<{
    color: string;
    suggested_questions: string[];
  }>();
  const [retrieval, setRetrieval] = useState("lexical");
  const [token, setToken] = useState(""),
    [email, setEmail] = useState(""),
    [password, setPassword] = useState("");
  const [projects, setProjects] = useState<Project[]>([]),
    [project, setProject] = useState("");
  const [assistants, setAssistants] = useState<Assistant[]>([]),
    [assistant, setAssistant] = useState("");
  const [tab, setTab] = useState(widget ? "Chat" : "Overview"),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  const [docs, setDocs] = useState<Document[]>([]),
    [services, setServices] = useState<Service[]>([]),
    [bookings, setBookings] = useState<Booking[]>([]),
    [tools, setTools] = useState<Tool[]>([]);
  const [slots, setSlots] = useState<Slot[]>([]),
    [service, setService] = useState(""),
    [operation, setOperation] = useState<Operation | null>(null),
    [reschedule, setReschedule] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]),
    [question, setQuestion] = useState(""),
    [conversation, setConversation] = useState<string>(),
    [mode, setMode] = useState("extractive");
  const [source, setSource] = useState<Citation | null>(null),
    [debugQuery, setDebugQuery] = useState(""),
    [results, setResults] = useState<(Citation & { score: number })[]>([]),
    [provider, setProvider] = useState("checking");
  const runtimeRequired = Boolean(
    projects.find((p) => p.id === project)?.runtime_required,
  );
  const currentScope = useRef({ assistant, project });
  currentScope.current = { assistant, project };
  const controller = useRef<AbortController | null>(null);
  const loadedDocs = useRef("");
  const chatEnd = useRef<HTMLDivElement | null>(null);
  const api = (suffix: string) => `/v1/projects/${project}${suffix}`;
  const bot = (suffix: string) => `/v1/assistants/${assistant}${suffix}`;
  async function action(fn: () => Promise<void>) {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    } finally {
      setBusy(false);
    }
  }
  async function createOrganization() {
    const name = prompt("New organisation name");
    if (!name?.trim()) return;
    await action(async () => {
      const result = await client.request<{ project_id: string }>(
        "/v1/organizations",
        { method: "POST", body: JSON.stringify({ name }) },
      );
      const list = await client.request<{ items: Project[] }>("/v1/projects");
      setProjects(list.items);
      setProject(result.project_id);
    });
  }
  async function refreshProvider() {
    if (!assistant) return;
    const result = await client.request<{ status: string; provider?: string }>(
      bot("/provider/status"),
    );
    setProvider(`${result.provider || "ollama"}: ${result.status}`);
    setMode(
      ["available", "configured"].includes(result.status)
        ? "model"
        : "extractive",
    );
  }
  async function refreshBranding() {
    if (!assistant) return;
    const configuration = await client.request<{
      configuration: { color: string; suggested_questions: string[] };
    }>(bot("/configuration"));
    if (currentScope.current.assistant !== assistant) return;
    setBranding(configuration.configuration);
    const bots = await client.request<{ items: Assistant[] }>(
      api("/assistants"),
    );
    if (
      currentScope.current.project === project &&
      currentScope.current.assistant === assistant
    )
      setAssistants(bots.items);
  }
  async function refreshServices() {
    setServices(
      (await client.request<{ items: Service[] }>(api("/services"))).items,
    );
  }
  async function refreshBookings() {
    setBookings(
      (await client.request<{ items: Booking[] }>(api("/bookings"))).items,
    );
  }
  async function refreshDocs() {
    const result = await client.request<{ items: Document[] }>(
      bot("/documents"),
    );
    if (currentScope.current.assistant === assistant) setDocs(result.items);
  }
  useEffect(() => {
    client.token = token;
    if (!token) return;
    let active = true;
    client
      .request<{ items: Project[] }>("/v1/projects")
      .then((r) => {
        if (active) {
          setProjects(r.items);
          setProject(r.items[0]?.id ?? "");
        }
      })
      .catch((e) => setError(e.message));
    return () => {
      active = false;
    };
  }, [token]);
  useEffect(() => {
    if (!project) return;
    let active = true;
    setAssistant("");
    setOperation(null);
    setReschedule("");
    setService("");
    setSlots([]);
    setAssistants([]);
    setServices([]);
    setBookings([]);
    setTools([]);
    if (runtimeRequired) return;
    Promise.all([
      client.request<{ items: Assistant[] }>(api("/assistants")),
      client.request<{ items: Service[] }>(api("/services")),
      client.request<{ items: Booking[] }>(api("/bookings")),
      client.request<{ items: Tool[] }>(api("/tools")),
    ])
      .then(([a, s, b, t]) => {
        if (!active) return;
        setAssistants(a.items);
        const requested = new URLSearchParams(location.search).get("assistant");
        setAssistant(
          a.items.find((x) => x.id === requested)?.id ?? a.items[0]?.id ?? "",
        );
        setServices(s.items);
        setBookings(b.items);
        setTools(t.items);
      })
      .catch((e) => setError(e.message));
    return () => {
      active = false;
    };
  }, [project, runtimeRequired]);
  useEffect(() => {
    setMessages([]);
    setConversation(undefined);
    setDocs([]);
    setSource(null);
    setResults([]);
    setBranding(undefined);
    if (!assistant || runtimeRequired) return;
    let active = true;
    loadedDocs.current = "";
    setProvider("checking");
    client
      .request<{ status: string; provider?: string }>(bot("/provider/status"))
      .then((result) => {
        if (!active) return;
        setProvider(`${result.provider || "ollama"}: ${result.status}`);
        setMode(
          ["available", "configured"].includes(result.status)
            ? "model"
            : "extractive",
        );
      })
      .catch(() => {
        if (active) {
          setProvider("unavailable");
          setMode("extractive");
        }
      });
    client
      .request<{
        configuration: { color: string; suggested_questions: string[] };
      }>(bot("/configuration"))
      .then((result) => {
        if (active) setBranding(result.configuration);
      })
      .catch(() => {});
    return () => {
      active = false;
      controller.current?.abort();
    };
  }, [assistant, runtimeRequired]);
  // Only poll IDs currently in flight; refresh full metadata on terminal
  // transitions or disappearance. No full-list transfers on unchanged polls.
  const pendingKey = JSON.stringify(
    docs
      .filter((doc) =>
        ["queued", "processing", "running"].includes(
          doc.processing_status ?? doc.status,
        ),
      )
      .map((doc) => doc.id)
      .sort(),
  );
  useEffect(() => {
    const ids = JSON.parse(pendingKey) as string[];
    if (!assistant || !ids.length || runtimeRequired) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    let delay = 4000;
    const abort = new AbortController();
    async function poll() {
      if (document.visibilityState === "visible") {
        try {
          const result = await client.request<{
            items: { id: string; status: string }[];
          }>(bot("/documents/progress"), {
            method: "POST",
            body: JSON.stringify({ ids }),
            signal: abort.signal,
          });
          if (!active) return;
          const pending = new Set(["queued", "processing", "running"]);
          if (
            result.items.length !== ids.length ||
            result.items.some((item) => !pending.has(item.status))
          ) {
            const snapshot = await client.request<{ items: Document[] }>(
              bot("/documents"),
              { signal: abort.signal },
            );
            if (!active) return;
            setDocs(snapshot.items);
            delay = 4000;
          } else {
            const statuses = new Map(
              result.items.map((item) => [item.id, item.status]),
            );
            setDocs((old) => {
              let changed = false;
              const next = old.map((doc) => {
                const status = statuses.get(doc.id);
                if (!status || status === (doc.processing_status ?? doc.status))
                  return doc;
                changed = true;
                return {
                  ...doc,
                  processing_status: status,
                  status: doc.status === "archived" ? "archived" : status,
                };
              });
              return changed ? next : old;
            });
            delay = Math.min(delay * 2, 16000);
          }
        } catch (error) {
          if (active) {
            setError(
              error instanceof Error
                ? error.message
                : "Could not refresh sources.",
            );
            delay = Math.min(delay * 2, 16000);
          }
        }
      }
      if (active) timer = setTimeout(poll, delay);
    }
    timer = setTimeout(poll, delay);
    return () => {
      active = false;
      clearTimeout(timer);
      abort.abort();
    };
  }, [assistant, pendingKey, runtimeRequired]);
  useEffect(() => {
    if (
      !assistant ||
      runtimeRequired ||
      (loadedDocs.current === assistant &&
        !["Knowledge", "Get started", "Builder"].includes(tab))
    )
      return;
    const abort = new AbortController();
    client
      .request<{ items: Document[] }>(bot("/documents"), {
        signal: abort.signal,
      })
      .then((result) => {
        if (!abort.signal.aborted) {
          loadedDocs.current = assistant;
          setDocs(result.items);
        }
      })
      .catch((error) => {
        if (!abort.signal.aborted) setError(error.message);
      });
    return () => abort.abort();
  }, [assistant, tab, runtimeRequired]);
  useEffect(() => {
    if (!project || !token || runtimeRequired || tab !== "Appointments") return;
    let active = true;
    client
      .request<{ items: Booking[] }>(api("/bookings"))
      .then((result) => {
        if (active) setBookings(result.items);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [tab, project, token, runtimeRequired]);
  useEffect(() => {
    chatEnd.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);
  async function login(e: React.FormEvent) {
    e.preventDefault();
    await action(async () => {
      const r = await client.request<{
        access_token: string;
        public_account?: boolean;
      }>("/v1/sessions", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setPassword("");
      setToken(r.access_token);
      if (r.public_account) setTab("Builder");
    });
  }
  async function send(e: React.FormEvent) {
    e.preventDefault();
    if (!question.trim() || !assistant) return;
    const text = question;
    setQuestion("");
    setMessages((m) => [...m, { role: "user", text }]);
    controller.current = new AbortController();
    await action(async () => {
      if (mode === "local" || mode === "model" || mode === "auto") {
        setMessages((m) => [
          ...m,
          { role: "assistant", text: "", provisional: true, mode },
        ]);
        let complete = false;
        try {
          for await (const event of streamChat(
            client,
            assistant,
            { text, conversation_id: conversation, mode, retrieval },
            controller.current!.signal,
          )) {
            if (event.type === "meta")
              setConversation(event.data.conversation_id as string);
            if (event.type === "token")
              setMessages((m) =>
                m.map((item, index) =>
                  index === m.length - 1
                    ? { ...item, text: item.text + String(event.data.text) }
                    : item,
                ),
              );
            if (event.type === "error")
              throw new Error(String(event.data.code));
            if (event.type === "result") {
              const result = event.data as unknown as ChatResult;
              setConversation(result.conversation_id);
              setMessages((m) =>
                m.map((item, index) =>
                  index === m.length - 1
                    ? {
                        role: "assistant",
                        text: result.text,
                        citations: result.citations,
                        action: result.action,
                        mode: result.mode,
                      }
                    : item,
                ),
              );
              complete = true;
            }
          }
          if (!complete)
            throw new Error(
              "Response interrupted; provisional text was discarded.",
            );
        } finally {
          if (!complete)
            setMessages((m) => m.filter((item) => !item.provisional));
        }
      } else {
        const r: ChatResult = await client.chat(
          assistant,
          text,
          conversation,
          mode,
          controller.current!.signal,
          retrieval,
        );
        setConversation(r.conversation_id);
        setMessages((m) => [
          ...m,
          {
            role: "assistant",
            text: r.text,
            citations: r.citations,
            action: r.action,
            mode: r.mode,
          },
        ]);
      }
    });
  }
  async function chooseService(id: string) {
    setService(id);
    setSlots([]);
    await action(async () =>
      setSlots(
        (await client.request<{ items: Slot[] }>(api(`/services/${id}/slots`)))
          .items,
      ),
    );
  }
  async function propose(kind: string, slotId = "", bookingId = "") {
    await action(async () => {
      const r = await client.request<Operation>(api("/operations"), {
        method: "POST",
        body: JSON.stringify({
          kind,
          slot_id: slotId,
          booking_id: bookingId,
          idempotency_key: crypto.randomUUID(),
        }),
      });
      setOperation(r);
    });
  }
  async function confirmBooking() {
    if (!operation) return;
    await action(async () => {
      const r = await client.request<Operation>(
        api(`/operations/${operation.id}/confirm`),
        { method: "POST" },
      );
      setOperation(r);
      await refreshBookings();
      if (service)
        setSlots(
          (
            await client.request<{ items: Slot[] }>(
              api(`/services/${service}/slots`),
            )
          ).items,
        );
      setReschedule("");
    });
  }
  async function clearChat() {
    await action(async () => {
      if (conversation)
        await client.request(bot(`/conversations/${conversation}`), {
          method: "DELETE",
        });
      setMessages([]);
      setConversation(undefined);
    });
  }
  return {
    createOrganization,
    branding,
    refreshBranding,
    refreshProvider,
    retrieval,
    setRetrieval,
    token,
    setToken,
    email,
    setEmail,
    password,
    setPassword,
    projects,
    setProjects,
    project,
    setProject,
    assistants,
    setAssistants,
    assistant,
    setAssistant,
    tab,
    setTab,
    error,
    setError,
    notice,
    setNotice,
    busy,
    setBusy,
    docs,
    setDocs,
    services,
    setServices,
    bookings,
    setBookings,
    tools,
    setTools,
    slots,
    setSlots,
    service,
    setService,
    operation,
    setOperation,
    reschedule,
    setReschedule,
    messages,
    setMessages,
    question,
    setQuestion,
    conversation,
    setConversation,
    mode,
    setMode,
    source,
    setSource,
    debugQuery,
    setDebugQuery,
    results,
    setResults,
    provider,
    setProvider,
    controller,
    chatEnd,
    api,
    bot,
    action,
    refreshServices,
    refreshBookings,
    refreshDocs,
    login,
    send,
    chooseService,
    propose,
    confirmBooking,
    clearChat,
  };
}
export type StudioState = ReturnType<typeof useStudio>;
