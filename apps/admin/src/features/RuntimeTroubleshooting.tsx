import { useEffect, useRef, useState } from "react";
import { client } from "../model";
import { setupChecks, type Snapshot, type SetupResults } from "./runtimeChecks";

const stateLabels = {
  ready: "Ready",
  review: "Review",
  action: "Action needed",
  unknown: "Not verified",
};

function value<T>(result: PromiseSettledResult<T>): T | null {
  return result.status === "fulfilled" ? result.value : null;
}

export function RuntimeTroubleshooting({
  assistant,
  snapshot,
  onNavigate,
}: {
  assistant: string;
  snapshot: Snapshot;
  onNavigate: (tab: string) => void;
}) {
  const [results, setResults] = useState<SetupResults>();
  const [busy, setBusy] = useState(false);
  const [checkedAt, setCheckedAt] = useState<number>();
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  async function run() {
    if (controller.current) return;
    const active = new AbortController();
    controller.current = active;
    setBusy(true);
    setResults(undefined);
    setCheckedAt(undefined);
    const root = `/v1/assistants/${assistant}`;
    const options = { signal: active.signal };
    try {
      const [provider, budget, integration] = await Promise.allSettled([
        client.request<NonNullable<SetupResults["provider"]>>(
          root + "/provider/status",
          options,
        ),
        client.request<NonNullable<SetupResults["budget"]>>(
          root + "/usage",
          options,
        ),
        client.request<NonNullable<SetupResults["integration"]>>(
          root + "/integration",
          options,
        ),
      ]);
      if (!active.signal.aborted) {
        setResults({
          provider: value(provider),
          budget: value(budget),
          integration: value(integration),
        });
        setCheckedAt(Date.now());
      }
    } finally {
      if (controller.current === active) controller.current = null;
      if (!active.signal.aborted) setBusy(false);
    }
  }
  const checks = setupChecks(snapshot, results);
  return (
    <section className="panel" aria-label="Setup and troubleshooting">
      <div className="section-heading">
        <div>
          <h2>Setup and troubleshooting</h2>
          <p className="muted">
            Review each step and open the relevant settings when action is
            needed.
          </p>
        </div>
        <button disabled={busy} onClick={() => void run()}>
          {busy ? "Checking…" : "Run connection checks"}
        </button>
      </div>
      <p className="fine">
        Uses the current resource snapshot. Connection checks read AI status,
        budget and publication only; nothing is changed or published.
      </p>
      {checkedAt && (
        <p role="status" className="fine">
          Connection checks completed {new Date(checkedAt).toLocaleTimeString()}
          . Review individual results below.
        </p>
      )}
      {busy && <p role="status">Checking AI, budget and publication…</p>}
      <ol className="troubleshoot-list">
        {checks.map((item) => (
          <li key={item.title} className="health-card">
            <div className="section-heading">
              <h3>{item.title}</h3>
              <span className={"check-state " + item.state}>
                {stateLabels[item.state]}
              </span>
            </div>
            <p>{item.detail}</p>
            {item.destination && (
              <button onClick={() => onNavigate(item.destination!)}>
                {item.action}
              </button>
            )}
          </li>
        ))}
      </ol>
      <button onClick={() => onNavigate("Chat")}>
        Test a private conversation
      </button>
    </section>
  );
}
