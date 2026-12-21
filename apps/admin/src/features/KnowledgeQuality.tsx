import { useState } from "react";
import { client } from "../model";
import { useResource, useTask, ErrorNotice } from "./shared";

type Case = { question: string; expected: string };
type Evaluation = {
  passed: number;
  total: number;
  method: string;
  results: (Case & { passed: boolean; sources: string[] })[];
};

export function KnowledgeQuality({ assistant }: { assistant: string }) {
  const root = `/v1/assistants/${assistant}`;
  const [version, setVersion] = useState(0);
  const health = useResource<{
    sources: Record<string, number>;
    helpful: number;
    not_helpful: number;
  }>(root + "/knowledge-health", version);
  const [cases, setCases] = useState<Case[]>([{ question: "", expected: "" }]);
  const [result, setResult] = useState<Evaluation>();
  const task = useTask();
  return (
    <section className="panel">
      <div className="section-heading">
        <h2>Knowledge health & testing</h2>
        <button onClick={() => setVersion((v) => v + 1)}>
          Refresh metrics
        </button>
      </div>
      <ErrorNotice error={task.error || health.error} />
      {health.data && (
        <div className="builder-counts">
          <span>
            <strong>{health.data.sources.ready ?? 0}</strong>Ready sources
          </span>
          <span>
            <strong>{health.data.sources.failed ?? 0}</strong>Failed sources
          </span>
          <span>
            <strong>{health.data.helpful}</strong>Helpful ratings
          </span>
          <span>
            <strong>{health.data.not_helpful}</strong>Not helpful ratings
          </span>
        </div>
      )}
      <h3>Test draft knowledge</h3>
      <p className="muted">
        Enter questions and an exact expected phrase. This checks retrieval
        against draft sources without calling a paid AI model. It is not a
        measure of generated-answer accuracy.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void task.task(async () => {
            setResult(
              await client.request(root + "/evaluate", {
                method: "POST",
                body: JSON.stringify({ cases }),
              }),
            );
          });
        }}
      >
        {cases.map((item, index) => (
          <div key={index} className="form-grid">
            <label>
              Test question {index + 1}
              <input
                required
                maxLength={500}
                value={item.question}
                onChange={(e) => {
                  setResult(undefined);
                  setCases((old) =>
                    old.map((c, i) =>
                      i === index ? { ...c, question: e.target.value } : c,
                    ),
                  );
                }}
              />
            </label>
            <label>
              Expected phrase {index + 1}
              <input
                required
                maxLength={200}
                value={item.expected}
                onChange={(e) => {
                  setResult(undefined);
                  setCases((old) =>
                    old.map((c, i) =>
                      i === index ? { ...c, expected: e.target.value } : c,
                    ),
                  );
                }}
              />
            </label>
          </div>
        ))}
        <div className="button-row">
          <button
            type="button"
            disabled={task.busy || cases.length >= 20}
            onClick={() =>
              setCases((old) => [...old, { question: "", expected: "" }])
            }
          >
            Add test case
          </button>
          <button
            type="button"
            disabled={task.busy || cases.length <= 1}
            onClick={() => {
              setResult(undefined);
              setCases((old) => old.slice(0, -1));
            }}
          >
            Remove last test
          </button>
          <button className="primary" disabled={task.busy}>
            Run knowledge tests
          </button>
        </div>
      </form>
      {result && (
        <div role="status">
          <h3>
            {result.passed} / {result.total} retrieval checks passed
          </h3>
          {result.results.map((item, index) => (
            <article className="passage" key={index}>
              <strong>
                {item.passed ? "Passed" : "Review needed"}: {item.question}
              </strong>
              <p>
                {item.sources.length
                  ? item.sources.join(", ")
                  : "No relevant source retrieved."}
              </p>
              {!item.passed && (
                <p>
                  Add or correct approved knowledge containing: {item.expected}
                </p>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
