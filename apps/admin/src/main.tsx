import React from "react";
import { createRoot } from "react-dom/client";
import { useStudio } from "./useStudio";
import { client, widget, type Assistant } from "./model";
import "./style.css";
import { RuntimeScreen } from "./screens/RuntimeScreen";
import { LoginScreen } from "./screens/LoginScreen";
import { OverviewScreen } from "./screens/OverviewScreen";
const BuilderScreen = React.lazy(() =>
  import("./screens/BuilderScreen").then((module) => ({
    default: module.BuilderScreen,
  })),
);
import { SetupScreen } from "./screens/SetupScreen";
import { KnowledgeScreen } from "./screens/KnowledgeScreen";
import { ChatScreen } from "./screens/ChatScreen";
import { AppointmentsScreen } from "./screens/AppointmentsScreen";
import { ToolsScreen } from "./screens/ToolsScreen";
import { IntegrateScreen } from "./screens/IntegrateScreen";
import { Settings } from "./features/Settings";
const RuntimeHealth = React.lazy(() =>
  import("./features/RuntimeHealth").then((module) => ({
    default: module.RuntimeHealth,
  })),
);
import { ProviderSettings } from "./features/ProviderSettings";
import { Support } from "./features/Support";
import { Privacy } from "./features/Privacy";
import { Analytics } from "./features/Analytics";
const Workflows = React.lazy(() =>
  import("./features/Workflows").then((module) => ({
    default: module.Workflows,
  })),
);
import { Calendars } from "./features/Calendars";
import { Team, Join } from "./features/Team";
function App() {
  const studio = useStudio();
  const [assistantName, setAssistantName] = React.useState("");
  const [createOpen, setCreateOpen] = React.useState(false);
  const [copyAppearance, setCopyAppearance] = React.useState(false);
  const [profile, setProfile] = React.useState<{
    file: File;
    project: string;
  } | null>(null);
  const {
    token,
    setToken,
    projects,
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
    provider,
    api,
    action,
  } = studio;
  if (location.hash.startsWith("#invite=")) return <Join />;
  if (!token) return <LoginScreen studio={studio} />;
  if (projects.find((p) => p.id === project)?.runtime_required)
    return <RuntimeScreen key={project} studio={studio} />;
  const role = projects.find((p) => p.id === project)?.role ?? "end_user";
  const writer = ["owner", "administrator", "developer"].includes(role);
  const current = assistants.find((a) => a.id === assistant);
  return (
    <div
      className={widget ? "layout widget" : "layout"}
      style={
        studio.branding
          ? ({ "--green": studio.branding.color } as React.CSSProperties)
          : undefined
      }
    >
      {!widget && (
        <aside className="sidebar">
          <div className="brand">◈ &nbsp; Studio</div>
          <div className="workspace">
            <span className="eyebrow">WORKSPACE</span>
            <select
              aria-label="Project"
              disabled={studio.busy}
              value={project}
              onChange={(e) =>
                e.target.value === "__new__"
                  ? void studio.createOrganization()
                  : setProject(e.target.value)
              }
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
              <option value="__new__">＋ New organisation</option>
            </select>
          </div>
          <nav>
            {[
              "Overview",
              "Builder",
              "Knowledge",
              "Chat",
              "Appointments",
              "Tools",
              "Integrate",
              "Settings",
              "Runtime health",
              "Support",
              "Workflows",
              "Privacy",
              "Analytics",
              "Team",
              "Calendars",
            ]
              .filter((name) => {
                if (
                  [
                    "Settings",
                    "Get started",
                    "Builder",
                    "Calendars",
                    "Workflows",
                    "Tools",
                    "Integrate",
                    "Knowledge",
                  ].includes(name)
                )
                  return writer;
                if (name === "Runtime health")
                  return ["owner", "administrator"].includes(role);
                if (name === "Team")
                  return ["owner", "administrator"].includes(role);
                if (name === "Analytics")
                  return [
                    "owner",
                    "administrator",
                    "analyst",
                    "support_agent",
                  ].includes(role);
                return true;
              })
              .map((name) => (
                <button
                  key={name}
                  className={tab === name ? "nav active" : "nav"}
                  aria-current={tab === name ? "page" : undefined}
                  onClick={() => {
                    if (name !== "Builder") setCreateOpen(false);
                    setTab(name);
                    setError("");
                  }}
                >
                  <span aria-hidden="true">
                    {
                      (
                        {
                          Overview: "◫",
                          "Get started": "✓",
                          Builder: "✦",
                          Knowledge: "▤",
                          Chat: "◌",
                          Appointments: "▦",
                          Tools: "⌘",
                          Integrate: "↗",
                          Settings: "⚙",
                          "Runtime health": "↟",
                          Support: "☏",
                          Workflows: "⇢",
                          Privacy: "◇",
                          Analytics: "▥",
                          Team: "♧",
                          Calendars: "▦",
                        } as Record<string, string>
                      )[name]
                    }
                  </span>
                  {name}
                </button>
              ))}
          </nav>
          <div className="sidebar-bottom">
            <div className="provider">
              <i />
              AI connection<small>{provider}</small>
            </div>
            <button
              className="text-button"
              onClick={() =>
                action(async () => {
                  await client.request("/v1/sessions/current", {
                    method: "DELETE",
                  });
                  client.token = "";
                  setToken("");
                  setProject("");
                  setAssistant("");
                })
              }
            >
              Sign out ↗
            </button>
          </div>
        </aside>
      )}
      <main className="main">
        {widget && (
          <nav aria-label="Widget navigation">
            <button onClick={() => setTab("Chat")}>Chat</button>
            <button onClick={() => setTab("Appointments")}>Appointments</button>
            <button onClick={() => setTab("Support")}>Support</button>
          </nav>
        )}
        <header>
          <div>
            <span className="eyebrow">
              {widget ? "ASSISTANT" : "YOUR ASSISTANT WORKSPACE"}
            </span>
            <h1>{widget ? (current?.name ?? "Assistant") : tab}</h1>
          </div>
          <div className="header-right">
            {writer && (
              <button
                className="text-button"
                onClick={() => setTab("Get started")}
              >
                Setup guide
              </button>
            )}
            {writer && project && !widget && (
              <button
                className="text-button"
                disabled={studio.busy}
                onClick={() => {
                  setCreateOpen(true);
                  setCopyAppearance(false);
                  setProfile(null);
                  setAssistantName("");
                  setTab("Builder");
                }}
              >
                ＋ New chatbot
              </button>
            )}
            <select
              disabled={studio.busy}
              aria-label="Assistant"
              value={assistant}
              onChange={(e) => {
                setCreateOpen(false);
                setAssistant(e.target.value);
              }}
            >
              {assistants.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </div>
        </header>
        {error && (
          <div role="alert" className="error">
            {error}
            <button aria-label="Dismiss error" onClick={() => setError("")}>
              ×
            </button>
          </div>
        )}
        {notice && (
          <div role="status" className="notice">
            {notice}
          </div>
        )}
        {writer &&
          project &&
          (!assistant || (tab === "Builder" && createOpen)) && (
            <section className="panel">
              <h2>
                {assistant
                  ? "Create a new chatbot"
                  : "Create your first assistant"}
              </h2>
              <p>
                Give it a name your customers will recognise. You can change
                this later.
              </p>
              <details>
                <summary>Import assistant profile</summary>
                <p className="muted">
                  Create a private draft from a downloaded configuration file.
                  No documents, AI keys or publishing permissions are imported.
                </p>
                <label>
                  Assistant profile (.json)
                  <input
                    type="file"
                    accept=".json,application/json"
                    disabled={studio.busy}
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      setProfile(file ? { file, project } : null);
                    }}
                  />
                </label>
                <button
                  disabled={
                    studio.busy || !profile || profile.project !== project
                  }
                  onClick={() => {
                    if (!profile || profile.project !== project) return;
                    void action(async () => {
                      if (profile.file.size > 50000)
                        throw new Error("Configuration exceeds 50 KB");
                      const imported = await client.request<Assistant>(
                        api("/runtime/import-profile"),
                        {
                          method: "POST",
                          body: JSON.stringify(
                            JSON.parse(await profile.file.text()),
                          ),
                        },
                      );
                      setAssistants((all) => [...all, imported]);
                      setAssistant(imported.id);
                      setCreateOpen(false);
                      setProfile(null);
                      studio.setNotice(
                        "Profile imported as a private draft. Upload sources and review publishing settings.",
                      );
                    });
                  }}
                >
                  Import private draft
                </button>
              </details>
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  void action(async () => {
                    const a = await client.request<Assistant>(
                      api("/assistants"),
                      {
                        method: "POST",
                        body: JSON.stringify({
                          name: assistantName.trim(),
                          ...(copyAppearance && assistant
                            ? { source_assistant_id: assistant }
                            : {}),
                        }),
                      },
                    );
                    setAssistants((old) => [...old, a]);
                    setAssistant(a.id);
                    setAssistantName("");
                    setCreateOpen(false);
                    setTab("Builder");
                  });
                }}
              >
                <label>
                  Assistant name
                  <input
                    value={assistantName}
                    onChange={(event) => setAssistantName(event.target.value)}
                    maxLength={100}
                    placeholder="For example, Acme support"
                    required
                  />
                </label>
                {assistant && (
                  <label className="check-label">
                    <input
                      type="checkbox"
                      checked={copyAppearance}
                      onChange={(e) => setCopyAppearance(e.target.checked)}
                    />{" "}
                    Copy the selected assistant’s appearance and settings (not
                    knowledge, credentials or public access)
                  </label>
                )}
                <button
                  className="primary"
                  disabled={studio.busy || !assistantName.trim()}
                >
                  Create assistant
                </button>
                {assistant && (
                  <button
                    type="button"
                    disabled={studio.busy}
                    onClick={() => setCreateOpen(false)}
                  >
                    Cancel
                  </button>
                )}
              </form>
            </section>
          )}
        {tab === "Overview" && <OverviewScreen studio={studio} />}
        {writer && assistant && tab === "Builder" && !createOpen && (
          <React.Suspense fallback={<p role="status">Opening your builder…</p>}>
            <BuilderScreen key={assistant} studio={studio} />
          </React.Suspense>
        )}
        {writer && tab === "Get started" && <SetupScreen studio={studio} />}
        {tab === "Knowledge" && <KnowledgeScreen studio={studio} />}
        {tab === "Chat" && <ChatScreen studio={studio} />}
        {tab === "Appointments" && <AppointmentsScreen studio={studio} />}
        {tab === "Tools" && <ToolsScreen studio={studio} />}
        {tab === "Integrate" && <IntegrateScreen studio={studio} />}
        {assistant && tab === "Settings" && (
          <>
            <ProviderSettings
              key={assistant + "-provider"}
              assistant={assistant}
              onChanged={() => void studio.refreshProvider()}
            />
            <Settings
              key={assistant}
              assistant={assistant}
              project={project}
              onChanged={() => void studio.refreshBranding()}
            />
          </>
        )}
        {assistant &&
          tab === "Runtime health" &&
          ["owner", "administrator"].includes(role) && (
            <React.Suspense
              fallback={<p role="status">Opening runtime health…</p>}
            >
              <RuntimeHealth
                key={assistant}
                assistant={assistant}
                onNavigate={setTab}
              />
            </React.Suspense>
          )}
        {project && tab === "Support" && (
          <Support key={project} project={project} />
        )}
        {project && tab === "Workflows" && (
          <React.Suspense
            fallback={<p role="status">Opening workflow editor…</p>}
          >
            <Workflows key={project} project={project} />
          </React.Suspense>
        )}
        {project && tab === "Privacy" && (
          <Privacy
            key={project}
            project={project}
            onErased={() => {
              studio.setMessages([]);
              studio.setConversation(undefined);
              studio.setBookings([]);
              studio.setOperation(null);
              studio.setSource(null);
              studio.setResults([]);
            }}
          />
        )}
        {project && tab === "Analytics" && (
          <Analytics key={project} project={project} />
        )}
        {project && tab === "Team" && <Team key={project} project={project} />}
        {project && tab === "Calendars" && (
          <Calendars
            key={project}
            project={project}
            onChanged={() => void studio.refreshServices()}
          />
        )}
        <footer>
          <span>◈ &nbsp; Assistant Studio</span>
          <span>Local first. Evidence always.</span>
        </footer>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
