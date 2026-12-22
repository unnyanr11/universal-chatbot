import { useState } from "react";
import { ErrorNotice, useResource } from "./shared";

type Gap = {
  question: string;
  occurrences: number;
  no_sources: number;
  faq_conflict: number;
  not_helpful: number;
};

export function KnowledgeGaps({
  assistant,
  upload,
  disabled,
}: {
  assistant: string;
  upload: (files: File[]) => Promise<number[]>;
  disabled: boolean;
}) {
  const [loaded, setLoaded] = useState(false);
  const [version, setVersion] = useState(0);
  const [question, setQuestion] = useState("");
  const [editing, setEditing] = useState(false);
  const [answer, setAnswer] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const gaps = useResource<{
    items: Gap[];
    sampled: number;
    truncated: boolean;
  }>(loaded ? `/v1/assistants/${assistant}/knowledge-gaps` : "", version);
  const valid =
    question.trim().length > 0 &&
    question.length <= 300 &&
    !/[\r\n]/.test(question) &&
    answer.trim().length > 0 &&
    question.length + answer.length + 19 <= 1000;
  async function save() {
    if (!valid || disabled || saving) return;
    setSaving(true);
    setNotice("");
    try {
      const indices = await upload([
        new File(
          [`Question: ${question.trim()}\nAnswer: ${answer.trim()}`],
          "FAQ - " + question.trim().slice(0, 100) + ".txt",
          { type: "text/plain" },
        ),
      ]);
      if (indices.length) {
        setEditing(false);
        setQuestion("");
        setAnswer("");
        setNotice(
          "FAQ accepted for indexing. Review the source and publish when ready.",
        );
      } else {
        setNotice("FAQ was not accepted. Review the upload error and retry.");
      }
    } catch {
      setNotice("FAQ was not accepted. Review the upload error and retry.");
    } finally {
      setSaving(false);
    }
  }
  return (
    <section className="panel">
      <div className="section-heading">
        <h2>Questions that need better answers</h2>
        <button
          disabled={disabled || saving}
          onClick={() => {
            setLoaded(true);
            setVersion((v) => v + 1);
          }}
        >
          {loaded ? "Refresh knowledge gaps" : "Find knowledge gaps"}
        </button>
      </div>
      <p className="muted">
        Review the last 30 days of questions visitors explicitly shared for
        improvement. Missing sources, conflicting FAQs and negative ratings are
        useful signals, not proof that an answer is wrong. No AI analysis is
        used.
      </p>
      <ErrorNotice error={gaps.error} />
      {loaded && !gaps.data && !gaps.error && (
        <p role="status">Finding gaps…</p>
      )}
      {gaps.data && (
        <>
          <p className="fine">
            {gaps.data.sampled} matching reports reviewed.
            {gaps.data.truncated &&
              " Showing the highest-frequency groups in the bounded recent sample."}
          </p>
          {!gaps.data.items.length && <p>No shared knowledge gaps found.</p>}
          <div className="source-list">
            {gaps.data.items.map((gap) => (
              <article key={gap.question}>
                <div className="grow">
                  <strong>{gap.question}</strong>
                  <small>
                    {gap.occurrences} reports · {gap.no_sources} missing sources
                    · {gap.faq_conflict} FAQ conflicts · {gap.not_helpful} not
                    helpful
                  </small>
                </div>
                <button
                  disabled={disabled || saving}
                  onClick={() => {
                    setEditing(true);
                    setQuestion(gap.question.replace(/\s+/g, " "));
                    setAnswer("");
                    setNotice("");
                  }}
                >
                  Create FAQ
                </button>
              </article>
            ))}
          </div>
        </>
      )}
      {editing && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <h3>Write an approved answer</h3>
          <p className="fine">
            Review the question and remove private details before adding it to
            public knowledge. The report is historical; publishing a FAQ does
            not erase it.
          </p>
          <label>
            Draft FAQ question
            <input
              maxLength={300}
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              disabled={saving}
            />
          </label>
          <label>
            Draft FAQ answer
            <textarea
              maxLength={981}
              value={answer}
              onChange={(event) => setAnswer(event.target.value)}
              disabled={saving}
            />
          </label>
          <div className="button-row">
            <button className="primary" disabled={!valid || disabled || saving}>
              Add FAQ to draft
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={() => {
                setEditing(false);
                setQuestion("");
                setAnswer("");
              }}
            >
              Cancel
            </button>
          </div>
        </form>
      )}
      {notice && <p role="status">{notice}</p>}
    </section>
  );
}
