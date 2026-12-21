import { useState } from "react";

const providers = [
  "openai",
  "gemini",
  "claude",
  "kimi",
  "nvidia",
  "deepseek",
  "custom",
] as const;
type Provider = (typeof providers)[number];

export function RuntimeSetup() {
  const [target, setTarget] = useState<"local" | "server">("local");
  const [os, setOs] = useState<"windows" | "unix">("windows");
  const [ai, setAi] = useState<"source" | "local" | "cloud">("source");
  const [provider, setProvider] = useState<Provider>("openai");
  const [domain, setDomain] = useState("");
  const [semantic, setSemantic] = useState(false);
  const [copied, setCopied] = useState("");
  const hostname = domain.trim().toLowerCase();
  const valid =
    target === "local" ||
    (hostname.length <= 253 &&
      hostname.includes(".") &&
      !hostname.split(".").every((part) => /^\d+$/.test(part)) &&
      hostname
        .split(".")
        .every((part) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(part)));
  const python = os === "windows" ? "python" : "python3";
  const setup = [
    python,
    "scripts/setup.py",
    "--deployment-mode",
    "runtime",
    ...(target === "local" ? ["--local"] : ["--domain", hostname]),
    ...(target === "server" ? ["--no-browser"] : []),
    ...(ai === "source"
      ? ["--source-only"]
      : ai === "cloud"
        ? ["--provider", provider]
        : ["--provider", "ollama"]),
    ...(ai !== "source" && semantic
      ? ["--enable-local-embeddings"]
      : ["--no-local-embeddings"]),
  ].join(" ");
  const clone =
    "git clone https://github.com/unnyanr11/universal-chatbot.git\ncd universal-chatbot";
  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied("Copied. Paste the command into your own terminal.");
    } catch {
      setCopied("Clipboard unavailable. Select and copy the command instead.");
    }
  }
  return (
    <div className="runtime-setup">
      <h3>Set up your own runtime</h3>
      <label>
        Where will it run?
        <select
          value={target}
          onChange={(e) => {
            const next = e.target.value as "local" | "server";
            setTarget(next);
            if (next === "server") setOs("unix");
            setCopied("");
          }}
        >
          <option value="local">My computer · private trial</option>
          <option value="server">My own server · website publishing</option>
        </select>
      </label>
      <label>
        Operating system
        <select
          value={os}
          onChange={(e) => {
            setOs(e.target.value as "windows" | "unix");
            setCopied("");
          }}
        >
          <option value="windows">Windows</option>
          <option value="unix">Linux / macOS</option>
        </select>
      </label>
      {target === "server" && (
        <label>
          Public domain
          <input
            placeholder="chat.example.com"
            value={domain}
            onChange={(e) => {
              setDomain(e.target.value);
              setCopied("");
            }}
            maxLength={253}
          />
          <small>
            Point its DNS to your server and allow inbound HTTPS and HTTP first.
          </small>
        </label>
      )}
      <label>
        Answer engine
        <select
          value={ai}
          onChange={(e) => {
            setAi(e.target.value as "source" | "local" | "cloud");
            setCopied("");
          }}
        >
          <option value="source">Source answers · no AI model downloads</option>
          <option value="local">Local AI · your own machine</option>
          <option value="cloud">Cloud AI · your own provider account</option>
        </select>
      </label>
      {ai === "cloud" && (
        <label>
          AI provider
          <select
            value={provider}
            onChange={(e) => {
              setProvider(e.target.value as Provider);
              setCopied("");
            }}
          >
            {providers.map((p) => (
              <option key={p} value={p}>
                {p === "custom" ? "Custom compatible endpoint" : p}
              </option>
            ))}
          </select>
        </label>
      )}
      {ai !== "source" && (
        <label className="check-label">
          <input
            type="checkbox"
            checked={semantic}
            onChange={(e) => {
              setSemantic(e.target.checked);
              setCopied("");
            }}
          />
          Enable local semantic embeddings (requires extra model storage and
          compute)
        </label>
      )}
      <p>
        Install Git, Python and Docker with Compose on the chosen machine. Then
        run the following commands in its terminal. The installer will ask for
        account credentials there, not in this portal.
      </p>
      <pre>{clone}</pre>
      <button type="button" onClick={() => void copy(clone)}>
        Copy repository commands
      </button>
      {valid ? (
        <>
          <pre>{setup}</pre>
          <button type="button" onClick={() => void copy(setup)}>
            Copy setup command
          </button>
        </>
      ) : (
        <p className="muted">
          Enter a valid hostname without a scheme, path or port to generate the
          setup command.
        </p>
      )}
      {copied && <p role="status">{copied}</p>}
      <p className="muted">
        {target === "local"
          ? "A localhost runtime is only accessible from your own machine. Use a public server before adding the chatbot to a public website."
          : "Your server must be provisioned by you. This wizard does not purchase hosting or deploy resources automatically."}
      </p>
    </div>
  );
}
