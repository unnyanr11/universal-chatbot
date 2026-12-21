import { useEffect, useState } from "react";
import { client } from "../model";
import { ErrorNotice, useResource, useTask } from "./shared";
type Integration = {
  revision: number;
  enabled: boolean;
  lead_capture: boolean;
  support_enabled: boolean;
  bookings_enabled: boolean;
  daily_limit: number;
  published: boolean;
  has_identity_secret: boolean;
};
const platforms = {
  link: {
    name: "Share a link / mobile app",
    instructions:
      "Share this URL in email, a QR code, your app, or open it in an in-app browser. No code needed.",
  },
  html: {
    name: "HTML / custom website",
    instructions:
      "Paste the snippet before the closing body tag on your website. Save and publish your website.",
  },
  wordpress: {
    name: "WordPress",
    instructions:
      "Download the plugin, then open Plugins → Add New → Upload Plugin in WordPress. Activate it and configure the assistant URL and ID.",
  },
  shopify: {
    name: "Shopify",
    instructions:
      "Use your theme’s custom liquid section or theme code editor to add the snippet. Preview your theme before publishing.",
  },
  wix: {
    name: "Wix / Squarespace",
    instructions:
      "Use your website builder’s custom code or code injection settings, if your plan supports them. Otherwise link to the shareable chat page.",
  },
  react: {
    name: "React / Next.js / other apps",
    instructions:
      "Load the widget script once on the client, or open the share link from your app. For an authenticated custom UI, see the developer integration below.",
  },
};
type Platform = keyof typeof platforms;
export function Installation({
  assistant,
  simple = false,
  brandColor = "#1e5548",
}: {
  assistant: string;
  simple?: boolean;
  brandColor?: string;
}) {
  const root = `/v1/assistants/${assistant}`;
  const [tick, setTick] = useState(0),
    [draft, setDraft] = useState<Integration>();
  const data = useResource<Integration>(root + "/integration", tick);
  const [platform, setPlatform] = useState<Platform>("link");
  const [label, setLabel] = useState("Chat with us");
  const [color, setColor] = useState(brandColor);
  const [position, setPosition] = useState("right");
  const [host, setHost] = useState("");
  const [check, setCheck] = useState<Record<string, unknown>>();
  const [secret, setSecret] = useState("");
  const [notice, setNotice] = useState("");
  const job = useTask();
  useEffect(() => setDraft(data.data), [data.data]);
  const shareUrl = new URL("/chat.html", location.origin);
  shareUrl.searchParams.set("assistant", assistant);
  const escape = (value: string) =>
    value
      .replaceAll("&", "&amp;")
      .replaceAll('"', "&quot;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;");
  const isLive = Boolean(data.data?.published && data.data.enabled);
  const changed = JSON.stringify(draft) !== JSON.stringify(data.data);
  const snippet = `<script defer src="${location.origin}/widget-loader.js" data-public="1" data-assistant="${escape(assistant)}" data-label="${escape(label)}" data-color="${color}" data-position="${position}"></script>`;
  return (
    <section className="panel">
      <h2>Publish and install</h2>
      <ErrorNotice error={job.error || data.error} />
      {draft && (
        <>
          <p>
            {draft.published
              ? simple
                ? "Your saved version is published. Enable public chat below, then share its link or install the widget."
                : "Published content is available. Allow your website host in Settings and publish again after changing it."
              : "Save and publish approved content in Settings before enabling public chat."}
          </p>
          <p>
            {isLive ? "Public chat is live." : "Public chat is not enabled."}
          </p>
          <label className="check-label">
            <input
              type="checkbox"
              disabled={job.busy}
              checked={draft.enabled}
              onChange={(event) =>
                setDraft({ ...draft, enabled: event.target.checked })
              }
            />{" "}
            Enable public guest chat
          </label>
          <details open={!simple}>
            <summary>Optional visitor features and usage limit</summary>
            <label>
              <input
                type="checkbox"
                checked={draft.lead_capture}
                onChange={(event) =>
                  setDraft({ ...draft, lead_capture: event.target.checked })
                }
              />{" "}
              Offer enquiry capture with visitor consent
            </label>
            <label>
              <input
                type="checkbox"
                checked={draft.support_enabled}
                onChange={(event) =>
                  setDraft({ ...draft, support_enabled: event.target.checked })
                }
              />{" "}
              Offer human support handoff
            </label>
            <label>
              <input
                type="checkbox"
                checked={draft.bookings_enabled}
                onChange={(event) =>
                  setDraft({ ...draft, bookings_enabled: event.target.checked })
                }
              />{" "}
              Offer appointments with verified customer identity
            </label>
            <label>
              Daily public-message limit (UTC)
              <input
                type="number"
                min={1}
                max={10000}
                value={draft.daily_limit}
                onChange={(event) =>
                  setDraft({
                    ...draft,
                    daily_limit: Number(event.target.value),
                  })
                }
              />
            </label>
          </details>
          <button
            disabled={job.busy || !changed}
            onClick={() =>
              job.task(async () => {
                await client.request(root + "/integration", {
                  method: "PUT",
                  body: JSON.stringify({
                    revision: draft.revision,
                    enabled: draft.enabled,
                    lead_capture: draft.lead_capture,
                    support_enabled: draft.support_enabled,
                    bookings_enabled: draft.bookings_enabled,
                    daily_limit: draft.daily_limit,
                  }),
                });
                setTick((value) => value + 1);
                setNotice(
                  "Integration saved. Existing public sessions must reconnect after a change.",
                );
              })
            }
          >
            Save public integration
          </button>
        </>
      )}
      <h3>Choose where to install</h3>
      <label>
        Platform
        <select
          aria-label="Platform"
          value={platform}
          onChange={(event) => setPlatform(event.target.value as Platform)}
        >
          {Object.entries(platforms).map(([id, item]) => (
            <option key={id} value={id}>
              {item.name}
            </option>
          ))}
        </select>
      </label>
      <p>{platforms[platform].instructions}</p>
      {platform === "wordpress" && (
        <p>
          <a href="/v1/downloads/wordpress">Download WordPress plugin</a>
        </p>
      )}
      {platform !== "link" && platform !== "wordpress" && (
        <>
          <div className="button-row">
            <label>
              Chat button text
              <input
                value={label}
                maxLength={40}
                onChange={(event) => setLabel(event.target.value)}
              />
            </label>
            <label>
              Button colour
              <input
                type="color"
                value={color}
                onChange={(event) => setColor(event.target.value)}
              />
            </label>
            <label>
              Button position
              <select
                value={position}
                onChange={(event) => setPosition(event.target.value)}
              >
                <option value="right">Bottom right</option>
                <option value="left">Bottom left</option>
              </select>
            </label>
          </div>
          <button
            type="button"
            style={{ backgroundColor: color, color: "white" }}
            disabled
          >
            {label || "Chat with us"}
          </button>
          <pre>{snippet}</pre>
          <button
            onClick={() =>
              job.task(async () => {
                await navigator.clipboard.writeText(snippet);
                setNotice("Public embed code copied.");
              })
            }
          >
            Copy public embed code
          </button>
        </>
      )}
      <label>
        Shareable chat link
        <input
          readOnly
          value={shareUrl.href}
          onFocus={(event) => event.target.select()}
        />
      </label>
      <div className="button-row">
        <button
          onClick={() =>
            job.task(async () => {
              await navigator.clipboard.writeText(shareUrl.href);
              setNotice("Chat link copied.");
            })
          }
        >
          Copy chat link
        </button>
        <a href={shareUrl.href} target="_blank" rel="noopener noreferrer">
          Open shareable chat page
        </a>
      </div>
      {!isLive && (
        <p className="muted">
          The live chat will become available once you publish your assistant
          and save guest chat as enabled.
        </p>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void job.task(async () => {
            setCheck(
              await client.request(root + "/installation-check", {
                method: "POST",
                body: JSON.stringify({
                  url: host,
                  app_origin: location.origin,
                }),
              }),
            );
          });
        }}
      >
        <label>
          Installed website page
          <input
            type="url"
            value={host}
            onChange={(event) => setHost(event.target.value)}
            required
          />
        </label>
        <button disabled={job.busy}>Verify website installation</button>
      </form>
      {check && (
        <div role="status">
          <p>
            Script: {check.script_detected ? "detected" : "not detected"} ·
            Domain: {check.domain_allowed ? "allowed" : "not allowed"} · Public
            chat: {check.public_enabled ? "enabled" : "disabled"}
          </p>
          <p>{String(check.note)}</p>
        </div>
      )}
      <details>
        <summary>Signed customer identity</summary>
        <p>
          Guests can ask questions and contact support. Verified website
          identity is required for booking and private appointment access. Your
          backend signs a short-lived assertion; the signing secret must never
          appear in HTML, browser bundles or WordPress options. See the
          signed-identity example in the repository.
        </p>
        <button
          disabled={job.busy}
          onClick={() =>
            job.task(async () => {
              const result = await client.request<{ secret: string }>(
                root + "/identity-secret",
                { method: "POST" },
              );
              setSecret(result.secret);
              setTick((value) => value + 1);
            })
          }
        >
          Create or rotate identity signing secret
        </button>
        {secret && (
          <>
            <p>
              Shown once. Save on your backend; rotating invalidates existing
              public sessions.
            </p>
            <code>{secret}</code>
            <button onClick={() => setSecret("")}>Hide signing secret</button>
          </>
        )}
      </details>
      <details>
        <summary>React and API integration</summary>
        <pre>{`// Use an application session token, never an AI provider key.\n<AssistantChat assistantId="${assistant}" token={sessionToken} mode="model" />\n\nPOST /v1/public/assistants/${assistant}/sessions\nPOST /v1/assistants/${assistant}/chat`}</pre>
        <p>
          For external sites use the iframe widget. Direct browser API requests
          are same-origin by default; use your own backend proxy for a
          cross-origin custom UI.
        </p>
      </details>
      {notice && <p role="status">{notice}</p>}
    </section>
  );
}
