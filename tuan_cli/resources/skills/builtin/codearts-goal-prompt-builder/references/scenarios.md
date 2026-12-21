# Scenario Skeletons

Loaded by `goal-prompt-builder` after the user picks a scenario in Step 2. Each section provides a fillable skeleton plus the design rationale (so Claude knows *why* the skeleton looks the way it does, and can adapt intelligently when the user's actual case doesn't fit perfectly).

Use only the scenario the user picked. Don't blend.

---

## § Refactor (single-subsystem change)

### When this fits
- Changes confined to 1-3 files or a single subsystem
- The change has a crisp "after" state (specific behavior change, specific test passing)
- Risk is contained — public API surface is preserved

### Skeleton
```
/goal <refactor action>, <concrete after state>.

Scope: <specific directory or file list>.

Constraints:
  - Do not modify <adjacent but unrelated subsystem>.
  - The public API (<specific export file>) signature stays unchanged.
  - <project-type default constraints — from references/project-types.md>
  - Do not introduce new dependencies.

Done when:
  1. <file X> implements <concrete behavior>.
  2. <test file Y> contains N new cases, all passing: (a) (b) (c).
  3. <exact test command> exits 0; paste the test summary.
  4. <build / type-check command> exits 0.
  5. CHANGELOG.md (if it exists) adds an entry under the "Unreleased" section.
  6. The final summary lists every modified file + changed line count.

Stop if:
  - The implementation requires modifying <explicit off-limits area>.
  - Existing tests start failing (regression — do not 'fix' by editing tests).
  - Adding a new dependency / upgrading the language version is required.
  - <project-type default stop-if>

Use a token budget of <60-100K> tokens for this goal.
```

### Rationale
- **Scope must precede Constraints**: scope draws "what to touch", constraints draw "what not to touch" — the former is an invitation, the latter a boundary
- **About 5 Done-when items is the sweet spot**: fewer than 3 and the audit can't catch much; more than 8 and the model tends to miss some
- **Test command must be complete**: "tests pass" is a proxy signal; "`npx tsc --noEmit && npm test -- src/auth` exits 0 + paste summary" is evidence
- **Stop if item 1 is always "modify off-limits area"**: this is the most common out-of-scope path

### Token budget guidance
- Single file ≈ 30-60K
- Two files + tests ≈ 60-100K
- 3+ files ≈ 100-150K

---

## § Feature (new feature — already has an SDD spec)

### When this fits
- The user already has OpenSpec / SpecKit / a self-written spec document
- The spec uses a structured form like SHALL / Acceptance / Scenarios
- The task is "implement per spec", not "figure out what to build"

### Skeleton
```
/goal Implement strictly according to all specs in <spec path>.

First action: read the following files verbatim, then report the counts:
  - <spec path>/proposal.md
  - <spec path>/design.md
  - <spec path>/tasks.md
  - <spec path>/specs/<capability>/spec.md
  - AGENTS.md (if it exists)
Report: number of tasks in tasks.md, number of SHALLs in spec.md, number of key constraints identified in AGENTS.md.
Wait for my confirmation before starting implementation.

Scope: Strictly follow the "MUST NOT modify" list in design.md; other files may be changed.

Constraints:
  - All Iron Rules in AGENTS.md are non-negotiable constraints.
  - <project-type default constraints>
  - Do not introduce new dependencies that aren't declared in the dependency list.
  - Modifying @Model / the data layer requires explicit permission in design.md; otherwise forbidden.

Done when:
  1. Every item in tasks.md is checked, each annotated with the corresponding file path + key change points.
  2. Every SHALL in spec.md is covered by at least one passing test, annotated with the test file + test name.
  3. Every GIVEN/WHEN/THEN scenario in spec.md has a corresponding integration test.
  4. <build command> exits 0; paste the build summary.
  5. <test command> exits 0; paste the test summary (number of new tests should be >= the number of SHALLs in spec.md).
  6. For every file in design.md's "MUST NOT modify" list, `git diff` output is empty.
  7. README.md (if required) appends a description of the new capability.

Stop if:
  - A task in tasks.md requires modifying a file listed in design.md's "MUST NOT modify" list.
  - Two SHALLs in spec.md conflict with each other (escalate, don't decide priority on your own).
  - The implementation requires adding a new dependency.
  - Existing tests start failing.
  - <project-type default stop-if>

Use a token budget of <100-150K> tokens for this goal.
```

### Rationale
- **First action is "read + report counts"**: this is the killer design of SDD mode. It bypasses the uncertainty of whether the `@filename` reference syntax is parsed by the coding agent, and forces the model to **explicitly report** how much it read before taking action. If the reported counts don't match, immediately `/goal pause` to investigate — much safer than letting it run for a long time only to find it never read the spec
- **Done when items 1-3 are "1:1 mappings"**: SHALL → test / Scenario → integration test / task → file — this 1:1 mapping is the core value of SDD + /goal working together
- **Stop if item 2 "SHALL conflict → escalate"**: this kind of conflict should be resolved back at the spec stage, not left to the model to decide
- **Higher budget (100-150K)**: SDD implementation usually involves multiple files + multiple tests; give enough budget

### Variant: "new feature" without an SDD spec
If the user only has a natural-language requirement and no spec document, suggest:
- First file an OpenSpec proposal (`/opsx:propose`) to generate a spec
- Then use this skeleton

Or downgrade to the § Refactor skeleton + expand the scope.

---

## § Batch (repetitive tasks — bug fixes, test backfill, batch renames)

### When this fits
- The task is "do N similar things"
- N is known or enumerable
- The "done" criteria for each item is the same

### Skeleton
```
/goal <batch action> N <objects>, <from where / how enumerated>.

Scope: <the modification range for each item>. One commit per item.

Constraints:
  - The N objects must come from <enumerable source> (e.g., GitHub issue tracker labels=bug+priority=high).
  - Each item's changes must not cross boundaries (one commit only touches related files).
  - Do not merge or close other objects outside the scope.
  - <project-type default constraints>
  - Commit message format: <specific format>.

Done when:
  1. Each of the N objects is associated with an independent commit.
  2. Each item has a corresponding <test / verification> under <test directory>, all passing.
  3. <test command> exits 0; number of new tests >= N.
  4. CHANGELOG.md lists N entries, each with a reference.
  5. The final summary is a table listing: object number / one-sentence description / modified files / test / commit hash.

Stop if:
  - An object's status changes during the process (closed / modified by someone else).
  - An item requires a breaking change (API signature / schema change).
  - Existing related tests start failing.
  - An object is actually unreproducible / nonexistent.
  - After completing N items, review finds < M items actually correct (M decided by the user, usually = N).

Use a token budget of <100-150K> tokens for this goal.
```

### Rationale
- **N must be a number**: "fix some bugs" is a wish; "fix 5 bugs" is a loop. The model uses this N as the length of the audit checklist during the continuation period
- **Enumerable source**: forces N's boundary to come from an external fact (issue tracker / file list / coverage report) rather than the model's subjective judgment
- **Commit isolation**: "one commit per item" makes rollback boundaries clear and provides natural checkpoints during audit
- **Stop if item 5 "after review, < M items correct"**: this is a backstop unique to batch tasks — prevents the situation of "completed 5 items but 3 are wrong" being declared done

---

## § Archaeology (code archaeology — read-only research)

### When this fits
- Taking over an unfamiliar project and want to understand the architecture
- Want to identify the "code does it but docs don't mention it" parts
- Want to generate onboarding documentation

### Skeleton
```
/goal Figure out all the workings of <project name> and output <N> documents; do not modify any source code.

Scope: Read-only access to <source directory>; the only writable files are the N new .md documents created by this goal.

Constraints:
  - Strictly forbidden to modify any existing files under <source directory>.
  - Do not modify <asset files, e.g., words.json / config files> (these are product assets).
  - Do not run any commands that modify the environment (npm install / cargo build, etc.).
  - Code references must use real file paths + line numbers; do not fabricate.
  - Highlight the "code does it but README / docs don't mention it" parts.

Done when:
  1. Create docs/ARCHITECTURE.md, containing: entry points, primary modules, external dependencies, data flow diagram (mermaid).
  2. Create docs/CALL_GRAPHS.md, containing the call chains of the top N user paths, each citing file:line.
  3. Create docs/UNDOCUMENTED.md, listing >= 5 "implemented in code but not mentioned in README" behaviors.
  4. The final summary confirms: during this goal, git diff shows only N new files under docs/, no source changes.

Stop if:
  - A file requires an external tool to parse (encrypted / binary / proprietary format).
  - git status shows any source file modified (out of scope; stop immediately).
  - Two existing docs are found to conflict on the same fact (escalate, let the user decide).

Use a token budget of <50-80K> tokens for this goal.
```

### Rationale
- **Constraints are longer and stricter than Scope**: the core value of this kind of goal is "don't touch the code"; the off-limits list must be exhaustive
- **"References must use real paths + line numbers"**: prevents the model from fabricating nice-looking reports. Done when should spot-check at least 1 cite for authenticity (during human review)
- **Done when's last item verifies git diff**: turns "didn't change code" into an explicitly mechanically verifiable acceptance item
- **Lower budget (50-80K)**: read-only goals don't need long runs; consumption is mainly in reads

---

## § UI Audit (review implementation against docs)

### When this fits
- The project has README / spec / design mockups describing "what it should look like"
- Want to audit the gap between "actual implementation" and "claimed behavior"
- Don't modify code, only generate a report

### Skeleton
```
/goal Against all features described by <claim source>, audit the actual implementation of <project>,
       generating a gap report; do not modify any code.

Scope: Read-only access to <UI code directory> and <claim source files>; the only writable file is the 1 docs/<NAME>_AUDIT.md created by this goal.

Constraints:
  - Do not modify any source code.
  - Do not start / run anything (this is a static audit; runtime verification is left for later).
  - Do not "claim" a feature exists or doesn't exist — must cite file path + line number.
  - Evaluation criteria are based on the specific content of <claim source>; do not introduce extra expectations.

Done when:
  1. Create docs/<NAME>_AUDIT.md, containing N sections (each corresponding to a unit being audited).
  2. Each section has 4 subsections: (a) verbatim excerpt of the claimed feature (b) actual implementation location cited with line numbers
     (c) implementation status ✅/⚠/❌ + 1-sentence reason (d) risk points (up to 5).
  3. A summary table at the end of the document: audited units × status counts.
  4. The end of the document gives "if you could only fix 1 thing, suggest where to start" + 1-sentence reason.
  5. The final summary confirms: only docs/<NAME>_AUDIT.md was created; no other git diff.

Stop if:
  - A claimed feature cannot be found anywhere in the source (list the searched keywords first; let the user decide whether it's really missing).
  - A case requires "running to judge" (e.g., animation behavior, async interaction) — mark it ⚠ and note "requires runtime verification"; do not blindly give ✅ or ❌.
  - git status shows any change other than the report.

Use a token budget of <60-90K> tokens for this goal.
```

### Rationale
- **Done when item 2 pins down the "output format"**: the 4 subsections are the concrete evidence targets of the audit. If you let the model freestyle the structure, results will be all over the place
- **Stop if "requires running to judge" → ⚠**: this is key to anti false-completion. Forces the model to actively admit "I haven't run it" rather than forcing a conclusion from static code analysis
- **Summary table + "suggest where to start"**: these two are the consumability metrics of an audit report — without them, the report becomes pure listing

---

## § Gatekeeper (assess mergeability)

### When this fits
- There are N PRs / branches to review
- The evaluation output is a judgment, not code
- Gatekeeper mode: review only, don't modify

### Skeleton
```
/goal Assess whether <branch / PR list> can be merged into <target branch>; do not push, merge, or modify code.

Scope: Read-only access to these N <branches / PRs>; the only writable files are the new REVIEW_*.md files.

Constraints:
  - Do not execute git push / merge / rebase.
  - Do not modify any <source files of the reviewed project>.
  - Each <branch / PR> must be reviewed independently; no cross-references.
  - The evaluation must be based on the actual diff + test run results, not just commit messages.

Done when:
  1. For each <branch / PR>, generate an independent report REVIEW_<name>.md, containing:
     (a) diff summary: number of files / lines added and removed;
     (b) risk level for each modified file (low / medium / high) + 1-sentence reason;
     (c) test run results: cite test files + exit codes;
     (d) missing items list (missing docs / missing migrations / missing changelog, etc.), up to 5;
     (e) final verdict: ready / needs-work / blocked; blockers up to 3.
  2. At the end of each report, attach "if you decide to merge, suggested next steps" (up to 3).
  3. The final summary is a table comparing the final verdicts of the N <branches / PRs>.

Stop if:
  - A <branch / PR> diff exceeds 2000 lines (outside auto-review scope; hand off to human).
  - A <branch / PR> requires a new dependency to run tests (may introduce unstated dependencies; needs human confirmation).
  - Running tests requires environment variables / credentials not declared in .env.example.
  - A <branch / PR> gets force-pushed during review (the diff has changed).

Use a token budget of <70-100K> tokens for this goal.
```

### Rationale
- **Each report is independent**: cross-PR references make the audit lose focus — one report corresponds to one judgment
- **"Based on actual diff + test results, not just commit messages"**: prevents the model from taking the lazy route of only reading commit messages
- **Verdict is limited to 3 values**: ready / needs-work / blocked. Open-ended verdicts ("looks okay-ish") make the summary table meaningless
- **Stop if item 4 "force-push"**: a PR can change during a long review; this is a backstop specific to batch / gatekeeper types

---

## § Custom

If the user's scenario isn't among the 6 above:

1. Don't force-fit it into some skeleton
2. Use the bare "5-section" template from the SKILL.md main body
3. Spend a bit more time on Done when and Stop if — these two are where custom goals tend to go wrong
4. At least 3 acceptance items + at least 3 stop-if items; otherwise do not render

Generic bare template (no scenario specialization):

```
/goal <objective>.

Scope: <files / subsystem / area>.

Constraints:
  - <hard rules>
  - <project-type default constraints>

Done when:
  1. <verifiable artifact>
  2. <verifiable artifact>
  3. <verifiable artifact>

Stop if:
  - <mechanical condition>
  - <mechanical condition>
  - <mechanical condition>

Use a token budget of <N> tokens for this goal.
```
