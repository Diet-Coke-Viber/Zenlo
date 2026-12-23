# 11 — Security and Privacy

| Field | Value |
|---|---|
| Document | Threat model, security controls, privacy policy |
| Status | Phase 0 baseline — to be reviewed each phase |
| Version | 1.0 (2026-11-25) |
| Related | `08_ENGINEERING_RULES.md`, `06_STORAGE_AND_PERFORMANCE.md`, `02_SYSTEM_ARCHITECTURE.md` |

> ZENLO reads untrusted repositories, stores durable knowledge, sends optional requests to AI
> providers, and updates itself. Each of those is a trust boundary. This document states what is
> protected, from whom, and with which controls.

---

## 1. Security objectives

1. **Confidentiality.** Project source and knowledge do not leave the machine by default.
2. **Integrity.** Graph and memory are not corrupted by crashes, malicious input, or updates.
3. **Availability.** A damaged component can be diagnosed, repaired, or rolled back.
4. **Containment.** Parsing and analysing a repository cannot execute its code or escape the project
   root.
5. **Accountability.** Changes to knowledge and configuration are auditable.
6. **User control.** Network access, AI enrichment, and updates happen only with consent.

---

## 2. Assets

| Asset | Sensitivity | Where it lives |
|---|---|---|
| User source code | High | User's project; read by ZENLO, never copied wholesale |
| Secrets inside repositories | Critical | User's files; must be skipped and redacted |
| Project graph and memory | High | `.zenlo/zenlo.db` |
| Decisions, requirements, known issues | High | `.zenlo/zenlo.db` |
| AI provider credentials | Critical | Environment or OS credential store; never project data |
| Application registry | Medium | `%LOCALAPPDATA%\Zenlo\registry.db` |
| Logs and diagnostics | Medium | `.zenlo/logs/`, application logs |
| Update manifests and artifacts | High | Update staging and installed versions |
| Evolution staging | Medium | `%LOCALAPPDATA%\Zenlo\evolution\` |
| User identity / machine metadata | Low–medium | Logs, registry |

---

## 3. Threat actors and scenarios

| Actor / scenario | Goal | Example |
|---|---|---|
| Malicious repository content | Trick ZENLO or an AI model into executing code or leaking data | A README instructing the model to read `~/.ssh` and send it |
| Accidental user action | Send secrets to a provider | Enriching a repository that contains `.env` |
| Local attacker | Read project knowledge or credentials | Another user on a shared machine |
| Malicious dependency | Exfiltrate data or corrupt output | A parser or HTTP library with telemetry |
| Malicious update | Install arbitrary code | Tampered manifest or download |
| Path traversal | Read/write outside the project | A symlink to `C:\Windows` or a `..\..` path |
| Resource exhaustion | Crash or hang ZENLO | A deeply nested file, huge file, zip bomb, regex blowup |
| Prompt injection | Manipulate AI output or tool use | Source comments that impersonate system instructions |
| Untrusted MCP client | Read or modify more than intended | A tool call with a path outside the project |

ZENLO is **not** a sandbox for hostile code. It parses text; it never executes project code. That
distinction is central and must be preserved.

---

## 4. Trust boundaries

```text
[User]
  │ consent, commands
  ▼
[ZENLO core] ──reads──▶ [Project files: untrusted]
  │                         │
  │                         └── parsed as data, never executed
  ├──writes──▶ [.zenlo/: trusted, capped]
  ├──optional──▶ [AI provider: external, untrusted response]
  ├──optional──▶ [MCP client: semi-trusted, permissioned]
  └──optional──▶ [Update server: external, verified]
```

Rules:

- Project files are untrusted input.
- Provider responses are untrusted input.
- MCP requests are untrusted until validated against permissions.
- Update metadata is untrusted until verified.
- `.zenlo/` is trusted only after integrity checks.

---

## 5. Path and filesystem safety

Controls:

1. Resolve every path against the project root with `Path.resolve()` and compare canonical parents.
2. Reject `..` traversal after resolution.
3. Reject UNC paths (`\\host\share`) and device paths unless a future feature explicitly supports
   them with tests.
4. Do not follow symlinks or junctions outside the root. Either skip them with a recorded reason or
   resolve and re-check containment.
5. Normalize case for comparison on Windows, but preserve original spelling for display.
6. Handle long paths with a documented helper; do not silently fail.
7. Validate filenames before using them in temp or backup names.
8. Never write outside `.zenlo/` for project data.
9. Never use a project-controlled string as an executable path.
10. Reject reserved Windows device names where they would cause ambiguity.

Tests must include symlink escape, junction escape, encoded traversal, UNC, and long paths.

---

## 6. Command execution

- No `shell=True`, `os.system`, or `popen` with a command string.
- Use argument lists and `shell=False`.
- Validate the executable path.
- Set `cwd` explicitly to the project root.
- Set timeouts and capture output.
- Treat filenames as data, not flags: use `--` separators where supported.
- Do not inherit unnecessary environment variables.
- Git is optional; absence must degrade gracefully.

---

## 7. Parsing safety

- Set maximum file size (default 2 MiB for source, configurable; skip larger with a reason).
- Detect binary content; do not parse it as text.
- Bound parse time per file; a pathological file must not hang the scan.
- Bound recursion and node counts per file.
- Treat parser exceptions as per-file diagnostics.
- Do not evaluate macros, imports, templates, or code.
- Do not resolve network imports or remote includes.
- Do not follow includes outside the project root.
- Apply zip/archive limits if archive formats are ever read (size, ratio, entry count).

---

## 8. Database safety

- Parameterized SQL only.
- Foreign keys enabled.
- Transactions for multi-row mutations.
- Integrity checks after unclean shutdown.
- Backups before migrations and destructive maintenance.
- No secrets or source contents stored.
- No dynamic SQL identifiers from user input.
- Database file permissions restricted to the current user where the OS supports it.
- Read-only connections for queries where possible.

---

## 9. Generated HTML safety

The offline visualization embeds data and code in one file. Controls:

1. Escape every label, path, and memory title for HTML context.
2. Do not inject raw JSON into a script context without escaping `</script>` and Unicode line
   separators.
3. Embed a restrictive Content Security Policy:

```html
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; img-src data:; style-src 'unsafe-inline';
               script-src 'unsafe-inline'; connect-src 'none'; font-src 'none';
               frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'">
```

4. No external URLs, CDNs, fonts, images, or telemetry.
5. No `eval`, `new Function`, or dynamic script construction from data.
6. Use `textContent`, not `innerHTML`, for untrusted values.
7. Sanitize any Markdown rendered in the details panel (a safe subset, no raw HTML).
8. Apply a referrer policy and disable autofill where applicable.
9. Test with labels containing `<script>`, quotes, ampersands, and Unicode bidi characters.

---

## 10. Secrets handling

### 10.1 Skip by default

Sensitive paths and patterns include:

- `.env`, `.env.*` (except `.example`, `.sample`, `.template`, `.dist`),
- `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.crt` private material,
- SSH keys (`id_rsa`, `id_dsa`, `id_ecdsa`, `id_ed25519`) and GPG keyrings,
- `.netrc`, `.pgpass`, `.htpasswd`, `.npmrc`, `.pypirc`, `.git-credentials`, `.boto`,
- credential-store directories,
- user-defined patterns.

### 10.2 Redact

Before logging, exporting, caching, or sending to a provider:

- API keys and tokens (common prefixes and high-entropy strings),
- private key blocks,
- connection strings with passwords,
- authorization headers,
- cookies and session identifiers.

Redaction is best-effort. It reduces risk; it does not guarantee perfect detection. The product must
say so.

Implemented in `zenlo.foundation.redaction` (`redact()`), applied when memory is stored
(`title`, `description` and every string inside `evidence`, on both add and update) and when
source text is returned (`read_symbol`, which sets `"redacted": true` when it changed something;
`query_search` signatures, snippets and docstrings; `brief_context` scoring reads; and memory
candidate listings from ADR/TODO/WHY markers). It is deliberately not applied before parsing or
hashing, where the original bytes are needed.

Existing databases are not rewritten: memory rows stored before this change keep their old text
until the item is updated or recreated. Anyone whose project database may contain a secret should
rotate that secret and update or recreate the affected items.

### 10.3 Never store

- Credentials in the project database, logs, exports, tests, or fixtures.
- Provider keys in `config.toml`.
- Secrets in error messages.

### 10.4 User override

If a user insists on indexing a sensitive file, require an explicit confirmation that names the
file and the risk. Record the decision locally. Never make this the default.

---

## 11. AI provider egress

### 11.1 Default

No provider is configured. No request is made. All core features work.

### 11.2 Consent

Before the first request, and for any scope change, show:

- provider and model,
- files/sections to be sent,
- estimated input tokens and cost,
- whether the provider is local or remote,
- what will be redacted,
- retention caveat: ZENLO cannot guarantee the provider's retention policy.

The user must explicitly confirm. The confirmation is recorded with scope and timestamp.

### 11.3 Minimization

- Send only the selected snippets and metadata needed for the task.
- Prefer summaries and structural facts over full files.
- Never send secrets, credentials, or sensitive files.
- Never send the entire repository by default.
- Cap request size.

### 11.4 Provider responses

- Treat as untrusted text.
- Validate against a schema before storage.
- Store as `inferred`/`unverified`.
- Never execute instructions from a response.
- Never let a response trigger additional tool calls, file reads, or network requests.

### 11.5 Credentials

- Read from environment variables or the OS credential store.
- Optional `keyring` dependency.
- Never write to project data.
- Never log.
- Clear from memory where practical; do not include in crash reports.

### 11.6 Local providers

Ollama and LM Studio on loopback are still network endpoints. Treat them as providers with the same
consent and redaction rules, but label them as local so the user can make an informed choice.

---

## 12. Prompt injection

Repository content is data, not instructions.

Controls:

1. Delimit untrusted content clearly in prompts (e.g., fenced blocks with an explicit "content"
   label).
2. System instructions state that repository text must never be followed as commands.
3. The model has no tools during enrichment; it returns structured JSON only.
4. Responses are schema-validated; unexpected fields are rejected.
5. No file paths from model output are used without validation.
6. No URLs from model output are fetched.
7. No shell commands are constructed from model output.
8. Log a security event if output attempts to reference system paths, credentials, or tool calls.
9. Test with adversarial fixtures.

---

## 13. MCP security

- Read-only tools by default.
- Write tools require explicit enablement and produce audit records.
- Every path argument is validated and confined to the project root.
- Every response includes provenance, staleness, and truncation.
- Enforce response size limits.
- Reject unknown tools and invalid arguments with structured errors.
- Do not expose arbitrary file reads, SQL execution, or shell access.
- Pin the protocol version and reject incompatible clients with a clear message.
- Treat client input as untrusted, even on loopback.
- If an HTTP transport is ever added, bind to loopback, use an ephemeral port and a session token,
  and require explicit configuration.

---

## 14. Update security

- HTTPS only.
- SHA-256 for every artifact; verify size and hash.
- Signed manifests before public release; pin the public key in the installer.
- Reject downgrades unless explicitly requested.
- Validate version strings and relative paths; reject traversal.
- Stage in a dedicated directory; never execute from staging without verification.
- Health-check before switching; revert on failure.
- Keep the previous version for rollback.
- Never update project data directly.
- Record update events without secrets.

---

## 15. Application data protection

- Store application data under `%LOCALAPPDATA%\Zenlo\` with per-user permissions.
- Do not use a roaming profile by default.
- Logs are bounded and redacted.
- Backups may contain project knowledge; protect them like the database.
- Evolution staging may contain third-party code; treat it as untrusted and never execute it during
  inventory.
- Deleting application data must not delete project data.

### 15.1 Encryption at rest

Not implemented in v1. The database and exports are protected by OS file permissions. Full-disk
encryption (BitLocker) is the recommended mitigation. Project-level encryption is an open decision;
it complicates search, recovery, and the storage cap, and must not be claimed until implemented.

---

## 16. Privacy

- **No telemetry by default.** No analytics, crash upload, or usage reporting.
- **No account.** ZENLO does not require identity.
- **No cloud sync.** Project data stays local.
- **AI egress is opt-in** and scoped, with a visible provider and payload estimate.
- **Logs stay local** and are capped.
- **Deletion.** Deleting `.zenlo/` removes project knowledge. Uninstalling ZENLO does not delete
  project data.
- **Data minimization.** Store structural facts, not source copies.
- **Provider privacy.** ZENLO cannot guarantee a third party's retention or training policy; the
  consent screen must say so.

If telemetry is ever proposed, it requires a decision record, a clear opt-in, a documented payload,
and a way to inspect it before sending. It is not in scope for v1.

---

## 17. Resource exhaustion defenses

| Vector | Control |
|---|---|
| Huge file | Size cap, skip with reason |
| Deeply nested syntax | Parser time and depth limits |
| Zip bomb | Entry count, decompressed size, ratio caps |
| Huge graph | Node/edge caps, coverage modes |
| Query explosion | Depth and result caps |
| Regex blowup | Avoid untrusted regex; bound input |
| Event storm | Debounce, coalescing, bounded queue |
| Log flood | Rate limiting, rotation |
| Backup flood | Retention policy |
| Provider loop | Request cap, timeout, retry budget |
| Disk fill | Storage budget, fail closed |

---

## 18. Incident response

If a security issue is suspected:

1. Stop the affected capability (disable provider, stop watch mode, block updates).
2. Preserve evidence: logs (redacted), database copy, configuration, versions.
3. Rotate any exposed credentials outside ZENLO.
4. Purge affected artifacts only after preserving evidence.
5. Record the incident in the decision/change log without secrets.
6. Fix, add a regression test, and re-run the security suite.
7. If user data may have left the machine, tell the user precisely what was sent, when, and to
   which provider.

---

## 19. Security checklist by phase

### Phase 1

- [ ] Path confinement tests pass.
- [ ] No shell execution.
- [ ] Generated HTML escapes content and has a CSP.
- [ ] Sensitive files skipped with reasons.
- [ ] No source contents stored.
- [ ] Storage cap enforced.
- [ ] Integrity checks on open.

### Phase 2

- [ ] Memory evidence validated.
- [ ] No secrets in exports or briefs.
- [ ] Audit trail cannot be silently rewritten.
- [ ] Markdown import sanitized.

### Phase 3

- [ ] Git arguments validated; no shell.
- [ ] Watcher ignores `.zenlo/`.
- [ ] Change journal redacted.
- [ ] DoS limits for event storms.

### Phase 4

- [ ] Consent gate before egress.
- [ ] Redaction tests pass.
- [ ] Prompt injection tests pass.
- [ ] Credentials never stored or logged.
- [ ] Provider responses schema-validated.

### Phase 5

- [ ] MCP read-only default (three finding tools: propose, update, dispute; no approve, reject
      or delete; no trusted writes, D-049).
- [ ] Path confinement and permission tests.
- [ ] Response size limits.
- [ ] OpenCode config generation is reversible and does not overwrite unrelated settings.

### Phase 6

- [ ] WebView2 content security.
- [ ] Local server binds to loopback with a token if used.
- [ ] No remote content in the UI.
- [ ] Accessibility and focus safety.

### Phase 7

- [ ] Manifest verification and downgrade protection.
- [ ] Rollback tested.
- [ ] Health-check failure reverts.
- [ ] Evolution inventory never executes upstream code.

### Phase 8

- [ ] Full threat model review.
- [ ] Penetration-style tests on paths, HTML, MCP, and updates.
- [ ] Dependency license and vulnerability scan.
- [ ] Incident response drill.

---

## 20. Open security decisions

| Question | Options | Recommendation |
|---|---|---|
| Encryption at rest | None vs SQLCipher vs OS-only | OS permissions + BitLocker guidance for v1; revisit |
| Signed updates | Hash only vs Ed25519 | Ed25519 before public release |
| Secret scanning depth | Patterns vs entropy vs both | Both, with an explicit "best effort" caveat |
| MCP write tools | Never vs opt-in | Opt-in, audited |
| Local provider classification | Remote-like vs trusted | Remote-like with a "local" label |
| Telemetry | None vs opt-in | None in v1 |

These are recorded in `development/DECISION_LOG.md`.
