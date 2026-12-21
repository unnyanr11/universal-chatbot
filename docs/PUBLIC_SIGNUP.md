# Public accounts

Public signup uses Supabase Auth for email/password accounts and email confirmation.
Existing local/bootstrap/invited accounts keep their existing login. A confirmed
Supabase account cannot take over an existing local account just by sharing its email.
New public users receive one private organization, an owner membership and a project. In the default external-runtime mode the application does not create a hosted assistant. Supabase user metadata is used only for the workspace's display name;
it never supplies a role or an organization identifier.

## Operator setup

1. Keep `PUBLIC_SIGNUP_ENABLED=false` while preparing email delivery.
2. Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in the target Vercel project's
   Production environment. A legacy `SUPABASE_ANON_KEY` is also supported. Never
   use a service-role key for this flow. `SUPABASE_DATABASE_URL` and the existing
   `PROVIDER_SECRET_KEY` are still required by the application API.
3. In Supabase Auth, enable email signup and keep email confirmation enabled.
   Configure custom SMTP with your sender domain. The default Supabase mail service
   only delivers to project team addresses, so it cannot support public signups.
4. Set Supabase Auth's Site URL and allowed redirect URL to the actual public app
   URL (for this project: `https://universal-chatbot-eight.vercel.app`). Set
   `PUBLIC_APP_URL` to that same URL. Confirmation links return users to sign-in;
   URL tokens are discarded, and only a server-verified password exchange opens
   an application session.
5. Run `python -m platform_api.migrate` against the production database, or let the
   worker migrate before opening signups. Schema revision 13 includes runtime connections and account provenance. All application tables use server-only RLS/revoked Data API privileges on Supabase.
6. Set `PUBLIC_SIGNUP_ENABLED=true`, redeploy, and test with an email outside your
   Supabase project team: register, confirm the email, sign in, save a user-owned runtime address, then separately sign in to that runtime, upload a source, test a reply and publish its widget. Do not announce public availability until that complete flow passes.

Closing signups does not lock out existing public accounts. Existing account login
still requires the Supabase URL/key. Never remove the public-account policy rows
to restore a deployment default: that would allow an unintended use of operator AI.

## External runtime by default

Public workspaces use their own deployment by default (`PUBLIC_WORKSPACE_RUNTIME=external`, also the default when omitted). The platform stores account/session records, workspace and team metadata, a runtime URL, and bounded security/administrative metadata. It does not proxy chat requests or store users' runtime database credentials or AI keys. On their own instance, users operate the full visual dashboard, worker, knowledge store, guest widget, support inbox, appointments and workflows using their own infrastructure.

Public workspaces cannot execute central chatbot operations, including through pre-existing widget sessions. Existing managed documents are not deleted or transferred automatically. Workspace owners can explicitly download and remove old sources, and users can export or erase their own existing activity. Previously issued widget links on the shared server stop working for these workspaces; publish fresh links from the user's own instance. Existing operator-controlled workspaces continue to work as before.

For an intentional compatibility deployment only, `PUBLIC_WORKSPACE_RUNTIME=managed` restores the earlier public-hosting behavior (and associated storage/compute costs). Use the same policy value on the API and worker; restart both together. In managed mode public workspaces still never inherit an operator generation key or local Ollama model. This option must not be enabled if the aim is to offload public workloads.

See [USER_OWNED_RUNTIME.md](USER_OWNED_RUNTIME.md) for the architecture, setup and migration steps.

## Boundaries and limits

There is a global budget of 10 registration requests per minute and 20 login requests per minute, plus Supabase Auth's rate limits. Public accounts can own up to three workspaces; their pending invitations plus members are capped at twenty per organization. In opt-in managed mode each public project can have ten assistants and each assistant can have fifty sources of at most 2 MB each. These are beta safeguards, not a billing or unlimited-storage service.

Invited public-workspace members must sign up and confirm their own public account first before accepting an invitation in external mode. Legacy local accounts originating in public workspaces retain the public-workspace policy for new organizations, rather than gaining trusted hosting as a result of local login. Entering a trusted workspace still requires an authorized invitation.

The application uses expiring, revocable opaque sessions after Supabase sign-in, not Supabase tokens for Data API access. Password recovery UI, billing, automated account deletion and CAPTCHA are not included. Configure Supabase abuse protections and adjust rate limits before scaling beyond a small beta.
