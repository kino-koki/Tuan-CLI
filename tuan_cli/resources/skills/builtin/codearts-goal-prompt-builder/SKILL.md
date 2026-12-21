---
name: goal-prompt-builder
description: Build high-quality /goal commands for coding agents that support goal mode, maximizing audit-friendliness and minimizing false-completion. Use this skill whenever the user wants to write, draft, generate, improve, or refine a /goal prompt — even if they don't say "skill" — including phrases like "help me write a goal", "design a goal for X", "review my goal command", "make a goal for this repo", or any request involving long-running agent tasks. Also trigger when the user mentions Ralph loop, persistent agent objectives, or asks a coding agent to "keep working until done". Produces a complete, copy-pasteable /goal command using the 5-section golden template (Objective/Scope/Constraints/Done when/Stop if), supports three interaction modes (step-by-step, full-description, hybrid), auto-detects project type (Node/Python/Swift/Go/Rust/static) by inspecting filesystem or repo URL, reads AGENTS.md/CLAUDE.md if present, and predicts audit-friendliness before output.
x-origin: CodeArts Agent (华为)
x-source-path: goal-prompt-builder
---

# /goal Prompt Builder

This skill turns a fuzzy task description ("I want the coding agent to help me refactor authentication") into a complete, audit-friendly `/goal` command that's ready to paste into any coding agent that supports goal mode.

## Why this skill exists

A Coding Agent that supports Goal mode treats `/goal` as a persistent objective and injects a runtime audit prompt (`continuation.md`). The audit prompt forces the model to build a "prompt-to-artifact checklist" — but **only if the user's goal text can be mapped onto a checklist**. A vague goal produces a vague checklist, which leads to false completion. This skill exists to ensure every `/goal` you generate has the structure that lets the audit mechanism actually work.

## The golden template (5 sections, in this order)

Every `/goal` Claude generates with this skill follows this structure exactly:

```
/goal <objective>.

[Optional: First action: read X, Y, Z and report counts. Wait for ack.]

Scope: <files / subsystem / feature area>.

Constraints:
  - <what not to change>
  - <compatibility / permission boundaries>
  - <project-specific rules from AGENTS.md / CLAUDE.md>

Done when:
  1. <verifiable artifact 1 — cite file or command>
  2. <verifiable artifact 2>
  ...

Stop if:
  - <mechanically detectable condition 1>
  - <mechanically detectable condition 2>
  ...
```

**Why this order**: matches `continuation.md`'s expected reading flow — objective first, then scope to bound the search, then constraints to prune options, then acceptance to define success, then stop-if as runtime guards.

## Workflow

When this skill triggers, walk the user through these 7 steps. Step 2 (interaction mode) and Step 3 (project detection) happen automatically — Step 2 needs one user choice, Step 3 needs zero if filesystem is accessible. Don't skip steps unless the user explicitly says "I'll fill it in myself, just give me the template".

### Step 1: Determine Whether Refinement Is Necessary

Before performing any refinement, first evaluate whether the user's original prompt is already sufficiently specified.

A prompt is sufficiently specified when the agent can begin reliable execution without inventing material requirements, user intent, or success criteria.

Consider the prompt sufficiently specified when:

- The requested objective or outcome is clear.
- The target of the work is clear enough to begin execution.
- Important constraints, requirements, or prohibited actions are provided where necessary.
- Completion or expected behavior is sufficiently clear to determine whether the task has been accomplished.
- There is no blocking ambiguity that requires additional user intent before work can begin.

The prompt does NOT need to explicitly contain sections named "Objective", "Scope", "Constraints", or "Done when". Judge the semantic completeness of the task, not its formatting or length.

#### If sufficiently specified

STOP the refinement workflow immediately.

Return that refinement is not needed and instruct the caller to use the original user prompt exactly as provided.

Do NOT:
- rewrite the prompt;
- summarize it;
- restructure it;
- normalize it;
- convert it into the five-section goal format;
- apply scenario templates;
- apply project-type defaults;
- add constraints or acceptance criteria;
- add implementation approaches, tools, libraries, dependencies, or assumptions.

The original prompt must remain the goal unchanged.

#### If not sufficiently specified

Continue with the existing goal refinement workflow below without modification.

### Step 2: Pick interaction mode

This skill supports three interaction modes. Ask **once** at the start:

> Which mode do you want for generating the /goal?
> - **A. Step-by-step (interrogation)** — I ask you section by section (safest, good for first-time /goal writers)
> - **B. Full-description** — You describe the requirement in one paragraph, I parse it into 5 sections and only ask you to confirm the uncertain parts (fastest, good for experienced users)
> - **C. Hybrid (default)** — Pick a scenario template first, then ask 3-5 key questions (recommended)

Once chosen, follow the matching flow:

- **A. Step-by-step** → Step 1 → Step 2 → Step 3a → 3b → 3c → 3d → 3e → Step 4 → Step 5 (each input gathered separately)
- **B. Full-description** → Step 1 → ask "describe in one paragraph what you want to do / scope / acceptance / what you don't want to happen" → parse into 5 sections → Step 4 → ask user to confirm only the gaps → Step 5
- **C. Hybrid** → Step 1 → Step 2 → Step 3 (batched: ask all missing fields at once) → Step 4 → Step 5

Mode B is most powerful when the user has thought about the task. Mode A is safest when they haven't. Mode C is the default sweet spot.

If the user doesn't answer this question explicitly, default to mode C and proceed.

### Step 3: Detect (don't ask) the project type

**Auto-detection comes first. Only fall back to asking if detection fails.**

Run this detection sequence:

1. **Check the conversation context.** Has the user already provided a repo URL, file path, or code snippet? Read those for hints first.

2. **Probe the filesystem** (if you have file tools and the user is in a project directory):
   - `package.json` exists → **Node / TypeScript**
   - `pyproject.toml` or `requirements.txt` or `setup.py` → **Python**
   - `*.xcodeproj/` or `Package.swift` → **Swift / iOS**
   - `Cargo.toml` → **Rust**
   - `go.mod` → **Go**
   - `astro.config.*` / `next.config.*` / `_config.yml` / `mkdocs.yml` → **Static / docs project**

3. **Fetch the repo if the user gave a URL** (only if web tools available):
   - GitHub URL → fetch the README + try to identify config files
   - Read `CLAUDE.md` and `AGENTS.md` if they exist (these are gold for Constraints)

4. **Fall back to asking** only if all auto-detection failed:
   > I couldn't auto-detect the project type — is this Node / Python / Swift / Go / Rust / static / other?

When detection succeeds, **announce what you found** in one sentence so the user can correct you:

> Detected this is a Swift / iOS project (found lingolearn.xcodeproj + CLAUDE.md).
> I'll adapt to Swift project default constraints. If that's wrong, tell me.

Then load the matching reference from `references/project-types.md`. **Also load any `CLAUDE.md` / `AGENTS.md` found** — these contain project-specific rules that override defaults.

### Step 4: Pick a scenario template

Ask: **Which type does this goal belong to?**

| Option | Description |
|---|---|
| **A. Refactor** | Modify a single file / subsystem |
| **B. New feature** | A feature that already has an SDD spec |
| **C. Batch test-adding / bug-fixing** | Repetitive tasks with enumerable sources |
| **D. Code archaeology / research** | Read-only, no hands-on changes |
| **E. UI / behavior audit** | Review implementation against docs |
| **F. Gatekeeper review** | Assess mergeability without modifying |
| **G. Custom** | Let me describe it |

Each option maps to a different default skeleton — see `references/scenarios.md` for the full templates.

### Step 5: Gather the 5 inputs (in this order)

Ask only what's still missing. Don't ask all 5 at once — ask incrementally so the user can think.

**3a. Objective (one sentence)**
- One sentence describing what changes by the end.
- If the user gives a verb-less noun phrase ("Cohere rerank support"), turn it into a verb phrase ("Add Cohere rerank support to retrieval pipeline").
- Reject vague verbs like "improve", "optimize", "clean up" — ask for the concrete change.

**3b. Scope (what to change, what not to change)**
- Which files / directories / subsystems are in play
- For brownfield projects: probe whether v1.x beta files or sensitive modules exist that should be off-limits

**3c. Constraints (hard constraints)**
- Pull from AGENTS.md / CLAUDE.md if available
- Add project-type defaults from the loaded reference (e.g., for Swift: "do not modify project.pbxproj")
- Ask if there's a "MUST NOT modify" list

**3d. Done when (acceptance checklist)**
- This is the most important section. Push back hard if items are vague.
- Each item must cite a file, command, test name, or measurable artifact.
- Replace "tests pass" → "`<exact command>` exits 0; paste summary"
- Replace "done" → enumerate the deliverables
- Aim for 5-8 items; fewer than 3 is a red flag

**3e. Stop if (stop conditions)**
- Each must be mechanically detectable
- Include project-type defaults (e.g., for Node: "needs npm install for new dep")
- Include a regression guard: "existing tests start failing — do not fix by editing tests"

### Step 6: Predict audit-friendliness

Before showing the final command, internally score it (don't show the math, just the verdict):

- **Acceptance count**: 0 = bad, 1-2 = warn, 3-5 = good, 6-8 = excellent
- **Vague verbs detected**: "improve", "optimize", "all", "entire", "everything" → flag
- **Stop-if specificity**: "if unclear" = bad, "if file X appears in git diff" = good
- **Mechanical verifiability**: every Done-when item has a cite-able artifact = good

If score is below ~70%, **don't ship the command yet**. Instead, surface the weak spots and ask the user to refine. Be specific:

> ⚠ I found two spots that could be strengthened:
> 1. Done when item 2 "test coverage" → change to "test name + exit code" for more precision
> 2. Stop if is missing a "existing test regression" backstop

### Step 7: Render and cite design choices

When all checks pass, render the final `/goal` in a code block (so it's copy-pasteable) and follow with a **brief** explanation of the key design choices — not a tutorial, just enough so the user knows why each choice was made.

Format:

```
/goal <full command here>
```

**A few key design choices**:
- Why Done when item N is written this way
- Why Stop if includes a particular bullet

Keep this explanation under 8 short lines. The user is here for the command, not a lecture.

## Project type loading

When the project type is known, read the corresponding reference:

- Node / TypeScript → `references/project-types.md` (Node section)
- Python → `references/project-types.md` (Python section)
- Swift → `references/project-types.md` (Swift section)
- Go → `references/project-types.md` (Go section)
- Rust → `references/project-types.md` (Rust section)
- Static / docs → `references/project-types.md` (Static section)

Each section provides:
- Default test command with full flags
- Default build / type-check command
- Project-type-specific Stop-if bullets to include
- Common false-completion traps to guard against

## Scenario templates

For the chosen scenario, read the corresponding skeleton:

- A. Refactor → `references/scenarios.md` § Refactor
- B. New feature → `references/scenarios.md` § Feature
- C. Batch test-adding / bug-fixing → `references/scenarios.md` § Batch
- D. Code archaeology → `references/scenarios.md` § Archaeology
- E. UI / behavior audit → `references/scenarios.md` § UI Audit
- F. Gatekeeper review → `references/scenarios.md` § Gatekeeper
- G. Custom → use bare 5-section template, no skeleton

Each scenario has its own emphasis — e.g., archaeology goals emphasize Constraints (off-limits areas), feature goals emphasize "First action: read SPEC + report counts".

## Worked examples

When the user's case is ambiguous about how to fill a section, consult `references/examples.md`. It contains 5 end-to-end transformations (vague request → final command) covering the most common patterns:

- Refactor (Node/TS) — cleanest baseline
- Feature with SDD spec (Swift) — most heavily constrained
- Vague request → push back instead of rendering — when *not* to render
- Archaeology (static / docs project) — read-only goals
- "Just give me the template" — when to skip the interview

Especially read example 3 for guidance on when to refuse rendering. Don't ship a goal you can't defend — surface the weak spots and ask for refinement first.

## Hard rules (always follow)

These are non-negotiable. They come from `continuation.md`'s actual behavior.

1. **Never write Stop-if as "if unclear, stop"** — that's not mechanically detectable. Ask the user to enumerate concrete conditions.
2. **Never let "all / everything / entire" through** — flag and ask for a number or enumerable source.
3. **Always include a "no test-rewriting" stop-if** for any goal that touches tested code: "Existing tests start failing — this is a regression, do not 'fix' by editing tests."
4. **For SDD-driven goals (scenario B), the first action is always "read X files and report counts"** — bypasses `@filename` reference uncertainty and exposes loading failures early.
5. **For brownfield projects, always ask about MUST NOT modify list** — the absence of one is the #1 cause of scope creep.

## Common failure modes to coach the user through

- **"Tests pass" as acceptance**: too vague. Force into "exact command + exit code + paste summary".
- **No Stop if**: the goal is a one-way door. Add at least 3 mechanically detectable conditions.
- **Scope = "the whole repo"**: too wide. Push for a specific directory or subsystem.
- **"I'll add acceptance later"**: this is the failure pattern. Refuse to render until at least 3 items exist.

## What this skill does NOT do

- Does not run the `/goal` for the user — it only generates the text
- Does not validate the project state (no `git status` checks, no test runs)
- Does not generate prompts for `/plan`, `/compact`, or other agent commands

## Output format reminder

Final output is **always**:
1. A markdown code block containing the `/goal` command (so the user can copy)
2. A short bullet list of the key design choices (no more than 8 short lines)
3. **Optional**: a one-line "audit-friendliness verdict" (e.g., "Audit-friendliness: excellent · 7 acceptance items · 0 risk flags")

That's it. No long lecture. The user is here for a command.
