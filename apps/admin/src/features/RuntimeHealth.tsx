import { useState } from "react";
import { client } from "../model";
import { ErrorNotice, useResource, useTask } from "./shared";

type Snapshot = {
  checked_at: number;
  guard_enabled: boolean;
  resources: {
    available_memory_mib: number | null;
    memory_limit_mib: number | null;
    cpu_pressure_percent: number | null;
    busy: boolean;
    reasons: string[];
  };
  indexing: {
    total: number;
    ready: number;
    failed: number;
    processing: number;
    queued: number;
    awaiting_retry: number;
    unknown: number;
    ready_with_warning: number;
  };
  optimizations: {
    query_embedding_cache: boolean;
    shared_embeddings: boolean;
    sql_semantic_ranking: boolean;
    hnsw_requested: boolean;
    embedding_model_configured: boolean;
  };
};

const providerLabels: Record<string, string> = {
  available: "Local model available",
  configured: "Cloud connection configured",
  unconfigured: "No AI model configured",
  unavailable: "AI connection unavailable",
  model_missing: "Local model not installed",
};

export function RuntimeHealth({ assistant }: { assistant: string }) {
  const root = `/v1/assistants/${assistant}`;
  const [version, setVersion] = useState(0);
  const { data, error } = useResource<Snapshot>(
    root + "/runtime-health",
    version,
  );
  const [ai, setAI] = useState<string>();
  const check = useTask();
  const memory = data?.resources;
  const memoryMeasured =
    memory?.available_memory_mib != null && !!memory.memory_limit_mib;
  const cpu = memory?.cpu_pressure_percent;
  const counters = data?.indexing;
  const awaiting = (counters?.queued ?? 0) + (counters?.awaiting_retry ?? 0);
  return (
    <div className="runtime-health">
      <section className="panel">
        <div className="section-heading">
          <div>
            <h2>Runtime status</h2>
            <p className="muted">
              A snapshot of this server and the selected chatbot. No automatic
              polling.
            </p>
          </div>
          <button
            disabled={!data && !error}
            onClick={() => setVersion((n) => n + 1)}
          >
            Refresh snapshot
          </button>
        </div>
        <ErrorNotice error={error} />
        {!data && !error && <p role="status">Checking runtime…</p>}
        {data && (
          <>
            <p className="fine">
              Checked {new Date(data.checked_at * 1000).toLocaleString()}
            </p>
            <div className="health-grid">
              <article className="health-card">
                <h3>Resource pressure</h3>
                <strong className="health-value">
                  {memory?.busy
                    ? "High pressure"
                    : memoryMeasured && cpu != null
                      ? "Normal"
                      : memoryMeasured || cpu != null
                        ? "No reported pressure"
                        : "Not measured"}
                </strong>
                <p className="muted">
                  {memory?.busy
                    ? `Pressure detected: ${memory.reasons.join(", ")}.`
                    : "Missing readings are not treated as proof of a healthy server."}
                </p>
                <p>
                  Automatic protection:{" "}
                  <b>{data.guard_enabled ? "Enabled" : "Disabled"}</b>
                </p>
              </article>
              <article className="health-card">
                <h3>Available memory</h3>
                <strong className="health-value">
                  {memoryMeasured
                    ? `${memory!.available_memory_mib!.toLocaleString()} MiB`
                    : "Not measured"}
                </strong>
                {memoryMeasured && (
                  <>
                    <progress
                      aria-label="Available memory"
                      value={Math.min(
                        memory!.available_memory_mib!,
                        memory!.memory_limit_mib!,
                      )}
                      max={memory!.memory_limit_mib!}
                    />
                    <p className="muted">
                      of {memory!.memory_limit_mib!.toLocaleString()} MiB
                      observed limit
                    </p>
                  </>
                )}
              </article>
              <article className="health-card">
                <h3>CPU pressure</h3>
                <strong className="health-value">
                  {cpu != null ? `${cpu.toFixed(1)}%` : "Not measured"}
                </strong>
                {cpu != null && (
                  <progress aria-label="CPU pressure" value={cpu} max={100} />
                )}
                <p className="muted">
                  Time tasks waited for CPU over the last 10 seconds, not CPU
                  usage.
                </p>
              </article>
            </div>
            <p className="fine">
              Measurements describe the API's observed local environment, not
              the GPU, remote model server, database or other containers.
            </p>
          </>
        )}
      </section>
      <section className="panel">
        <h2>Knowledge indexing</h2>
        {counters && (
          <>
            <div className="builder-counts">
              <span>
                <strong>{counters.ready}</strong>Ready
              </span>
              <span>
                <strong>{awaiting}</strong>Waiting
              </span>
              <span>
                <strong>{counters.processing}</strong>Processing
              </span>
              <span>
                <strong>{counters.failed}</strong>Failed
              </span>
            </div>
            <progress
              aria-label="Sources ready"
              value={counters.ready}
              max={Math.max(counters.total, 1)}
            />
            <p>
              {counters.ready} of {counters.total} active sources ready.{" "}
              {counters.awaiting_retry > 0 &&
                `${counters.awaiting_retry} awaiting retry. `}
              {counters.unknown > 0 &&
                `${counters.unknown} with unknown status.`}
            </p>
            {counters.ready_with_warning > 0 && (
              <p className="notice">
                {counters.ready_with_warning} ready with indexing warnings.
                Review them in Knowledge.
              </p>
            )}
            <p className="fine">
              Processing indicates an active job lease, not a worker heartbeat.
              Archived sources are excluded.
            </p>
          </>
        )}
      </section>
      <section className="panel">
        <div className="section-heading">
          <h2>AI connection</h2>
          <button
            disabled={check.busy}
            onClick={() =>
              void check.task(async () => {
                setAI(undefined);
                const result = await client.request<{ status: string }>(
                  root + "/provider/status",
                );
                setAI(result.status);
              })
            }
          >
            {check.busy ? "Checking…" : "Check AI connection"}
          </button>
        </div>
        <ErrorNotice error={check.error} />
        <p role="status">
          <strong>
            {ai
              ? (providerLabels[ai] ?? "Status unknown")
              : "Not checked here yet"}
          </strong>
        </p>
        <p className="muted">
          Checks local model availability or cloud configuration only. Does not
          generate a reply or verify cloud credentials.
        </p>
      </section>
      {data && (
        <section className="panel">
          <h2>Runtime optimization settings</h2>
          <dl className="health-settings">
            {(
              [
                [
                  "Query embedding cache",
                  data.optimizations.query_embedding_cache,
                ],
                [
                  "Shared embedding storage",
                  data.optimizations.shared_embeddings,
                ],
                [
                  "Database-side semantic ranking",
                  data.optimizations.sql_semantic_ranking,
                ],
                ["HNSW indexing requested", data.optimizations.hnsw_requested],
                [
                  "Embedding model configured",
                  data.optimizations.embedding_model_configured,
                ],
              ] as const
            ).map(([name, enabled]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{enabled ? "Yes" : "No"}</dd>
              </div>
            ))}
          </dl>
          <p className="fine">
            These are runtime configuration flags, not measured savings or proof
            that an index or model is ready.
          </p>
        </section>
      )}
    </div>
  );
}
