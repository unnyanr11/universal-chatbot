import { useState } from "react";
import { client, type Document } from "../model";
import { type StudioState } from "../useStudio";

export function SourceControls({
  doc,
  studio,
}: {
  doc: Document;
  studio: StudioState;
}) {
  const [labels, setLabels] = useState(false);
  const [category, setCategory] = useState("");
  const [tags, setTags] = useState("");
  const [revision, setRevision] = useState(0);
  const [editor, setEditor] = useState<{ content: string; hash: string }>();
  const root = studio.bot("/documents/" + doc.id);
  const staged = doc.status === "archived" && !!doc.replaces_document_id;
  const canEdit =
    doc.status === "ready" &&
    ["txt", "md"].includes(doc.kind ?? "") &&
    !doc.website;
  async function saveLabels() {
    await studio.action(async () => {
      await client.request(root + "/organization", {
        method: "PUT",
        body: JSON.stringify({
          category,
          tags: tags
            .split(",")
            .map((tag) => tag.trim())
            .filter(Boolean),
          revision,
        }),
      });
      setLabels(false);
      await studio.refreshDocs();
      studio.setNotice("Source labels saved.");
    });
  }
  return (
    <div className="source-controls">
      {(doc.category || !!doc.tags?.length) && (
        <small>
          {[doc.category, ...(doc.tags ?? [])].filter(Boolean).join(" · ")}
        </small>
      )}
      <button
        disabled={studio.busy}
        onClick={() => {
          setCategory(doc.category ?? "");
          setTags((doc.tags ?? []).join(", "));
          setRevision(doc.organization_revision ?? 0);
          setLabels(!labels);
        }}
      >
        Organize
      </button>
      {canEdit && (
        <button
          disabled={studio.busy}
          onClick={() =>
            void studio.action(async () => {
              setEditor(
                await client.request<{ content: string; hash: string }>(
                  root + "/edit",
                ),
              );
            })
          }
        >
          Edit text
        </button>
      )}
      {staged && doc.processing_status === "ready" && (
        <button
          disabled={studio.busy}
          onClick={() => {
            if (
              !confirm(
                "Use this revision in the next draft? The published version won't change until you publish.",
              )
            )
              return;
            void studio.action(async () => {
              await client.request(root + "/activate-revision", {
                method: "POST",
              });
              await studio.refreshDocs();
              studio.setNotice(
                "Revision included in draft. Review and publish when ready.",
              );
            });
          }}
        >
          Use revision in draft
        </button>
      )}
      {labels && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void saveLabels();
          }}
        >
          <label>
            Folder name
            <input
              maxLength={60}
              value={category}
              onChange={(event) => setCategory(event.target.value)}
            />
          </label>
          <label>
            Tags (comma separated)
            <input
              maxLength={410}
              value={tags}
              onChange={(event) => setTags(event.target.value)}
            />
          </label>
          <div className="button-row">
            <button disabled={studio.busy}>Save labels</button>
            <button type="button" onClick={() => setLabels(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
      {editor && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void studio.action(async () => {
              const result = await client.request<{ unchanged: boolean }>(
                root + "/revisions",
                {
                  method: "POST",
                  body: JSON.stringify({
                    content: editor.content,
                    expected_hash: editor.hash,
                  }),
                },
              );
              setEditor(undefined);
              await studio.refreshDocs();
              studio.setNotice(
                result.unchanged
                  ? "No content changes; nothing reprocessed."
                  : "Revision queued privately. Use it in the draft once ready.",
              );
            });
          }}
        >
          <p className="fine">
            Edits create a separate source revision. The current source remains
            unchanged until you activate and publish the revision.
          </p>
          <label>
            Source content
            <textarea
              rows={8}
              maxLength={100000}
              value={editor.content}
              onChange={(event) =>
                setEditor({ ...editor, content: event.target.value })
              }
              required
            />
          </label>
          <div className="button-row">
            <button disabled={studio.busy || !editor.content.trim()}>
              Prepare revision
            </button>
            <button type="button" onClick={() => setEditor(undefined)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
