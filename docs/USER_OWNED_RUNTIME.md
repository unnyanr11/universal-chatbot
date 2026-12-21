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

1. Install the repository on the user's own machine or server using the documented Docker/Compose setup wizard. For internet-facing installations use the user's chosen domain and HTTPS, with their own database and AI provider. No hosted database password or provider key from the operator is needed. The self-hosted local/bootstrap workspace retains access to the complete visual builder.
2. Create an owner account on the separate installation. No cross-installation single sign-on or automatic deployment is implemented.
3. Open the shared platform portal, select the public workspace, and save the runtime origin (for example, `https://chat.example.com`).
4. Follow **Open your chatbot studio**, sign in on that server, create the assistant and add approved knowledge. Publish from that server and install its generated widget code on the user's website.

Heavy requests travel directly to the user's runtime. Their visitors do not need central platform accounts. Running the runtime on their own infrastructure does not imply hosting or AI providers are free; the runtime owner is responsible for their provider terms, resource limits, security and charges.

## Existing managed public workspaces

This is a deliberate change in the default hosting model. Central chat/widget/worker operations for public workspaces are denied, including old guest and preview sessions; publish new widgets on the independent runtime. Documents and old data are not automatically migrated or deleted. Owners can list/download each previously stored document through the migration panel, import it into their own runtime, verify the new assistant, then explicitly delete old copies. Source deletion redacts dependent answers in the old workspace. Retained data and database backups continue to consume storage until handled through the appropriate retention procedures. The portal also supports user-scoped existing-activity export/erasure; this does not export every shared business record or reconstruct an assistant automatically.

## Operator rollout

- Back up the database and run `python -m platform_api.migrate` (schema 13).
- Deploy the API and frontend, and restart the worker using the **same** policy. Leave `PUBLIC_WORKSPACE_RUNTIME=external` (default). The compatibility value `managed` deliberately allows older public-hosted behavior and should be used only if the operator accepts its resource costs.
- Operator/bootstrap trusted workspaces continue to use the existing hosted functions. Public workspace endpoints fail closed, including newly added endpoints that are not on the control-plane allowlist. Explicit invitations to a trusted workspace still grant the permissions of that trusted workspace.
- The worker excludes public documents, source backfill, website watches, reminder delivery and webhook deliveries from claims. Existing queued tasks remain retained rather than silently marked successful or deleted. Restart both processes together so older running workers do not continue offloaded jobs. Idle polling backs off to 15 seconds and routine expiry cleanup runs roughly every minute.
- Review existing trusted workspace membership, sign-up abuse limits, backup policy and old stored data. The central application still uses database and network resources for accounts, admin requests, allowed downloads, login rate limits and operating trusted workspaces. This design reduces the hosted workload; it does not guarantee a zero bill or prevent all malicious request traffic.

A runtime URL is a bookmark, not proof of ownership or a managed connection. Do not paste secrets, query tokens or credentials into it. No database connection string, AI credential, or live server access is required by the central portal.
