# User-owned chatbot infrastructure

## Architecture

The default public-workspace policy separates a shared account/control plane from a user's separately deployed full Assistant Studio runtime.

| Shared platform | User's runtime |
|---|---|
| Account identity, login, sessions | AI generation, embeddings, provider secrets |
| Organization, membership and invitations | Document uploads, extraction, OCR, vector and keyword indexes |
| Project record and runtime origin | Website crawling, revision monitoring and workers |
| Security rate limits and administrative events | Conversations, feedback, customer activity records |
| Explicit access to legacy stored data | Public chat/widget traffic, bookings, workflows, diagnostics and webhooks |

The central browser never forwards its platform bearer token, passwords, provider keys or connection strings to the external link. It does not fetch or health-check the supplied origin. The user's browser opens a separately authenticated site in a new tab; the central backend is not a reverse proxy. HTTPS is required for remote origins; loopback HTTP is permitted for local setup.

## Set up a runtime

1. Open **Your infrastructure → Set up your own runtime** in the public portal. Choose private/local or internet-facing hosting, the operating system, and source-only, local AI, or a cloud provider. The browser generates copyable setup commands; no infrastructure is provisioned by the portal. Install the repository on the user's own machine or server using the documented Docker/Compose setup wizard. For internet-facing installations use the user's chosen domain and HTTPS, with their own database and AI provider. No hosted database password or provider key from the operator is needed. The self-hosted local/bootstrap workspace retains access to the complete visual builder.
2. Create an owner account on the separate installation. No cross-installation single sign-on or automatic deployment is implemented.
3. Open the shared platform portal, select the public workspace, and save the runtime origin (for example, `https://chat.example.com`).
4. Follow **Open your chatbot studio**, sign in on that server, create the assistant and add approved knowledge. Publish from that server and install its generated widget code on the user's website.

Heavy requests travel directly to the user's runtime. Their visitors do not need central platform accounts. Running the runtime on their own infrastructure does not imply hosting or AI providers are free; the runtime owner is responsible for their provider terms, resource limits, security and charges.

## Existing managed public workspaces

This is a deliberate change in the default hosting model. Central chat/widget/worker operations for public workspaces are denied, including old guest and preview sessions; publish new widgets on the independent runtime. Documents and old data are not automatically migrated or deleted. Owners can export each saved assistant profile from the migration panel and then use **New chatbot → Import assistant profile** on their own runtime. The imported assistant is a new private draft containing the validated appearance and behavior configuration. Provider secrets, source documents, conversations, previous publishing state, and allowed website domains are excluded. Owners can list/download each previously stored document through the migration panel, import it into their own runtime, verify the new assistant, then explicitly delete old copies. Source deletion redacts dependent answers in the old workspace. Retained data and database backups continue to consume storage until handled through the appropriate retention procedures. The portal also supports user-scoped existing-activity export/erasure; this does not export every shared business record or reconstruct an assistant automatically.

## Operator rollout

- Back up the database and run `python -m platform_api.migrate` (schema 21).
- Deploy the API and frontend, and restart the worker using the **same** policy. Leave `PUBLIC_WORKSPACE_RUNTIME=external` (default). The compatibility value `managed` deliberately allows older public-hosted behavior and should be used only if the operator accepts its resource costs.
- Operator/bootstrap trusted workspaces continue to use the existing hosted functions. Public workspace endpoints fail closed, including newly added endpoints that are not on the control-plane allowlist. Explicit invitations to a trusted workspace still grant the permissions of that trusted workspace.
- The worker excludes public documents, source backfill, website watches, reminder delivery and webhook deliveries from claims. Existing queued tasks remain retained rather than silently marked successful or deleted. Restart both processes together so older running workers do not continue offloaded jobs. Idle polling backs off to 15 seconds and routine expiry cleanup runs roughly every minute.
- Review existing trusted workspace membership, sign-up abuse limits, backup policy and old stored data. The central application still uses database and network resources for accounts, admin requests, allowed downloads, login rate limits and operating trusted workspaces. This design reduces the hosted workload; it does not guarantee a zero bill or prevent all malicious request traffic.

A runtime URL is a bookmark, not proof of ownership or a managed connection. Do not paste secrets, query tokens or credentials into it. No database connection string, AI credential, or live server access is required by the central portal.

## Completely lightweight operator portal (optional)

Set `PLATFORM_MODE=control-plane` on the shared API and its worker if you want **every** workspace, even trusted operator workspaces, to use independent runtimes. The normal default is `PLATFORM_MODE=runtime`, which preserves trusted local execution and still blocks public hosted workloads unless deliberately enabled. Unknown mode values cause startup failure rather than falling back to shared execution.

For the Docker installer, run this from the repository on the operator's own portal server:

```sh
python3 scripts/setup.py --deployment-mode control-plane --domain chat.example.com --no-browser
```

Use your actual domain and DNS, or replace the domain option with `--local` for a private trial. This starts the database, API and maintenance worker, not Ollama. The fresh initial owner has no assistant, starter guide or indexing job. Readiness verifies only database, account and UI. Existing assistants and queues remain in storage and cannot execute in this mode, even with `PUBLIC_WORKSPACE_RUNTIME=managed`. The worker runs expiry maintenance about once per minute, with no heavy work polling. Old widget links stop working for all workspaces. Restart every API and worker using the same setting; a previously running older process can still have in-flight work.

The portal does not require model-provider credentials. Existing credentials and source records are not deleted automatically. Set `PLATFORM_MODE=runtime` on a separate user-owned instance, or rerun the installer with `--deployment-mode runtime` to re-enable trusted local execution deliberately. The user-facing wizard always generates runtime commands, never the central-only mode.

## Reduced model-service footprint

On a user-owned server, source-only setup skips generation and embeddings. A cloud model can be combined with lexical retrieval via `--no-local-embeddings`, eliminating the need to start an Ollama container. Choose `--enable-local-embeddings` when local semantic search is desired. The installer starts the model service only when a local model or embedding model is selected and stores the source-only and embedding choices for reruns. It stops Ollama when not needed; existing model volumes are preserved. A runtime with Ollama stopped cannot serve local models until the service is explicitly enabled again.

These setup options control compute, not provider pricing, and do not guarantee a free deployment.

### Repeated AI answers

Published assistants default to exact, same-user automatic answer reuse. The user-owned runtime holds a bounded in-memory index of saved message IDs for up to ten minutes. It has no separate cache service or central database writes. Owners may switch reuse off in assistant configuration and publish that change. New conversations still save their own messages; deleted originals, changed publications and source redaction invalidate reuse.

### Backup AI connection

After migrating to schema 15, open Settings → Optional backup AI model. Select a model and save your own connection credentials. Cloud connections require separate consent because the backup may receive the same question and source context. Saving activates failover for Automatic mode; disconnect the backup to revert to primary-only generation. Both attempts and each connection test consume the existing daily AI allowance. Failed requests may still be billed by providers; connect only services on your own runtime and account. No backup credentials or inference traffic go through the external-only portal.

### AI token usage and estimated costs

After schema 16, open Settings → AI request budget → Token usage and estimated cost. Enter your own model's flat input and output USD prices per million tokens, or leave both blank if unknown. Model changes deactivate old rates. Costs are estimates for reported, priced generation attempts only; missing reports are not free requests. The counters are stored only on the executing runtime, with no additional central database calls.

### Repeated semantic queries

To reduce customer-runtime model traffic, set `QUERY_EMBED_CACHE=1` in the runtime's environment
(or Compose `.env`) and restart the API. The default is off, and a control-plane-only
installation never allocates this cache. Each API process can reuse exact query embeddings for
the same assistant, embedding model and server URL for up to two minutes. It holds at most 512
entries and 4 MiB of packed vector data plus small index overhead. Entries expire lazily on lookup
or subsequent cache writes; restart clears all entries. It stores keyed digests (not raw query
text), but vectors may still encode information about the queries, so enable only where appropriate
for your data retention policy. Restart the API after replacing model weights under the same tag.

Every search still checks the current knowledge and publication in the runtime database. No
document, citation or search result is cached, and failures are not cached. Hybrid and automatic
retrieval retain their keyword path and fallback behavior. Pure semantic searches omit the unused
keyword-ranking query. Separate API workers do not share cache entries, and concurrent misses may
still invoke the model independently. No extra database, cache server, central traffic or schema
migration is required.

### Resource-aware runtime admission

On resource-constrained customer servers, set `RUNTIME_RESOURCE_GUARD=1` in the runtime's
environment (or Compose `.env`) and restart the API and worker. This optional guard reads local
Linux memory availability and cgroup v2 memory and CPU pressure files, with a five-second
process-local sampling interval. It uses the smaller of the observed host and finite cgroup memory
budgets, subtracts reclaimable inactive file cache, and treats available memory below 10% (clamped
to 32–256 MiB) or CPU pressure `some avg10` of at least 50% as busy. Missing measurements do not
block execution. On platforms without these Linux files, the guard may have no usable readings.

The worker defers new document claims, website checks and lexical backfill under pressure, then
rechecks after 15 seconds. Queued ingestion retains its retry budget. Routine expiry and reminder
maintenance still runs; webhook delivery continues at the reduced loop frequency. Already started
jobs are not interrupted. Local generation and semantic retrieval reject new heavy work while
busy; automatic retrieval can fall back to lexical, and existing generation fallback rules still
apply. Independently of the optional guard, query embedding misses share the API process's existing
generation semaphore, with a 100 ms admission deadline and 65 s overall embedding deadline.

Run `python -m platform_api.doctor` on the runtime for local pressure and guard status. No metrics
are sent to the shared platform or stored in the database. The probe is advisory, not an OS quota:
it does not measure GPU/VRAM, siblings in other containers, remote model hosts or remote database
load, and per-process concurrency limits do not coordinate separate replicas. Set container/model
server limits separately for hard resource isolation. Guard defaults off to avoid imposing
unmeasured deployment-specific admission thresholds.

### Visual runtime health

The **Runtime health** tab is available to owners and administrators of a runtime workspace.
Open it to load an on-demand snapshot and use **Refresh snapshot** to update it. The portal's
public workspaces (including legacy managed public workspaces) cannot access the resource
endpoint. The tab shows available memory, CPU pressure, resource guard status, active knowledge
source counts and runtime optimization configuration. Job processing is inferred from an active
lease, not a worker heartbeat; ready sources may still have indexing warnings.

**Check AI connection** uses the existing provider status endpoint, which checks local model
availability or cloud configuration without generating a paid completion. Cloud configuration
is not verified credential validity. No polling, history collection, telemetry export or schema
migration is added. Measurements are local to the API's observed environment, may be unavailable
on unsupported platforms, and are not production performance or cost benchmarks.

### Guided troubleshooting

In Runtime health, owners and administrators can follow **Setup and troubleshooting**.
The resource and indexing checks reuse the current snapshot. **Run connection checks** explicitly
reads the existing provider status, generation-budget and publishing endpoints in parallel.
Individual failures are reported as not verified; optional source-only mode, paused generation
budgets, private drafts and disabled guest chat are legitimate choices, not deployment failures.
Use the suggested Studio navigation buttons to review settings, knowledge, installation and private
chat. Refreshing the runtime snapshot clears the prior connection-check results.

The checks never change configuration, increase a budget, publish, install a widget, provision
infrastructure or generate an AI completion. Website reachability and cloud credentials still
require their existing explicit tests; there is no background polling or central telemetry.
The older installation diagnostics now use an aggregate and return at most 20 recent active-source
issues, with an exact total count; archived sources are excluded.

### No-code workflow draft preview

Open Workflows, choose a starting template, edit the steps, then select **Preview without saving**.
Enter synthetic text, whole numbers or yes/no values and run a local preview to inspect the
conditional path. Try different inputs to check each branch. The preview is browser-only, never
executes live tools or writes a run record, and clears when the graph changes. The saved dry run
and private chatbot preview remain necessary for runtime and publication validation. New templates
do not create tickets or feedback ratings automatically.

### Read-only REST connections

Open **Tools → External REST connections** in your customer-owned Studio and identify
the project ID. The runtime operator adds a catalog of approved endpoints to the
customer's environment, not to the central platform. Example (replace the project ID,
URL, field and placeholder token):

```dotenv
REST_CONNECTIONS='[{"id":"status","project_id":"YOUR_PROJECT_ID","name":"Service status","url":"https://api.example.com/status","field":"available","token_env":"REST_TOKEN_1"}]'
REST_TOKEN_1=YOUR_PRIVATE_TOKEN
```

For Compose, recreate the API container after changing these environment values.
The default Compose file forwards REST_TOKEN_1 through REST_TOKEN_5 to the API only.
For a native deployment, any REST_TOKEN_* name meeting the catalog validation is allowed.
Omit token_env for an unauthenticated endpoint. Use a read-only scoped token and a
non-sensitive response field. Do not put credentials in URLs or commit your environment file.

Refresh the catalog in Tools, select the approved connection and test it explicitly.
In Workflows add a **Read external API** node, choose the connection and name its result
variable. Use a condition to compare that variable with an expected value. The lookup
runs during an explicit live Studio workflow run; the test also performs a real GET.
Dry runs stop before the lookup. Generic REST lookups cannot execute in public chat; native connectors may opt in using the policy below.

The catalog supports at most 20 entries, with up to one lookup per workflow. Only fixed
public HTTPS GET URLs without dynamic parameters, redirects, query strings or embedded
credentials are supported. Responses are limited to 64 KiB, and only a selected top-level
string (up to 1,000 characters), safe integer or boolean is returned. The selected value
may be saved in customer-owned workflow run history, so do not select private data.
Requests are DNS-pinned, blocked from private destinations, and limited to two concurrent
requests per API process. The external provider can charge for real requests.

No central database schema changes, background requests, cloud proxy or central
credential storage are required. Operator approval is required for every connection;
OAuth for generic REST, public-chat generic REST actions, arbitrary user-supplied URLs and write operations are not
supported in this release.

### Integration marketplace

Open **Tools → Integration marketplace** on a customer runtime. Choose a spreadsheet,
CRM, commerce, calendar, support, or custom REST recipe. The recipe describes a
non-sensitive value that your own service or API bridge can expose. It is not a native
OAuth connection to the named third-party platform; the customer must provide the
compatible fixed HTTPS endpoint and arrange upstream access independently.

Enter a name, a unique connection ID, the endpoint and a response field. Select a
credential slot only if needed; the actual token never belongs in this form. The example
response checker runs entirely in browser memory, using synthetic JSON. It checks the
shape and approximate scalar compatibility, not DNS, authentication or live response
behavior. The Python runtime remains authoritative (including strict integer parsing).

Download the connection configuration. Append its JSON object to the existing
REST_CONNECTIONS array, preserving all projects' entries. Do not replace the entire
catalog with the downloaded single object. Set the chosen REST_TOKEN_* environment
variable on the API only; avoid accidentally reusing an unrelated credential slot.
Recreate the API container or restart the native API process with the updated environment.
Refresh approved connections in Tools, explicitly test the connection, and add
**Read external API** in Workflows.

The form, examples, validation and export are browser-only; none creates a connection,
changes the database or contacts an external provider. A real test or explicit live
Studio workflow may incur costs on the customer's infrastructure.

### Native Google Sheets

Use **Tools → Integration marketplace → Google Sheets (native)**. Unlike the
generic spreadsheet recipe, this adapter directly calls the Google Sheets API.
It requires no custom bridge and does not require a publicly shared spreadsheet.

1. In the customer's Google Cloud project, enable the Google Sheets API and create
   a dedicated service account. See [Google's server-to-server authorization guide](https://developers.google.com/identity/protocols/oauth2/service-account).
   Avoid broad project roles and domain-wide delegation. The runtime supports service
   account JSON keys, not interactive Google user sign-in, ADC, or workload identity.
   If the customer's organization prohibits keys, keep the connector disabled.
2. Share a dedicated spreadsheet containing only approved non-sensitive information
   with the service account email as **Viewer**. The OAuth scope is read-only, but
   Google grants permissions at spreadsheet level, not cell level. The operator
   must not share sensitive workbooks with this account.
3. In Studio enter the Google Sheets link or ID, exact tab name and a single cell
   such as B2. Choose a dedicated credential slot and download the JSON entry.
4. The runtime administrator appends the entry to the existing REST_CONNECTIONS
   array. For example:

```json
{
  "kind": "google_sheets",
  "id": "stock",
  "project_id": "YOUR_PROJECT_ID",
  "name": "Public stock count",
  "spreadsheet_id": "YOUR_SPREADSHEET_ID",
  "sheet_name": "Inventory",
  "cell": "B2",
  "credential_env": "SHEETS_SERVICE_ACCOUNT_1"
}
```

5. Inject the service account JSON securely into the selected environment variable
   on the customer's API container/process (five slots are supported).
   Compose forwards these slots only to the API. Use the customer's secret-management
   tooling; never paste the key into Studio, a repository, a shared file,
   logs or screenshots. Preserve existing REST_CONNECTIONS entries. Recreate the
   API container or restart the process with the updated configuration.
6. Refresh approved connections, select the Sheets connection and explicitly test it.
   Add **Read external API** to a Studio workflow and use its scalar result in a branch.
   Blank cells, ranges, decimals, unsafe integers and strings exceeding 1,000
   characters are rejected. A failed authorization or read does not silently invent a value.

The runtime uses Google's official Python authentication library with a fixed token
endpoint, restricted HTTPS transport, and the spreadsheets.readonly scope. It requests
one cell using [spreadsheets.values.get](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/get)
and selects the values field only. OAuth token responses are capped at 16 KiB and cell
responses at 64 KiB. Tokens are cached in process memory for at most five credential-and-scope
fingerprints, with expiry headroom; cell values are not cached. Revocation/permission
failures invalidate the cached token, and a changed key creates a new fingerprint.
No redirects, automatic retries, background sync, or central database changes are
introduced. Operator-approved live Studio runs may store the selected value in
customer-owned workflow history. Public-chat reads require explicit opt-in (see below); write access remains disabled.

### Native Google Calendar and WooCommerce

These two read-only recipes are available under **Tools → Integration marketplace**.
The browser generates a configuration entry only; an operator must approve and
install it. Both integrate with the existing **Read external API** workflow step.

#### Google Calendar availability

1. Enable the Google Calendar API in the customer's Google Cloud project and create
   a dedicated service account. Share only an approved business calendar with that
   account using free/busy-only viewing access (not event details or editing).
   Do not grant domain-wide delegation. This adapter uses a service-account key,
   not interactive Google sign-in or workload identity.
2. Select **Google Calendar (native)**, enter the explicit calendar ID (email-style),
   set a 5–1,440 minute window and choose an unused calendar credential slot.
3. Download the configuration and append it to the existing REST_CONNECTIONS array:

```json
{
  "kind": "google_calendar",
  "id": "calendar",
  "project_id": "YOUR_PROJECT_ID",
  "name": "Business availability",
  "calendar_id": "your-calendar-id@group.calendar.google.com",
  "minutes": 30,
  "credential_env": "CALENDAR_SERVICE_ACCOUNT_1"
}
```

4. Securely inject the service-account JSON into the chosen
   CALENDAR_SERVICE_ACCOUNT_1 through CALENDAR_SERVICE_ACCOUNT_5 variable on the
   customer API process. Compose forwards these only to the API. Never upload,
   log or commit the key. Recreate or restart the API, refresh approved
   connections, and explicitly test.

The adapter uses the [Google Calendar Freebusy query](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy/query)
with the calendar.events.freebusy OAuth scope. Each invocation checks one explicit
calendar for the window starting at the runtime's current UTC time. It returns
true only when no overlapping busy periods are reported. A provider permission
error, missing calendar, group expansion or malformed response fails closed.
An empty calendar is not proof of business opening hours or a guaranteed bookable slot.
No events are listed, created, changed or booked, and event times are not returned
to Studio. Tokens are cached by credential **and scope** in the existing bounded
Google token cache; no access token can be reused across Calendar and Sheets scopes.
Responses are capped at 64 KiB; there is no background polling or automatic retry.

#### WooCommerce stock status

1. Ensure the customer store's WooCommerce Store API is available publicly over
   HTTPS and the intended product is published and not password protected.
2. Select **WooCommerce (native)**. Enter the WordPress site base URL (including a
   simple installation subdirectory if applicable) and a single numeric product ID.
   Do not enter admin URLs, keys, cookies or other credentials.
3. Download and append the entry to the existing REST_CONNECTIONS array:

```json
{
  "kind": "woocommerce",
  "id": "inventory",
  "project_id": "YOUR_PROJECT_ID",
  "name": "Public stock status",
  "store_url": "https://shop.example.com",
  "product_id": 42
}
```

4. Recreate or restart the customer API, refresh approved connections and explicitly test.

The adapter performs one unauthenticated [Store API product lookup](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)
using WordPress's [_fields parameter](https://developer.wordpress.org/rest-api/using-the-rest-api/global-parameters/)
to request only the ID, stock flag and password-protection flag. It requires a
compatible WooCommerce version exposing these fields, checks the returned ID and
rejects missing or password-protected products. It returns only the boolean stock
flag, not quantity, price, customer data, cart or order information. This is not a
purchase, delivery or fulfillment guarantee. DNS pinning, no redirects and a
16 KiB response cap apply. There is no provider credential or cache of stock values.

Neither connector uses a central proxy or changes the database schema. Calls occur
only during explicit connection tests, live private Studio workflow runs, or explicitly
approved public lookup workflows described below, never dry runs. The existing per-process two-request gate and project isolation
remain in force. Customer-owned workflow history may store the returned boolean.

### Opt-in published chatbot reads

Public reads are **off by default**. They are supported only for native Google Sheets,
Google Calendar and WooCommerce connections, on independent customer runtimes.
Arbitrary REST URLs, central/control-plane execution, and legacy managed public
workspaces cannot opt in. Only approve values intended for any visitor to see.
Public Sheets results must be a boolean or safe whole number; public text is
intentionally rejected even if it can be read in Studio.

1. Open a native integration recipe, enter the approved source, then select
   **Allow visitors to read this non-sensitive value**. Choose a daily lookup limit
   (1–500) and cache duration (15–300 seconds).
2. Download the configuration. The entry includes an optional policy:

```json
"public_read": {"daily_limit": 100, "cache_seconds": 30}
```

   Add this field to the native connection object in the runtime's REST_CONNECTIONS
   catalog, maintaining its existing project-scoped ID and all other settings.
   The runtime administrator must install and approve the entry. Restart/recreate
   the API and refresh approved connections. To revoke access, remove public_read
   and restart the API; the conversation trigger will stop returning provider data
   even if the workflow remains published.
3. In Workflows, create a new graph starting with exactly one **Read external API**
   step and choose the public-approved native connection. Follow it with branches,
   validations, messages or variable assignments, then End. Collect/input steps and
   any other tools are unavailable for these single-turn workflows.
4. In Builder, add a conversation trigger for the saved version marked live read.
   Use **Exact phrase** (including optional exact aliases), save, then publish.
   Use public preview or published chat to test the exact phrase. This is a real
   lookup and consumes the same budget when not cached. The matching test and
   browser draft preview do not make provider requests. Saved workflow dry runs
   never make external calls.

The public lookup budget is a durable UTC-day counter per project and connection
ID shared by all assistants, visitors and API workers on that customer database.
A cache miss reserves one attempt before provider contact; failed requests and
unsupported scalar responses consume attempts as well. Once the limit is reached,
uncached lookups return a generic unavailable message. A still-valid cached result
can be reused without spending another attempt. The budget counts connector
executions, not individual HTTP requests (Google may also need a token exchange).
Private Studio tests and explicit live Studio runs remain outside this public budget.

The API keeps at most 64 scalar results in process memory with bounded TTLs, keyed
by project connection configuration and a credential fingerprint. No response
bodies, visitor text or credentials are cached. Concurrent misses for the same
key in one process receive a temporary-unavailable response instead of duplicating
requests; each process permits at most two in-flight public keys. Multi-process
runtimes share the durable budget but not the in-memory caches. Cached availability
may be stale for the configured duration; do not present the result as a booking,
purchase or business-hours guarantee.

The existing customer IntegrationCounter table records attempts; no schema change
or central database traffic is required. Provider I/O runs off the asyncio event
loop after committing the reservation and releasing database locks. Before
persisting a response after I/O, the API rechecks the conversation, authenticated
session, published route, human handoff status and connection approval. Only the
authored workflow reply is stored in the existing conversation transcript. No
background polling, automatic provider retries, public write operations or
public generic REST execution are added.
