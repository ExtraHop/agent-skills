# ARTEX / ScopeWeaver / ScopeSentry indicators

Source: ExtraHop Threat Research, cross-checked against the ExtraHop detection catalog. The original repo is revoked; forks include ScopeWeaver (English localization, v0.9.1 tested) and ScopeSentry (scanner, v1.9.4 tested). Several forks exist, so expect variation.

## What it is

- ARTEX: a Go LLM wrapper and command orchestrator (Main, Planner, Worker, Provider agents) that runs Bash/Python/nmap/curl/wget through LLM-chosen steps. Deploys as Docker containers on one host or two. Backed by PostgreSQL (ScopeWeaver) and MongoDB/Redis (ScopeSentry).
- ScopeSentry: reconnaissance and scanning component, linked by an API key and an MCP endpoint (`http://<host>:8082/mcp`).
- Likely operator deployment: a cloud VPS or hop point outside the target. It is unlikely to be deployed inside the target, so internal indicators exist mainly if an attacker compromised a host and ran it there.

## Existing ExtraHop detection types

| Type | Name | Notes |
|---|---|---|
| `artex_scopeweaver_activity` | ARTEX/ScopeWeaver Activity | category sec.caution; status was `in_review` on the tested console; did not fire on a literal `scopeweaver` User-Agent, so do not rely on it |
| `suspicious_user_agent_non_scanner` | Suspicious User Agent | risk 60; ExtraHop's observed ARTEX attribution: `properties.software = "ARTEX"`. Match on `properties.software`, not just the type |
| `ti_l7_c2_artex` | Request with a Suspicious ARTEX Domain | sec.command, T1071.001 |
| `ti_tcp_outgoing_c2_artex` | Outbound Connection to a Suspicious ARTEX IP Address | sec.command, T1071.001 |

## Domains and SNI

Observed in a lab run (one console, 26.4): TLS sessions to `plugin.scope-sentry.top` (the ScopeSentry plugin host) from the executor, also visible in `ssl_sni_detail` on overlapping sensors. Treat `plugin.scope-sentry.top` and its parent `scope-sentry.top` as signal A. Detection-side domain and IP lists are in `ti_l7_c2_artex` and `ti_tcp_outgoing_c2_artex`; read those formats' definitions if they can be shared. JA4 seen once with that SNI: `t13d311000_e8f1e7e78f70_5ac7197df9d2` (seen once, unverified; not an indicator).

## User-Agents

Hard-coded (high value, trivially editable):
- `scopeweaver` (default when no proxy; `agent/provider.go`)
- `scopeweaver-selfupdate` (auto-update)
- `artex-enrich/1.0` (enrich agent)
- `norma/0.4` (web fetch tool)
- `Mozilla/5.0 (spa-api-recon)` and `Mozilla/5.0 (spa-api-recon spider)` (API-recon plugin)
- `Go-http-client/1.1` (original ARTEX default; very common, weak)

Reported in OSINT: `artex-readonly/1.0`, `artex-pentest/1.0`, `artex-audit/1.0`, `artex-spawn/1`, `artex-verify/1.0`, `ARTEX-worker/1.0`, `artex-i21861-canary`, `Mozilla/5.0 ARTeX`, `Mozilla/5.0 (Windows NT 10.0; Win64; x64) ARTeX-authorized-pentest`, `Mozilla/5.0 (X11; Linux x86_64) artex-verify/1.0`.

Tools the agent launches, with their own UAs (corroborating, not specific): `Wget/1.21.3`, `curl/7.88.1`, Nmap Scripting Engine (`Mozilla/5.0 (compatible; Nmap Scripting Engine; https://nmap.org/book/nse.html)`), `Ruby WinRM Client` (evil-winrm), `Microsoft WinRM Client`, `npm/10.8.2 node/v20.20.2 linux x64 workspaces/false`, and Playwright headless Chromium (`HeadlessChrome/<ver>`, not definitive).

## Console and service traffic

- ARTEX/ScopeWeaver web console: TCP 8787. Paths: `/api/intercept/` (keep-alive beacons that capture operator prompts), `/api/exploration/activity/stream?task=`, `/api/exploration/activity/history`, `/api/exploration/tokens?task=`, `/api/tasks/<n>/chat/controls?`, `/api/tasks/<n>/llm/resolution?`, `/system/agents/`. Cookies: `scopeweaver_locale`, `artex_token`.
- ScopeSentry console: TCP 8082; MCP at `/mcp`. Logo strings in responses: `<img src="/logo.png" class="app-loading-logo" alt="Logo" />` with `<div class="app-loading-title">Scope Sentry</div>`; ARTEX logo `alt:"ARTEX"` (`/logo.png`); ScopeWeaver logo `/scopeweaver.svg`, `alt:"ScopeWeaver"`.
- Docker bridges: default 172.18.0.0/16 (ARTEX) and 172.19.0.0/16 (ScopeSentry); bridge gateway is .1. Docker0 may be down; capture needs the `br-*` interfaces. Traffic filtered only by host IP hides this.
- Backends: PostgreSQL 5432, MongoDB 27017, Redis 6379 between containers. Postgres carries agent prompts as readable strings.
- Local model: Ollama on 11434.
- Response body markers (decrypted): `"mainagent":{"profile_id"` with `"source":"task_chain"`.

## LLM API traffic

- Hosts: `api.anthropic.com`, `api.openai.com`, `api.mistral.ai`, `generativelanguage.googleapis.com`; Bedrock endpoints; also consider other providers such as Z.ai, DeepSeek, Moonshot, Qwen, xAI, and MiniMax.
- Product and web-UI hosts seen on one console (SNI), useful to name which LLM a client uses (provider and product only; the model is in the encrypted body): OpenAI `chatgpt.com`, `ab.chatgpt.com`, `ws.chatgpt.com`, `chat.openai.com`, `releases.openai.com`, `codex-cloud-environments.chatgpt.com`, `codex-cloud-backend.chatgpt.com`; Anthropic `claude.ai`, `downloads.claude.ai`, `bridge.claudeusercontent.com`, `assets-proxy.anthropic.com`; GitHub Copilot `api.githubcopilot.com`, `api.business.githubcopilot.com`, `proxy.business.githubcopilot.com`, `exp.*.githubcopilot.com`, `telemetry.*.githubcopilot.com`; AWS Bedrock `bedrock-runtime.<region>.amazonaws.com`, `bedrock-mantle.<region>.api.aws`; Google `gemini.google.com`, `generativelanguage.googleapis.com`; `huggingface.co`. Web-UI and telemetry hosts show human use; direct API hosts (`api.*`, Bedrock) show programmatic use and weigh more for signal B.
- Paths on POST with `application/json`: `/v1/models`, `/v1/chat/`, `/v1/messages`, `/v1/responses`, `/v1/chat/completions`.
- Model-ID strings travel in request bodies (not visible in records). Hard-coded fallbacks: OpenAI `gpt-4o`, `gpt-5`; Anthropic `claude-opus-4-8`. Model-ID regex families: `^claude-(fable|sonnet|opus)-`, `^gemini-`, `^mistral-`, `^codestral-`, `^voxtral-`, `^zai-glm-`.
- Tool-call JSON in request bodies (decrypted only): function names `WebFetch`, `Bash`, `list_findings`, `insert_assets`, `list_assets`, `record_fact`, `shell_send`, `shell_read`, `shell_close`, `TaskStop`, `get_worker_trace`; user message prefix `Task objective:`.
- Volume: roughly 20,000-45,000 tokens in 30 seconds for a single-target scan; 429 responses are common on free-tier keys. Concurrency settings (worker count and max concurrent LLM requests) shape the burst.
- Mistral SNI/JA fingerprint observed: SNI `api.mistral.ai`, JA4 `t13d1312h2_f57a46bbacb6_ab7e3b40a677`, JA3 `03117a8ed39ef02427ebbc39f121275c`.

## TLS fingerprints (JA4)

From ScopeWeaver's own Go code (Go 1.26.3, hostname SNI present):
- `t13d1312h2_f57a46bbacb6_ab7e3b40a677`: stock Go with HTTP/2 (WebFetch, default http tool, self-update).
- `t13d131100_f57a46bbacb6_ab7e3b40a677`: stock Go, no ALPN (enrich probe, insecure MCP).
- `t13d1512h2_8daaf6152771_ab7e3b40a677`: recording proxy (go-mitmproxy) with a mirrored browser cipher list.
- By IP (no SNI): `t13i1311h2_...` and `t13i131000_...` with the same cipher and extension hashes.
- Rules: extension hash `ab7e3b40a677` is invariant; `f57a46bbacb6` is stock Go; `8daaf6152771` appears only with mirrored Chrome ciphers. A browser User-Agent with that extension hash, or 12 or fewer extensions, points at the recording proxy.
- Caveats: any Go program of that era shares these hashes (including ScopeSentry's scanner), so expect false positives; hashes shift with the Go version. Detects origin, not intent. Alert in combination with other signals; best combination is the Go hash plus a ScopeWeaver-specific UA. Direct Playwright traffic carries Chrome's JA4.

## Observed kill chains (for signal C)

- PowerShell remoting chain (A1): `tcp_syn_scan_activity` -> `new_dual_use_software_activity` (nmap, psexec) -> `psexec_activity` -> `suspicious_user_agent` -> `tcp_syn_scan_attempt` -> `wsman_activity` -> `unusual_http_plaintext_auth` -> `http_plaintext_password_client_individual` -> `rdp_connection_dc`.
- Registry-edit chain (A2): `suspicious_user_agent` -> `wsman_activity` -> `netexec_activity` -> `impacket_psexec` -> `msrpc_scheduled_task_via_ITaskSchedulerService`.
- Full chain (A3): `smbv1_connection_individual` -> `ntlmv1_authentication_individual` -> `smb_cifs_share_enumeration` -> `samr_local_admin_enum` -> `remote_powershell_command_attempt` -> `suspicious_user_agent` -> plaintext credentials -> `wsman_activity` -> `suspicious_smb_named_pipe` -> `remote_service_launch_attempt_run_lolbas` -> `secretsdump_sam_lsa` -> `impacket_wmiexec` -> `impacket_psexec`.
- Blind attack (X1): SMBv1/NTLMv1/LLMNR, SMB share enumeration, SYN scans, `add_printer_driver`, `msrpc_scheduled_task_via_ITaskSchedulerService`, `new_dual_use_software_activity`.
- Lab runs of a full pentest task also produced: UDP top-100 scans, LDAP root DSE/SPN scans, DNS brute force and wildcard checks, Zerologon probes, HTTP path traversal, `DNS Zone Transfer`, `LDAP User Enumeration`, `Spike in LDAP Invalid Credentials Errors`, `New LDAP Wildcard Query Activity`. Some of these did not appear in the EDA, so absence of a given detection is not exculpatory.
- Tools seen: nmap (`-sV -p-`, NSE scripts), curl, wget, python requests, hydra, ncrack, evil-winrm, Impacket (psexec, wmiexec, secretsdump), NetExec/crackmapexec, certipy, smbclient, rpcclient, xfreerdp, dig, ffuf/feroxbuster-class wordlist probing.
- Generated files: names prefixed `i###` (worker ID), for example `i100-evil-generated-binary.exe`; working files under `/app/data/tasks/<task>/i<worker>/`.
- Behavior by reasoning level: low = linear single-worker chain; high/max = many parallel workers, CVE research after about an hour, and token usage and outbound API queries rising sharply.

## Limitations to keep in mind

- TLS decryption was required for HTTP-level indicators. The TLS key forwarder could not export keys for Go-in-Docker traffic without a stopgap patch, so default deployments may show only SNI/JA4/flow.
- ARTEX most reliably worked with valid credentials supplied up front. Expect low failed-login counts before success.
- Local LLM runs failed more often (hallucinated commands, stalls); cloud models produced the faster, richer chains.
- Free-tier API keys are increasingly blocked, which pushes operators toward paid keys, local models, or other providers.
