import { lazy, Suspense, useState } from "react";
import { client } from "../model";
import { ErrorNotice, useResource, useTask } from "./shared";

const IntegrationMarketplace = lazy(() =>
  import("./IntegrationMarketplace").then((module) => ({
    default: module.IntegrationMarketplace,
  })),
);

type Connection = {
  id: string;
  name: string;
  field: string;
  credential_required: boolean;
  kind?: "google_sheets" | "google_calendar" | "woocommerce";
  public_read?: { daily_limit: number; cache_seconds: number };
};
type Result = { id: string; value: string | number | boolean };

export function RestConnections({ project }: { project: string }) {
  const root = `/v1/projects/${project}/rest-connections`;
  const [tick, setTick] = useState(0);
  const { data, error } = useResource<{ items: Connection[] }>(
    project ? root : "",
    tick,
  );
  const [selected, setSelected] = useState("");
  const [result, setResult] = useState<Result>();
  const task = useTask();
  const connection = data?.items.find((item) => item.id === selected);
  return (
    <>
      {data && (
        <Suspense fallback={<p role="status">Loading integration recipes…</p>}>
          <IntegrationMarketplace
            project={project}
            usedIds={data.items.map((item) => item.id)}
          />
        </Suspense>
      )}
      <section className="panel" aria-label="REST connections">
        <div className="section-heading">
          <h2>External REST connections</h2>
          <button
            disabled={task.busy}
            onClick={() => {
              setResult(undefined);
              setTick((n) => n + 1);
            }}
          >
            Refresh connections
          </button>
        </div>
        <p>
          Read a single approved value from a customer's API, then use it in a
          workflow. Public access requires explicit native connector approval.
          Requests run only on your runtime.
        </p>
        <ErrorNotice error={error || task.error} />
        {data && data.items.length === 0 && (
          <p>
            No connections approved for this project. Ask your runtime
            administrator to configure REST_CONNECTIONS for project{" "}
            <code>{project}</code>.
          </p>
        )}
        {!!data?.items.length && (
          <>
            <label>
              Approved connection
              <select
                disabled={task.busy}
                value={selected}
                onChange={(e) => {
                  setSelected(e.target.value);
                  setResult(undefined);
                }}
              >
                <option value="">Choose connection</option>
                {data.items.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            {connection && (
              <p className="fine">
                {connection.kind === "google_sheets" ? (
                  "Returns one approved Google Sheets cell."
                ) : connection.kind === "google_calendar" ? (
                  "Returns whether the configured calendar window is free."
                ) : connection.kind === "woocommerce" ? (
                  "Returns the public product stock flag."
                ) : (
                  <>
                    Returns field <b>{connection.field}</b>.
                  </>
                )}{" "}
                {connection.credential_required
                  ? "Uses a runtime-owned credential."
                  : "No credential configured."}{" "}
                {connection.public_read
                  ? `Public access approved: ${connection.public_read.daily_limit} lookups per UTC day, ${connection.public_read.cache_seconds}s cache.`
                  : "Private Studio only."}
              </p>
            )}
            <button
              disabled={!connection || task.busy}
              onClick={() =>
                void task.task(async () => {
                  if (!connection) return;
                  setResult(undefined);
                  const response = await client.request<{
                    value: Result["value"];
                  }>(root + "/" + encodeURIComponent(connection.id) + "/test", {
                    method: "POST",
                  });
                  setResult({ id: connection.id, value: response.value });
                })
              }
            >
              {task.busy ? "Checking connection…" : "Test approved connection"}
            </button>
            {result && result.id === selected && (
              <p role="status">
                Returned value: <strong>{String(result.value)}</strong>
              </p>
            )}
          </>
        )}
        <p className="fine">
          Testing makes a real read request to the approved provider; its
          charges may apply. Credentials and full responses are not returned.
          Use non-sensitive fields only. Unapproved public chat and write
          requests are not supported.
        </p>
      </section>
    </>
  );
}
