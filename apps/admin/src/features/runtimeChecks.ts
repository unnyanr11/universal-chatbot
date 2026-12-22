export type Snapshot = {
  checked_at: number;
  guard_enabled: boolean;
  resources: {
    available_memory_mib: number | null;
    memory_limit_mib: number | null;
    cpu_pressure_percent: number | null;
    busy: boolean;
    reasons: string[];
  };
  indexing: {
    total: number;
    ready: number;
    failed: number;
    processing: number;
    queued: number;
    awaiting_retry: number;
    unknown: number;
    ready_with_warning: number;
  };
  optimizations: {
    query_embedding_cache: boolean;
    shared_embeddings: boolean;
    sql_semantic_ranking: boolean;
    hnsw_requested: boolean;
    embedding_model_configured: boolean;
  };
};

export type SetupResults = {
  provider: { status: string } | null;
  budget: {
    daily_limit: number;
    remaining_today: number;
    reset_at: number;
  } | null;
  integration: {
    published: boolean;
    enabled: boolean;
    daily_limit: number;
  } | null;
};
type State = "ready" | "review" | "action" | "unknown";
export type Check = {
  title: string;
  state: State;
  detail: string;
  destination?: "Settings" | "Knowledge" | "Chat" | "Integrate";
  action?: string;
};

export function setupChecks(
  snapshot: Snapshot,
  results?: SetupResults,
): Check[] {
  const { resources: r, indexing: k } = snapshot;
  const measured =
    r.available_memory_mib != null &&
    r.memory_limit_mib != null &&
    r.memory_limit_mib > 0 &&
    r.cpu_pressure_percent != null;
  const capacity: Check = r.busy
    ? {
        title: "Server resources",
        state: "action",
        detail:
          "Local resource pressure is high. Wait for other workloads to finish, or ask your runtime administrator to review resource limits. " +
          (snapshot.guard_enabled
            ? "Automatic protection is enabled."
            : "Automatic protection is disabled."),
      }
    : {
        title: "Server resources",
        state: measured ? "ready" : "unknown",
        detail: measured
          ? "No high pressure detected in the measured resources."
          : "Some local resource readings are unavailable. This is not a complete health check.",
      };
  const waiting = k.queued + k.processing + k.awaiting_retry;
  const knowledge: Check = {
    title: "Knowledge and indexing",
    destination: "Knowledge",
    action: "Open Knowledge",
    ...(k.failed > 0 || k.ready_with_warning > 0 || k.unknown > 0
      ? {
          state: "action" as const,
          detail:
            "Some sources need attention. Review indexing warnings or failed sources; retry only after correcting the cause.",
        }
      : waiting > 0
        ? {
            state: "review" as const,
            detail: `${waiting} source(s) are waiting or processing. Keep your runtime worker running, then refresh the snapshot.`,
          }
        : k.ready === 0
          ? {
              state: "action" as const,
              detail:
                "Add approved business information before testing knowledge-based answers.",
            }
          : {
              state: "ready" as const,
              detail: `${k.ready} active source(s) are ready. Test the actual answers before publishing.`,
            }),
  };
  const provider = results?.provider?.status;
  const ai: Check = {
    title: "AI connection",
    destination: "Settings",
    action: "Open AI settings",
    ...(provider === "available"
      ? {
          state: "ready" as const,
          detail:
            "The local model was found. Response generation has not been tested.",
        }
      : provider === "configured"
        ? {
            state: "review" as const,
            detail:
              "Cloud settings are present. Credential validity and generation are not verified; a provider test may incur charges.",
          }
        : provider === "unconfigured"
          ? {
              state: "review" as const,
              detail:
                "AI is optional. Source-only answers can be used without an AI provider.",
            }
          : provider === "model_missing" || provider === "unavailable"
            ? {
                state: "action" as const,
                detail:
                  "Check the local model installation or saved provider configuration. Source-only mode remains an option.",
              }
            : {
                state: "unknown" as const,
                detail: results
                  ? "The provider check did not return a known status. Try again."
                  : "Run connection checks to inspect the configured provider.",
              }),
  };
  const b = results?.budget;
  const budget: Check = {
    title: "AI request budget",
    destination: "Settings",
    action: "Review AI budget",
    ...(b == null
      ? {
          state: "unknown" as const,
          detail: results
            ? "The budget check failed. Try again."
            : "Run connection checks to see the remaining request allowance.",
        }
      : b.daily_limit === 0
        ? {
            state: "review" as const,
            detail:
              "AI generation is intentionally paused by a zero daily limit. Source-only answers do not require this allowance.",
          }
        : b.remaining_today === 0
          ? {
              state: "review" as const,
              detail:
                "Today's AI request limit is reached. Wait for the daily reset or review the limit; raising it can increase provider fees.",
            }
          : {
              state: "ready" as const,
              detail: `${b.remaining_today.toLocaleString()} generation attempts remain today. This is not a currency limit.`,
            }),
  };
  const i = results?.integration;
  const publishing: Check = {
    title: "Publishing and installation",
    ...(i == null
      ? {
          state: "unknown" as const,
          detail: results
            ? "Publishing status could not be checked. Try again."
            : "Run connection checks to inspect publication and guest chat.",
        }
      : !i.published
        ? {
            state: "review" as const,
            detail:
              "The assistant is private. Review and publish the draft only when you are ready.",
            destination: "Settings" as const,
            action: "Review publication",
          }
        : !i.enabled
          ? {
              state: "review" as const,
              detail:
                "A version is published, but guest chat is disabled. Enable it only if you want external visitors.",
              destination: "Integrate" as const,
              action: "Open integration",
            }
          : i.daily_limit === 0
            ? {
                state: "review" as const,
                detail:
                  "Guest chat is enabled with a zero daily limit. Review whether this pause is intentional.",
                destination: "Integrate" as const,
                action: "Review guest limit",
              }
            : {
                state: "review" as const,
                detail:
                  "Guest chat is enabled. Run the installation check on your own website; reachability has not been tested.",
                destination: "Integrate" as const,
                action: "Check installation",
              }),
  };
  return [capacity, knowledge, ai, budget, publishing];
}
