import { useState } from "react";
import { client } from "../model";
import { ErrorNotice, useResource, useTask } from "./shared";

type Totals = {
  input_tokens: number;
  output_tokens: number;
  reported: number;
  unknown: number;
  priced: number;
  estimated_usd: string | null;
};
type Slot = {
  slot: "primary" | "backup";
  provider: string;
  model: string;
  rate_key: string;
  revision: number;
  input_rate: string | null;
  output_rate: string | null;
  today: Totals;
  total: Totals;
};

function RateForm({
  item,
  root,
  canManage,
  refresh,
}: {
  item: Slot;
  root: string;
  canManage: boolean;
  refresh: () => void;
}) {
  const [input, setInput] = useState(item.input_rate ?? "");
  const [output, setOutput] = useState(item.output_rate ?? "");
  const job = useTask();
  const valid = (value: string) =>
    /^\d+(\.\d{1,3})?$/.test(value) && Number(value) <= 1000;
  const changed =
    input !== (item.input_rate ?? "") || output !== (item.output_rate ?? "");
  const allowSave = (!input && !output) || (valid(input) && valid(output));
  return (
    <section aria-label={item.slot + " token usage"}>
      <h4>{item.slot === "primary" ? "Primary model" : "Backup model"}</h4>
      <p>
        {item.model
          ? item.provider + " · " + item.model
          : "No model configured"}
      </p>
      <p className="fine">
        Slot totals include previous models used in this connection.
      </p>
      <dl>
        <dt>Reported tokens today</dt>
        <dd>
          {item.today.input_tokens.toLocaleString()} input ·{" "}
          {item.today.output_tokens.toLocaleString()} output
        </dd>
        <dt>Recorded attempts today</dt>
        <dd>
          {item.today.reported} with token totals · {item.today.unknown}{" "}
          unreported
        </dd>
        <dt>Estimated cost today</dt>
        <dd>
          {item.today.estimated_usd === null
            ? "Not available"
            : "$" + item.today.estimated_usd}{" "}
          ({item.today.priced} of {item.today.reported} reported attempts
          priced)
        </dd>
        <dt>All-time recorded tokens</dt>
        <dd>
          {item.total.input_tokens.toLocaleString()} input ·{" "}
          {item.total.output_tokens.toLocaleString()} output
        </dd>
        <dt>All-time recorded attempts</dt>
        <dd>
          {item.total.reported} with token totals · {item.total.unknown}{" "}
          unreported
        </dd>
        <dt>All-time estimated cost</dt>
        <dd>
          {item.total.estimated_usd === null
            ? "Not available"
            : "$" + item.total.estimated_usd}{" "}
          ({item.total.priced} of {item.total.reported} reported attempts
          priced)
        </dd>
      </dl>
      {item.rate_key && (
        <>
          <div className="form-grid">
            <label>
              Input USD per million tokens
              <input
                type="number"
                min={0}
                max={1000}
                step={0.001}
                value={input}
                disabled={!canManage || job.busy}
                onChange={(event) => setInput(event.target.value)}
              />
            </label>
            <label>
              Output USD per million tokens
              <input
                type="number"
                min={0}
                max={1000}
                step={0.001}
                value={output}
                disabled={!canManage || job.busy}
                onChange={(event) => setOutput(event.target.value)}
              />
            </label>
          </div>
          <ErrorNotice error={job.error} />
          {canManage && (
            <button
              disabled={job.busy || !allowSave || !changed}
              onClick={() =>
                job.task(async () => {
                  await client.request(root + "/" + item.slot, {
                    method: "PUT",
                    body: JSON.stringify({
                      revision: item.revision,
                      rate_key: item.rate_key,
                      input_rate: input || null,
                      output_rate: output || null,
                    }),
                  });
                  refresh();
                })
              }
            >
              Save {item.slot} rates
            </button>
          )}
        </>
      )}
    </section>
  );
}

function TokenDashboard({ assistant }: { assistant: string }) {
  const root = `/v1/assistants/${assistant}/token-usage`;
  const [tick, setTick] = useState(0);
  const { data, error } = useResource<{ can_manage: boolean; items: Slot[] }>(
    root,
    tick,
  );
  const refresh = () => setTick((value) => value + 1);
  return (
    <>
      <p className="fine">
        Only provider-reported generation tokens count. Missing totals do not
        mean zero cost. Enter the rates from your AI account in USD per million
        tokens; clear both to stop estimates. Estimates use flat rates for
        future reported attempts, not your actual bill. Cached-token discounts,
        other fees and model hosting are not included.
      </p>
      <ErrorNotice error={error} />
      {data
        ? data.items.map((item) => (
            <RateForm
              key={item.slot + tick}
              item={item}
              root={root}
              canManage={data.can_manage}
              refresh={refresh}
            />
          ))
        : !error && <p role="status">Loading token usage…</p>}
      <button onClick={refresh}>Refresh token usage</button>
    </>
  );
}

export function TokenUsage({ assistant }: { assistant: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Token usage and estimated cost</summary>
      {open && <TokenDashboard assistant={assistant} />}
    </details>
  );
}
