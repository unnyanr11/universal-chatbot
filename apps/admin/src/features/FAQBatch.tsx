import { useState } from "react";

const MAX_ROWS = 20;
type Pair = { question: string; answer: string };

function key(question: string) {
  return question
    .trim()
    .toLowerCase()
    .replace(/\s+/g, " ")
    .replace(/[?.!]+$/, "")
    .trim();
}

function parseRows(text: string): Pair[] {
  const lines = text
    .replace(/^\uFEFF/, "")
    .split(/\r?\n/)
    .filter((line) => line.trim());
  if (lines[0]?.trim().toLowerCase() === "question\tanswer") lines.shift();
  if (!lines.length || lines.length > MAX_ROWS)
    throw new Error("Paste between 1 and 20 question and answer rows.");
  const pairs = lines.map((line, index) => {
    const columns = line.split("\t");
    if (columns.length !== 2)
      throw new Error(
        `Row ${index + 1}: copy exactly two spreadsheet columns.`,
      );
    return { question: columns[0].trim(), answer: columns[1].trim() };
  });
  validate(pairs);
  return pairs;
}

function validate(pairs: Pair[]) {
  const seen = new Set<string>();
  for (const [index, { question, answer }] of pairs.entries()) {
    if (
      !key(question) ||
      !answer.trim() ||
      question.length > 300 ||
      /[\r\n\t]/.test(question) ||
      /[\r\n\t]/.test(answer) ||
      question.length + answer.length + 19 > 1000
    )
      throw new Error(
        `Row ${index + 1}: enter a question up to 300 characters and a short, single-line answer (under 1,000 characters together).`,
      );
    const normalized = key(question);
    if (seen.has(normalized))
      throw new Error(
        `Row ${index + 1}: this question is repeated in the batch.`,
      );
    seen.add(normalized);
  }
}

export function FAQBatch({
  disabled,
  upload,
}: {
  disabled: boolean;
  upload: (files: File[]) => Promise<number[]>;
}) {
  const [input, setInput] = useState("");
  const [pairs, setPairs] = useState<Pair[]>([]);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const blocked = disabled || submitting;
  function preview() {
    setError("");
    setPairs([]);
    try {
      setPairs(parseRows(input));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to read rows.");
    }
  }
  async function submit() {
    setError("");
    try {
      validate(pairs);
      setSubmitting(true);
      const accepted = new Set(
        await upload(
          pairs.map(
            ({ question, answer }) =>
              new File(
                [`Question: ${question.trim()}\nAnswer: ${answer.trim()}`],
                "FAQ - " + question.trim().slice(0, 100) + ".txt",
                { type: "text/plain" },
              ),
          ),
        ),
      );
      const remaining = pairs.filter((_, index) => !accepted.has(index));
      setPairs(remaining);
      setInput(
        remaining
          .map(({ question, answer }) => question + "\t" + answer)
          .join("\n"),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to import FAQs.");
    } finally {
      setSubmitting(false);
    }
  }
  return (
    <details>
      <summary>Import multiple FAQs from a spreadsheet</summary>
      <p className="fine">
        Copy up to 20 rows from two columns, Question and Answer. Review them
        before uploading. All preparation happens in your browser.
      </p>
      <label>
        Paste FAQ rows
        <textarea
          value={input}
          disabled={blocked}
          maxLength={25000}
          rows={5}
          placeholder={"Question\tAnswer\nWhen do you open?\t9 AM on weekdays"}
          onChange={(event) => {
            setInput(event.target.value);
            setPairs([]);
            setError("");
          }}
        />
      </label>
      <button
        type="button"
        disabled={blocked || !input.trim()}
        onClick={preview}
      >
        Preview FAQ rows
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!!pairs.length && (
        <div className="source-list">
          <p>
            {pairs.length} FAQs ready for review. Short exact matches can answer
            without AI. Republish after indexing to update live chat.
          </p>
          {pairs.map((pair, index) => (
            <article key={index}>
              <div className="grow">
                <strong>{pair.question}</strong>
                <p style={{ overflowWrap: "anywhere" }}>{pair.answer}</p>
              </div>
            </article>
          ))}
          <button
            type="button"
            className="primary"
            disabled={blocked}
            onClick={() => void submit()}
          >
            Upload {pairs.length} approved FAQs
          </button>
        </div>
      )}
    </details>
  );
}
