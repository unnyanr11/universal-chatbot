import { useEffect, useState } from "react";
import { client } from "../model";
import { type StudioState } from "../useStudio";
import { type Config, type SettingsRecord } from "../features/Settings";
import { ErrorNotice, useResource, useTask } from "../features/shared";
import { ProviderSettings } from "../features/ProviderSettings";
import { Onboarding } from "../features/Onboarding";
import { Installation } from "../features/Installation";
import { LanguageSettings } from "../features/Languages";
import { KnowledgeScreen } from "./KnowledgeScreen";

const steps = ["Design", "Knowledge", "Try it", "Publish", "Share"] as const;
type Template = Pick<
  Config,
  "name" | "description" | "welcome_message" | "suggested_questions"
> & { id: string };
const palette = ["#1e5548", "#2456a6", "#6d3c91", "#a44d2a", "#27354b"];
const split = (value: string) =>
  value.split("\n").filter((line) => line.trim());
const hosts = (value: string) =>
  Array.from(
    new Set(
      split(value).map((line) => {
        const url = new URL(
          line.includes("://") ? line.trim() : "https://" + line.trim(),
        );
        if (
          !["https:", "http:"].includes(url.protocol) ||
          url.username ||
          url.password ||
          !/^[a-z0-9.-]+(?::[0-9]{1,5})?$/i.test(url.host)
        )
          throw new Error("Enter a valid website address.");
        return url.host.toLowerCase();
      }),
    ),
  );

export function BuilderScreen({ studio }: { studio: StudioState }) {
  const root = studio.bot("");
  const [draftTick, setDraftTick] = useState(0);
  const initial = useResource<SettingsRecord>(
    root + "/configuration",
    draftTick,
  );
  const templates = useResource<{ items: Template[] }>(
    "/v1/assistant-templates",
  );
  const [record, setRecord] = useState<SettingsRecord>();
  const [draft, setDraft] = useState<Config>();
  const [domainText, setDomainText] = useState("");
  const progressKey = "builder-step:" + studio.assistant;
  const [step, setStep] = useState(() => {
    try {
      const saved = Number(sessionStorage.getItem(progressKey) || 0);
      return Number.isInteger(saved) && saved >= 0 && saved <= 4 ? saved : 0;
    } catch {
      return 0;
    }
  });
  useEffect(() => {
    try {
      sessionStorage.setItem(progressKey, String(step));
    } catch {
      /* storage unavailable */
    }
  }, [step, progressKey]);
  const [reviewed, setReviewed] = useState(false);
  const [previewUrl, setPreviewUrl] = useState("");
  const [notice, setNotice] = useState("");
  const [refresh, setRefresh] = useState(0);
  const integration = useResource<{ enabled: boolean; published: boolean }>(
    step === 3 ? root + "/integration" : "",
    refresh,
  );
  const job = useTask();
  const ready = studio.docs.filter((doc) => doc.status === "ready");
  const pending = studio.docs.filter((doc) =>
    ["queued", "processing", "running"].includes(doc.status),
  );
  const failed = studio.docs.filter((doc) => doc.status === "failed");
  const readyKey = ready
    .map((doc) => doc.id)
    .sort()
    .join(",");
  useEffect(() => setReviewed(false), [readyKey, step]);
  useEffect(() => {
    if (initial.data) {
      setRecord(initial.data);
      if (!initial.data.published_version)
        setStep((current) => (current === 4 ? 3 : current));
      setDraft(initial.data.configuration);
      setDomainText(initial.data.configuration.allowed_domains.join("\n"));
    }
  }, [initial.data]);
  if (!draft || !record)
    return (
      <section className="panel">
        <ErrorNotice error={initial.error} />
        {!initial.error && <p role="status">Opening your builder…</p>}
      </section>
    );
  const dirty =
    JSON.stringify(draft) !== JSON.stringify(record.configuration) ||
    domainText !== record.configuration.allowed_domains.join("\n");
  const blocked = job.busy || studio.busy || !initial.data;
  function change<K extends keyof Config>(key: K, value: Config[K]) {
    setDraft((old) => old && { ...old, [key]: value });
    setNotice("");
  }
  async function save() {
    if (!draft || !record) return;
    const configuration = {
      ...draft,
      name: draft.name.trim(),
      suggested_questions: draft.suggested_questions
        .map((q) => q.trim())
        .filter(Boolean),
      allowed_domains: hosts(domainText),
    };
    if (!configuration.name) throw new Error("Give your assistant a name.");
    if (configuration.allowed_domains.length > 20)
      throw new Error("Add no more than 20 website addresses.");
    if (configuration.suggested_questions.some((q) => q.length > 200))
      throw new Error("Keep suggested questions under 200 characters each.");
    if (!dirty && record.revision > 0) return;
    const next = await client.request<SettingsRecord>(root + "/configuration", {
      method: "PUT",
      body: JSON.stringify({ revision: record.revision, configuration }),
    });
    setRecord(next);
    setDraft(next.configuration);
    setDomainText(next.configuration.allowed_domains.join("\n"));
    setPreviewUrl("");
    setNotice("Draft saved.");
    void studio.refreshBranding().catch(() => {});
  }
  function navigate(next: number) {
    if (blocked || next === step) return;
    void job.task(async () => {
      if (step === 0) await save();
      if (next >= 3 && dirty && step !== 0)
        throw new Error("Save your appearance changes first.");
      if (next === 4 && !record?.published_version)
        throw new Error("Publish your assistant first.");
      setNotice("");
      setStep(next);
    });
  }
  const live = Boolean(integration.data?.published && integration.data.enabled);
  return (
    <div className="builder">
      <section className="panel builder-header">
        <div className="section-heading">
          <div>
            <h2>Build your chatbot</h2>
            <p className="muted">
              Design it, teach it, test it, then share it.
            </p>
          </div>
          <span className="badge">
            {record.published_version
              ? `Published v${record.published_version}`
              : "Private draft"}
          </span>
        </div>
        <nav className="builder-steps" aria-label="Builder steps">
          {steps.map((title, index) => (
            <button
              key={title}
              aria-current={index === step ? "step" : undefined}
              className={index === step ? "current" : ""}
              disabled={
                blocked ||
                index > step + 1 ||
                (index === 4 && !record.published_version)
              }
              onClick={() => navigate(index)}
            >
              <span>{index + 1}</span>
              {title}
            </button>
          ))}
        </nav>
      </section>
      <ErrorNotice error={job.error || integration.error || initial.error} />
      {(job.error || initial.error) && (
        <button
          disabled={job.busy}
          onClick={() => {
            if (
              dirty &&
              !confirm(
                "Discard unsaved appearance edits and reload the saved draft?",
              )
            )
              return;
            setPreviewUrl("");
            setReviewed(false);
            setDraftTick((value) => value + 1);
            setStep(0);
          }}
        >
          Reload saved draft
        </button>
      )}
      {notice && (
        <p role="status" className="notice">
          {notice}
        </p>
      )}
      {step === 0 && (
        <div className="builder-design">
          <section className="panel builder-form">
            <h2>Make it yours</h2>
            <p>
              Start with a template or customise the current assistant.
              Templates only change the draft text.
            </p>
            <ErrorNotice error={templates.error} />
            <div className="builder-templates">
              {templates.data?.items.map((template) => (
                <button
                  disabled={blocked}
                  key={template.id}
                  onClick={() => {
                    setDraft({
                      ...draft,
                      description: template.description,
                      welcome_message: template.welcome_message,
                      suggested_questions: template.suggested_questions,
                    });
                    setNotice(
                      `${template.name} template applied to your draft.`,
                    );
                  }}
                >
                  <strong>{template.name}</strong>
                  <small>{template.description}</small>
                </button>
              ))}
            </div>
            <fieldset disabled={blocked} className="builder-fields">
              <label>
                Assistant name
                <input
                  maxLength={100}
                  value={draft.name}
                  onChange={(e) => change("name", e.target.value)}
                  required
                />
              </label>
              <label>
                Welcome message
                <textarea
                  rows={2}
                  maxLength={1000}
                  value={draft.welcome_message}
                  onChange={(e) => change("welcome_message", e.target.value)}
                />
              </label>
              <label>
                What should your assistant help with?
                <textarea
                  rows={3}
                  maxLength={1000}
                  value={draft.description}
                  onChange={(e) => change("description", e.target.value)}
                />
              </label>
              <div className="form-grid">
                <label>
                  Answer style
                  <select
                    value={draft.tone}
                    onChange={(e) => change("tone", e.target.value)}
                  >
                    <option value="friendly">Friendly</option>
                    <option value="formal">Professional</option>
                    <option value="concise">Short and direct</option>
                  </select>
                </label>
                <label>
                  Text style
                  <select
                    value={draft.font_family || "system-ui"}
                    onChange={(e) => change("font_family", e.target.value)}
                  >
                    <option>system-ui</option>
                    <option>arial</option>
                    <option>georgia</option>
                    <option>verdana</option>
                  </select>
                </label>
              </div>
              <LanguageSettings
                values={draft.languages}
                onChange={(languages) => change("languages", languages)}
              />
              <label>
                Brand colour
                <input
                  type="color"
                  value={draft.color}
                  onChange={(e) => change("color", e.target.value)}
                />
              </label>
              <div className="builder-swatches">
                {palette.map((color) => (
                  <button
                    key={color}
                    type="button"
                    aria-label={`Choose colour ${color}`}
                    aria-pressed={draft.color === color}
                    style={{ background: color }}
                    onClick={() => change("color", color)}
                  />
                ))}
              </div>
              <label>
                Suggested questions (one per line, up to six)
                <textarea
                  rows={4}
                  value={draft.suggested_questions.join("\n")}
                  onChange={(e) =>
                    change(
                      "suggested_questions",
                      e.target.value.split("\n").slice(0, 6),
                    )
                  }
                />
              </label>
              <label>
                Websites where the chatbot may appear (optional)
                <textarea
                  rows={2}
                  value={domainText}
                  onChange={(e) => setDomainText(e.target.value)}
                  placeholder="https://yourbusiness.com"
                />
                <small>
                  Enter one website address per line. A direct chat link does
                  not need a website.
                </small>
              </label>
            </fieldset>
            <button
              disabled={blocked || !dirty}
              onClick={() => void job.task(save)}
            >
              Save draft
            </button>
            {dirty && (
              <p className="fine">Changes will be saved when you continue.</p>
            )}
          </section>
          <aside className="panel builder-preview">
            <h2>Live appearance</h2>
            <p className="fine">
              Visual preview only. Test real answers in the Try it step.
            </p>
            <div
              className="builder-phone"
              style={{ fontFamily: draft.font_family || "system-ui" }}
            >
              <header style={{ background: draft.color }}>
                <strong>{draft.name || "Your assistant"}</strong>
                <small>Assistant</small>
              </header>
              <div className="builder-preview-body">
                <p>{draft.welcome_message || "How can I help?"}</p>
                {draft.suggested_questions.filter(Boolean).map((q, i) => (
                  <span key={i}>{q}</span>
                ))}
              </div>
              <div className="builder-preview-input">
                Type a message… <span aria-hidden="true">➜</span>
              </div>
            </div>
          </aside>
        </div>
      )}
      {step === 1 && (
        <>
          <section className="panel">
            <h2>Teach your assistant</h2>
            <p>
              Upload documents, write information, or review a website page.
              Your assistant searches approved content; it does not retrain the
              AI model.
            </p>
            <div className="builder-counts">
              <span>
                <strong>{ready.length}</strong> ready
              </span>
              <span>
                <strong>{pending.length}</strong> preparing
              </span>
              <span>
                <strong>{failed.length}</strong> failed
              </span>
            </div>
          </section>
          <KnowledgeScreen studio={studio} simple />
          <Onboarding
            assistant={studio.assistant}
            websiteOnly
            onChanged={() => {
              void studio.refreshDocs();
            }}
          />
        </>
      )}
      {step === 2 && (
        <>
          <section className="panel">
            <h2>Try your private chatbot</h2>
            <p>
              Ask real questions and check the answers. This preview includes
              saved draft knowledge. It expires after ten minutes and cannot
              create real bookings or enquiries.
            </p>
            {pending.length > 0 && (
              <p className="notice">
                Some sources are still being prepared. Wait for them before
                testing those answers.
              </p>
            )}
            <button
              className="primary"
              disabled={blocked}
              onClick={() =>
                void job.task(async () => {
                  const response = await client.request<{
                    access_token: string;
                  }>(root + "/preview", { method: "POST" });
                  setPreviewUrl(
                    `/chat.html?assistant=${encodeURIComponent(studio.assistant)}#session=${encodeURIComponent(response.access_token)}`,
                  );
                })
              }
            >
              {previewUrl ? "Start a fresh test" : "Start private test"}
            </button>
            {previewUrl && (
              <iframe
                key={previewUrl}
                className="builder-test"
                title="Private chatbot test"
                src={previewUrl}
                referrerPolicy="no-referrer"
                sandbox="allow-scripts allow-same-origin allow-forms"
              />
            )}
          </section>
          <details className="panel">
            <summary>Optional: connect an AI service</summary>
            <ProviderSettings
              assistant={studio.assistant}
              onChanged={() => {
                setPreviewUrl("");
                void studio.refreshProvider().catch(() => {});
              }}
            />
          </details>
        </>
      )}
      {step === 3 && (
        <section className="panel">
          <h2>Review before publishing</h2>
          <p>
            Publishing updates the saved content for existing visitors. Enabling
            guest access is a separate step.
          </p>
          <dl className="builder-review">
            <dt>Assistant</dt>
            <dd>{record.configuration.name}</dd>
            <dt>Approved sources</dt>
            <dd>{ready.length} ready</dd>
            <dt>Websites</dt>
            <dd>
              {record.configuration.allowed_domains.join(", ") ||
                "Direct chat link only"}
            </dd>
            <dt>Public access</dt>
            <dd>
              {integration.data ? (live ? "Enabled" : "Disabled") : "Checking…"}
            </dd>
          </dl>
          {ready.length > 0 && (
            <ul className="builder-review-list">
              {ready.map((doc) => (
                <li key={doc.id}>{doc.title}</li>
              ))}
            </ul>
          )}
          {pending.length > 0 && (
            <p className="error">
              Wait for preparation to finish before publishing.
            </p>
          )}
          {failed.length > 0 && (
            <p className="notice">
              {failed.length} failed sources will not be included. Return to
              Knowledge to retry or remove them.
            </p>
          )}
          {!ready.length && (
            <p className="notice">
              There are no ready sources. Your assistant may be unable to answer
              business questions.
            </p>
          )}
          <label className="builder-check">
            <input
              type="checkbox"
              checked={reviewed}
              onChange={(e) => setReviewed(e.target.checked)}
              disabled={blocked}
            />{" "}
            I have reviewed the saved appearance and approved sources and want
            to publish them.
          </label>
          <div className="button-row">
            <button
              className="primary"
              disabled={
                blocked ||
                !reviewed ||
                pending.length > 0 ||
                dirty ||
                !record.revision
              }
              onClick={() =>
                void job.task(async () => {
                  const result = await client.request<SettingsRecord>(
                    root + "/publish",
                    {
                      method: "POST",
                      body: JSON.stringify({
                        revision: record.revision,
                        expected_document_ids: ready.map((doc) => doc.id),
                      }),
                    },
                  );
                  setRecord(result);
                  setRefresh((value) => value + 1);
                  setStep(4);
                  setNotice(
                    `Version ${result.published_version} published. Choose how to share it below.`,
                  );
                  void studio.refreshBranding().catch(() => {});
                })
              }
            >
              Publish approved chatbot
            </button>
            <button
              disabled={blocked}
              onClick={() => void job.task(studio.refreshDocs)}
            >
              Refresh source list
            </button>
          </div>
        </section>
      )}
      {step === 4 && (
        <Installation
          assistant={studio.assistant}
          simple
          brandColor={record.configuration.color}
        />
      )}
      <section className="panel builder-footer">
        <button
          disabled={blocked || step === 0}
          onClick={() => navigate(step - 1)}
        >
          Back
        </button>
        <span className="muted">
          Step {step + 1} of {steps.length}
        </span>
        {step < 3 ? (
          <button
            className="primary"
            disabled={blocked}
            onClick={() => navigate(step + 1)}
          >
            {step === 0 ? "Save & continue" : "Continue"}
          </button>
        ) : step === 4 ? (
          <button onClick={() => studio.setTab("Overview")}>Finish</button>
        ) : (
          <span />
        )}
      </section>
    </div>
  );
}
