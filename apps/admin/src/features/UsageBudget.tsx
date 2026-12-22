import { useState } from "react";
import { client } from "../model";
import { TokenUsage } from "./TokenUsage";
import { ErrorNotice, useResource, useTask } from "./shared";

type Usage = {
  daily_limit: number;
  attempts_today: number;
  remaining_today: number;
  total_attempts: number;
  reset_at: number;
  revision: number;
  can_manage: boolean;
};

export function UsageBudget({ assistant }: { assistant: string }) {
  const root = `/v1/assistants/${assistant}/usage`;
  const [tick, setTick] = useState(0);
  const { data, error } = useResource<Usage>(root, tick);
  const [edit, setEdit] = useState<{ source: Usage; value: string }>();
  const [refreshing, setRefreshing] = useState<Usage>();
  const job = useTask();
  const limit =
    edit && edit.source === data ? edit.value : String(data?.daily_limit ?? "");
  function reload() {
    setRefreshing(data);
    setEdit(undefined);
    setTick((value) => value + 1);
  }

  const valid =
    limit.trim() !== "" &&
    Number.isInteger(Number(limit)) &&
    Number(limit) >= 0 &&
    Number(limit) <= 100000;

  return (
    <section aria-label="AI usage limits">
      <h3>AI request budget</h3>
      <p className="muted">
        Limit how many AI generation attempts this chatbot can make each day.
        Source-only replies and exact FAQ answers do not use this allowance.
      </p>
      <ErrorNotice error={error || job.error} />
      {data && data !== refreshing ? (
        <>
          <p>
            <strong>
              {data.attempts_today.toLocaleString()} /{" "}
              {data.daily_limit.toLocaleString()}
            </strong>{" "}
            attempts today · {data.remaining_today.toLocaleString()} remaining
          </p>
          <progress
            aria-label="Today's AI request usage"
            max={Math.max(1, data.daily_limit)}
            value={Math.min(data.attempts_today, Math.max(1, data.daily_limit))}
            style={{ width: "100%" }}
          />
          <p className="fine">
            Resets {new Date(data.reset_at * 1000).toLocaleString()} (midnight
            UTC). {data.total_attempts.toLocaleString()} total recorded
            attempts.
          </p>
          <div className="form-grid">
            <label>
              Daily AI request limit
              <input
                type="number"
                min={0}
                max={100000}
                step={1}
                value={limit}
                disabled={job.busy || !data.can_manage}
                onChange={(event) =>
                  setEdit({ source: data, value: event.target.value })
                }
              />
            </label>
          </div>
          <p className="fine">
            Set 0 to pause AI generation. Failed requests, streaming attempts
            and provider tests count because the provider may charge for them.
            This is a request limit, not a currency or token spending limit.
          </p>
          <div className="button-row">
            {data.can_manage && (
              <button
                disabled={
                  job.busy || !valid || Number(limit) === data.daily_limit
                }
                onClick={() =>
                  job.task(async () => {
                    await client.request(root, {
                      method: "PUT",
                      body: JSON.stringify({
                        daily_limit: Number(limit),
                        revision: data.revision,
                      }),
                    });
                    reload();
                  })
                }
              >
                Save AI request limit
              </button>
            )}
            <button disabled={job.busy} onClick={reload}>
              Refresh AI usage
            </button>
          </div>
        </>
      ) : error ? (
        <button onClick={reload}>Retry AI usage</button>
      ) : (
        <p role="status">Loading usage…</p>
      )}
      <TokenUsage assistant={assistant} />
    </section>
  );
}
