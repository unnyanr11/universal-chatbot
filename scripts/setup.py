"""Interactive local/server setup. Requires Python 3.10+ and Docker Compose v2 only."""

import argparse
import base64
import getpass
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SetupError(Exception):
    pass


def run(command, *, capture=False, data=None, env=None):
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        input=data,
        stdin=subprocess.DEVNULL if data is None else None,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        check=False,
    )
    if result.returncode:
        # Arguments never contain passwords. Docker's own logs identify the failing service.
        raise SetupError(
            "Command failed: " + " ".join(command[:4]) + ". Fix the error and rerun setup."
        )
    return result.stdout or ""


def read_config(path):
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if not separator or not re.fullmatch(r"[A-Z_][A-Z_0-9]*", key):
                raise SetupError("Unsupported .env syntax; use KEY=value lines.")
            values[key] = value.strip().strip("\"'")
    return values


def valid_domain(value):
    if not value:
        return True
    labels = value.split(".")
    return (
        len(value) <= 253
        and len(labels) >= 2
        and not all(label.isdigit() for label in labels)
        and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
    )


def configure(values, *, domain, port, source_only):
    values = dict(values)
    values["POSTGRES_PASSWORD"] = values.get("POSTGRES_PASSWORD") or secrets.token_hex(32)
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", values["POSTGRES_PASSWORD"]):
        raise SetupError(
            "POSTGRES_PASSWORD must be 16–256 URL-safe letters, digits, underscores or hyphens."
        )
    values["APP_PORT"] = str(port if port is not None else values.get("APP_PORT") or 8000)
    if not values["APP_PORT"].isdigit() or not 1 <= int(values["APP_PORT"]) <= 65535:
        raise SetupError("APP_PORT must be between 1 and 65535.")
    values["APP_DOMAIN"] = (domain if domain is not None else values.get("APP_DOMAIN", "")).lower()
    if not valid_domain(values["APP_DOMAIN"]):
        raise SetupError(
            "Use a public domain such as chat.example.com, without scheme, port or path."
        )
    for key, default in (
        ("OLLAMA_MODEL", "smollm2:360m"),
        ("OLLAMA_EMBED_MODEL", "all-minilm:latest"),
    ):
        values[key] = "" if source_only else values.get(key) or default
        if values[key] and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}", values[key]):
            raise SetupError("Invalid model tag in " + key)
    if any("\n" in value or "\r" in value for value in values.values()):
        raise SetupError("Configuration values must be single-line.")
    return values


def configure_ai(values, provider=None, model=None, api_key=None, base_url=None):
    values = dict(values)
    provider = provider or values.get("AI_PROVIDER") or "ollama"
    if provider not in {
        "ollama",
        "openai",
        "gemini",
        "claude",
        "kimi",
        "nvidia",
        "deepseek",
        "custom",
    }:
        raise SetupError("Unknown AI provider.")
    previous = values.get("AI_PROVIDER", "ollama")
    values["PROVIDER_SECRET_KEY"] = (
        values.get("PROVIDER_SECRET_KEY")
        or base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    )
    try:
        if len(base64.urlsafe_b64decode(values["PROVIDER_SECRET_KEY"])) != 32:
            raise ValueError("Invalid encryption key")
    except ValueError:
        raise SetupError(
            "PROVIDER_SECRET_KEY must be a valid Fernet key; do not replace an existing key."
        ) from None
    values["AI_PROVIDER"] = provider
    if provider != previous:
        values["AI_API_KEY"] = ""
        values["AI_MODEL"] = ""
        values["AI_BASE_URL"] = ""
    if provider != "ollama":
        values["AI_MODEL"] = model if model is not None else values.get("AI_MODEL", "")
        values["AI_API_KEY"] = api_key if api_key is not None else values.get("AI_API_KEY", "")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}", values["AI_MODEL"]):
            raise SetupError("Enter an exact model ID from your provider account.")
        if (
            not 8 <= len(values["AI_API_KEY"]) <= 4096
            or not values["AI_API_KEY"].isascii()
            or not values["AI_API_KEY"].isprintable()
            or any(c.isspace() for c in values["AI_API_KEY"])
        ):
            raise SetupError("A valid provider API key is required.")
        values["OLLAMA_MODEL"] = ""
        if provider == "custom":
            values["AI_BASE_URL"] = (
                base_url if base_url is not None else values.get("AI_BASE_URL", "")
            ).rstrip("/")
            parts = urllib.parse.urlsplit(values["AI_BASE_URL"])
            if (
                parts.scheme not in {"https", "http"}
                or not parts.hostname
                or parts.username
                or parts.password
                or parts.query
                or parts.fragment
            ):
                raise SetupError(
                    "Custom provider needs a base URL without credentials, query or fragment."
                )
            approved = {item for item in values.get("AI_CUSTOM_BASE_URLS", "").split(",") if item}
            approved.add(values["AI_BASE_URL"])
            values["AI_CUSTOM_BASE_URLS"] = ",".join(sorted(approved))
        else:
            values["AI_BASE_URL"] = ""
    values["AI_MAX_OUTPUT_TOKENS"] = values.get("AI_MAX_OUTPUT_TOKENS") or "1024"
    if (
        not values["AI_MAX_OUTPUT_TOKENS"].isdigit()
        or not 256 <= int(values["AI_MAX_OUTPUT_TOKENS"]) <= 8192
    ):
        raise SetupError("AI_MAX_OUTPUT_TOKENS must be between 256 and 8192.")
    values["AI_TOKEN_PARAMETER"] = values.get("AI_TOKEN_PARAMETER") or "max_tokens"
    if values["AI_TOKEN_PARAMETER"] not in {"max_tokens", "max_completion_tokens"}:
        raise SetupError("AI_TOKEN_PARAMETER must be max_tokens or max_completion_tokens.")
    return values


def write_config(path, values):
    # Atomic replacement keeps an interrupted run from losing existing credentials.
    fd, temporary = tempfile.mkstemp(prefix=".env-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as file:
            file.write("# Generated by scripts/setup.py. Keep private; do not commit.\n")
            for key, value in values.items():
                if "\n" in value or "\r" in value:
                    raise SetupError("Configuration values must be single-line.")
                # Preserve literal values rather than letting Compose interpolate dollars.
                if "'" in value:
                    raise SetupError("Single quotes are unsupported in .env values.")
                file.write(f"{key}='{value}'\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def wait_public(url):
    print("Waiting for public HTTPS. This can take up to three minutes.")
    deadline = time.monotonic() + 180
    while True:
        try:
            with urllib.request.urlopen(url + "/health", timeout=10) as response:
                if json.load(response).get("status") == "alive":
                    return
        except (OSError, ValueError, urllib.error.URLError):
            pass
        if time.monotonic() >= deadline:
            raise SetupError(
                "Local application is ready, but public HTTPS is not. Check domain DNS, ports 80/443 and Caddy logs, then rerun setup."
            )
        time.sleep(3)


def deployment_services(values):
    services = ["db", "api", "worker"]
    if values.get("PLATFORM_MODE", "runtime") == "runtime" and (
        values.get("OLLAMA_MODEL") or values.get("OLLAMA_EMBED_MODEL")
    ):
        services.append("ollama")
    return services


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    location = parser.add_mutually_exclusive_group()
    location.add_argument(
        "--domain", help="Public domain; requires DNS pointing to this server and ports 80/443 open"
    )
    location.add_argument(
        "--local", action="store_true", help="Run on localhost without a public domain"
    )
    parser.add_argument("--port", type=int, help="Local application port, default 8000")
    parser.add_argument(
        "--deployment-mode",
        choices=["runtime", "control-plane"],
        help="Enable full chatbot runtime or lightweight account portal only",
    )
    embeddings = parser.add_mutually_exclusive_group()
    embeddings.add_argument(
        "--no-local-embeddings",
        action="store_true",
        help="Use lexical retrieval instead of downloading local embedding models",
    )
    embeddings.add_argument(
        "--enable-local-embeddings",
        action="store_true",
        help="Re-enable local embedding models after a previous lexical-only setup",
    )
    parser.add_argument(
        "--source-only",
        action="store_true",
        help="Explicitly skip model downloads and use source passages",
    )
    parser.add_argument(
        "--provider",
        choices=["ollama", "openai", "gemini", "claude", "kimi", "nvidia", "deepseek", "custom"],
    )
    parser.add_argument("--model", help="Exact cloud model ID")
    parser.add_argument(
        "--base-url", help="Custom OpenAI-compatible endpoint approved by this server operator"
    )
    parser.add_argument(
        "--api-key-stdin",
        action="store_true",
        help="Read the cloud API key from stdin before the owner password",
    )
    parser.add_argument("--owner-email")
    parser.add_argument("--organization")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read initial owner password from stdin, for automation",
    )
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if not shutil.which("docker"):
        raise SetupError("Install Docker with Compose v2, start Docker, then rerun this command.")
    run(["docker", "compose", "version"], capture=True)
    run(["docker", "info"], capture=True)
    path = ROOT / ".env"
    existing = read_config(path)
    mode = args.deployment_mode or existing.get("PLATFORM_MODE", "runtime")
    if mode not in {"runtime", "control-plane"}:
        raise SetupError("PLATFORM_MODE must be runtime or control-plane")
    source_only = args.source_only or (existing.get("SOURCE_ONLY") == "1" and not args.provider)
    disable_embeddings = args.no_local_embeddings or (
        existing.get("LOCAL_EMBEDDINGS_DISABLED") == "1" and not args.enable_local_embeddings
    )
    domain = "" if args.local else args.domain
    if domain is None and "APP_DOMAIN" not in existing:
        domain = input("Public domain (blank for localhost): ").strip()
    values = configure(existing, domain=domain, port=args.port, source_only=source_only)
    values["PLATFORM_MODE"] = mode
    values["SOURCE_ONLY"] = "1" if source_only else "0"
    values["LOCAL_EMBEDDINGS_DISABLED"] = "1" if disable_embeddings else "0"
    if disable_embeddings:
        values["OLLAMA_EMBED_MODEL"] = ""
    if mode == "runtime":
        selected = args.provider or existing.get("AI_PROVIDER")
        if source_only:
            selected = "ollama"
        if selected is None:
            selected = (
                input(
                    "AI provider [ollama / openai / gemini / claude / kimi / nvidia / deepseek / custom] (ollama): "
                )
                .strip()
                .lower()
                or "ollama"
            )
        model, api_key, base_url = args.model, None, args.base_url
        if selected != "ollama":
            print(
                "This provider receives questions and relevant source/context text. Completion checks may be billed by your provider."
            )
            if not model and (
                selected != existing.get("AI_PROVIDER") or not existing.get("AI_MODEL")
            ):
                model = input("Exact model ID from your provider account: ").strip()
            if args.api_key_stdin:
                api_key = sys.stdin.readline().rstrip("\r\n")
            elif selected != existing.get("AI_PROVIDER") or not existing.get("AI_API_KEY"):
                api_key = getpass.getpass("Provider API key (hidden): ")
            if selected == "custom" and not base_url and not existing.get("AI_BASE_URL"):
                base_url = input("Approved custom API base URL: ").strip()
        values = configure_ai(
            values, provider=selected, model=model, api_key=api_key, base_url=base_url
        )
    else:
        print("Account portal only: no AI or embedding model will be started.")
    write_config(path, values)
    env = {**os.environ, **values}
    command = ["docker", "compose", "--env-file", str(path), "-f", "compose.yaml"]
    if values["APP_DOMAIN"]:
        command += ["-f", "compose.public.yaml"]
        print("HTTPS requires this domain's DNS to point here and inbound TCP 80/443 to be open.")
    else:
        print("Starting on localhost. Database and model ports remain private.")

    def compose(*parts, capture=False, data=None):
        return run(command + list(parts), capture=capture, data=data, env=env)

    # Start the private stack first. Public routing is enabled after account/readiness checks.
    services = deployment_services(values)
    if "ollama" not in services:
        compose("stop", "ollama")
    compose("up", "--build", "-d", "--wait", "--wait-timeout", "180", *services)
    for key in ("OLLAMA_MODEL", "OLLAMA_EMBED_MODEL"):
        if "ollama" in services and values[key]:
            print("Preparing model:", values[key])
            compose("exec", "-T", "ollama", "ollama", "pull", values[key])
    status = json.loads(
        compose(
            "exec", "-T", "api", "python", "-m", "platform_api.bootstrap", "--status", capture=True
        )
    )
    document_id = status.get("document_id")
    if not status["initialized"]:
        email = args.owner_email or input("Owner email: ").strip()
        name = args.organization or input("Organisation name: ").strip()
        if args.password_stdin:
            password = sys.stdin.readline().rstrip("\r\n")
        else:
            password = getpass.getpass("Choose a password (16–256 characters): ")
            if password != getpass.getpass("Repeat password: "):
                raise SetupError("Passwords did not match. Rerun setup to finish account creation.")
        # Send the secret over stdin, never in process arguments or the saved .env.
        payload = json.dumps({"email": email, "name": name, "password": password})
        result = json.loads(
            compose(
                "exec",
                "-T",
                "api",
                "python",
                "-m",
                "platform_api.bootstrap",
                "--stdin",
                capture=True,
                data=payload,
            )
        )
        document_id = result.get("document_id")
    else:
        print("Existing accounts preserved. Sign in with your current credentials.")
    check = ["exec", "-T", "api", "python", "-m", "platform_api.readiness"]
    if document_id:
        check += ["--document", document_id]
    compose(*check)
    if values["APP_DOMAIN"]:
        compose("up", "-d", "caddy")
        url = "https://" + values["APP_DOMAIN"]
        wait_public(url)
    else:
        url = "http://localhost:" + values["APP_PORT"]
    print("Setup complete. Sign in at " + url)
    if mode == "runtime":
        print(
            "Ask: How do I upload my business documents? Then replace the starter guide with your information."
        )
    else:
        print("Connect public workspaces to their independently deployed chatbot studios.")
    if not args.no_browser:
        webbrowser.open(url)


if __name__ == "__main__":
    try:
        main()
    except (SetupError, OSError, ValueError) as exc:
        print("Setup stopped: " + str(exc), file=sys.stderr)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nSetup interrupted. Rerun the same command to continue.", file=sys.stderr)
        sys.exit(1)
