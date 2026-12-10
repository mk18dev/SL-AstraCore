# Security policy

## Supported code

Security fixes are developed against the latest commit on `main`. Older commits,
tags and locally modified builds are not maintained as separate supported
releases; a fix ships in the next tagged release.

## Reporting a vulnerability

Do not publish credentials, exploit details, or sensitive repository data in a
public issue. Use GitHub's private vulnerability reporting / security advisory
flow for this repository. If that feature is not enabled, contact the repository
owner privately through GitHub before disclosing details.

## Authentication and authorisation

Reads are public; writes are not. `GET`, `HEAD` and `OPTIONS` are served to an
anonymous visitor as a **viewer** - status, graph, files, context, metrics and
the event stream need no token. Everything that changes state needs one:
registering or removing a repository, applying a patch, running the agent and
saving provider settings.

- `ASTRA_TOKEN` (or a random token generated and printed at startup) is the
  **admin** token.
- `ASTRA_OPERATOR_TOKEN` is optional and may run the agent, apply patches and
  replay the journal, but may not change provider settings or add/remove
  repositories.
- `ASTRA_READONLY_TOKEN` is optional and grants nothing beyond what an anonymous
  read already has; it exists for clients that always send a header.

`/api/providers*` stays private even as a read, because it names the model
endpoint and whether a key exists. `/openapi.json` is public, like `/docs`: the
schema carries no data.

Tokens are compared with `hmac.compare_digest`, and every candidate is compared
after a match, so a wrong token does not leak which one was close. The required
role is derived from the HTTP method and path in `astra/auth.py`, not from the
client: `needs_token()` answers "does this request change state" and
`required_role()` answers "how much may this identity do". There is no switch
that turns authentication off.

A shared link may carry the token as `?token=...`. The page immediately moves it
into `sessionStorage` and removes it from the address bar, but the initial
request line (and therefore any access log or TLS-terminating proxy in front of
the server) can contain it. Prefer the `Authorization` header for anything
other than a deliberate share link, and rotate `ASTRA_TOKEN` to invalidate old
links.

Because reads are public, anyone who can reach the dashboard can read the graph
it indexed: file paths, symbols, commit summaries and context packs. Bind to
loopback, or put the instance behind your own access control, if the indexed
tree is not meant to be seen by whoever can reach the port.

Requests per token are rate limited in memory (default 600/minute, configurable
with `ASTRA_RATE_LIMIT_PER_MINUTE`, disabled at `0`) and answer `429` with
`Retry-After` when exceeded. Anonymous reads are keyed by the first
`X-Forwarded-For` hop when a proxy sets it, otherwise they share the direct
address; a caller can only exhaust its own ceiling.

## Deployment model

SL-AstraCore is a local-first, single-user repository analysis tool. It is not
a multi-tenant service.

- Direct dashboard launches bind to `127.0.0.1` by default. Setting
  `ASTRA_HOST` explicitly opts into a different bind address.
- The Docker image binds inside the container to `0.0.0.0` so port publishing
  works. Do not publish it directly to an untrusted network. Put it behind a
  TLS-terminating reverse proxy and firewall.
- The hosted profile runs as a serverless function with a 60-second ceiling and
  a non-persistent `/tmp`. It re-indexes on cold start and stores the graph,
  registry and journal under `/tmp/astra`. Nothing written there survives the
  instance.

## Secrets at rest

Provider API keys are stored under `$ASTRA_HOME` (`~/.astra` by default) and are
protected in this order, with the scheme recorded in `providers.json` and
reported by the API rather than implied:

1. the OS credential store through `keyring` (Windows Credential Manager, macOS
   Keychain, Secret Service);
2. Windows DPAPI (`CryptProtectData`), bound to the current Windows account;
3. plain text with owner-only permissions (`0600` on POSIX).

The third case is reported as `plain`; it is weaker protection, not encryption.
Never commit `providers.json`, copy it into support bundles, or share the
`.astra` directory.

Remote provider endpoints must use HTTPS. Plain HTTP is accepted only for
loopback endpoints such as local Ollama. Only configure endpoints you trust:
the API key is sent to the configured endpoint.

## Content security

- The SPA is one inlined HTML file, so the CSP allows `'unsafe-inline'` for
  scripts and styles. Everything else is locked to the origin: no remote
  scripts, no frames, `object-src 'none'`, `base-uri 'none'`,
  `frame-ancestors 'none'`, plus `nosniff`, `Referrer-Policy: no-referrer`
  and HSTS at the host.
- Request bodies are capped at 16 MiB on the declared length, and the
  patch/reply fields have their own caps.
- Cross-origin requests are refused unless the `Origin` host equals the request
  `Host` (or is loopback), in addition to the token check.
- The application never writes HTML with `innerHTML`; the chart tooltip and
  rows are built with DOM APIs.

## Untrusted input

Repository source, documentation and model output are untrusted. A repository
can contain instructions aimed at the model; the agent loop treats them as data.
Review proposed edits and their diffs, and never execute generated code just
because a model proposed it. Applying a reviewed proposal is a separate,
explicit operation with stale-file and path-containment checks.

## Known limitations

These are documented rather than represented as stronger protections:

- One bearer-token boundary with three fixed roles; no per-user identities,
  audit trail of who did what, or password recovery.
- The application does not terminate TLS itself.
- Provider credentials may end up in plain text when neither keyring nor DPAPI
  is available.
- The hosted function has no durable storage and a 60-second execution limit.
