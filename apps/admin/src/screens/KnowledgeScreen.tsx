import { useState } from "react";
import { type StudioState } from "../useStudio";
import { client } from "../model";
import { type Citation } from "../../../../packages/js-sdk/index";
export function KnowledgeScreen({
  studio,
  simple = false,
}: {
  studio: StudioState;
  simple?: boolean;
}) {
  const {
    assistant,
    setNotice,
    busy,
    docs,
    setMessages,
    setSource,
    debugQuery,
    setDebugQuery,
    results,
    setResults,
    bot,
    action,
    refreshDocs,
  } = studio;
  const { retrieval, setRetrieval } = studio;
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [progress, setProgress] = useState("");
  async function uploadFiles(files: File[]) {
    if (!files.length || !assistant || busy) return;
    await action(async () => {
      const failures: string[] = [];
      let accepted = 0;
      try {
        for (const [index, file] of files.entries()) {
          setProgress(
            `Uploading ${index + 1} of ${files.length}: ${file.name}`,
          );
          try {
            const data = new FormData();
            data.append("file", file);
            await client.request(bot("/documents"), {
              method: "POST",
              body: data,
            });
            accepted++;
          } catch (failure) {
            failures.push(
              `${file.name}: ${failure instanceof Error ? failure.message : "Upload failed"}`,
            );
          }
        }
        await refreshDocs();
        setNotice(
          `${accepted} of ${files.length} sources accepted. Processing continues in the background.`,
        );
        if (failures.length) throw new Error(failures.join("\n"));
      } finally {
        setProgress("");
      }
    });
  }
  return (
    <>
      <section className="panel">
        <div className="section-heading">
          <div>
            <h2>Approved knowledge</h2>
            <p className="muted">
              TXT, Markdown, CSV, DOCX and text PDFs · Up to 2 MB · No OCR
            </p>
          </div>
          <label className="upload">
            ＋ Add source
            <input
              aria-label="Upload source"
              disabled={busy || !assistant}
              type="file"
              accept=".txt,.md,.pdf,.csv,.docx"
              multiple
              onChange={(e) => {
                const files = Array.from(e.target.files ?? []);
                e.target.value = "";
                void uploadFiles(files);
              }}
            />
          </label>
        </div>
        {progress && <p role="status">{progress}</p>}
        <details>
          <summary>Write information or FAQs directly</summary>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              if (!title.trim() || !content.trim()) return;
              void uploadFiles([
                new File([content], title.trim().slice(0, 120) + ".txt", {
                  type: "text/plain",
                }),
              ]);
            }}
          >
            <label>
              Source title
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                maxLength={120}
                required
                placeholder="Business hours and FAQs"
              />
            </label>
            <label>
              Information
              <textarea
                value={content}
                onChange={(e) => setContent(e.target.value)}
                maxLength={100000}
                rows={7}
                required
                placeholder={
                  "Q: When are you open?\nA: Monday to Friday, 9 am to 5 pm."
                }
              />
            </label>
            <button
              disabled={busy || !assistant || !title.trim() || !content.trim()}
            >
              Add written source
            </button>
          </form>
        </details>
        {docs.length === 0 ? (
          <div className="empty">
            ▤<h3>Your assistant is ready to learn</h3>
            <p>Add service details, business hours or your FAQ.</p>
          </div>
        ) : (
          <div className="source-list">
            {docs.map((d) => (
              <article key={d.id}>
                <div className="file-icon">▤</div>
                <div className="grow">
                  <strong>{d.title}</strong>
                  <small>
                    {d.error || "Private to this assistant’s workspace"}
                  </small>
                </div>
                <span className={"badge " + d.status}>{d.status}</span>
                {d.status === "failed" && (
                  <button
                    disabled={busy}
                    onClick={() =>
                      void action(async () => {
                        await client.request(
                          bot("/documents/" + d.id + "/retry"),
                          { method: "POST" },
                        );
                        await refreshDocs();
                        setNotice("Source queued for another attempt.");
                      })
                    }
                  >
                    Retry
                  </button>
                )}
                <button
                  disabled={busy}
                  onClick={() => {
                    if (
                      !confirm(
                        "Remove this source and redact answers citing it?",
                      )
                    )
                      return;
                    void action(async () => {
                      await client.request(bot("/documents/" + d.id), {
                        method: "DELETE",
                      });
                      await refreshDocs();
                      setMessages([]);
                      setSource(null);
                      setResults([]);
                    });
                  }}
                >
                  Remove
                </button>
              </article>
            ))}
          </div>
        )}
      </section>
      {!simple && (
        <section className="panel">
          <h2>Test knowledge search</h2>
          <select
            aria-label="Debug retrieval method"
            value={retrieval}
            onChange={(e) => setRetrieval(e.target.value)}
          >
            <option value="lexical">Lexical</option>
            <option value="semantic">
              Semantic (local embeddings required)
            </option>
            <option value="hybrid">Hybrid (local embeddings required)</option>
          </select>
          <p className="muted">
            Lexical ranking scores describe search relevance, not answer
            confidence.
          </p>
          <form
            className="inline-form"
            onSubmit={(e) => {
              e.preventDefault();
              void action(async () =>
                setResults(
                  (
                    await client.request<{
                      items: (Citation & { score: number })[];
                    }>(
                      bot(
                        "/search?q=" +
                          encodeURIComponent(debugQuery) +
                          "&method=" +
                          retrieval,
                      ),
                    )
                  ).items,
                ),
              );
            }}
          >
            <input
              aria-label="Search knowledge"
              value={debugQuery}
              onChange={(e) => setDebugQuery(e.target.value)}
              placeholder="Search your sources…"
              required
            />
            <button disabled={busy}>Search passages</button>
          </form>
          {results.map((r) => (
            <article className="passage" key={r.chunk_id}>
              <strong>
                {r.title} · page {r.page}
              </strong>
              <span className="badge">Score {r.score}</span>
              <p>{r.text}</p>
            </article>
          ))}
        </section>
      )}
    </>
  );
}
