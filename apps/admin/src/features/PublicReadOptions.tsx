import type { PublicReadDraft } from "./publicReadDraft";

export function PublicReadOptions({
  value,
  onChange,
}: {
  value: PublicReadDraft;
  onChange: (value: PublicReadDraft) => void;
}) {
  return (
    <fieldset className="integration-setup">
      <legend>Published chatbot access</legend>
      <label className="check-label">
        <input
          type="checkbox"
          checked={value.enabled}
          onChange={(e) => onChange({ ...value, enabled: e.target.checked })}
        />
        Allow visitors to read this non-sensitive value
      </label>
      {value.enabled && (
        <>
          <p className="fine">
            Only choose data intended for anyone to see. Public lookups accept
            booleans and safe whole numbers, not text. The runtime administrator
            must approve the configuration.
          </p>
          <div className="integration-fields">
            <label>
              Daily public lookup limit
              <input
                type="number"
                min={1}
                max={500}
                step={1}
                value={value.dailyLimit}
                onChange={(e) =>
                  onChange({ ...value, dailyLimit: e.target.value })
                }
              />
            </label>
            <label>
              Public result cache (seconds)
              <input
                type="number"
                min={15}
                max={300}
                step={1}
                value={value.cacheSeconds}
                onChange={(e) =>
                  onChange({ ...value, cacheSeconds: e.target.value })
                }
              />
            </label>
          </div>
          <p className="fine">
            The limit counts provider lookup attempts across visitors and
            assistants using this connection, per UTC day. Cached results may be
            slightly older than the latest provider data.
          </p>
          <p className="fine">
            Put Read external API first in a single-turn workflow, add
            conditional messages, then publish an exact-phrase trigger.
          </p>
        </>
      )}
    </fieldset>
  );
}
