import { useEffect, useState } from "react";
import { client } from "../model";
import { type StudioState } from "../useStudio";
import { downloadJson, useResource } from "../features/shared";
import { Team } from "../features/Team";
import { RuntimeSetup } from "../features/RuntimeSetup";

type Runtime = { url: string; required: boolean };
type LegacySource = {
  id: string;
  title: string;
  assistant: string;
  status: string;
};

export function RuntimeScreen({ studio }: { studio: StudioState }) {
  const {
    project,
    projects,
    setProject,
    action,
    busy,
    error,
    setNotice,
    notice,
    setToken,
    setAssistant,
  } = studio;
  const root = "/v1/projects/" + project;
  const [version, setVersion] = useState(0);
  const { data, error: loadError } = useResource<Runtime>(
    root + "/runtime",
    version,
  );
  const [url, setUrl] = useState("");
  const [showSources, setShowSources] = useState(false);
  const [showProfiles, setShowProfiles] = useState(false);
  const profiles = useResource<{ items: { id: string; name: string }[] }>(
    showProfiles ? root + "/runtime/legacy-profiles" : "",
  );
  const [showTeam, setShowTeam] = useState(false);
  const [sourcesVersion, setSourcesVersion] = useState(0);
  const sources = useResource<{ items: LegacySource[] }>(
    showSources ? root + "/runtime/legacy-sources" : "",
    sourcesVersion,
  );
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const admin = ["owner", "administrator"].includes(
    projects.find((p) => p.id === project)?.role ?? "",
  );
  useEffect(() => {
    if (data) setUrl(data.url);
  }, [data]);
  function signedOut() {
    client.token = "";
    setToken("");
    setProject("");
    setAssistant("");
  }
  async function download(source: LegacySource) {
    await action(async () => {
      // This request is same-origin. Never forward the platform token to the user's runtime.
      const response = await fetch(
        root + "/runtime/legacy-sources/" + encodeURIComponent(source.id),
        {
          headers: { Authorization: "Bearer " + client.token },
          credentials: "omit",
        },
      );
      if (!response.ok) throw new Error("Could not download the source.");
      const objectUrl = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = objectUrl;
      const encoded = response.headers
        .get("Content-Disposition")
        ?.split("filename*=UTF-8''")[1];
      link.download = encoded ? decodeURIComponent(encoded) : source.title;
      link.click();
      setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    });
  }
  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">◈ &nbsp; Studio</div>
        <div className="workspace">
          <label>
            Workspace
            <select
              aria-label="Project"
              disabled={busy}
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
          </label>
        </div>
        <nav>
          <button className="nav active" aria-current="page">
            Your infrastructure
          </button>
        </nav>
        <div className="sidebar-bottom">
          <button
            className="text-button"
            onClick={() =>
              void action(async () => {
                await client.request("/v1/sessions/current", {
                  method: "DELETE",
                });
                signedOut();
              })
            }
          >
            Sign out ↗
          </button>
        </div>
      </aside>
      <main className="main runtime-portal">
        <header>
          <div>
            <h1>Your infrastructure</h1>
            <p className="muted">
              Your chatbot runs in your own hosting environment, with your own
              database and AI credentials.
            </p>
          </div>
        </header>
        {(error || loadError) && (
          <p className="error" role="alert">
            {error || loadError}
          </p>
        )}
        {notice && <p role="status">{notice}</p>}
        <section className="panel">
          <h2>Connect your chatbot server</h2>
          <p>
            Install Assistant Studio on a server you control. Its visual
            builder, document processing, conversations and widgets run there.
            This account keeps only your workspace and server link.
          </p>
          <RuntimeSetup />
          <ol>
            <li>
              <a
                href="https://github.com/unnyanr11/universal-chatbot#ready-to-use-setup-recommended"
                target="_blank"
                rel="noopener noreferrer"
              >
                Install Universal Chatbot using the setup wizard
              </a>
              .
            </li>
            <li>
              Complete setup there using your own database, hosting and AI
              provider. Your runtime has its own login.
            </li>
            <li>
              Save its address below. Publish widgets from that server rather
              than this account portal.
            </li>
          </ol>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void action(async () => {
                await client.request(root + "/runtime", {
                  method: "PUT",
                  body: JSON.stringify({ url }),
                });
                setVersion((v) => v + 1);
                setNotice("Server address saved.");
              });
            }}
          >
            <label>
              Chatbot server address
              <input
                type="url"
                value={url}
                maxLength={300}
                placeholder="https://chat.yourbusiness.com"
                disabled={!admin || busy || !data}
                onChange={(e) => setUrl(e.target.value)}
              />
            </label>
            {admin && (
              <button className="primary" disabled={busy || !data}>
                Save server address
              </button>
            )}
          </form>
          {data?.url && (
            <p>
              <a
                className="primary"
                href={data.url}
                target="_blank"
                rel="noopener noreferrer"
              >
                Open your chatbot studio ↗
              </a>
            </p>
          )}
          <p className="muted">
            No credentials are required here. The address is a bookmark, not a
            verified connection or a proxy.
          </p>
        </section>
        {admin && (
          <section className="panel">
            <h2>Move your previous chatbot</h2>
            <p>
              Export a saved assistant profile, then choose Import assistant
              profile in your own studio. Website authorizations, credentials
              and documents are not included in the profile.
            </p>
            <button
              disabled={busy}
              onClick={() => setShowProfiles(!showProfiles)}
            >
              {showProfiles
                ? "Hide assistant profiles"
                : "Show assistant profiles"}
            </button>
            {profiles.error && <p className="error">{profiles.error}</p>}
            {showProfiles && profiles.data?.items.length === 0 && (
              <p>No previously configured assistants.</p>
            )}
            {showProfiles &&
              profiles.data?.items.map((profile) => (
                <article className="tool-row" key={profile.id}>
                  <div className="grow">
                    <strong>{profile.name}</strong>
                  </div>
                  <button
                    disabled={busy}
                    onClick={() =>
                      void action(async () => {
                        downloadJson(
                          "assistant-configuration.json",
                          await client.request(
                            root +
                              "/runtime/legacy-profiles/" +
                              encodeURIComponent(profile.id),
                          ),
                        );
                      })
                    }
                  >
                    Export profile
                  </button>
                </article>
              ))}
            <h3>Previously uploaded knowledge</h3>
            <p>
              Download existing sources to import into your own studio. After
              verifying the import, you can remove the old copies. Nothing is
              automatically deleted.
            </p>
            <button
              disabled={busy}
              onClick={() => setShowSources(!showSources)}
            >
              {showSources ? "Hide sources" : "Show existing sources"}
            </button>
            {sources.error && <p className="error">{sources.error}</p>}
            {showSources && sources.data?.items.length === 0 && (
              <p>No previously stored sources.</p>
            )}
            {showSources &&
              sources.data?.items.map((source) => (
                <article className="tool-row" key={source.id}>
                  <div className="grow">
                    <strong>{source.title}</strong>
                    <small>
                      {source.assistant} · {source.status}
                    </small>
                  </div>
                  <button disabled={busy} onClick={() => void download(source)}>
                    Download
                  </button>
                  <button
                    disabled={busy}
                    onClick={() => {
                      if (
                        confirm(
                          "Permanently remove this old source and redact answers citing it?",
                        )
                      )
                        void action(async () => {
                          await client.request(
                            root +
                              "/runtime/legacy-sources/" +
                              encodeURIComponent(source.id),
                            { method: "DELETE" },
                          );
                          setSourcesVersion((v) => v + 1);
                        });
                    }}
                  >
                    Remove old copy
                  </button>
                </article>
              ))}
            <button onClick={() => setShowTeam(!showTeam)}>
              {showTeam ? "Hide team" : "Manage workspace team"}
            </button>
          </section>
        )}
        {admin && showTeam && <Team project={project} />}
        <section className="panel">
          <h2>Account and privacy</h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void action(async () => {
                await client.request("/v1/me/password", {
                  method: "POST",
                  body: JSON.stringify({
                    current_password: currentPassword,
                    new_password: newPassword,
                  }),
                });
                setCurrentPassword("");
                setNewPassword("");
                signedOut();
              });
            }}
          >
            <label>
              Current password
              <input
                required
                type="password"
                autoComplete="current-password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
              />
            </label>
            <label>
              New password
              <input
                required
                type="password"
                minLength={16}
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </label>
            <button disabled={busy}>Change password</button>
          </form>
          <button
            disabled={busy}
            onClick={() =>
              void action(async () => {
                downloadJson(
                  "workspace-data.json",
                  await client.request(root + "/my-data"),
                );
              })
            }
          >
            Export my old workspace activity
          </button>
          <details>
            <summary>Erase my old workspace activity</summary>
            <p>
              This erases your eligible activity stored here, not your account,
              shared sources, or the data on your own server.
            </p>
            <label>
              Type DELETE MY WORKSPACE DATA
              <input
                value={confirmation}
                onChange={(e) => setConfirmation(e.target.value)}
              />
            </label>
            <button
              disabled={busy || confirmation !== "DELETE MY WORKSPACE DATA"}
              onClick={() =>
                void action(async () => {
                  await client.request(root + "/my-data", {
                    method: "DELETE",
                    body: JSON.stringify({ confirmation }),
                  });
                  setConfirmation("");
                  setNotice("Your old workspace activity was erased.");
                })
              }
            >
              Erase activity
            </button>
          </details>
        </section>
      </main>
    </div>
  );
}
