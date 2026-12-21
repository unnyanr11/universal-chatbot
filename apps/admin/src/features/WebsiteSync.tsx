import { useState } from "react";
import { client, type WebsiteWatch } from "../model";
import { type StudioState } from "../useStudio";

type Review = WebsiteWatch & {
  pending_text: string;
  pending_title: string;
  current_text: string;
};

export function WebsiteSync({
  watch,
  studio,
}: {
  watch: WebsiteWatch;
  studio: StudioState;
}) {
  const { action, bot, busy, refreshDocs, setNotice } = studio;
  const [review, setReview] = useState<Review | null>(null);
  const path = "/website-watches/" + watch.id;
  async function decide(accepted: boolean) {
    if (!review) return;
    await action(async () => {
      await client.request(bot(path + "/review"), {
        method: "POST",
        body: JSON.stringify({ pending_hash: review.pending_hash, accepted }),
      });
      setReview(null);
      await refreshDocs();
      setNotice(
        accepted
          ? "Website revision queued. Publish again after indexing to update the live assistant."
          : "Website change dismissed.",
      );
    });
  }
  return (
    <details className="website-sync">
      <summary>Website sync · {watch.state.replaceAll("_", " ")}</summary>
      <p className="muted">{watch.url}</p>
      <label>
        Check for changes
        <select
          value={watch.interval_hours}
          disabled={busy || Boolean(watch.replacement_id)}
          onChange={(e) => {
            const interval_hours = Number(e.target.value);
            void action(async () => {
              await client.request(bot(path), {
                method: "PUT",
                body: JSON.stringify({ interval_hours }),
              });
              await refreshDocs();
            });
          }}
        >
          <option value={0}>Off</option>
          <option value={24}>Daily</option>
          <option value={168}>Weekly</option>
        </select>
      </label>
      {watch.checked_at > 0 && (
        <small>
          Last checked: {new Date(watch.checked_at * 1000).toLocaleString()}
        </small>
      )}
      <p className="muted">
        Changes require your approval. Your live assistant stays on its
        published version.
      </p>
      {watch.pending_hash && (
        <button
          disabled={busy}
          onClick={() =>
            void action(async () => {
              setReview(await client.request<Review>(bot(path)));
            })
          }
        >
          Review detected change
        </button>
      )}
      <button disabled={busy} onClick={() => void action(refreshDocs)}>
        Refresh status
      </button>
      {review?.pending_hash && (
        <div className="website-change">
          <h4>{review.pending_title}</h4>
          <div className="website-comparison">
            <section>
              <h5>Current source</h5>
              <pre>{review.current_text}</pre>
            </section>
            <section>
              <h5>Detected version</h5>
              <pre>{review.pending_text}</pre>
            </section>
          </div>
          <button disabled={busy} onClick={() => void decide(true)}>
            Approve revision
          </button>
          <button disabled={busy} onClick={() => void decide(false)}>
            Dismiss change
          </button>
        </div>
      )}
    </details>
  );
}
