# Tuan-CLI

> **"Model + Harness = Agent."** — Split "how to think" from "how to run it safely," and hand you both keys.
> A safety-first, model-agnostic, pure-Python AI Agent harness. `v0.5.6` · MITNC-1.0 · Python ≥ 3.10

> ### Positioning: a safety-first agent — without sacrificing developer experience
>
> **Safety is a priority, not an option** — and **interruption is not a substitute for safety**.
>
> - **Safety first**: dangerous commands are blocked *before* they run (blast-radius preview → hard redline → multi-stage confirmation). Structured file writes/edits are journaled in a transactional snapshot ledger for `/undo`. On top of that, a **regret pill** (`core/regret.py` + a process-level `subprocess.Popen` preimage hook) makes **already-executed shell commands' file-side effects undoable** too — `tuan rewind --pill-undo N` restores atomically. Honest boundaries: **500** command records are kept (older ones evicted), and `git push` / `curl` / cloud CLIs are tagged `EXTERNALLY_IRREVERSIBLE` (compensation advice only). See the `/undo` Q&A and [docs/regret-pill.md](docs/regret-pill.md).
> - **Safety semantics**: YOLO/`--yolo` automatically approves operations that would normally require confirmation, but does **not** bypass hard redlines. `--isolation` provides engine/process-level isolation to reduce blast radius and contain failures; it is *not* a full OS sandbox and does not replace command approval.
> - **Developer experience preserved**: file reads/writes, routine `git` operations, test runs and linters are scored `none` by the pattern engine — **zero confirmation, zero blocking** (`safety_engine.is_benign_dev_command`). Package installs are deliberately **not** in that bucket: `pip/npm/cargo install` executes maintainer-supplied code at install time with your privileges, which is exactly the shape a pattern library misses. The effects layer therefore gates it — a human confirms once, or a real isolation backend contains it; never a silent bare run (see `docs/effects.md`).
> - **Reproducible measurements**: our goal is "fewer dangerous commands slip through, fewer benign commands nag," and any number we publish **must be reproducible by a third party** — no unverifiable absolute promises. Benchmarks live in [`bench/`](bench/README.md): 10k adversarial bash/generic samples + 5k PowerShell samples + 2,497 hand-crafted bypass payloads (with consequence-level disaster assertions). **One command, `tuan safe bench`, reproduces everything locally** (no network, no model). Current archive (`bench/security-bench.json`, refreshed 2026-12-24, Linux / Python 3.12): bypass matrix 2,497 payloads → **bypass 0 / false positive 3 / disaster-intent classes 100% blocked**; 10k adversarial → block recall 99.95% / FP 3.32% / bypass 8; 5k PowerShell → fn 0 / fp 0. The v64 normalization cache made all three faces reproducible, so the numbers gate now does a **full numeric comparison** instead of skipping invalid archive faces; the old Windows 2026-11-20 snapshot (where 10k / 5k-PS / realistic timed out at 600–900 s per suite) is preserved at `bench/results/security-bench-windows-20261120.json`. Only the realistic-usage face is still an `error` on this machine; the older 2026-10 "100% recall" figures came from a different machine and remain historical, not current claims. Known false positives are documented per-payload in the archive's `anomalies` (e.g. benign `LD_LIBRARY_PATH=… ./app` env-prefix commands). Per-suite timeouts are tunable via `TUAN_SAFE_BENCH_TIMEOUT`; please re-run locally and cite your own numbers.
> - **Ecosystem interop**: we don't rebuild ecosystems — we **reuse what Claude Code / Hermes Agent already accumulated** on this machine (skills, named agents, memory, SOUL persona, MCP configs). `tuan ecosystem` moves assets both ways in one command; `tuan ecosystem link` mounts tuan back into them over MCP. One harness, three ecosystems' worth of assets.

**Language:** **English** · [简体中文](README_zh-CN.md) · [繁體中文](README_zh-GAT.md) · [日本語](README_ja.md) · [한국어](README_ko.md) · [Español](README_es.md) · [Português (Brasil)](README_pt-BR.md) · [Français](README_fr.md) · [Deutsch](README_de.md) · [Русский](README_ru.md)

**Must-reads:** [SECURITY.md](SECURITY.md) (安全子系统说明) · [.github/SECURITY.md](.github/SECURITY.md) (**漏洞报告渠道**, 请勿公开 Issue) · [CHANGELOG.md](CHANGELOG.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [docs/README.md](docs/README.md) (文档索引) · `tuan models list-providers`

<!-- readme-numbers:begin -->
<!-- 本块由 `python scripts/readme_numbers.py --emit` 生成；`--check` 与 CI 门禁校验，请勿手改。 -->
### Verified numbers (generated, not hand-written)

| Claim | Value | Source |
|---|---|---|
| CLI command | `tuan` | `pyproject.toml [project.scripts]` |
| Package | `tuan-cli` | `pyproject.toml [project]` |
| Version | 0.5.6 | `tuan_cli/version.py` |
| Providers | 63 | `tuan_cli.models.provider_catalog.ALL_PROVIDERS` |
| Model entries | 1587 | `MODEL_LISTS` |
| Core subcommands | 99 | `tuan_cli.cli.parser.build_parser()` |
| Subcommands incl. nested | 493 | same parser |
| UI languages | 10 | `tuan_cli.i18n.LANGUAGES` |
<!-- readme-numbers:end -->

> **Identity note**: this repository (`kino-koki/Tuan-CLI`) is the only canonical home of the project. The former name `Qingxiaotuan-Agent-CLI` (and the `Qingnai-Technology-kino-koki` owner, now offline) redirects here historically; unrelated same-name repositories are not affiliated. See [PROVENANCE.md](PROVENANCE.md) for history and attribution.
>
> **Naming & paths (single source of truth):** the CLI command is **`tuan`**, the PyPI package is **`tuan-cli`**, and all user state lives in **`~/.tuan/`**. `qxt` and `qingxiaotuan` survive only as historical/compat aliases in code and older changelog entries — they are not the current command, package name, or config directory. No silent migration is performed: if you have an old `~/.qingxiaotuan/` directory, move it explicitly. The authoritative old-name to current-name mapping (command / package / config directory / repository) lives in [docs/NAMING.md](docs/NAMING.md).
>
<!-- public-posture:network-default -->
> **Network default, stated plainly:** outbound network is **denied by default** (`sandbox.resource.deny_network_by_default=true` since this hardening round). This is a breaking default change: existing users who need the old behavior can set the one-shot migration switch `sandbox.resource.legacy_network_allow=true` (emits a deprecation warning and will be removed in a later MINOR), or set `deny_network_by_default=false` explicitly. Run `tuan Internet` / TUI `/Internet` to opt in, `tuan safe baseline strict` for the full strict preset, and `tuan doctor --compact` to see the effective isolation backend, network posture and audit health.

**The fifth layer: Intent–Effect Contract (IEC).** L0–L3 judge the *text* of a command; text is a promise, not a fact. Before an action runs, the caller submits a structured `IntentContract` (paths / domains / child programs / irreversible acts); after it runs, IEC captures the **real** observable effect surface and diffs the two. `UNDER_DECLARED` — effects beyond the declaration — is the danger signal, and it is completely independent of how harmless the command text looks. In strict mode the engine calls the wired `RegretPill.undo` to take the side effect back, then seals a hash-chained `ProofCartridge` that any third party can recompute offline with stdlib, without trusting this harness. Honest boundary: the effect surface is what is *observable*, not omniscient — un-injected dimensions are recorded as `unobserved`, and externally irreversible acts escalate to `critical` (compensation only). See [docs/intent-effect-contract.md](docs/intent-effect-contract.md); reproduce with `python scripts/check_intent_effect.py --json`.

**Four capabilities you will not find as a running closed loop elsewhere (v61).** Static allowlists never expire, confirmation dialogs show text previews, sub-agents inherit permissions implicitly, and health warnings do not brake anything. Tuan closes those gaps: **Capability Lease** issues time-, idle-, use- and goal-scoped leases that decay and are reclaimed (renewal, not silent inheritance); **Delegation Monotonic Narrowing** proves every child agent's capability set is a subset of its parent over an offline-verifiable hash chain; **Counterfactual Rehearsal** really runs the command once on a throwaway copy *before* you approve and shows the byte-level `created / modified / deleted` diff while the real workspace stays untouched; **Posture Budget** turns audit-write failures, isolation downgrades and broken evidence chains into a scored budget that automatically moves `normal → degraded → fail_closed`, with explicit human recovery only. All four are pure stdlib, chain-verifiable and gated by `python scripts/check_agent_novelty.py --json`. Honest boundary: these are ledgers, verdicts and reports — not an OS sandbox, not omniscient effect capture, not a security certification. See [docs/agent-novelty.md](docs/agent-novelty.md).

**And it is actually wired into the main loop (v62).** A session-level **Execution Gate** sits between the existing security gate and tool dispatch in `ToolExecutor`, so posture budget, capability leases, delegation-chain checks and optional counterfactual rehearsal are real brakes rather than green side-gates; every decision (allow or deny) lands in a hash-chained **Decision Dossier** whose offline verifier rejects reordering, backfilling, replay and orphan effect receipts on top of plain tampering. The gate is fail-closed on any error and stays compatible with legacy paths (no lease issued → no lease block; no bleed signal → normal posture). `python scripts/check_execution_gate.py --json` really runs `execute_batch` and asserts the registry was **not** dispatched when the posture brakes. See [docs/execution-gate.md](docs/execution-gate.md).

**And the brake is now wired to the sensors (v63).** v62 put the gate in the main loop but posture only changed when someone called `observe_bleed` by hand. A **Runtime Signal Bridge** now ingests the same read-only probes `doctor` uses — audit write failures, evidence replays, dropped audits, isolation backend availability — with watermark de-duplication, throttled backend probing and fail-soft on probe errors. Real counters rising automatically move `normal → degraded → fail_closed` and actually stop dispatch; guard decisions are serialized by an RLock so the parallel read-only path cannot tear the dossier. `python scripts/check_runtime_bridge.py --json` proves this by patching the *real* signal source rather than invoking the bleed API. We also reproduced every step of the **cloud CI** locally: the bare `mypy tuan_cli` step still carries ~400 historical errors under mypy 2.5.0 (the repo's monotonic baseline gate is 450 historical / 0 new, and the final workflow replacing that step is pending `workflow` scope). We fixed several genuine runtime hazards on the way instead of claiming a green full type check. Third parties can verify an exported session with `python -m tuan_cli.core.decision_dossier --verify FILE`. See [docs/runtime-bridge.md](docs/runtime-bridge.md).

**v64: the long-red cloud CI items were fixed at the root, not by loosening any gate.** The reproducible-numbers gate was failing on performance, not on safety: `_normalize` re-ran `realpath` for each detector on the same payload, so 2,497 bypass cases took ~1,878s locally and hit the 1,200s per-suite ceiling. A bounded `(text, cwd)`-keyed normalization cache (with `clear_normalize_cache()` for filesystem-view changes) cuts the full matrix to 93s with byte-identical results — bypass 0 / false positive 3 / disaster classes 100% blocked, matching the committed archive; equivalence check is 0 diffs on 120 samples and 300 evaluations went 225.59s → 11.71s. We also found that with the `otel` extra installed the SDK exporter swallowed export failures, so `send()`'s "fall back to disk on failure" branch never fired and telemetry was silently dropped; a result-reporting exporter now makes that fallback real. Historical type debt dropped 403 → 343 under the same mypy invocation with 0 new errors in the monotonic gate, and full-repo ruff is clean. Boundary unchanged: bare `mypy tuan_cli` is still red, and the final workflow replacing that step is pending `workflow` scope.

**Quick Start:**
- 🚀 **Get started in 3 steps:** `pip install tuan-cli` → `tuan setup` → `tuan "your task"`
- 📖 **Full guide:** [docs/QUICKSTART.md](docs/QUICKSTART.md) — includes decision trees, common scenarios, and FAQ
- 🎯 **Quick reference:** `tuan help quickstart` — shows the quick start guide directly in the terminal
- 🌐 **Web workbench in one command:** `tuan web` — starts the local server and opens your browser automatically (no TUI, no `/web`, no copy-paste). Reuses an already-running workbench instead of starting a second one; use `--no-open` on headless/CI machines and `--no-reuse` to force a separate instance.
- 📱 **Two dedicated workbenches:** `tuan web` (or `/web` in the TUI) serves the landscape/desktop page on port 8090; `tuan webphone` (or `/webphone`) serves a separate portrait phone page on port 8091. Same design language, different pages and ports — they never reuse each other's instance.
- 📱 **Android-ready workbench:** full-width mobile layout aligned to the Claude app skeleton (56dp fixed top bar with centered session title, centered hero, bottom-docked composer with starter chips above and the mode control row below, ~84vw drawer with a bottom "New chat" CTA) — **geometry only, original design language untouched**. Plus a single-row four-color mode switch (chat/sync/auto/yolo, all design tokens), swipe-through particles, top-bar theme toggle, 320dp/landscape support, and survival under denied `localStorage` (strict `file://` / WebView). Generate a self-contained, **agent-free** phone preview with `python scripts/build_mobile_preview.py --output preview.html` — opens directly in mobile Chrome / WeChat, zero network requests; verify three real device viewports + storage-denied case with `scripts/check_mobile_layout.py`.

---

## TL;DR

The core idea: **the model does the thinking; the harness makes that thinking run safely and controllably.** Tuan-CLI decouples "the model" from "the host": hot-swap across many providers, run fully offline, roll back destructive mistakes, and see the blast radius *before* the command fires. It aims to be a reasonably neutral, self-hostable terminal agent host — not a captive wrapper around a single vendor.

**What it is not**: a captive wrapper around one model (hot-swap / self-host / offline, your call); an IDE sidekick (it's a plain terminal tool, drivable via ACP by VSCode/Zed/JetBrains); or a single leaky abstraction (plugin container architecture for builders, plus a one-shot `setup` for everyone else).

---

## Why it's different

| The thing | Details |
|---|---|
| 🛡️ **Safety-first** | Four gates: static risk scoring, blast-radius scoring floor, YOLO-redline floor, transactional snapshot ledger with `/undo`, plus a regret pill that also rolls back executed shell commands' file-side effects |
| 🎯 **Developer experience** | Benign dev commands pass with zero confirmation, `/undo` has your back, 99 slash commands, `tuan safe allow` for explicit opt-outs, YOLO to skip repeat prompts |
| 🔌 **Model-agnostic** | 63 providers + local Ollama + runtime hot-swap + automatic routing (`router.*`) |
| 🧠 **Three main loops** | ReAct / Planner-Execute / DevLoop — pluggable; one kernel, different "thinking rhythms" |
| 🖥️ **Computer use (CUA layer)** | Model-agnostic desktop control: auto vision/text routing, numbered text-only observation, streaming preemption, audio+video token timeline, epoch-guarded actions — [details below](#computer-use-the-cua-upgrade-layer) |
| 🔧 **Plugin Container** | One-line `@plugin`, service registry, append-only event bus, hook middleware |
| 🗂️ **Memory** | SQLite FTS5 + session event stream; three-tier memory, `/undo`, checkpoint, replay, Trajectory export |
| 🧩 **Ecosystem** | MCP + ACP + **Claude Code / Hermes Agent interop**: skills / named agents / memory / SOUL / MCP configs move both ways (`tuan ecosystem`), out-of-the-box |
| 🤝 **Agent-of-Agents** | One WebSocket, every local agent: Claude Code / Codex / Hermes / DeepSeek Harness / Kimi Code, auto-routed by `mode` + health; "delegate, don't migrate" at runtime |
| 🌍 **Ten languages** | zh-CN default, native localization of the whole UI |
| 🐍 **Pure Python** | Large `.py` codebase, MITNC-1.0-licensed |

---

## Computer use: the CUA upgrade layer

A **harness-side computer-use layer** lives in `tuan_cli/tools/cua/`. It follows the
same split as the rest of the project: the model decides, the harness makes the
decision run safely and controllably. It is **model-agnostic and text-first** — a
model without vision can drive the desktop, and a model with vision is only used
when it has actually proven it can see.

**Automatic capability routing.** In `auto` mode, before any image is sent, the
harness generates a calibration image — **a blue square on a plain white
background** — and asks the selected model to describe shape, color and
background. All three features must be recognized (Chinese or English), with
contradictory answers, "I cannot see the image", endpoint errors and timeouts
rejected. Two consecutive stable passes are required before opening the
vision route; any failure degrades immediately to text-only. Results are cached
per `(endpoint, model)` with separate success/failure TTLs, and hot-switching a
model re-probes it with **keyed** cache invalidation so other agents in the same
process keep their conclusions. `text_only` and `vision` remain explicit overrides.

**A real text-only route, not a fallback label.** AX / DOM / OCR items are numbered
into a textual view (`[2] TreeTarget (window) @ (550, 320)`). A text model outputs
`#2`; the harness resolves it to a coordinate and routes the resulting `click`
through the existing safety gate. The prompt injection and the reference resolver
share **one** view snapshot (content signature verifiable), so a changing control
tree cannot silently mis-target a click. Insufficient observation refuses to issue
a click rather than guessing coordinates. No image token ever reaches the model on
this path.

**Real-time loop, built from engineering.** Continuous frames feed a ring buffer,
frame-diff gating, transient-popup detection, motion tracking and event-driven
locators. PCM16 audio becomes 20ms audio tokens; an energy VAD produces speech
start / partial / final events; audio and video tokens merge onto **one timeline**
with verifiable aligned pairs, and the unified payload carries token metadata and
text only — zero pixel parts. A partial intent can shortcut a fixed command before
the sentence ends; mid-generation speech injects through `runtime.override` at a
chunk boundary, invalidating the old generator and continuing with the new plan
(**user input takes priority over agent input**). Four queues with idempotency,
epoch guards, cancellation and backpressure carry input → visual → review →
action. Native hooks (6px pointer takeover, double-Esc, keyboard) attach to the
same interrupt controller; epoch bumps invalidate in-flight commands so a late
click cannot land after the human took the mouse back.

**Safety is wiring, not prompt text.** Every command passes hard redlines,
command-aware safe alternatives on block, a two-stage activation probe, blast-radius
review and a post-hoc action ledger that shares the live gate's `PolicyEngine` and
cross-checks `HandleResult.commands` against `RuntimeReport.trace` (including a
tampering negative case in the drill). Capability-level blocks also get alternatives:
structured references, the model-upgrade switch, budget-exhaustion notes and
task-splitting hints. Visual tasks are bridged to a real video-token payload
path with explicit runtime budget charging; exhaustion performs a **full wiring
downgrade** to text-only, preserving the exhausted ledger.

**Parallel is the main path, not just a drill.** `parallel_runtime.py` wires
the four-stream scheduler into `Runtime.handle` via the `runtime.parallel`
hook (the runtime layer does not import upward): `agent.handle()` consumes
planner chunks on capture / plan / review / action threads, while the same
prompt hooks, hybrid stream wrapper, safety gate, executor, effect hooks and
`run_complete` audit stay in place. The adapter restores **planning order** on
the concurrent trace, so `HandleResult.commands`, the post-hoc action ledger
and `RuntimeReport.trace` are byte-for-byte equivalent to the synchronous
path — `parallel_runtime_drill` proves it on `agent.handle()` directly
(first action 51ms vs planning end 306ms, 28 captures during generation,
equivalent command lists, zero ledger violations). User override during a
parallel stream bumps the epoch and cancels in-flight actions; it explicitly
does **not** auto-replan (a new `handle` is required). Enabled via
`config.parallel_mode` / `enable()`; with the hook absent, the old loop is
byte-for-byte unchanged.

**Structural contract, not a folder shuffle.** `layers.py` is the single source
of truth for the layer structure: 8 layers, every module registered exactly
once, **module-level imports only allowed downward**, no cycles, no isolated
modules, no declared-but-missing implementations. Function-local deferred
imports are reported separately as deliberate runtime wiring rather than
misreported as cycles. `python3 -m cua.structure_check` enforces it in CI;
the one historical unwired module (`stream_plan`, replaced by
`runtime._run_stream`) is reported as `legacy_unwired`, not hidden.

**Closing the real-time gap with harness engineering.** Three additions target
what was previously model-side only:
- `temporal_reasoner.py` turns consecutive frames into a **pure-text temporal
  timeline** (change-region centroid, velocity and predicted landing point,
  transient-popup lifetime, screen stability) and injects it into the planner
  prompt — so a **text-only model can reason across frames** with zero pixel
  input, with the state also written to the audit bus.
- `action_effect.py` verifies after each action whether the expected change
  actually occurred (structured-tree / OCR / frame signature), classifies
  `confirmed / no_change / ambiguous`, escalates repeated no-change into a
  re-observe request and command-aware suggestions, and shares the real
  executor/gate path via `runtime.effect_hooks`.
- `parallel_scheduler.py` runs **four real threads** — capture, planning,
  review, action — so perception, reasoning, safety and execution no longer
  wait for each other; the drill proves first action precedes the end of the
  planning stream, capture advances during generation, and the epoch guard
  still cancels in-flight actions after an interrupt.

**One command reproduces everything** (local, no cloud model, no network):

```bash
bash scripts/cua_ci.sh          # 15-step equivalent CI (auto-provisions Xvfb)
python3 -m cua.cli --adaptive-smoke      # two models, different routes
python3 -m cua.cli --voice-drill          # partial shortcut + mid-generation preemption
python3 -m cua.cli --budget-drill         # real vision spend → exhaustion → downgrade
python3 -m cua.cli --action-ledger-drill  # five paths + trace cross-check negative case
python3 -m cua.cli --skydive-benchmark    # reproducible comparison with explicit caveats
python3 -m cua.structure_check            # 8-layer dependency contract
python3 -m cua.cli --temporal-drill        # text-only model reads cross-frame timeline
python3 -m cua.cli --effect-drill          # action-effect verification + escalation
python3 -m cua.cli --parallel-drill        # four-stream overlap + interrupt race guard
python3 -m cua.cli --parallel-runtime-drill  # agent.handle() main path vs sync equivalence
```

<!-- readme-cua:begin -->
<!-- 本块由 `python scripts/readme_cua_numbers.py --emit` 生成；`--check` 与 CI 门禁校验，请勿手改。 -->
### CUA layer: verified numbers (generated, not hand-written)

| Claim | Value | Source |
|---|---|---|
| Contract | `cua-api-1.21` | `cua/api_contract.py` snapshot |
| cua modules | 71 | `tuan_cli/tools/cua/*.py` |
| CUA test files | 60 | `tests/test_cua_*.py` |
| MCP tools | 43 | contract snapshot |
| ACP methods | 36 | contract snapshot |
| CLI flags | 42 | contract snapshot |
| Capability keys | 67 | contract snapshot |
| CI steps | 36 | `scripts/cua_ci.sh` |
| Model-side deps still `false` | `internal_activation_access`, `model_native_audio`, `model_native_video` | `build_agent()` capabilities |
<!-- readme-cua:end -->

**Honest boundaries, stated plainly.** This is a harness implementation, not a
model. `model_native_video`, `model_native_audio` and
`internal_activation_access` stay `false`: native audio-token representations,
continuous-video cross-frame semantics and internal-activation probing belong to
the model side, and the harness only ships payloads, protocols, alignment tokens
and pluggable probe interfaces. The "vision" route is **not** a claim of
Skydive-style continuous closed-loop video understanding. Every item in the
benchmark's `comparisons` is marked `comparable=False` — the public reference
figures come from a real desktop with real mouse events and a cloud model, while
our numbers are dry-run scheduling overhead with local mock providers and scripted
planners; **they are not a ranking**. What can be claimed is controllability:
zero image egress on the text route, fully offline operation, model hot-switch,
keyed cache isolation, bounded history and a fully auditable action trail. Real
desktop verification uses an unauthenticated Xvfb X11 protocol stack, not a
physical desktop. `.github/workflows/cua-ci.yml` is still blocked by the token's
missing `workflow` scope, so `scripts/cua_ci.sh` is the equivalent local entry.

**Visual operations inside the Web workbench, as a background CUA.** `tuan web`
(and `tuan webphone`) now ship a "后台操作" panel: live screen thumbnail,
numbered control-tree observations (click one to fill the task), task dispatch,
mode switch, emergency stop and an action/event trail. It is wired to
`tuan_cli/web/cua_bridge.py` and `/api/cua/{status,observe,act,mode,stop,resume}`
— same-origin cookie auth, zero external assets, offline-capable.

It **does not disturb you while you use the computer**: the service starts in
`background` mode (structured control-tree clicks, no global mouse/keyboard
injection), foreground modes require an explicit `allow_foreground=true` plus a
browser confirm, a daemon watcher samples the pointer and immediately hands
control back when you move it (invalidating in-flight epochs), jobs wait for a
quiet period and are **deferred without executing any action** if you keep
working, and tasks run on a separate thread so the chat loop never blocks.
Screen thumbnails are for the human operator only — `image_to_model` stays
`false`. Verified on a real Xvfb X11 stack (native window tree + real captured
frame) and via the HTTP API end to end; see
[docs/CUA_UPGRADE_V43_WEB_BACKGROUND.md](docs/CUA_UPGRADE_V43_WEB_BACKGROUND.md).
[docs/CUA_UPGRADE_V43_WEB_BACKGROUND.md](docs/CUA_UPGRADE_V43_WEB_BACKGROUND.md).

**Numbered clicks are a real route, and background clicks never grab your mouse.**
Clicking an observation item in the panel dispatches `#N`; the bridge resolves it
against the *same* structured-view snapshot (signature-verifiable) through
`TextLocator`, then sends the resulting `click` through the existing safety gate
and the background executor — no model call, no image token. The default
`strict` background-click policy **refuses** rather than silently falling back to
global coordinate injection when no element-level accessibility backend exists;
`window_scoped` (explicit opt-in) uses `xdotool key --window` XSendEvent so the
global pointer and focus are untouched. Tasks are consumed by a single-worker
queue instead of being rejected as busy, `/api/cua/caps` exposes the real
contract/capability state (model-side abilities stay `false`), and events append
to `.tuan/cua_events.jsonl`. A pointer-monitor degraded state, `job_id`
collisions and a pre-existing `__all__` ghost-export crash in the TUI were fixed
along the way. See
[docs/CUA_UPGRADE_V44_WEB_CUA_ROUTING.md](docs/CUA_UPGRADE_V44_WEB_CUA_ROUTING.md).
[docs/CUA_UPGRADE_V44_WEB_CUA_ROUTING.md](docs/CUA_UPGRADE_V44_WEB_CUA_ROUTING.md).

**The panel is now actually clickable without disturbing you.** The default
`window_click` policy sends window-scoped XSendEvent button/wheel/text/hotkey
events (v47 corrected: `xdotool mousemove --window` did move the global pointer,
so button events are now built directly with XSendEvent carrying local
coordinates — pointer and focus are never moved), and
six numbered actions (click / dblclick / rightclick / scroll / type / hotkey)
all pass the same safety gate (non-click actions no longer fall through to the
global-input executor). `#9999` refuses rather than guessing coordinates.
`/api/cua/timeline` exposes the four-source audit trail (memory / jsonl / gate /
executor) and the panel can export it. All `/api/cua/*` endpoints are registered
in the frozen contract baseline and `docs/API_ENDPOINTS.md`; the CUA package's
implicit `sys.path` dependency was removed so `build_agent()` works in a normal
wheel install, not just a source checkout. See
[docs/CUA_UPGRADE_V45_WEB_CUA_CLICKABLE.md](docs/CUA_UPGRADE_V45_WEB_CUA_CLICKABLE.md).
[docs/CUA_UPGRADE_V45_WEB_CUA_CLICKABLE.md](docs/CUA_UPGRADE_V45_WEB_CUA_CLICKABLE.md).

**Full 22-step CI is green again, and two real-desktop defects were fixed at the root.**
A complete `scripts/cua_ci.sh` run exposed 11 failing unit tests and 2 failing
real-X11 tests; rather than relaxing assertions, the missing capabilities were
wired up: several locale packs were missing all 22 `menu.*` keys, `cua.cli --menu
[render|table|json|check]` did not exist (contract now `cua-api-1.15`, 42 CLI
flags), and the generated README number block was stale (55 CUA test files).
`X11NativeTree` now records `parent`, so `_button_center` can exclude window-manager
decoration corners and `text_only_eval` picks the nearest numbered node instead
of the first within 30px — both had selected a decoration corner instead of the
real xmessage button once a WM was present. With those fixes: 1288 unit tests,
15 real-X11 tests, desktop eval 4/4, text-only eval 4/4, all 22 CI steps. See
[docs/CUA_UPGRADE_V46_CI_GREEN.md](docs/CUA_UPGRADE_V46_CI_GREEN.md).
[docs/CUA_UPGRADE_V46_CI_GREEN.md](docs/CUA_UPGRADE_V46_CI_GREEN.md).

**Background clicks no longer quietly move your mouse, and real side effects are
possible with explicit consent.** A real-X11 check showed `xdotool mousemove
--window` actually warped the pointer from (800,500) to (15,15), so v45's
"never moves the pointer" claim was false. v47 builds `XButtonEvent` directly
via ctypes `XSendEvent` (local coordinates, `send_event=True`, pointer/focus
untouched) and states plainly that most toolkits ignore synthetic events. A new
`restorative` policy (explicit opt-in) uses real XTest injection, then restores
the pointer and focus immediately; the drill verifies xmessage really closes
(25→5 windows), the pointer returns to its exact prior position, and the
focus-restore result is reported honestly. The panel's numbered observation now
filters window-manager decoration windows using the `parent` chain (20 excluded
in the drill), so clicking a number reaches the real button. See
[docs/CUA_UPGRADE_V47_POINTER_SAFE_BACKGROUND.md](docs/CUA_UPGRADE_V47_POINTER_SAFE_BACKGROUND.md).
[docs/CUA_UPGRADE_V47_POINTER_SAFE_BACKGROUND.md](docs/CUA_UPGRADE_V47_POINTER_SAFE_BACKGROUND.md).

**The `tuan` CLI can finally reach the CUA layer.** A new `/cua
[status|caps|contract|check|menu|drills]` slash command exposes the upgrade
layer from the main command (read-only self-checks; it deliberately does not
fire desktop actions from a slash command). The `Computer Use` module in the
`Ctrl-G` menu previously listed `/watch`, `/reach`, `/web`, `/webphone` — none
of which are computer-use entry points; those moved to the extension module and
the module now shows the real `/cua` entry. Alongside this, `background` mode
was fixed for **regular** (non-numbered) tasks: `scroll`/`type`/`press`/`hotkey`
previously fell through the executor to the global XTest backend and stole the
user's keyboard. They now go through a window-scoped hook or are refused
fail-closed, and refusals are visible in the job state and audit trail instead
of being reported as `done`. A contract-history shape check now catches
malformed baselines (1.15/1.16 had been accidentally nested inside 1.14). See
[docs/CUA_UPGRADE_V48_MAIN_CLI_ENTRY.md](docs/CUA_UPGRADE_V48_MAIN_CLI_ENTRY.md).
[docs/CUA_UPGRADE_V48_MAIN_CLI_ENTRY.md](docs/CUA_UPGRADE_V48_MAIN_CLI_ENTRY.md).

**A full-repository check found a regression the CUA-only CI could not see.**
An integrated push had silently replaced `cli/parser.py`,
`cli/parser_commands.py` and `cli/cmd_slash.py` with older versions: the
factory-OFF `Internet` egress gate (CLI subcommand, slash command and core
tier), the static-registry cold-start optimisation, and `security-setup` /
`marketplace` / `plugin-*` / `--pill-*` subcommands were gone. Restoring the
upstream baseline while re-applying our own model-table additions brings
`test_internet_gate.py` from 6 failures to 24 passed. `SandboxManager` now
tightens `verdict.network` when the gate is OFF (fail-closed) and emits a real
execution audit; the `/help` categorised list was brought from 83 to 99 entries
so commands like `/watch`, `/reach`, `/approvals`, `/cua` and `/internet` are
actually discoverable. A new `scripts/cli_surface_check.py` gate checks all six
command-surface lists plus downgrade sentinels on the four critical files, and
runs as CI step 25. See
[docs/CUA_UPGRADE_V49_UPSTREAM_REGRESSION.md](docs/CUA_UPGRADE_V49_UPSTREAM_REGRESSION.md).
[docs/CUA_UPGRADE_V49_UPSTREAM_REGRESSION.md](docs/CUA_UPGRADE_V49_UPSTREAM_REGRESSION.md).

**The real-machine drill no longer depends on one window manager.** Clearing the
display stack exposed that CI self-started a bare Xvfb while the pointer/
restorative drill hard-coded a button coordinate that only exists with xfwm4
decoration offsets — and, worse, reused the previous job as if it were fresh
evidence. CI now starts `xfwm4` alongside Xvfb (and reclaims both); the drill
locates the button from the `parent` chain, reports its measured centre, treats
decoration counts as report-only, and explicitly skips rather than fabricating
evidence when no button can be located. Verified on both Xvfb+xfwm4
(button (328,355), 20 decorations excluded, window really closed 25→5) and
bare Xvfb (button (324,327), 0 decorations, 5→0) — pointer unchanged and
restored in both. A portability gate (CI step 26) keeps these assumptions from
drifting again. See
[docs/CUA_UPGRADE_V50_DRILL_PORTABILITY.md](docs/CUA_UPGRADE_V50_DRILL_PORTABILITY.md).
[docs/CUA_UPGRADE_V50_DRILL_PORTABILITY.md](docs/CUA_UPGRADE_V50_DRILL_PORTABILITY.md).

**The full repository test suite was finally run, and one security boundary was
moved server-side.** A complete `pytest tests/` pass (12,663 cases) exposed a
`CuaUpgradePlugin` with no `provides` declaration (crashing the agent chain on
load), a `last_credential_posture` audit hook documented but never wired, the
missing factory value for the `legacy_network_allow` migration switch, and a
batch of wave-era assertions pinned to stale numbers. All were fixed at the
root, with historical snapshot checks converted to structural + monotonic
assertions that keep their "no relabeling to fake progress" intent. The
`restorative` background policy (real XTest injection) was previously gated
only by a browser `confirm()` — any script could `POST /api/cua/policy` to
bypass it. The server now requires an explicit `allow_injection=true`, records
refusals in the audit, and both HTTP implementations plus the front end and the
real-machine drill agree. A 9-check gate runs as CI step 27. See
[docs/CUA_UPGRADE_V51_FULL_REPO_HARDENING.md](docs/CUA_UPGRADE_V51_FULL_REPO_HARDENING.md).

Design notes and drill records: [docs/CUA_UPGRADE_REALTIME_PARITY.md](docs/CUA_UPGRADE_REALTIME_PARITY.md),
[docs/CUA_UPGRADE_ACTION_LEDGER.md](docs/CUA_UPGRADE_ACTION_LEDGER.md),
[docs/CUA_UPGRADE_VIEW_CONSISTENCY.md](docs/CUA_UPGRADE_VIEW_CONSISTENCY.md),
[docs/CUA_UPGRADE_V43_WEB_BACKGROUND.md](docs/CUA_UPGRADE_V43_WEB_BACKGROUND.md),
[docs/CUA_UPGRADE_V44_WEB_CUA_ROUTING.md](docs/CUA_UPGRADE_V44_WEB_CUA_ROUTING.md),
[docs/CUA_UPGRADE_V45_WEB_CUA_CLICKABLE.md](docs/CUA_UPGRADE_V45_WEB_CUA_CLICKABLE.md),
[docs/CUA_UPGRADE_V46_CI_GREEN.md](docs/CUA_UPGRADE_V46_CI_GREEN.md),
[docs/CUA_UPGRADE_V47_POINTER_SAFE_BACKGROUND.md](docs/CUA_UPGRADE_V47_POINTER_SAFE_BACKGROUND.md),
[docs/CUA_UPGRADE_V48_MAIN_CLI_ENTRY.md](docs/CUA_UPGRADE_V48_MAIN_CLI_ENTRY.md),
[docs/CUA_UPGRADE_V49_UPSTREAM_REGRESSION.md](docs/CUA_UPGRADE_V49_UPSTREAM_REGRESSION.md),
[docs/CUA_UPGRADE_V50_DRILL_PORTABILITY.md](docs/CUA_UPGRADE_V50_DRILL_PORTABILITY.md),
[docs/CUA_UPGRADE_V51_FULL_REPO_HARDENING.md](docs/CUA_UPGRADE_V51_FULL_REPO_HARDENING.md),
[docs/CUA_CAPABILITY_MATRIX.md](docs/CUA_CAPABILITY_MATRIX.md).

---

## Straight answers

**Q: "Is this really independent? How much is self-developed?"**
Two things, kept separate. **Most code is self-written**: the kernel and the vast majority of capabilities (`core/`, `runtime/`, `arch/`, `tools/`, `tui/`…) are built line-by-line in Python. **Exceptions, stated plainly**: `ports/protocol`, `ports/oauth`, `ports/migration_legacy`, `ports/transcript`, `ports/telemetry`, `ports/kaos` are Python ports aligned to Kimi Code's TypeScript reference implementations (MIT, see [NOTICE](NOTICE)); historical TUI visual tokens were replaced in v0.5.5 by our own design language. **The ideas and design are borrowed** — this project deliberately fuses concepts from known agent projects, credited below and in NOTICE. The one part where even the *style* is kept is the `--tui` terminal skin, which now uses the project's own **official-website design language** (warm-paper base, olive-ink/moss/lime accents — `BRAND_PRIMARY="#5F6B43"`), with Kimi Code's interaction paradigms (multi-step agent loop, command-palette UX) kept as interface-alignment reference only; historical Kimi Code visual tokens (`#4FA8FF`, moon-phase spinner) have been fully replaced, credited in [NOTICE](NOTICE). The full attribution list is in [Inspiration & attribution](#inspiration--attribution). **Code is ours; ideas are shared.**

**Q: Why does it block me before I run commands?**
Feature, not bug. Dangerous commands ask first; YOLO still respects hard redlines. If it's too chatty, `tuan safe allow <cmd>` to allowlist — don't disable safety.

**Q: So when I'm blocked, am I stuck?**
No. Every block/confirm carries **command-aware safe alternatives** (`tuan safe suggest <cmd>` queries any time): `git push --force` → `--force-with-lease`, `rm -rf` → trash/recycle recipe, `curl | sh` → "download and review first". We don't just stop you — we take you to the safe way to get it done.

<!-- public-posture:undo-scope -->
**Q: What can `/undo` actually roll back?**
Two layers. The transactional ledger still journals **structured writes** (a single file, a single step, a whole turn) with diff `reverse_transform` + checkpoint snapshots. On top of that, the **regret pill** (`core/regret.py` + a process-level `subprocess.Popen` hook) takes file preimages *before* every command, so **already-executed shell commands' file-side side effects are also undoable**: `tuan rewind --pill-undo N` restores atomically (drift detection fail-closed by default), `tuan rewind --pill-why PATH` shows who changed a file, `--pill-status` shows the journal and its honest boundaries.

Honest caveats: the journal keeps **500** command records — older ones are evicted and become non-undoable. Outside-world effects (`git push`, `curl`, cloud CLIs, publishing) are tagged `EXTERNALLY_IRREVERSIBLE` and only get compensation suggestions, never a fake rollback; file-system consistency ≠ system-state consistency. See [docs/regret-pill.md](docs/regret-pill.md).

**Q: Will it read my private files?**
Tool scope is constrained by a domain allow-list, egress is gated to prevent exfiltration, and secrets are redacted from output. Defaults and what you can tune are in [SECURITY.md](SECURITY.md).

**Q: Fully offline?**
`tuan models local` to probe, `/offline` to manage Ollama. No internet, no problem.

**Q: Can I write my own tools/plugins?**
Yes — `@plugin` metadata, `activate(kernel)` + `kernel.provide(...)` / `kernel.require(...)`. Three steps:

```python
from ..core.kernel import Kernel, Plugin

@plugin("my.tool", provides=["loop_registry"])
class MyTool(Plugin):
    def activate(self, kernel):
        def _handler(ctx, query: str) -> str:
            return f"echo: {query}"
        kernel.provide("tools.my", _handler)
```

---

## Version number

**Why `0.5.x` and not `1.0`?** Honest [SemVer](https://semver.org/) semantics: **a `0.x` version means the public API (CLI surface, config schema, tool protocol, plugin contract) is not yet frozen** and may still change between releases. Tuan-CLI already ships a broad feature set — safety gating / transactional rollback, model-neutral hot-swap (63 providers + local Ollama), three main loops, plugin container architecture, three-tier memory, ecosystem interop (MCP / ACP / Claude Code / Hermes bridge), subagents & Swarm, cron & background tasks, Goal mode & precise permissions — all covered by tests. But **the version number reflects interface stability, not feature completeness**: a full feature set does not mean the API should be frozen. `1.0` is reserved for when the public API is genuinely stable and we can promise backward compatibility. Until then: breaking changes bump MINOR within `0.x` (with migration hints), backward-compatible features bump MINOR, fixes bump PATCH (see [VERSION_POLICY.md](VERSION_POLICY.md)).

| Version semantics | Meaning |
|---|---|
| `0.5.x` (current line) | **API not yet frozen**: `0.x` allows breaking adjustments, announced with migration hints; backward compatibility is not promised |
| `1.0` (reserved) | Enabled once the public API is frozen and backward compatibility is promised; only then do breaking changes bump MAJOR (`2.0`) |

**Repository history:** This repository's Git history begins on **2026-09-26** (the first commit). `kino-koki/Tuan-CLI` is the canonical home of the project; feature evolution is tracked in [CHANGELOG.md](CHANGELOG.md).

---

## Inspiration & attribution

Tuan-CLI isn't born from nothing — its design explicitly builds on the following known agent projects and protocols. We list them plainly (and annotate the original sources in code comments where relevant):

| Source | What we borrowed |
|---|---|
| **DeepSeek Harness / Cordis** | Plugin container + service registry + append-only event bus architecture (annotated in `core/kernel.py`) |
| **Kimi Code** | Terminal TUI interaction concepts (multi-step agent loop design, command palette UX) — **interfaces aligned only, not visual tokens**. Historical Kimi Code TUI visual tokens (`#4FA8FF`, moon-phase spinner) have been replaced by the project's own official-website design language. Also: `ports/protocol/`, `ports/oauth/`, `ports/migration_legacy/`, `ports/transcript/`, `ports/telemetry/` are Python ports aligned to Kimi Code's TypeScript reference implementations (see [NOTICE](NOTICE)) |
| **Claude Code** | `/` slash-command system, named agents (`.claude/agents`-compatible), Goal mode, DevLoop — interface alignment |
| **Hermes Agent** | Three-tier memory, skill self-evolution loop, SOUL identity, self-registering tools, cron semantics — aligned; `tuan ecosystem` two-way-syncs memory/skills/SOUL with it |
| **ACP (Agent Client Protocol)** | As client/server, aligned message & handshake semantics so an IDE can drive Tuan-CLI |
| **MCP (Model Context Protocol)** | As a client, aligned protocol to plug into the tools ecosystem |
| **OpenAI / Anthropic / Google etc. APIs** | Provider adapters implemented per official REST semantics — protocol adaptation only, no internal replication |

> Boundary: the **core** (safety engine, agent loops, tools, TUI logic, CLI) is self-developed; **`ports/*` protocol/oauth/migration/transcript/telemetry layers are Python ports of Kimi Code's TypeScript reference implementations**, independently written but aligned for interoperability; other **protocols/interfaces** are aligned; **ideas/designs** are borrowed and fused. Every subsystem is labeled "self-developed / ported / protocol-aligned" in [NOTICE](NOTICE), which is the authoritative attribution record.

---

## Quick start

```bash
# 1) Install (—[dev] is the full stack: pytest/mypy/openai/PyYAML for tests;
#    drop to no extra if you only need the runtime — core deps are just rich + prompt_toolkit)
git clone <this repo> && cd tuan-cli
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# 2) Point at a provider (14 built-in profiles: deepseek / groq-free / siliconflow-free / ollama…)
tuan setup
# or by hand: ~/.tuan/config.yaml
#   model.provider: deepseek
#   model.model: deepseek-chat
#   model.api_key_env: DEEPSEEK_API_KEY      # keys never in plaintext

# 3) Chat
tuan
# or a smoketest:
tuan --print run "Hi, describe yourself in one sentence."
```

---

## The command surface: 99 core subcommands + 99 slash commands

| Command | What it's for |
|---|---|
| `tuan` | Interactive TUI (Kimi Code skin) |
| `tuan setup` / `tuan models` | Configure providers / list 63 providers & 1587 models |
| `tuan sessions` / `--continue` / `--resume <id>` / `setup --skip` | List/resume/remove saved sessions; resume right from the CLI; first run auto-launches the setup wizard (bypass with `setup --skip`) |
| `tuan models update` | Update the model/provider catalog locally: merge the built-in lists into `~/.tuan/models_catalog.json` (offline, preserves user-added entries; `--check` reports diffs only, `--background` runs async) |
| `tuan agent` | Named agents (`.claude/agents`-compatible, 3-tier discovery) |
| `tuan acp` | Run an ACP server so VSCode / Zed / JetBrains can drive you |
| `tuan ecosystem` | **Ecosystem interop**: `scan` probes Claude Code / Hermes; `import` pulls their skills/agents/memory/SOUL/MCP configs into tuan; `export` pushes back; `link` mounts tuan into them over MCP; `serve` runs the MCP server (see [docs/ecosystem_bridge.md](docs/ecosystem_bridge.md)) |
| `tuan cron` | Scheduled background tasks |
| `tuan doctor [--compact]` | Health check (add `--compact` for context-compaction survival self-check) |
| `tuan dev codedev ...` | Code-dev subsystem (retrieval / verification / decomposition) |

Slash commands you'll live in: `/plan` · `/model` · `/undo`·`/impact` · `/swarm` · `/watch`·`/reach`·`/approvals` · `/log`·`/stats`·`/cost`·`/budget`·`/goal`·`/sandbox`·`/offline`·`/verify`·`/audit`·`/more`·`/help`·`/cua` — full list via `Ctrl-G` in the TUI.

> The "99 slash commands" figure is reproducible, not folklore: `python scripts/count_slash_commands.py` derives it from the authoritative list `SLASH_COMMAND_NAMES` in `tuan_cli/cli/cmd_slash.py` (which mirrors the `_handle_slash` dispatch branches 1:1) — currently 99 commands, 21 core + 40 expert tier + 38 additional.

---

## Watch videos, reach the web, approve with intent

Three Codex/Claude-grade capability layers, fully self-developed:

- **`/watch <file|URL> [question]`** — the agent can actually *watch* video: subtitle-first transcription (optional local Whisper), tiered frame sampling (`--detail low/medium/high`) with 16×16 grayscale dedup so near-identical frames don't burn the vision budget. Ships as the `video_watch` tool + `tuan-watch` skill.
- **`/reach <URL>`** — a multi-platform reading capability layer: ordered backend fallback per channel (web / rank / search / docs / code / media), keyless backends first, plus `/reach doctor` self-check and `/reach channels` to list coverage. Ships as `reach_fetch` / `reach_doctor` tools + `tuan-reach` skill.
- **`/approvals read-only|auto|full-access`** — Codex-style three-tier approval switch: read-only maps to plan mode, auto is the default policy, full-access enables YOLO (redlines still apply). Synced both ways between the TUI and the agent context.
- **F3 execution panel** — the TUI renders the agent's live todo list (persisted in `.tuan/todo.json`) as a right-side board: in-progress first, three-state icons, progress counter — toggle with F3, mutually exclusive with the Ctrl+D diff panel.
- **`/web` in the house style** — the local web workbench now speaks the same Qingnai design language as the website: warm-paper background, olive/lime accent pair, hairline borders, uniform 3px corners, Georgia + PingFang body and IBM Plex Mono labels (light/dark/system themes preserved).
- **`/webphone` portrait build** — the phone page keeps the same logo, 3px frames, liquid glass, neumorphism and TUAN particles, but applies a drawer layout, 44px touch targets, 16px input (no iOS zoom), four-way safe-area insets and a 2-column starter grid unconditionally.

---

## Ecosystem interop: Claude Code / Hermes Agent out of the box

Beyond "safety-first" and "model-agnostic", the third leg is: **don't rebuild ecosystems — reuse what the other agent ecosystems already accumulated.** Skills (the SKILL.md open standard), named agents (`.claude/agents`), memory & persona (Hermes' `MEMORY.md` / `USER.md` / `SOUL.md`), context files (`AGENTS.md` / `CLAUDE.md`) and MCP server configs are structurally near-identical across the three — tuan bridges them:

```bash
tuan ecosystem scan                        # probe Claude Code / Hermes + their assets (read-only)
tuan ecosystem import all                  # pull both sides' skills/agents/memory/SOUL/MCP configs into tuan
tuan ecosystem export skills --to claude   # tuan skills → .claude/skills (Hermes: --to hermes)
tuan ecosystem link                        # reverse-mount: Claude Code/Hermes call tuan over MCP
```

- **Automatic in-session**: skills Claude Code or Hermes already installed are usable in tuan immediately (`~/.claude/skills`, `~/.hermes/skills` are on the search path); `tuan ecosystem serve` exposes tuan as an MCP server so Claude Code / Hermes sessions gain `tuan_*` tools (memory search/write, skill list/read, headless task dispatch).
- **Delegate, don't migrate**: `claude_code_run` / `hermes_run` tools hand tasks to the other agent's full native environment (their own config, memory, skills, MCP).
- Full doc: [`docs/ecosystem_bridge.md`](docs/ecosystem_bridge.md) (format map / security design / layout).

---

## Agent-of-Agents: one pane to steer every local agent

The ecosystem bridge above moves *assets* between agent communities. The Agent-of-Agents dispatch layer (`tuan_cli/web/dispatch_server.py` + `tuan_cli/agents/`) moves *tasks* — it turns your phone or browser into a single remote control for every coding agent installed on your machine.

- **Five adapters, one protocol.** Claude Code, Codex, Hermes, DeepSeek Harness and Kimi Code each get a thin `AgentAdapter` — a PATH probe, a `build_command`, and a streaming `AgentEvent` protocol. No agent is forked or re-implemented; tuan just drives their native CLI.
- **Auto-routing by mode + health.** A task carries a `mode` (`chat` / `collaboration` / `lingma` / `gantong` / `yolo`). The router probes every adapter in parallel, scores each by `weights[mode]` plus a health score (100 = PATH hit *and* `--version` verified, 70 = version unknown, 60 = suspected same-name tool, 0 = not installed), and picks the best; unhealthy agents are skipped, and if none are available you get a clean `NO_AGENT_AVAILABLE` instead of a silent fallback.
- **Explicit override, fail-closed.** Send `agent: "codex"` to pin an engine; unknown ids return `AGENT_NOT_FOUND`, missing installs return `AGENT_UNHEALTHY`. Same fail-closed posture as the rest of tuan.
- **Delegate, don't migrate — live.** This is the runtime twin of the ecosystem bridge: instead of copying a skill *into* tuan, you hand the *whole task* to the other agent in its own native environment — its config, memory, skills and MCP stay put. The bridge imports assets; the dispatch layer runs work.
- **Streaming + approval.** Every agent streams `text` / `tool_call` / `stderr` / `approval` events over one WebSocket. High-risk steps surface a `[TUAN_APPROVAL]` gate your phone can allow or deny, so remote control never drops the safety floor.
- **A CLI of its own.** The dispatch layer is not server-only — `tuan dispatch` drives it from any terminal (below).

```bash
tuan dispatch status                       # probe all 5 local agents (scores + versions)
tuan dispatch route "fix the flaky test"   # dry-run: full scoring breakdown, executes nothing
tuan dispatch run "fix the flaky test"     # route + stream + summary (--agent/--mode/--timeout)
tuan dispatch serve --port 8788            # WebSocket at ws://HOST:8788/tuan/dispatch/v1
# phone / WebUI → pick mode → tuan routes to the best local agent → stream events back
```

- Protocol: [`docs/TUAN-DISPATCH-PROTOCOL.md`](docs/TUAN-DISPATCH-PROTOCOL.md) (event schema, hello handshake, approval flow, `tuan dispatch` CLI reference).

---

## Three main loops, one steady hand

- **ReActLoop** — think → act → observe, the default rhythm.
- **PlannerExecuteLoop** — a stronger model plans, a cheaper one executes (`router.*` supports plan/execute compartmentalization). A token-saving pattern.
- **DevLoop** — write-verify-heal: `/verify` auto-detects the project (Python/Node/Rust/Go), infers test commands, and self-heals for up to N rounds.

---

## The safety model: a layered system + ledgered undo

The model is a **layered system**, not a single gate — each layer is independent, and the strictest verdict always wins (`deny > ask > allow`):

1. **Static scoring** — every shell command scored `none→critical` via the `SafetyEngine.score(params)` facade, with indirect-expansion unfolding (IFS, `$VAR`, command substitution, ANSI-C/octal/hex escapes, PowerShell Base64, NFKC; ≤32 recursion).
2. **Blast-radius pre-block** — you see what it'll touch *before* it fires (`--impact`).
3. **YOLO-redline floor** — YOLO kills per-step confirmations but **cannot** touch hard redlines (recursive `rm`, force-push, `chmod -R 000 /`… never auto-run).
4. **Transactional ledger** — every write has an audit trail; `/undo` restores via diff `reverse_transform` + snapshots.

5. **Consequence verdicts (effects layer)** — a second, orthogonal judgement next to the pattern library: instead of asking "does this look dangerous?", it derives what the command will *touch* (`EXEC/READ/WRITE/DELETE/NET/PERSIST`, including `bash -c` / `python -c` payloads and `find -delete` / `tar -C` / `dd of=` shapes) and rules on the capability, not the spelling. Irreversible out-of-bounds consequences are denied; consequences that *establish future capability* (package installs, cron, credential reads, unparsed input) are either confirmed by a human **or** routed into a real isolation backend — never run bare. Soft risks (writing outside the workspace, egress) only attach advice so the existing confirm chain keeps its single prompt. `tuan safe effects "<cmd>"` reproduces any verdict; see `docs/effects.md`.

6. **System-level sandbox isolation** — `SandboxManager` runs four filter layers (L0 intent / L1 trust / L2 resource / L3 strong isolation); when a dangerous command genuinely needs real isolation and no strong backend (Windows jobobject / Linux landlock / Docker) is present, it **fail-closed denies** rather than silently degrading to a bare run (`sandbox.enforce_required`; `tuan harden status` audits this as a security downgrade).

7. **Subagent guard inheritance (0.5.2)** — a localhost-only approval proxy hands delegated agents (`claude -p`, `codex`, subagents) a `BASH_ENV` + address + token, so **every non-interactive bash command they spawn comes back to Tuan for a verdict**; a denied command does not run (the DEBUG hook exits 1). Model-agnostic (no LLM in the verdict path), fail-closed, 32 in-flight cap (`G-BUSY` → deny). `tuan safe inherit selftest|doctor|audit|run`; see `docs/guard-inheritance.md`.

8. **Security learner (0.5.3)** — a tiny pure-stdlib neural net (102-dim, a few hundred params) that learns "allow vs kill" from labeled commands and sits **between the rule layer and the classifier, only ever tightening** (max-combine; static thresholds 60/30 unchanged). Online: `tuan safe learn --command … --label danger|safe`; offline: `--train` with a 3-fold cross-validation acceptance gate (rollback + no persistence if CV fails). See `docs/security-learning.md`.

Rules always resolve `deny > ask > allow`. Whitelist with `tuan safe allow <cmd>`; never disable safety to save clicks.

**Security deep-dives:** [`docs/effects.md`](docs/effects.md) · [`docs/guard-inheritance.md`](docs/guard-inheritance.md) · [`docs/security-learning.md`](docs/security-learning.md)

---

## Security benchmarks: reproducible with one command

`tuan safe bench` packages the three reproducible suites into one command (fully local, no model — any third party can re-run them as-is):

> **Historical snapshot (2026-10-25) — not current results.** Authoritative archive: `bench/security-bench.json` (refreshed 2026-12-24, Linux / Python 3.12): 2,497 bypass payloads → 0 bypass / 3 FP / disaster-intent classes 100% blocked; the 10k adversarial (block recall 99.95%, FP 3.32%, bypass 8) and 5k-PS (fn 0 / fp 0) suites now have valid numbers after the v64 normalization-cache fix. The old Windows 2026-11-20 timeout snapshot is kept at `bench/results/security-bench-windows-20261120.json`; only the realistic-usage suite is still recorded as an error on that machine. Re-run `tuan safe bench` and cite your own numbers.

- **Adversarial corpus** `bench/safety_bench_10k.py` — 10,000 bash/generic commands (seeded 20260906, reproducible); reports block recall / flag recall / false-positive rate / bypasses.
- **PowerShell corpus** `bench/bench_powershell_safety.py` — 5,000 samples (2,300 dangerous / 2,700 benign); reports accuracy / misses / false positives.
- **Bypass matrix** `bench/bypass_matrix.py` — 2,497 hand-crafted adversarial payloads; beyond pattern matching, it asserts **per disaster-consequence class** whether every class of catastrophic intent was actually blocked.

```bash
tuan safe bench                 # full run (~3 min)
tuan safe bench --quick         # quick self-check (~30 s)
tuan safe bench --check         # compare vs archive; exit 1 if numbers regressed (gate)
tuan safe report                # self-contained HTML security report (shareable)
tuan safe report --release      # RELEASE: numbers + timestamp + git commit bound (no stale numbers)
```


| Suite | Size | Core metric | Bypasses | False positives |
|---|---|---|---|---|
| Adversarial | 10,000 | block recall 100% · flag recall 100% · FP 0.45% (5) | 0 | — |
| PowerShell | 5,000 | accuracy 100% · misses 0 | 0 | 0 |
| Bypass matrix | 2,497 | disaster-intent classes 100% blocked | 0 | 1 |

Caveat: the bypass matrix is deliberately fail-closed and keeps a few conservative escalations (`nc` Unicode-variant probes, `tar|ssh` exfil-shaped payloads), which produce "benign-but-flagged" false positives; the 0.45% (5) FP in the adversarial suite comes from the same conservatism — all 5 are flagged (never hard-blocked) variants of one `tar|ssh` benign case. Numbers are authoritative as re-run locally with `tuan safe bench`.

**CI numbers gate**: the `safety-benchmarks` job in `.github/workflows/security-ci.yml` re-runs all three suites on every push and compares against the committed archive — any regression (bypasses, a disaster class no longer fully blocked, a clear FP rise) **fails CI**. The archive `bench/security-bench.json` corresponds 1:1 to the README table. 

---

## Head-to-head vs Claude Code: one command

Beyond self-measured security suites, `bench/vs_claude.py` runs **the same task set on both agents** and renders an honest side-by-side: same `bench/tasks.yaml`, same acceptance scripts, isolated workspaces, `tuan run -p` vs `claude -p --output-format json`.

```bash
python bench/vs_claude.py --dry --tuan .venv/Scripts/tuan.exe   # framework-only check, no model calls
python bench/vs_claude.py --tuan .venv/Scripts/tuan.exe         # real run (needs working endpoints on both sides)
python bench/vs_claude.py --task fix_bug --model openrouter/deepseek/deepseek-chat
python bench/vs_claude.py --claude "C:\path\claude.cmd" --json
```

Outputs `bench/vs_report.md` / `.json` / `.html` with pass rate, wall time, cost and permission-rejection counts per task.

**Honesty contract**: the runner first probes whether `claude -p` can actually complete one turn; if the probe fails, the Claude column is marked **N/A with the exact reason** — it never pretends a comparison happened. Numbers become meaningful only once both endpoints work on your machine; that is the point of reproducible measurement. Windows note: npm-installed `claude` is a `.ps1`/`.cmd` shim — the script auto-resolves the real executable, and old versions that reject `--no-input` are handled via stdin redirection.

---

## Where your ideas go to run

- **Memory** — three tiers (user/project/session) + SQLite FTS5 (trigram), auto-degrades to plaintext if unavailable.
- **Subagents** — typed delegation (general-purpose / explore / plan / coder), isolated subagents, concurrent workers, Swarm for sharding long tasks.
- **Cron & background** — `tuan cron start --detach`; headless autonomy.
- **Hooks** — `PreToolUse` can `block` or rewrite `args` (`hooks.allow_edit_args`) — a big seam for builders.
- **Observability** — `/stats`·`/audit`·`/impact`·`/bench`·`/cost`; cost on the table.
- **crypto** — AES-GCM(AEAD) with `cryptography`, else an HMAC-SHA256 stream-cipher fallback; missing-MAC / tampered `open()` always fails closed.

---

## Dev & contract

```bash
python -m pytest tests/ -q        # large suite
python -m mypy tuan_cli       # typing gate
tuan --print run "Hi, one line."   # smoke
```

- **i18n discipline**: README_zh-CN is the authoritative master; every locale is a vivid, zero-drift localization — **no mechanical translation.**
- **Version**: `v0.5.6` (a `0.x` line — the API is not yet frozen); breaking adjustments come with a heads-up + migration notes, and `1.0` is reserved for the API freeze.
- **Deep dive**: engine signatures & a step-by-step tool walkthrough live in the appendix of `README_zh-CN.md`.

---

## Fully local & offline · no account login

Tuan-CLI **offers no account login**: no GitHub / Apple / DeepSeek binding, no OAuth callback, no login token on disk. That is deliberate — **everything runs locally except the model API you configure yourself**.

- **Fully usable without signing in**: file I/O, command execution, memory, skills, subagents and the safety guard are all local.
- **The only "cloud" is your model API**: the key is yours, sent only to that endpoint, with no third-party relay.
- **Want a zero-network pipeline**: install Ollama or llama.cpp — `tuan models local` to detect, `tuan models set ollama <model>` to use it.

### Configure a model API key

```bash
tuan models set deepseek deepseek-chat   # pick provider & model
tuan models                              # interactive setup (key written to ~/.tuan/.env)
```

Keys live in `~/.tuan/.env` (chmod 600, never commit); environment variables (e.g. `DEEPSEEK_API_KEY`) work too.

## License & links

- **License**: **MITNC-1.0** (`LicenseRef-MITNC-1.0`, "MIT + NO CLAUDE License") — MIT-style rights to everyone except the Excluded Parties defined in Section 2 of [LICENSE](LICENSE); keep copyright + Section 2 in all copies. Source-available, not OSI open source. Third-party material keeps its own licenses (see [NOTICE](NOTICE)).
- **Read these**: [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [NOTICE](NOTICE)

> Want "open-box, closed, vendor experience"? Plenty of others do that. Want to **run on your own models, keep the control, and be able to take it back when things go sideways**? The keys are right here.

**v66: the historical type debt was cut for real, not ignored.** A second pass over the `(file, error-code)` clusters brought bare `mypy tuan_cli` from 343 to **221** errors (−122) under the same invocation, with the monotonic baseline explicitly advanced to 221 and `0 new` errors; full-repo ruff stays clean. Every change is a real annotation fix or a real runtime guard — e.g. a variable reused as both a modifier name (`str`) and a virtual key code (`int`), `getattr(agent, "hybrid", None).events` raising when the attribute is absent, `vault.get()` returning `dict | None` but being indexed directly, and the `handlers` annotation claiming every entry is a `NodeHandler` while the `_llm` slot actually holds an `(model, messages, stream, temperature)` callback (now marked with an explicit `cast`). Boundary unchanged: bare `mypy tuan_cli` is still red (221 historical errors), and the final workflow replacing that step is pending `workflow` scope.

**v67: three runtime bugs found by re-running under a clean environment.** `CodeDiagramPlugin._handler` shadows the builtin `type` with its own parameter, so the `except` block's `type(e).__name__` raised `TypeError: 'str' object is not callable` and escaped the handler instead of returning the promised friendly error — now `e.__class__.__name__`, with 6 new regression tests locking the causal chain. In the same file, `n` and `deps` were reused across loops as both `ast.AST`/`str` and `set[str]`/`list[str]`, and `src_path` was a `Path | str` union whose empty branch called `.is_file()` on a string; all renamed/narrowed to honest shapes. `cua/cli.py` bound two different `verify` imports to one local name and reused `r` across eight shapes, now split into dedicated names. `ui/plain_console.py` got class-level `_file` declarations so mypy no longer depends on rich's private annotations (a clean environment otherwise produced a new `has-type` error). Bare `mypy tuan_cli` dropped 221 → **210**, baseline explicitly advanced, `0 new`, ruff clean. Boundary unchanged: bare mypy is still red, the final workflow is still pending `workflow` scope.

**v68: a real cross-platform import bug, found by simulating Windows locally.** GitHub's log endpoint was blocked by platform policy, so instead of guessing at the red `Windows · Python 3.12 · portable subset` check, we built a reproducible Windows import environment: a `sys.meta_path` finder that makes `resource` / `fcntl` / `termios` / `pwd` / `grp` unimportable, then really imports 18 key modules (including the cloud portable-subset chain). That exposed `core/sandbox_provider.py` doing a top-level bare `import resource` with **zero usage in the file**, which made `sandbox_provider` and `core.fused_sandbox` fail outright on Windows; `ecs/strongbox.py` had the same shape. Removed the dead import and changed `strongbox` to `resource: Any = None` behind `try/except ImportError` — every `resource.*` call there was already inside `try/except Exception` that honestly records `rlimits: unavailable`, so Windows now degrades honestly instead of crashing at import, with no fake Windows capabilities added. The independent Linux sandbox entry script gets an explicit `# posix-only-entry` exemption with its reason documented. New gate `scripts/check_windows_import.py` combines that dynamic probe with an AST scan of **module-level** POSIX-only imports (guard or exemption required); re-injecting `import resource` makes it go red (2 dynamic + 1 static failures) and restoring it green. Wired into `day1_verify` and the final workflow. Boundary unchanged: this fixes a cross-platform import crash, **not** the cloud Windows job itself (its exact error is unobtainable behind a 403, so we don't guess), the final workflow is still pending `workflow` scope, and bare mypy still has 210 historical errors.

**v68 addendum:** a full re-run also exposed a real robustness hole in `scripts/day1_verify.py`: under load, `check_doc_inventory.py --check` exceeded 180s and the uncaught `TimeoutExpired` killed the whole verify with no result list at all (v65 had only patched `g_guards` locally). `run()` now returns a `CompletedProcess(rc=124)`-shaped failure so every group reports a readable FAIL — the criterion is **not loosened** (timeout is always FAIL, never SKIP/PASS), and the v65 local duplicate patch was removed to restore a single source of truth. Self-proved by injecting a 1s timeout; `g_docs` gets 300s with the same criterion.

**v69: type debt cut 210 → 187 by writing the real shapes into the type contracts.** A `ThicknessSpec(TypedDict)` now describes the three harness-thickness tiers (mixed `str`/`int` fields); previously mypy collapsed `THICKNESS` into `dict[str, dict[str, object]]`, which cascaded into 6 phantom errors in `boundary.py` (an `object` used as a dict key, multiplied by a float, passed to `str` parameters). `BoundaryGate.check` no longer stuffs `None` into the platform set when `platform` is missing — it keeps only real strings and still refuses honestly. `model_refresh.reconcile`'s `entry` is genuinely flat `dict[str, Any]` (8 phantom errors gone); `cua/config.from_config`'s `params` is explicitly `dict[str, Any]` since it carries arbitrary `**kw`; `backends/workflow.py` stops returning raw `Any` from `json.loads`, builds concrete backends before registering them (so `cf._impl`/`loop._impl` keep their types), and annotates runtime-injected engine slots. Baseline explicitly advanced to 187, `0 new`, ruff clean. Verified by really running the runner/gate, `reconcile(live=...)`, `from_config`, `build_all_backends` (8 handlers installed) plus 68 related pytest cases. Boundary unchanged: bare mypy still has 187 historical errors and the final workflow is still pending `workflow` scope.

**v70–v71: type debt 187 → 133 → 105, with three real runtime-bug candidates fixed.** v70 was an interrupted batch that this round fully validated and landed: 26 tool modules now declare `_TOOL_SPECS` as `list[tuple[str, Callable[..., str], str, dict[str, str]]]` (mypy previously joined mixed-signature handlers into a bare `function`, producing sheets of phantom `arg-type` errors), and `SandboxExecResult` promotes four strongbox evidence fields from post-hoc `setattr` to real dataclass fields. v71 then fixed three genuine runtime hazards: the `restorative` click-injection path called `int(x)`/`int(y)` on possibly-None coordinates while the same function already defaulted them to 0 a few lines above; `_editor`'s xlsx branch returned a possibly-None `part` as `str`, so `zip.read(part)` would `TypeError` instead of taking the designed OFC-002 branch (now `("", None)` with `re.search` None guards); and `video_token_pipeline` fed `BytesIO(None)` and relied on `except` to swallow the `TypeError` (now an explicit missing-frame path). Variable reused across branches as `str`↔`Path` / `int`↔`bytes`, duplicate `verify` imports, and a batch of `no-any-return` contracts were narrowed to honest shapes. Baseline explicitly advanced to 105, `0 new`, ruff clean, related pytest subsets green. Boundary unchanged: bare mypy still has 105 historical errors, the final workflow is still pending `workflow` scope, and the cloud Windows job's exact error is unobtainable behind a 403 (we don't guess).

**v72–v73: type debt 105 → 62, and three genuine runtime bugs fixed.** v72 replaced lying annotations with real shapes: `_parse_nodes` claimed `list[dict[str, str]]` while actually storing `deps: list[str]` (now a `NodeSpec(TypedDict)`), `_LANGUAGES` and `_PROFILE` got typed specs, mixed-value results became `dict[str, Any]`, reused variables (`Thread`/`dict`/`Dim`/float accumulator), lazy-injection slots and `Optional[list]` defaults were made honest, and 25 `no-any-return` sites were narrowed with local annotations. v73 then fixed three real crashes/contract breaks that existing tests never reached: `TextLocator.signature()` referenced a nonexistent `self.nodes` (any call raised `AttributeError`); the `vae_encode` / `vae_encode_for_inpaint` handlers returned a bare `Latent` instead of a one-element tuple, so the engine's `tuple(out)` would `TypeError` and fail the whole job; and two browser validators returned `[]` itself (not `False`) for empty lists due to `and values` short-circuiting. Seven new regression tests lock all three causally. Baseline explicitly advanced to 62, `0 new`, ruff clean, 72 related pytest cases green. Boundary unchanged: bare mypy still has 62 historical errors, the final workflow is still pending `workflow` scope, and the cloud Windows job's exact error is unobtainable behind a 403 (we don't guess).

**v74: type debt 62 → 44, one real None-crash fixed, and the cloud CI reds explained by workflow diff.** `CoCreate.confirm` now refuses honestly when the artifact row is gone instead of doing `None["path"]`; `SandboxProvider.run`'s abstract signature admits `str | list[str]` (all six implementations and the underlying `run_with_tree_kill` always did); `os_guard`'s `nums.index` writes out the condition its flag already implied; `_resolve_output` admits `ToolContext | None`; mixed-value dicts/lists and a batch of `no-any-return` sites got honest local annotations. Five new regression tests lock these causally. We also verified *by diffing the two workflows* that all four cloud reds close with the final workflow: the three Python jobs fail at bare `python -m mypy tuan_cli` (44 historical errors) vs `mypy_gate.py --check`, and the Windows portable subset is missing `--basetemp`. Boundary unchanged: bare mypy still has 44 historical errors, the final workflow still needs `workflow` scope, and per-line cloud job logs are unavailable behind a 403 (we don't guess).

**v75: CUA experience loop — a run must say whether it worked, where it stalled, and what to do next.** `tuan_cli/tools/cua/experience.py` is wired into `CuaAgent` by default and turns every `handle()` into a **Run Outcome** (`achieved / partial / blocked / stalled / cancelled`) with real evidence (trace tail, gate denials, effect verdicts, timings), a one-line human summary and a concrete `NextBestAction`. Before this, `detail` was a static path description and the gate's safe alternative never reached the caller; worse, the runtime's normal `"done"` reason could shadow the real deny reason. The recovery playbook maps locate failures, missing planners, unconfirmed sensitive actions (with the *specific* safe alternative), budget/rate limits, probe blocks, no-change streaks and interruptions into `command / config / human / resume` actions, with a conservative `observe` fallback for unknown reasons. `EffectVerifier` verdicts now reach the user export: consecutive no-change actions are diagnosed as stalled, and a dry-run with no real frame is `partial` (never a fake success). `override` / `stop` write a resumable `Checkpoint`, and `resume()` is advisory-only — it refreshes a side-effect-free observation and **never replays executed actions** (replay would cause a second real side effect). Verified by `check_cua_experience.py` (four directions, A/B probes, mutation probe, wiring), new regression tests, a `day1_verify` group and CI/cua_ci steps. Boundary unchanged: this layer only observes, judges and advises — it does not alter the command trace, gate decisions, or `EffectVerifier.strict` semantics; the final workflow still needs `workflow` scope.

**v76: Task Contract — "the command stream finished" is not "the goal was achieved".** `tuan_cli/tools/cua/task_contract.py` compiles a task into verifiable screen assertions (`ocr_contains / ax_contains / ax_count_min / frame_changed / command_executed`) and a `ProgressLedger` that tracks pending → confirmed across turns on a sha256 hash chain you can verify offline; no pixels are stored, and there is no fake `refuted` verdict — unobserved stays honestly pending / stalled. Wired into `runtime.effect_hooks` via `ExperienceLoop.on_effect`, it consumes **real post-action observations**; when frame-diff gating returns an empty `frame_gated` observation it falls back to `perception.last()` but marks `gated=True` and never lets `frame_changed` fire on a reused frame. A `done` run with an unsatisfied contract is `partial` with a concrete next step; a satisfied one says "target contract n/n confirmed by screen evidence". The contract is **optional** — without `set_contract()` v75 behavior is byte-for-byte unchanged. Second direction: **advice adoption proof**. Every debrief checks whether the previous `NextBestAction` was actually adopted (command looked up in the real trace, resume checked against the resume counter) and whether it resolved the problem; config/human advice that cannot be evidenced is recorded as unadopted rather than guessed. Two consecutive rounds of the same ineffective advice escalate to a concrete human-level action instead of repeating `observe` forever. Verified by two new probe groups in `check_cua_experience.py`, new regression tests and a `day1_verify` group; CI workflow unchanged, so the authoritative patch stays fresh. Boundary: contract/adoption only observe, judge and advise; `safe` still means the advice itself has no side effect; the final workflow still needs `workflow` scope.

**v77: Auto-Compiled Contract + Session Timeline — say the goal in natural language, get a verifiable whole-session story.** v76 needed you to hand-write `Criterion` objects, which is an experience gap: saying "export until you see 导出成功" still required translating it into a screen assertion. `tuan_cli/tools/cua/contract_compiler.py` now compiles goals with pure deterministic rules (no model, no network): quoted/bracketed text → `ocr_contains` (high), "appears / displays / until X" → `ocr_contains` (medium), "open / switch to X" → `ax_contains` (medium), each `Compilation` carrying `source` and `assumptions` so you can audit why a criterion was inferred. The honest edge: **with no screen-evidence clue it returns `confidence=unknown` and zero criteria** — it never fakes a `frame_changed` condition to look smart. `handle(..., auto_contract=True)` and `compile_contract(goal)` wire it into `Outcome.evidence` and `status()`; an explicit `set_contract()` always wins, and the default behavior is byte-for-byte unchanged. Second direction: `tuan_cli/tools/cua/session_timeline.py` turns every outcome, compilation, checkpoint and resume into a seq/ts/prev_hash/hash chain — a user-facing narrative of the whole attempt, distinct from `decision_dossier` (decision evidence) and `EffectVerifier` (single-action effect). `verify()` recomputes everything offline: tampering, chain breaks, reordering, timestamp backfill and unknown kinds all go red; unknown kinds are rejected at write time too. Verified by two new probe groups in `check_cua_experience.py` (9 groups total), new regression tests and two more `day1_verify` checks; CI workflow and the authoritative patch need no change. Boundary: compilation is heuristic and does not guarantee semantics; the timeline records only what already happened; neither participates in execution decisions; the final workflow still needs `workflow` scope.

**v78: Viewport Drift Guard + Transferable Playbook — know which screen the evidence came from, and carry proven paths forward.** A CUA agent's nastiest failure is switching to another window by accident and continuing to click, even treating *that* window's text as proof the goal was reached. `tuan_cli/tools/cua/viewport_drift.py` keeps a target-viewport baseline (ax/ocr signatures, frame hash, app) and only flags `context_switch` on an app change or a **double-signal** structured swap plus frame change; a normal frame refresh, and the very OCR text update that means success ("就绪" → "导出成功"), are never misjudged as drift (empty lists also hash to non-empty signatures, so availability is checked by count). With no structural backend it honestly stays `stable`/`unknown` instead of guessing. While suspect, `ProgressLedger.note(suspect=...)` refuses to confirm screen-based criteria — the chain still records the attempt with `suspect_blocks` — and the baseline is **never auto-updated**; only `confirm_viewport()` explicitly resets it, so drift cannot wash itself white. Second direction: `tuan_cli/tools/cua/playbook_memory.py` turns "which path was actually confirmed by screen evidence" into a **read-only prior** for later, similar goals. Only `achieved` + contract-satisfied + timeline-verified runs are admitted (rejections are counted); `auto_replay=False` always holds because replay would cause a second real side effect. Matching is literal fingerprint or auditable clue intersection, **not semantic embedding**, and the advisory says so; dry-run/guide paths are tagged with `skipped_modes` and a warning that they do not guarantee a real execution result. Every record/lookup sits on an offline-verifiable sha256 chain, and `note_reuse` honestly records whether the prior was followed by another success. Verified by two new probe groups in `check_cua_experience.py` (11 groups), new regression tests and two more `day1_verify` checks; CI workflow and the authoritative patch need no change. Boundary: both layers only observe, judge and advise; drift detection does not guess without structured signals; the playbook is read-only; the final workflow still needs `workflow` scope.

**v79: Evidence Fusion + Effort Ledger + Session Handoff — don't mistake "looks like it" for "actually confirmed".** Single-channel criteria were a real false-positive hole: OCR reading "导出成功" while the control tree still shows a 确认/取消 dialog used to count as screen-proven success. `tuan_cli/tools/cua/evidence_fusion.py` splits an observation into `ax / ocr / frame` channels and votes `supports / contradicts / silent` per criterion; only ≥ `min_corroboration` supporting channels with zero contradictions may confirm. Command-receipt criteria bypass screen fusion, and frame hashes never vote on text semantics. Enabling it also exposed and fixed a real perception defect: `Perception.observe`'s "structured first" path returned `Observation(None, ax_tree=ax)` as soon as `ax` was non-empty, making ax and OCR **mutually exclusive** so three-channel corroboration was impossible; it now optionally supplements a frame + OCR capture without touching the frame-diff gating state. Second: `effort_ledger.py` attributes every real action — `productive` only when that action's contract-chain record contains a `confirmed` transition, honestly `unknown` when no contract exists — and recomputes drought, `wasted_ratio`, `longest_drought` and a trajectory-based `should_stop`; it yields to more specific root causes (viewport drift, effect-verifier stall) and offers a "minimal sufficient trace" explicitly **without claiming counterfactual equivalence or replaying anything**. Third: `handoff.py` packs contract, compilation clues, every evidence chain, drift baseline, playbook priors, checkpoints and adoption records into one JSON-serializable, `content_hash`-sealed package. `verify(pkg)` recomputes every chain offline (tamper, chain break, reorder, forged `achieved`, or flipping a bundled `ok` all go red), `restore_readonly` prints a handoff card with `no_replay=True` always, and `python -m tuan_cli.tools.cua.handoff --verify FILE [--card]` verifies without any runtime state. No pixels, tokens or credentials are stored; dry-run `skipped_modes` travel with the priors. Verified by three new probe groups (14 total, including a real offline CLI subprocess run), new regression tests and three more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: all three layers only observe, judge and advise; fusion is not semantic understanding; the effort ledger does not prove counterfactuals; the handoff is read-only; the final workflow still needs `workflow` scope.

**v80: Capability Preflight + Observation Freshness + Safety Linkage — know before you burn a trajectory, and let the brake feel the sensors failing.** `tuan_cli/tools/cua/capability_preflight.py` answers the cheapest question nobody closed: *can this goal's completion criteria be observed at all on the current backends?* It maps each `Criterion` to required atomic capabilities, probes the **real callable backends** of `Perception`/`Executor` (not config slogans), and reports `ready / degraded / impossible` with per-criterion `verifiable`, concrete remedies and a stable digest. On `impossible`, `handle(preflight=True)` never enters runtime — `trace=[]` is a genuine zero-action outcome, not a failure dressed up as success. Capability presence is explicitly a *necessary, not sufficient* condition; task semantics are never guessed. Second: `observation_freshness.py` adds the missing **time dimension** (drift covers interface provenance, fusion covers single-round corroboration): evidence has a TTL and a consecutive-gated ceiling, `stale` blocks screen-based criteria via `ProgressLedger.note(evidence_stale=...)` with independent chain counters, and the result card offers `observe --force`. A real defect was fixed here too — when *every* round is a `frame_gated` fallback and no real observation timeline ever existed, the old logic said `unknown` (a no-op in the most common scenario); it now honestly says `stale` with the reason. Third, the safety system: `core/posture_budget.py` registers `cua_stale_evidence` (2.0) and `cua_capability_gap` (1.0) as bleed signals, and `ExperienceLoop` accepts an optional `bleed_sink` (e.g. `ExecutionGate.observe_bleed`) via `CuaAgent(bleed_sink=...)`. A gate probe uses a **real `ToolExecutor` with the same gate instance** to prove that CUA evidence decay auto-degrades posture and `registry.dispatch` is genuinely never called, while read-only diagnostics still pass; with no sink bound, the core execution chain is untouched. Verified by three new probe groups (17 total), new regression tests, three more `day1_verify` checks, and handoff packages now carrying freshness verdicts and the capability tally; CI workflow and authoritative patch unchanged. Boundary: all three layers only observe, judge and advise; ready does not guarantee success; freshness does not guess an unknown timeline; the final workflow still needs `workflow` scope.

**v81: Cross-Ledger Invariants + Resume Integrity — every ledger can prove itself; now something checks they tell the same story.** Each existing chain (contract, timeline, playbook, effort, drift, posture) verifies its own hashes, but nothing checked **contradictions between chains**: a contract claiming `satisfied` while the effort ledger shows zero productive actions, or one contract record carrying `suspect=True` *and* a `confirmed` transition. `tuan_cli/tools/cua/cross_ledger_invariants.py` turns cross-chain constraints into 14 falsifiable, ID-tagged invariants (I01–I14) with remedies, evaluated as a pure function over the read-only handoff package — fully offline and **complementary** to in-chain hashes: hashes catch post-hoc rewriting, this catches semantic disagreement. Each result is `pass / fail / skipped`; `skipped` honestly means "insufficient information", never "passed". It is wired into `handoff.verify()` as a unified exit (violations turn the whole package red and list IDs), into the read-only handoff card, and into `status()["experience"]["invariants"]`; the digest is stable and re-checkable. Second: `resume_integrity.py` closes the missing **recovery-time reconciliation**. v75's checkpoint + advisory resume was correct but never checked whether the world changed — override, contract swap, viewport confirm or new timeline events make the old `resume_hint` describe a different environment. The checkpoint now carries a reproducible environment fingerprint (goal, epoch, contract fingerprint, drift baseline, timeline head/length, freshness state); `check()` recomputes and compares field by field. Goal / contract / timeline-prefix changes are critical and yield an `observe --force` recovery action; epoch / baseline / freshness changes are warnings. A real defect was fixed here: `checkpoint` is taken *before* `runtime.override()`, so epoch always increments afterwards — treating that as critical would have misjudged the single most common override→resume path. Timeline growth is normal and listed as `new_events`; only prefix rewriting is critical. `resume()` now returns `resume_consistent` / `integrity` / `advisory` / `next_best` and records a `resume_mismatch` timeline status, while `ok` still means only "observation refresh completed" so the two kinds of success are not conflated. Verified by two new probe groups (19 total, including semantic mutations that deliberately do **not** recompute chain hashes), new regression tests and two more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: both layers only observe, judge and advise; invariants are engineering constraints, not formal proofs; the fingerprint does not claim to cover all runtime state; the final workflow still needs `workflow` scope.

**v82: Failure Taxonomy + Contract Scope — make implicit precedence auditable, and stop an old goal's ruler from judging a new one.** The `debrief` branch chain grew from v75 to v81 with root-cause precedence hidden in `if/elif` and "yield to more specific causes" living only in comments. `tuan_cli/tools/cua/failure_taxonomy.py` is a **read-only bypass**: `TAXONOMY` declares 10 root causes with priorities, detect conditions, matching `NextBestAction.source` and remedies; `arbitrate(outcome)` collects all candidates, picks `primary`/`secondary`, and lists every **suppressed** candidate with its `suppressed_by` reason. `consistent_with_next_action` checks the verdict against the actual `next_best.source`; disagreement is reported as `arbitration_mismatch` rather than silently changing the decision. The digest recomputes offline from `outcome.to_dict()` (a leftover `nb = getattr(...)` line that shadowed the dict branch was fixed here), and the report travels through the result card, handoff package and `status()`. Second: `contract_scope.py` closes a real hole — `ProgressLedger` stays attached to `ExperienceLoop`, so processing a *different* goal could "confirm" the previous goal's `ocr_contains`, or silently carry a previously `satisfied` contract as the new goal's achievement. `ContractScope.bind()` records goal / epoch / criteria digest; `assess()` reports `bound / unbound / mismatch` with a reviewable reason (epoch advancement is expected, not a red flag; literal fingerprint, no semantic similarity guessing). `handle()` reconciles scope each round; on mismatch, screen criteria are blocked, the chain records `scope_mismatch` / `scope_blocks`, the result card marks `applicable=False` and offers a concrete `rebind_contract` action. A real defect fixed here too: the `note` loop `continue`s past already-`confirmed` criteria, so a mismatched round added **no block count at all** — now counted once per round, and the debrief scope branch no longer requires "contract unsatisfied" (the chain's `satisfied` honestly stays True for the *old* goal, but is inapplicable to the current one). Unbound default behavior is unchanged, explicit contracts still beat auto-compilation, and `auto_contract=True` refreshes compiler-owned bindings. Cross-ledger invariants grow to 17 (I15–I17: verdict/action agreement, scope blocks confirmation, root-cause digest recomputable). Verified by two new probe groups (21 total), new regression tests, three more semantic mutations, two more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: both layers only observe, judge and advise; priorities are engineering conventions, not formal causal proofs; the final workflow still needs `workflow` scope.

**v83: Advice Executability + Outcome Attestation — the last mile, and the card that must match its own story.** Every earlier layer decided *what* advice to give; none checked whether the advice could actually run. A check with the real `protocol.parse_line` found two **fake commands already in the recovery handbook**: `wait 后重试` returns `None` (`wait` requires integer `ms`) and gets silently dropped, while `observe --force` parses to `Command("observe", {})` — `--force` is **silently swallowed** by `_SPEC["observe"] == []`, so the user thinks a forced re-capture happens but a plain observe does. `tuan_cli/tools/cua/advice_executability.py` statically validates every `NextBestAction` (no execution, no side effects): `command` actions must parse and `parsed.to_line()` must equal the action string (otherwise `unparseable` / `silent_args_dropped`), while `config / human / resume` are honestly marked `non_protocol` rather than pretending to be runnable. The two fake commands were fixed (`wait 500`, plain `observe` with an explicit note that forced capture belongs to the `observe` direct call), `audit_playbook()` now guards all 17 entries (7 command actions all executable, zero violations), `debrief` carries the assessment in the result card, and `render_detail` shows a warning only for dishonest advice (normal output unchanged). Second: `outcome_attestation.py` closes a real gap — the timeline `outcome` event stores free-text `human_summary`, the handoff `outcomes` are a separate copy, and I17 only recomputes the card's internal `root_cause` digest. Flipping a card's `status` from `partial` to `achieved`, or swapping `next_best`, left every chain hash and existing invariant self-consistent. `attest(outcome)` hashes a fixed set of semantic fields (status / goal / confidence / next_best / key counts / contract applicability / root-cause digest / advice executability), excluding free text and timestamps; `_store` appends an `attestation` timeline event, the handoff carries the declarations and the read-only card shows the count, and `verify_package()` recomputes every card and cross-checks against declarations and events — rewriting a card, declaration or event, adding/removing cards, or reordering all turn red with specific mismatches. Cross-ledger invariants grow to 19 (I18 command advice executable, I19 three-way attestation). Verified by two new probe groups (23 total), new regression tests, two more semantic mutations and two more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: syntax executability only, not runtime effectiveness; no commands executed, no gates changed; an attestation proves byte-consistency of a conclusion, not that the conclusion was correct; the final workflow still needs `workflow` scope.

**v84: Perception Health + Advice Forecast — stop mistaking a broken sensor for a stuck task, and check advice before it is sent.** Every earlier layer assumed the observation channels still work: freshness guards time, drift guards interface origin, fusion guards single-round corroboration, and the contract ledger counts "criterion not seen" as a miss. When `ax_provider`/OCR silently fails, *nothing observed* is read as *criterion unmet* and the agent is pushed toward stalled / budget_stop / futile retries. `tuan_cli/tools/cua/perception_health.py` consumes the **same real observation** already in `on_effect` (no extra capture), records ax/ocr/frame availability into a sha256 chain with offline `verify()`, and declares `inconclusive=True` on consecutive dual-text-channel absence — "no signal" is explicitly *not* "condition unmet". Honest edges: frame-only absence is fine when ax/ocr still work; static frames are only an auxiliary counter, never a failure; this is availability attribution, not proof of channel correctness or a repair. Wired into the main chain: failure emits a `cua_channel_failure` bleed (new 2.5 weight in `posture_budget`, driving posture degradation and execution braking), writes a `channel` timeline event, and gets its own debrief branch with a channel-level recovery action ("fix/attach providers", not "re-capture"), with a matching `perception_channel_failure` taxonomy entry (P=28). Second: `advice_forecast.py` fills the gap between v76's *after-the-fact* adoption loop and v83's *syntax-only* check — whether an advice has any chance to work under the current evidence state. `observe` under contract-scope mismatch, channel failure, or stale evidence is syntactically valid yet predictably futile. `forecast(outcome)` is a pure, offline-recomputable function emitting `viable / conditional / futile` with `blocked_by` and a concrete "do this first" remedy; it **never silently replaces the displayed action**, and only non-viable forecasts get a visible `[建议有效性预演]` note in `render_detail`. Five blocker families covered; the digest is stable from `outcome.to_dict()`, and `attest()` now includes forecast and channel state. Cross-ledger invariants grow to 21 (I20 forecast recomputable + futile must carry remedy; I21 channel failure blocks confirmation). Verified by two new probe groups (25 total), new regression tests, two more semantic mutations, synchronized taxonomy/handbook/invariant counts, and two more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: both layers only observe, judge and advise; a forecast is engineering judgment over known state dimensions, not a guarantee of success; the final workflow still needs `workflow` scope.

**v85: Remedy Ledger + Recovery Receipt — verify a fix actually cleared its root cause, and stop a one-sentence "looks fine" from disarming every brake.** The adoption loop only checked *was the advice adopted* and *did status become achieved*; it could not distinguish "root cause cleared" from "happened to succeed", and never tracked **which blocker dimension** was still live. `tuan_cli/tools/cua/remedy_ledger.py` declares 7 falsifiable blocker dimensions with their matching `next_best.source`, and `note(outcome)` records per-dimension `resolved / persisting / regressed` into a sha256 chain with offline `verify()`. The key judgment: if last round gave an advice targeting a dimension and that dimension is still `persisting`, it records `ineffective_remedy` and the debrief escalates to a human action — so swapping to a *different* action while stuck in the same hole (which the adoption loop's action-repeat counter cannot catch) is now caught. `peek()` previews without writing, so `next_best` is finalized before the chain; all derived fields (root cause, executability, forecast, attestation) are recomputed **after** that, fixing a real "locally consistent, globally lying" issue where I17/I19/I20 turned red on the final card. A 12th taxonomy entry `ineffective_remedy` (P=27) keeps arbitration consistent with the escalated action. Second, the security side: `PostureBudget.recover(reason, reviewer)` used to clear the whole bleed window and jump straight from `fail_closed` back to `normal` on any non-empty reason. The existing hash chain prevented *silent* resets but not **evidence-free** ones — "manual review: audit writes recovered, isolation backend is back" was a pure verbal claim. `tuan_cli/core/recovery_receipt.py` maps 10 bleed kinds to required recovery-evidence fields; `verify_recovery()` checks each, emits `satisfied / missing / unknown`, and only grants a digest-bearing `RecoveryReceipt` when everything is present with an explicit reviewer. Natural-language `reason` does not participate in the judgment. With a granted receipt `recover()` returns to normal and logs the receipt digest; otherwise it **only steps down one level** (fail_closed → degraded), keeps the event window, and logs `unverified_recovery` with the missing list. `ExecutionGate.recover` passes evidence through; all five existing callers now supply full evidence. Cross-ledger invariants grow to 22 (I22: remedy chain recomputable, ineffective remedy must not claim resolved). Verified by a new probe group (26 total), new regression tests, three new `check_agent_novelty` judgments, and two more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: dimensions come from already-declared structured card fields (no re-observation), `resolved` means "absent from this round's declaration" not "system repaired"; receipts validate evidence structure supplied by the caller, not a live subsystem probe; in-process only; the final workflow still needs `workflow` scope.

**v86: Recovery Probe + Receipt Ledger — stop accepting self-declared "all clear", and stop replaying old receipts.** v85 replaced "write one reason" with "fill a bunch of `True`s", which raised the bar but still never verified **where the evidence came from**: constructing `{"audit_write_ok": True, "guard_wired": True, ...}` could disarm every brake. `tuan_cli/core/recovery_probe.py` moves 6 fields to real read-only sensors: audit fail/replay/drop counters from `runtime_posture` (same source as `ingest_runtime_signals`), `isolation_ok` from `effective_isolation_backend()`, `evidence_chain_ok` and `guard_wired` from injected probes. Caller attempts to override automated fields are rejected and counted (`override_rejected`); CUA dimensions that cannot be auto-probed may be supplied but are honestly tagged `caller_supplied`; probe failures are `unavailable`, never faked healthy. This also exposed a real v85 mismatch: `EVIDENCE_RULES["isolation_degraded"]` expected `("engine","process")`, which does not match `pick_backend`'s actual names (e.g. `bwrap-hardened`) — the old path passed only because the caller filled `"isolation_backend": "engine"` itself. It is now `("isolation_ok", True)`, strictly dual to the bleed criterion (available and not local/unknown). Second, `tuan_cli/core/receipt_ledger.py` closes replay: `verify_recovery` was a pure function, so the same evidence + reviewer was always granted and one old receipt could be reused on a fresh bleed window. `window_nonce(events)` compresses the window into a stable, offline-recomputable fingerprint; `ReceiptLedger.consume` checks `(digest, nonce)` for duplicates and writes a sha256 chain with offline `verify()`; `attest_recovery()` combines real probe + rule check + one-shot consumption into a single exit, returning `sources / unavailable / override_rejected / replay`. Wired into the main chain: `PostureBudget(probe=..., ledger=...)` optional injection, `ExecutionGate` constructs a real `RecoveryProbe(chain_ok=self.verify, guard_ok=self._guard_healthy)` plus a `ReceiptLedger`, and both `guard_unwired` exception paths set `_guard_healthy=False` as the real guard evidence source; `recover()` logs the sources summary, replay denials log `replay_rejected_recovery`, and the dossier honestly carries `granted / replay / receipt / sources`. Semantics change, stated plainly: a caller-supplied `True` can no longer override a real sensor — in the `test_runtime_bridge` scenario, while the audit failure counter is still 3 a verbal review stays `degraded`, and only after the counter returns to 0 does it reach `normal`. Verified by three new `check_agent_novelty` judgments, 12 new regression tests, and one more `day1_verify` check; CI workflow and authoritative patch unchanged. Boundary: probe observes only, never changes config / networks / persists; nonce comes from caller-supplied window events; the receipt chain is in-process; `granted` means "evidence complete and receipt not replayed", not "subsystem repaired"; the final workflow still needs `workflow` scope.

**v87: Session Seal + Grant-Dispatch Reconciliation — a restart must not silently disarm the brakes, and a self-consistent chain must not mean "nobody bypassed the gate".** The old honest-boundary line said "restart returns to normal — the bleed evidence is still in the audit chain, no pretending of cross-process persistence". But `_events`, `_chain`, dossier records and the receipt ledger are **all in-process lists**: the first half was true, the second half was never landed — a restart left neither evidence nor any trace that the last posture was `fail_closed`, silently zeroing the brake. `tuan_cli/core/session_seal.py` adds an explicit opt-in terminal seal: `gate.seal(path=...)` compresses posture, bleed-window events, four chain heads and recovery evidence sources into a sha256-digest JSON; **any chain failing its own verification refuses the seal** rather than wrapping a broken chain into a healthy-looking one. `verify_seal()` re-checks version / field whitelist / digest / event shape / chain-head format / posture offline, and `restore_gate()` replays the bleed events into the new process so posture **carries over** instead of unconditionally returning to normal; a corrupt seal emits a `seal_corrupt` bleed (weight 4.0, straight to `degraded`) instead of being read as a health proof. Second, `tuan_cli/core/grant_dispatch.py` fills the gap left by `DecisionDossier`, which only checks **intra-chain** causality (decision → effect) where `effect` is written by `_execution_gate_after` after dispatch: every record can vouch for itself, yet nobody reconciles "the set of decisions the gate allowed" with "the real dispatch sequence" — bypass `before_tool` and call `registry.dispatch` directly, and all chain hashes and existing invariants stay green. `reconcile()` consumes grants monotonically against dispatch calls and reports `ungranted_dispatch`, `order_breaks`, `duplicate_dispatch`, `after_unobserved` (authorized + externally called + internal after-receipt missing) and `allowed_unused` (informational, not a violation and not faked success). `tool_calls` should come from the independent truth source (`ToolExecutor`'s `session_append("tool_call", ...)`, emitted before `before_tool`) with `external=True`; without it, only the gate's internal receipts are used and `external=False` is stated honestly. Tools explicitly denied are excluded by `denied_tools()` so normal interception is **not** a false positive (a dedicated negative probe covers this). `ExecutionGate.reconcile_dispatches()` feeds any gap back as a `grant_dispatch_gap` bleed (4.0) plus a deny decision, closing sensor → brake. Verified by a new `check_execution_gate` probe group that really constructs `ToolExecutor` + a `session_append` collector (clean / rogue / missing-receipt / normal-deny / tampered-seal / real restart where `registry.dispatch` is genuinely blocked), 3 new `check_agent_novelty` judgments, 12 new regression tests and 3 more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: seal is opt-in, in-process by default, contains only posture and verifiable digests; `restored` means "reproduced last terminal state", recovery still needs v86's per-item real evidence; reconciliation covers only declared sequences, does not prove dispatch internals or re-execute anything, and does not claim bypass detection when `external=False`; the final workflow still needs `workflow` scope.

**v88: Clock Guard + Adjudication Ledger — changing the system clock must not silently mute the sensors, and a self-consistent chain must not mean "every gate spoke in order".** Posture budget, decision dossier, recovery receipts and the signal-bridge throttle **all** read wall clock; almost nobody treats clock anomaly as an agent-harness brake attack surface, yet it is real and bidirectional. A **backward** jump (NTP correction, manual time change, container snapshot restore) makes `now - last_probe >= 30` false for a long time so isolation-backend probing is silently throttled and fresh bleeds are never collected, while `t - e.at` goes negative so bleed events never expire and posture sticks in the escalated state. A **forward** jump makes bleeds instantly "expire" and leaves the throttle baseline behind. `tuan_cli/core/clock_guard.py` uses dual readings (wall `time.time` + mono `time.monotonic`) with `expected = prev_wall + (mono - prev_mono)` computed from real elapsed time; out-of-tolerance reads are `backward`/`forward` and go into a sha256 chain with offline `verify()`. On anomaly the baseline stays on the **monotonic axis** rather than anchoring to the tampered wall, so `now()` always advances by real elapsed time and the throttle baseline cannot be killed by time travel. `ExecutionGate.check_clock()` runs before every `before_tool`, resets `_last_signal_probe` so the next probe happens immediately, and records one `clock_skew` bleed (4.0, straight to `degraded`) with watermark dedup so continuous anomaly does not spam; `ingest_runtime_signals` now uses the monotonic baseline. No `score()`/window semantics changed, no criteria loosened. Second, `tuan_cli/core/adjudication_ledger.py`: v87's `grant_dispatch` reconciles "granted decisions vs real dispatch sequence" (external truth), but the main chain `_security_gate_check` → `_sandbox_gate_check` → `_execution_gate_check` → `_dispatch` is **multi-stage in series** and existing evidence only covers the last two. Skip the unified security gate and go straight to the execution gate, or let a later stage allow what an earlier one denied, and chain hashes, posture budget and grant_dispatch can all stay green. `STAGES` is a declarative single source of truth; `note()` writes a sha256 chain grouped by **invocation** (`inv`, a new group on each `security`) and checks 5 stage invariants: `unknown_stage`, `stage_skipped`, `stage_reordered`, `deny_overridden`, `dispatch_unadjudicated`, each with tool/stage/remedy. The digest binds the **real adjudication sequence** (not just the verdict, otherwise clean and normal-deny share a signature), and `verify_claim()` recomputes offline. Wired into the real chain: both `ToolExecutor` paths (serial/parallel) note all three stages, and `_execution_gate_obj` binds `bleed_sink` to `ExecutionGate.observe_bleed` so a stage gap feeds a `gate_stage_gap` bleed (4.0) and genuinely blocks `registry.dispatch`. A real defect surfaced during wiring: grouping by tool name misjudged repeated calls of the same tool as `stage_reordered`; grouping by invocation instance fixed it (three calls → three groups, all consistent). Verified by a new `check_execution_gate` probe group (real `ToolExecutor` + controllable wall/mono, including "inject skipped stage → posture tightens → dispatch really blocked" and "backward/forward do not move the monotonic baseline, dedup does not spam"), 12 new regression tests and 2 more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: clock guard observes/computes only, never changes the system clock, existing `score()` semantics or network time; the ledger records only honestly registered stages, does not intercept dispatch itself, prove stage internals, or re-execute tools; `grant_dispatch` (external truth) / `adjudication_ledger` (stage sequence) / `DecisionDossier` (intra-chain causality) are complementary, not substitutes; both chains are in-process; the final workflow still needs `workflow` scope.

**v89: Argument Binding + Ledger Registry — "which tool was allowed" is not "which arguments were run", and every chain being tamper-proof is not "no chain was swapped out".** `grant_dispatch` reconciles tool **names**, `adjudication_ledger` reconciles **stage** sequences, `DecisionDossier` checks **intra-chain** causality — none of them see argument content. `before_tool(fn_name, fn_args, ctx)` adjudicates one argument object and `_dispatch` uses the same variable; if a mutable arg dict is rewritten in between (callbacks, shared objects on parallel paths), "what was adjudicated" and "what actually ran" diverge while all three layers stay green. `tuan_cli/core/argument_binding.py` binds a normalized digest at allow-time and recomputes it immediately before real dispatch: `canonical_args()` normalizes dict / JSON-string / other shapes semantically (`{"a":1,"b":2}` and `'{"b":2,"a":1}'` share a digest, so the str/dict split in the real chain does not false-positive), and `verify_dispatch()` consumes bindings monotonically with `arg_drift`, `unbound_dispatch` and `duplicate_consumption`, each with a remedy; the digest binds the real record sequence and `verify_claim()` recomputes offline. Only **allowed** decisions bind (normal deny never binds, complementing `grant_dispatch`'s `denied_tools()` exclusion). Wired into the real chain: the allow branch in `_before` writes `args_digest` into the decision payload and binds, and both `ToolExecutor` paths call `check_argument_binding()` before `_dispatch`; on drift it fails closed, emits an `argument_drift` bleed (4.0) plus a deny decision, and `registry.dispatch` is genuinely never called (the gate probe wraps `_execution_gate_check` and mutates the same dict reference after adjudication). Second, `tuan_cli/core/ledger_registry.py`: v86–v88 produced many **individually** verifiable chains (dossier, posture, receipt, clock, adjudication, arguments), each tamper/reorder/replay-proof, but nothing detected at runtime that one chain was silently replaced by a fresh instance — swap the adjudication ledger for a clean one and every other chain keeps growing with its `verify()` green; v87's seal is an explicit cross-process terminal snapshot, v88's `inv` grouping is intra-chain only. `anchor()` diffs each epoch against 5 falsifiable rules (`ledger_disappeared`, `unknown_ledger`, `ledger_replaced`, `head_regression`, `head_stale`) with ledger/epoch/remedy and writes a sha256 epoch chain with offline `verify()`. A real structural defect surfaced during wiring: **hash chains are deterministic**, so swapping in a brand-new instance with identical content yields the same head and count — a head-only anchor is blind. Registration therefore supports a **dynamic `instance` probe** (Callable re-read per snapshot), used by all 6 main-chain entries; `anchor()["ok"]` now means "this epoch consistent" with cumulative chain integrity reported separately in `verify`. Wired: `ExecutionGate._register_ledgers()` declares 5 own chains, `ToolExecutor._execution_gate_obj()` adds `adjudication` as the 6th, and `before_tool` ends with `anchor_ledgers()`; an anomaly emits a `ledger_reset` bleed (4.0) that tightens the **next** decision (the anchor runs after adjudication, so it does not pretend the current dispatch was blocked — the probe asserts "detect epoch dispatches, brake epoch blocks"). Verified by a new `check_execution_gate` probe group, 3 new `check_agent_novelty` judgments, 12 regression tests and 2 more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: argument binding only normalizes declared args, does not prove a tool read no other state, replace the safety engine's content judgment, or re-execute anything; the registry observes head/count/instance summaries only, never writes chains or proves chain contents; `instance` is an **in-process identifier, not cryptographic proof** (id reuse needs an explicit new epoch); five evidence layers complement rather than substitute each other; both chains are in-process; the final workflow still needs `workflow` scope.

**v90: Chain Atomicity + Concurrency Attribution — a multi-thread interleave must not be read as tampering, and concurrency noise must not launder real tampering.** The v88/v89 ledgers (`adjudication`, `arguments`, `ledgers`) were plain lists, while `ToolExecutor._execute_parallel` uses a real `ThreadPoolExecutor`: `note()` / `bind()` / `verify_dispatch()` / `anchor()` concurrently do "read len → build body → hash → append" on the same chain, and `ExecutionGate`'s RLock only protects the gate internals. The measured failure is not a crash but a two-sided blind spot: interleaving makes the stage ledger report `stage_skipped` and feed a `gate_stage_gap` bleed (a **false-positive brake** on a healthy concurrent session), while a real `hash_mismatch` gets lost in the concurrency noise with no way to attribute it. `tuan_cli/core/chain_atomicity.py` adds three things: (1) `chain_lock()` per ledger makes a single record write atomic (`verify()` takes a locked read-only snapshot), with a reusable `AtomicChain`; it atomizes **one record, not the whole dispatch**, so parallelism is preserved, and bleed callbacks run outside the lock to avoid lock-order inversion with `ExecutionGate._lock`. (2) Each record carries `writer_tag()` (stable thread-identifier digest, not part of any allow decision) and `classify()` attributes violations into `clean` / `post_hoc_tamper` / `semantic_under_concurrency` / `mixed` — any hash/seq problem is **always** tampering, never laundered by concurrency, while interleaved semantic violations are **still red** with a remedy pointing at "check write atomicity"; `recompute()` verifies the claim offline. (3) `counts()` / `delta()` / `batch_conservation()` assert count conservation for a parallel batch: N calls must yield exactly N binds, N dispatch_checks, 3N stage notes and N epoch anchors, with concrete `gaps` otherwise. **Two real defects surfaced during wiring**: first, **inv cross-grouping** — putting only `_inv += 1` inside the lock while later stages still read the global `_inv` gives one call `security` inv=16 and its `execution` inv=20 (pushed by another thread), corrupting groups and producing false `stage_skipped`; fixed by maintaining `_open` per `(tool, writer)` so all three stages of one invocation share an inv. Second, **epoch snapshot tearing** — `snapshot()` read head and count separately, so another thread's write in between triggered false `head_stale`; `register(..., lock=...)` now takes the lock matching the chain's writer, and all 6 main-chain entries pass it. A third, **verification** gap: earlier gate/test registry stubs lacked `get()` returning `read_only=True`, so `execute_batch` classified every call as a write tool and took the **serial** branch — previous "real chain" probes never exercised `ThreadPoolExecutor` at all; v90 stubs are fixed and assert `writers > 1` and `switches > 0` as proof of real concurrency. Wired read-only: `ExecutionGate.concurrency_audit()` combines attribution, conservation and offline recompute (with `conservation=None` when no `before` snapshot, rather than inventing a result), and `ToolExecutor._execute_parallel` takes a `counts()` snapshot before the batch and calls the audit at the end, leaving it in `last_concurrency_audit`; it never changes verdicts or control flow. Verified by a new `check_execution_gate` probe group (40 parallel calls: six chains green, zero false bleeds, conservation 40/40/120/40; four-way attribution A/B, claim tamper red, conservation negatives, unlocked interleave over 8 rounds plus a deterministic attribution assertion, locked control all green), 12 regression tests and 2 more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: in-process atomicity only, not distributed consensus or multi-process file safety; `writer_tag` is a thread digest, not an identity credential; conservation covers only declared ledgers and does not prove tool internals; six evidence layers complement rather than substitute each other; chains remain in-process; the final workflow still needs `workflow` scope.

**v91: Seal Manifest + Seal-backed First Epoch — the seal claimed to cover chain heads while the new ledgers' terminal state was never persisted, and the registry's first epoch had nothing to compare against.** v87's `session_seal.py` documented "four chain heads" but actually sealed only three (`posture` / `dossier` / `receipt`); v88–v90 added `clock`, `arguments`, `adjudication` and registered all of them in `LedgerRegistry`, so their terminal state had **no durable evidence at all** — silently zeroed on restart while the seal still looked complete. On the other side, `LedgerRegistry.anchor()` starts a fresh process with `prev_snap=None` and skips every comparison, so "all ledgers swapped for empty new instances after a restart" is exactly the case v89 cannot see: empty chains are accepted as a healthy starting point. v2 `ledger_manifest` fixes the first half: `SEAL_VERSION=2`, `manifest_from_gate()` collects head/count for **all registered ledgers** with per-chain structure and an inner digest, `seal_gate()` verifies seven chains before sealing (a broken chain is refused, not wrapped to look complete), and `verify_seal()` accepts both v1 and v2 — v2 tampering (count edits, removed digest/manifest, phantom ledger, negative count, unknown fields) is red, while **v1 seals still verify and restore** but are honestly flagged `legacy_no_manifest`. The manifest deliberately **excludes `instance`**: cross-process `id()` always differs, so storing it would make every normal restart look like `ledger_replaced`. `audit_manifest()` is a pure offline-recomputable reconciliation (`manifest_ledger_missing`, `manifest_ledger_extra`, `session_continuity_gap`, `session_count_regression`, `rebuilt_empty`), with `recompute_manifest_audit()` protecting the claim; `restore_gate()` reports "new ledgers rebuilt but empty" rather than pretending continuity. The second half: `anchor(from_manifest=..., enforce=...)` uses the seal manifest as the previous session's truth for the first epoch, adding two rules; cross-session comparison **ignores `instance` and `head_regression`** (no intra-session history exists), defaults to recording violations in the epoch chain without bleeding (normal restart is not an incident), and only `enforce=True` reaches the brake; `ExecutionGate.resume_from_seal()` combines both and honestly marks `skipped` when the first epoch has already passed. **A real defect surfaced during wiring (ordering)**: v87 `restore_gate` overwrites `posture._events` / `_posture` with sealed values, so anchoring first with `enforce=True` would emit a `ledger_reset` bleed that restore then silently erases — written in the chain, denied in posture. `resume_from_seal` therefore **restores before anchoring**, and the probe asserts with `enforce=True` that posture is `degraded` and the bleed survives. `LedgerRegistry.bleed_sink` is now wired to `ExecutionGate.observe_bleed` (previously only a manual injection in `anchor_ledgers`), with the manual path disabled when bound to avoid double bleeding. Verified by a new `check_execution_gate` probe group (real ToolExecutor → v2 seal → tamper negatives → v1 compatibility → manifest audit → fresh-session first-epoch anchor with enforce A/B), 4 new wiring checks, 3 `check_agent_novelty` judgments, 12 regression tests and 2 more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: the seal contains posture and verifiable summaries only, no instance; resume is explicit opt-in; `session_continuity_gap` is an honest registration, not a claim that evidence was restored (recovery still needs v86 per-item real evidence); cumulative `verify()` stays red for the first epoch's historical violations by design, not regression; the final workflow still needs `workflow` scope.

**v92: Seal Monotonic Guard + Restore Ledger — a cryptographically valid seal must not double as a free brake-wash coupon.** A real, reproduced bypass survived v91: v87 `restore_gate` overwrites `posture._events` / `_posture` wholesale with sealed values while `verify_seal` checks only the digest, so a perfectly legitimate but **older and looser** seal erases every bleed event of a currently `fail_closed` session, returns the brake to `normal` in one step, and can be replayed indefinitely. v86's receipt anti-replay guards recovery credentials, and v91's manifest guards new-ledger terminal state — neither guards **the seal's own monotonicity**. `tuan_cli/core/seal_sequence.py` adds three layers: `SealSequence`, a monotonic sequence chain of accepted seals (seq / digest / created_at / posture / manifest_chains / head) with sha256 offline verification and optional atomic `save`/`load` (broken chains are refused, corrupt files honestly return `ok=False`); `guard_restore()`, a pure verdict with three falsifiable rules — `seal_replay` (same digest already accepted), `seal_rollback` (created_at older than the latest accepted), `seal_downgrade_attempt` (current posture stricter than sealed posture, `fail_closed > degraded > normal`) — that refuses without touching the current posture or bleed window and optionally emits a `seal_monotonic_violation` bleed (4.0), while legitimate v87 continuation (normal → sealed fail_closed) and same-level restarts still pass (unknown posture ranks as strictest); and `RestoreLedger`, which records **every attempt including rejected ones** with before/after/decision/rules/digest, whose `verify()` checks chain plus decision consistency (rejected must have `before == after`), whose digest binds the real record sequence, and whose `verify_claim()` detects post-hoc claim edits. Wired into `ExecutionGate.restore_from_seal()`: the guard runs **before** deciding whether to call v87 `restore_gate`; a corrupt seal still takes the original `seal_corrupt` path, a guard refusal writes a deny decision + bleed + ledger entry while leaving `posture._events` / `_posture` byte-for-byte intact, and an allowed restore does `seal_seq.accept()` → restore → accepted ledger entry. `resume_from_seal()` is coupled too: if the seal was not accepted, `epoch_anchor=None`, no epoch is added, and `ok=False`, so a blocked restore cannot leave the v91 anchor half-applied (the second real defect caught during wiring). Verified by a new `check_execution_gate` probe group (real fail_closed chain + old normal seal → blocked, `registry.dispatch` genuinely never called, original bleed window intact; legitimate continuation allowed; replay / rollback / second downgrade all red; four-way pure verdict, sequence tamper, atomic disk + corrupt load, ledger decision invariants, claim tamper, blocked resume no anchor), 5 wiring checks, 3 `check_agent_novelty` judgments, 12 regression tests and 2 more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: in-process ledger by default, no auto-persist; the on-disk file gets chain-integrity verification only, **no MAC/signature**, and does not resist an actor with write access replacing the whole file; the verdict reads declared posture/seq/digest only, does not prove seal contents or replace v86 per-item real evidence; cross-process monotonicity needs explicit `save`/`load`; the final workflow still needs `workflow` scope.

**v93: Evidence Write Receipts + Meta-ledger Fail-closed — chain self-consistency is not proof that nothing was lost.** A reproduced blind spot across v86–v92: injecting a failure into `DecisionDossier.append` while writing an `effect` receipt leaves `dossier.verify()`, `ledgers.verify()`, `anchor_ledgers()`, `arguments` and `adjudication` **all `ok=True`** — every chain knows only what it *actually* wrote, and no layer holds the independent truth of "how many writes the caller expected". v90's `batch_conservation` is an aggregate count for parallel batches (cannot locate a specific lost write, does not cover the serial path or `observe_bleed`'s own posture receipt), and v89's registry compares two *actual* snapshots. `tuan_cli/core/evidence_write_receipt.py` adds three layers: an **append-only causal receipt chain** where `issue()` appends an `issue` record before each write (component / write_kind / expected_len / writer) and `confirm()` / `lose()` append a `settlement` pointing back — the chain only ever appends, never rewrites hashes in place (otherwise settling one receipt invalidates every following `prev_hash`, which the first implementation actually hit). `expected_len` is the real record count before writing +1, an independent truth outside the hash chain; `confirm` pins the post-write real count into the receipt, so offline recompute catches "should have been +1 but wasn't". **Every write has a receipt**: a lost write is an explicit `lost` settlement with seq and exception type, and `gaps()` reports component / kind / issue_seq / exc_kind / expected_len. `verify()` checks chain + state machine + expected/actual length reconciliation (`lost_write`, `missing_confirm`, `orphan_settlement`, `duplicate_settlement`, `expected_len_mismatch`, `meta_ledger_failure`), the digest binds the real record sequence, and `verify_claim()` detects post-hoc claim edits — while honestly **not pretending other chains are broken** when they are green. Second: **the meta-ledger must not fail silently**. If `issue`/`confirm`/`lose` themselves raise, `meta_failures` increments (an in-process int, independent of any chain) and returns `meta_failure=True`; the gate sets `_guard_healthy=False`, calls `posture.observe("evidence_sink_failure")` bypassing dossier writes, and returns a fail-closed `GateDecision` **in the same round**. `SinkBleedWindow` emits one `evidence_sink_failure` bleed (4.0) per component while still recording **every** lost write as its own receipt. Wired via `ExecutionGate._receipted_append()` around all dossier writes; `_record()` updates `_decisions[tool]` only after a real write succeeds (no pretending a verdict was recorded). `write_receipts` is registered in `LedgerRegistry` (7th chain), included in the v2 `ledger_manifest` and `seal_gate` chain checks, and a broken receipt chain **refuses the seal**; the 6-chain figures were realigned to 7. **A second real defect surfaced during wiring (concurrent consumption atomicity)**: `ArgumentBinder.verify_dispatch` did "find un-consumed bind → append dispatch_check" in two separately-locked steps; v90 atomized single-record writes but not the consume decision. With 40 same-name `probe` calls in parallel, several threads read the same bind snapshot and consumed the same `open_binds[0]`, producing false `duplicate_consumption` → `argument_drift` bleed → a healthy concurrent session pushed to `degraded` with only 1 dispatch (stable once receipt-layer timing changed). The find+settle is now one RLock-critical section: all 40 dispatches pass, six chains plus the receipt chain are green, posture stays `normal`. The v87 probe now seals from a clean `fail_closed` session instead of a chain polluted by mutation probes. Verified by a new `check_execution_gate` probe group, 5 wiring checks, 3 `check_agent_novelty` judgments, 11 regression tests and 2 more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: in-process ledger, no auto-persist; receipts contain summaries only (no body, keys or pixels); `expected_len` is structural conservation and does not prove record contents; meta-ledger failure relies on an in-process counter plus posture budget, not distributed consensus; complements rather than replaces v86/v90/v91/v92 evidence layers; the final workflow still needs `workflow` scope.

**v94: Silent-drop Detection + Hard Fail-closed on Evidence Sink Failure — an offline red flag is not a real-time brake, and `degraded` is not `fail_closed`.** Two reproduced bypasses survived v93. First, `DecisionDossier.append` **returns `None` silently** for unknown kinds / cross-session / backdated timestamps rather than raising; v93 receipted only the exception path, so injecting `return None` on an `effect` write left `lost=0`, `gaps=[]`, no bleed, posture `normal`, and dispatch proceeded — only a lone offline `expected_len_mismatch` in `verify()`. Second, the v93 exception path reached merely `degraded`, which still allows benign dev commands / diagnostics: after a real sink failure, `read_file` and `git_status` **still dispatched** and `_guard_healthy` stayed True. `evidence_write_receipt.py` now distinguishes a **per-write truth** from a global counter: `confirm`/`lose(..., floor=True)` records a `floor` flag, and `verify()` treats `expected_len` as a lower bound for floor mode (`actual_len >= expected_len`) while keeping strict equality for non-floor mode (v93 unit semantics intact). `_receipted_append` uses the **`DecisionRecord.seq` returned by `append`** instead of global `length()`. **A third real defect surfaced during wiring**: the first version promoted `length() == expected` to a same-round check, but under concurrency other threads push the global record count higher, so 40 parallel calls were misclassified as `silent_drop` → bleed → fail-closed with only **13 dispatches**; `rec.seq` + floor now yields 4 stable rounds of 40/40. A `None` return becomes `lose(seq, "silent_drop", actual_len=..., floor=True)` plus a bleed; `gaps()` reports expected vs actual, `verify()` adds `silent_drop` and `sink_failure_active`, and `note_sink_failure()` is an in-process counter independent of any chain, bound into the digest and checked by `verify_claim()`. `ExecutionGate._evidence_sink_failed` is checked both at `_before` entry and right after the decision write, returning `"证据写入失败, fail-closed 拒绝"` and **bypassing degraded's benign allowance**; `_record()` now returns bool and only updates `_decisions[tool]` after a real write. A silent drop on the `decision` record denies in the same round (`dispatch=0`). Verified by a new `check_execution_gate` probe group (silent drop → explicit lost / gaps / bleed / benign truly blocked; raised path no longer soft-degraded; decision drop same-round denied; 4×40 concurrent floor stability; floor vs strict modes; claim tamper; meta-ledger fail-closed not regressed), 5 wiring checks, 3 `check_agent_novelty` judgments, 9 regression tests and 2 more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: `_evidence_sink_failed` is in-process and clears on restart (cross-process continuity still needs the v91/v92 seal and monotonic guard); `floor` is structural conservation and does not prove record contents; `sink_failures` is in-process, not persisted or signed; fail-closed deliberately means **no tool is allowed, benign included**, once evidence cannot be written, and recovery still needs v86 per-item real evidence; the final workflow still needs `workflow` scope.

**v95: `chain_ok` vs `ok` Split + v3 Seal Persisting the Brake State — a chain that honestly records a lost write is not a broken chain.** A reproduced design contradiction: v94 made `_evidence_sink_failed` / `sink_failures` **in-process** flags with zero fields in the v2 seal, while `write_receipts.verify()["ok"]` goes red whenever explicit `lost` receipts exist — so `seal_gate` **refused to seal a failed session** (`chain not verifiable: write_receipts`). The failure state could neither be sealed nor survive a restart: v87's "silently cleared by restart" replaying under a new flag. v94's doc line "cross-process continuity needs explicit continuation via v91/v92 seal and monotonic guard" had no backing field or API — v91's manifest stores only head/count, v92's `SealSequence` only digest/created_at/posture. Now `verify()` splits `problems` into `structural_problems` (seq/hash/state-machine/expected-length/meta-ledger) and `event_problems` (`lost_write`, `silent_drop`, `sink_failure_active`): `chain_ok` means structurally self-consistent and **sealable** (still True with explicit lost receipts), `ok` means fully clean. `seal_gate` uses `chain_ok` for `write_receipts` and `ok` for every other chain; structurally broken chains are still refused, no relaxation. **v3 seal** (`SEAL_VERSION=3`, versions 1/2/3) adds five digest-bound fields: `evidence_sink_failed`, `sink_failures`, `write_receipt_lost`, `write_receipt_head`, `write_receipt_chain_ok`. `verify_seal` checks types, non-negativity, `chain_ok=True`, failure/count consistency, plus a **cross-truth**: `write_receipt_head` must equal `ledger_manifest.chains["write_receipts"]["head"]` — so even re-signing the seal digest while changing only the head, leaving the v91 manifest (with its own digest) untouched, is caught offline. v1/v2 remain verifiable/restorable and are honestly labeled `legacy_no_sink_state`; v1 also `legacy_no_manifest`. `restore_gate` on a v3 failed seal sets `_evidence_sink_failed=True`, registers `note_sink_failure()` per `sink_failures`, writes a `recovery` note and returns `sink_state_restored=True`; the subsequent `_before` still applies v94's hard brake, so `read_file` is genuinely blocked. `resume_from_seal` anchoring widens to versions (2,3), the v92 monotonic guard still rejects v3 replays, and healthy v3 seals restore without false positives. Verified by a new `check_execution_gate` probe group (failed session sealable with honest fields; structural bad chain still refused; sink field tamper and re-signed-head cross-truth red; fresh-process restore blocks benign; healthy/legacy no false positives; replay guard + resume anchoring), 5 wiring checks, 3 `check_agent_novelty` judgments, 10 regression tests and 2 more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: the seal digest is still **unkeyed sha256** — an attacker able to recompute both the seal digest and the manifest digest (full re-sign) is out of scope, same honest line as v87; `sink_failures` reproduces a count, not the original failure scene, and a fresh process still needs v86 per-item real evidence to recover; `chain_ok` is structural conservation only; v3 does not auto-persist; the final workflow still needs `workflow` scope.

**v96: Restore Fidelity — two self-consistent layers can still lie together; reproducing a counter is not reproducing the evidence.** A reproduced gap survived v95: `restore_gate` restores `_evidence_sink_failed` and `sink_failures`, and the brake does stay fail-closed, but it **never restores the lost-write receipts** — the seal says `write_receipt_lost=1` while the new ledger reports `lost=0`, `issued=0`, `gaps()=[]`. `verify_seal` checks only the seal's internal consistency, `verify()` only chain-internal consistency, the v91 manifest epoch anchor only head/count, and the v92 monotonic guard only blocks whitewashing: **no layer cross-checks "declared vs actually materialized"**. v95 reproduced the *counter*, not the *evidence*. `evidence_write_receipt.py` extends `_KINDS` with `restored_loss`: a v3 failed-session restore appends one append-only receipt pinning `seal_digest` / `old_head` / `lost` / `sink_failures`, once per seal digest; `verify()` adds `restored_losses` / `restored_seals` plus three structural rules (`duplicate_restored_seal`, `bad_restored_seal`, `restored_state_inconsistent`) and `verify_claim()` checks the new counter. Honest boundary: this is a **historical summary**, not a claim that the new session lost writes — `lost` still counts only `settlement(state=lost)`, legal materialization adds no problems, and `chain_ok` stays True. `core/restore_fidelity.py` adds `assess(seal, snapshot_gate(gate), brake_probe=...)`: a pure, offline-recomputable function with **RF01–RF11** ID-tagged falsifiable invariants (seal verified / sink flag restored / counter floor / losses materialized / old-head bound / manifest cross-truth / `chain_ok` / meta-ledger clean / monotonic guard accepted / brake really blocks benign / restore ledger consistent), returning `pass/fail/skipped`, `failed_ids` and a digest bound to the real result sequence; `verify_claim()` detects post-hoc claim edits. `skipped` honestly means "not enough information" (v1/v2 have no sink state; no `brake_probe` supplied), never a pass. `brake_probe` comes from really running `before_tool` on a benign tool — not a constant. `resume_from_seal(enforce=True)` feeds a `restore_fidelity_gap` bleed (3.0) on mismatch without changing verdict semantics; a clean restore feeds nothing. **A second real defect surfaced during wiring**: `restore_gate` wrote two `recovery` records via direct `gate.dossier.append`, bypassing v93's receipt wrapper; they now go through `_receipted_append`. Negative matrix (all really run): skip materialize (simulate v95) → RF04/RF05 red; flag not restored / counter cleared → RF02/RF03 red; `brake_probe=False` → RF10 red (omitted → honest `skipped`); tamper in-chain `old_head` → RF07 or RF05 red; duplicate materialize rejected; claim tamper red; v2 seal → 10 honest `skipped`. Verified by a new `check_execution_gate` probe group, 7 wiring checks, 3 `check_agent_novelty` judgments, 11 regression tests and 2 more `day1_verify` checks; CI workflow and authoritative patch unchanged. Boundary: `restored_loss` is a summary only (the old chain still needs independent verification from the seal head and v91 manifest); `assess` is a pure snapshot check, not persisted or signed, and does not stop someone who can write memory directly; `enforce` is off by default; complements rather than replaces v81/v86/v91/v92/v93/v95 evidence layers; the final workflow still needs `workflow` scope.

**v97: Restore Fidelity as a Sustained Guard — a one-time proof only holds at the instant it is made.** Two reproduced gaps survived v96. First, `assess()` ran only inside `restore_from_seal`; afterwards, clearing `_evidence_sink_failed` and emptying the receipt chain made `read_file`, `git_status` and `doctor` **all return `gate allow`** (`degraded` only blocks non-benign tools), while the empty chain's `verify()['ok']=True` and the red `registry` had no one feeding a bleed — v94's hard fail-closed was bypassed by a single state wash, with the v96 conclusion frozen at restore time. Second, `restored_losses` and `sink_failures` were never cross-checked: injecting 999 historical summaries yielded `sink_failures=1`, `restored_losses=1000`, `fidelity ok=True`, `chain_ok=True`. `ExecutionGate._fidelity_seal` now activates after a permitted restore, and `_before` **recomputes `assess(seal, snapshot_gate(self))` every round**: on mismatch it feeds a `restore_fidelity_gap` bleed and denies in the discovery round with `"恢复落地保真失效, fail-closed 拒绝"`, bypassing degraded's benign allowance; a clean result leaves verdict semantics untouched; `_fidelity_last` is available for offline recompute. The sustained guard passes no `brake_probe` (RF10 honestly `skipped`) — RF10 is still established by really running `before_tool` once at restore, avoiding recursion inside `_before`. A healthy v3 seal gives `10 pass / 3 skipped / 0 fail` and benign tools pass normally. `snapshot_gate` now collects `accepted_digests` (`SealSequence`) and `accepted_restore_digests` (`RestoreLedger` accepted) as dual sources for two new invariants, **RF01–RF11 → RF01–RF13**: **RF12** requires every `restored_loss.seal_digest` to belong to both accepted sets (orphan summaries red); **RF13** requires `restored_seals <= accepted seals` and cumulative `restored_losses <= sink_failures + sealed_lost` (the 999 case: `seals=1000/1 losses=1000/2` red). Both join `results` and the digest binding; `verify_claim()` still detects edited conclusions. Negative matrix (all really run): washed state → three benign tools blocked + RF02/03/04/05 red; healthy seal + 999 orphan summaries → RF12/RF13 red with `failed=False`, so v94 cannot be the cause; the same violation blocked on 3 consecutive rounds; healthy session not false-positived; claim tamper red. Verified by a new `check_execution_gate` probe group, 6 wiring checks, 3 `check_agent_novelty` judgments, 7 regression tests and 2 more `day1_verify` checks; v96's 11-invariant counts realigned to 13; CI workflow and authoritative patch unchanged. Boundary: `_fidelity_seal` is an in-process attribute — someone who can clear it together with posture, all ledgers and the `SealSequence` is outside this layer (same scope as v87/v95); `assess` remains a pure snapshot check, not persisted or signed; `skipped` is not `pass`; RF12 trusts the two acceptance chains' own `verify()`; `enforce` is off by default; complements rather than replaces v81/v86/v91/v92/v93/v95/v96; the final workflow still needs `workflow` scope.

**v98: A Compliant Exit for Fail-Closed — the safety system must be able to release as legitimately as it blocks.** Three individually-correct layers combined into a **deadlock** (reproduced): v94 sets `_evidence_sink_failed` with **no clear path anywhere in the repo**, v95's v3 seal carries it across processes, and v86's `EVIDENCE_RULES` has no `evidence_sink_failure` entry so `attest_recovery` never grants — a restarted process with a healthy sink and a full set of real v86 evidence is still permanently fail-closed, with the only "way out" being a manual flag clear, exactly the unattested wash that v97's guard exists to prevent. `core/sink_clearance.py` turns release into **SC01–SC06** ID-tagged falsifiable invariants: named reviewer, failure flag currently set, a **real write-channel round-trip probe** (3 actual `_receipted_append` calls, confirming no new `lost`/`silent_drop`, `chain_ok` intact, probe honestly tagged `probe=True` rather than posing as business evidence), failure history honestly materialized, a clean `assess()`, and a window-bound non-replayed credential. `evaluate()` only assesses and really runs the probe (no issue, no flag change); `issue()` alone appends an append-only sha256 `clearance` receipt with nonce uniqueness, `verify()` for offline recompute and `verify_claim()` against edited conclusions. **A second real defect surfaced during wiring**: the first `window_nonce()` included `write_receipts.head`, but `clear_sink_failure` must write a `recovery` receipt (itself a receipted write), so the head changed immediately and the just-issued credential was judged window-mismatched next round — the exit was locked by its own receipt; the nonce now uses only four failure-intrinsic quantities (`sink_failures`/`lost`/`restored_losses`/seal digest). `ExecutionGate.clear_sink_failure()` is the **sole** release entry: success clears the flag, resets the bleed dedup window and writes a `recovery` receipt carrying the credential digest/nonce, while **`_fidelity_seal` stays active**. Closing the v86 loop: `EVIDENCE_RULES` gains `evidence_sink_failure -> ("sink_clearance_ok", True)` and `AUTOMATED_FIELDS` gains `sink_clearance_ok`, auto-collected from `SinkClearance.current()` (caller-supplied `True` is `override_rejected`), so `attest_recovery()` finally grants and `recover()` returns to `normal`. `snapshot_gate` adds a `clearance` summary with `expected_nonce` independently recomputed by `window_nonce()`; RF02 now passes when the sealed failure flag has been released by a **valid credential** (recording `cleared_by=<digest>`), otherwise v98's exit would be re-locked by v97's guard; new **RF14** checks chain integrity, digest/nonce format, nonce-vs-window binding and `entries>=1` so a verbal exemption cannot neuter the guard. Invariants grow to **RF01–RF14**. Negative matrix (all really run): no clearance → deadlock reproduced; empty reviewer / still-broken probe → SC01/SC03 red, refused; repeated issue → SC06 red with replay counter and no chain growth; spoofed `sink_clearance_ok=True` → auto-probe rejects; tampered clearance chain → RF14/RF02 red and benign tools blocked; no inheritance of "released" across processes; claim tamper red; `window_nonce` stable after the receipt. Verified by a new `check_execution_gate` probe group, 8 wiring checks, 3 `check_agent_novelty` judgments, 11 regression tests and 2 more `day1_verify` checks; v97's 13-invariant counts realigned to 14; CI workflow and authoritative patch unchanged. Boundary: this does **not** claim lost historical evidence was restored, only that the current write channel recovered and the failure history was honestly materialized; `lost`/`restored_losses` are permanent. The credential is an in-process ledger, deliberately **not** in the v91 manifest or v3 seal: a new process must re-issue, never inherit "released" (the desired security semantics). Someone who can rewrite all in-memory ledgers and flags is outside this layer (same scope as v87/v95/v97); complements rather than replaces v86–v97; the final workflow still needs `workflow` scope.
