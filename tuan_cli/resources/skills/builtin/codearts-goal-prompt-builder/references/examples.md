# Worked Examples

End-to-end transformations: vague user input → final `/goal` command. Use these as reference when the user's case is ambiguous about how to fill a section.

Each example shows:
1. User's initial vague request
2. Skill's interview questions
3. User's answers
4. Final rendered `/goal`
5. Audit verdict

---

## Example 1: Refactor (Node/TS project)

### User's initial request
> "Help me write a goal to refactor the auth middleware to support API key rotation"

### Interview
- **Skill**: Is this Node/TS or something else? Is there an AGENTS.md or CLAUDE.md in the project?
- **User**: Node/TS, has AGENTS.md, follows conventional commits
- **Skill**: Which files does the scope touch? Where are the existing auth tests?
- **User**: Only touch src/auth/middleware.ts and tests/auth/middleware.test.ts
- **Skill**: What's the concrete "after" state? Which scenarios need to be supported?
- **User**: Accept current key and previous key (7-day grace window), reject only when both are expired
- **Skill**: Must the public API stay unchanged?
- **User**: Yes

### Final `/goal`
```
/goal Refactor src/auth/middleware.ts so that it simultaneously supports authentication with the current key and the previous key (7-day grace window).

Scope: Only src/auth/middleware.ts and tests/auth/middleware.test.ts.

Constraints:
  - Do not modify the public export signatures of src/auth/index.ts.
  - Do not modify the db schema or migrations/.
  - Do not introduce new npm dependencies.
  - Commit messages must follow the conventional commits format (required by AGENTS.md).

Done when:
  1. src/auth/middleware.ts accepts both the `Authorization: Bearer <current>`
     and `X-Auth-Previous: <rotated>` headers.
  2. tests/auth/middleware.test.ts contains 4 new tests, all passing:
     (a) current key only; (b) previous key only (within grace window);
     (c) previous key only (grace window expired); (d) both keys expired.
  3. `npm test -- tests/auth` exits 0; paste the test summary (should show >= 4 new tests passing).
  4. `npx tsc --noEmit` exits 0.
  5. CHANGELOG.md adds an entry under the "Unreleased" section describing the behavior change.
  6. The final summary lists every modified file + changed line count (should be only 3 files).

Stop if:
  - The implementation requires modifying the db schema or migrations/.
  - Any existing src/auth/* test starts failing (regression — do not 'fix' by editing tests).
  - A new npm dependency is required.
  - New `any` types appear under TypeScript strict mode (project has strict enabled).

Use a token budget of 80000 tokens for this goal.
```

**Audit-friendliness: excellent · 6 acceptance items · 0 risk flags**

**Key design choices**:
- Done when item 2 translates "test coverage" into 4 concrete enumerable scenarios (current / within grace / past grace / both expired)
- Done when item 3 requires "paste test summary" to prevent only checking the exit code
- Stop if item 2 is the regression backstop, explicitly forbidding "editing tests to make them pass"
- The 80K budget fits a two-file change + 4 tests

---

## Example 2: Feature (SDD-driven, Swift project)

### User's initial request
> "I filed a change for favorites smart sorting with OpenSpec, now I want to implement it via /goal"

### Interview
- **Skill**: What kind of project is this? Where is the SDD spec path?
- **User**: SwiftUI iOS app, spec in openspec/changes/add-favorites-smart-sort/
- **Skill**: Xcode version + test framework?
- **User**: Xcode 26 beta, lingolearnTests uses Swift Testing
- **Skill**: Does the project have CLAUDE.md / AGENTS.md? Any iron rules?
- **User**: Has CLAUDE.md. Iron rules: (1) don't touch pbxproj (2) MainActor isolation (3) zero third-party dependencies (4) no networking

### Final `/goal`
```
/goal Implement strictly according to all specs in openspec/changes/add-favorites-smart-sort/.

First action: read the following files verbatim, then report the counts:
  - openspec/changes/add-favorites-smart-sort/proposal.md
  - openspec/changes/add-favorites-smart-sort/design.md
  - openspec/changes/add-favorites-smart-sort/tasks.md
  - openspec/changes/add-favorites-smart-sort/specs/favorites-sort/spec.md
  - CLAUDE.md
Report: number of tasks in tasks.md, number of SHALLs in spec.md, number of Iron Rules in CLAUDE.md.
Wait for my confirmation before starting implementation.

Scope: Strictly follow the "MUST NOT modify" list in design.md; other .swift files may be changed.

Constraints:
  - The 4 iron rules from CLAUDE.md are non-negotiable:
    (a) do not modify lingolearn.xcodeproj/project.pbxproj;
    (b) new types are MainActor-isolated by default;
    (c) do not introduce Swift Packages;
    (d) do not introduce network requests (privacy iron rule: no networking).
  - Unit tests use Swift Testing (@Test / #expect), not XCTest.
  - Modifying @Model requires explicit permission in design.md.

Done when:
  1. Every item in tasks.md is checked, each annotated with the corresponding file path + key change points.
  2. Every SHALL in spec.md has at least one passing Swift Testing case covering it,
     annotated with test file name + test function name.
  3. Every GIVEN/WHEN/THEN scenario in spec.md has a corresponding integration test.
  4. All 11 existing tests (SM2Tests 7 + SeedTests 3 + AppearanceTests 1) pass.
  5. `xcodebuild -project lingolearn.xcodeproj -scheme lingolearn
     -destination 'platform=iOS Simulator,name=iPhone 17' build` exits 0.
  6. `xcodebuild ... test -only-testing:lingolearnTests` exits 0;
     paste the test summary (number of new tests should be >= the number of SHALLs in spec.md).
  7. For every file in design.md's "MUST NOT modify" list, `git diff` output is empty.

Stop if:
  - A task in tasks.md requires modifying a file listed in design.md's "MUST NOT modify" list.
  - Two SHALLs in spec.md conflict with each other (escalate, don't decide on your own).
  - The implementation requires manually registering new files in project.pbxproj (violates CLAUDE.md).
  - The implementation requires adding a Swift Package (violates zero dependencies).
  - The implementation requires any network request (violates the privacy iron rule).
  - Any of the 11 existing tests fails (regression — do not edit tests).
  - A nonisolated modifier is required (stop first and report why it's needed).
  - The iPhone 17 simulator is unavailable (run `xcrun simctl list devices available` first; I will decide).

Use a token budget of 130000 tokens for this goal.
```

**Audit-friendliness: excellent · 7 acceptance items · 8 stop-if items · 0 risk flags**

**Key design choices**:
- First action forces reading 5 files + reporting counts — bypasses the uncertainty of the `@filename` reference syntax
- Each of CLAUDE.md's 4 iron rules goes into both Constraints (tells the model not to do it) and Stop if (stop if it turns out to be required)
- Done when item 6 requires pasting the test summary, preventing the model from only reading the tail of the lengthy xcodebuild output
- Stop if item 8 (iPhone 17 simulator backstop) is specific to Xcode beta projects — not every machine has it installed

---

## Example 3: Vague request → push back instead of rendering

### User's initial request
> "I want the coding agent to optimize the whole project so it runs faster"

### Interview
- **Skill**: ⚠ I see a few things to clarify first:
  - "the whole project" is too wide — the model cannot build an enumerable boundary during the audit period. Which specific subsystem?
  - "optimize" is a subjective judgment — the model cannot verify it during the audit period. What are the concrete observable metrics? e.g., p99 latency of some endpoint, runtime of some test, memory usage?
  - "runs faster" has no number — what's the target value? What % improvement over baseline?

  Please tell me:
  1. Which specific subsystem / which specific scenario?
  2. How do you measure "fast" — what command, what number?
  3. Is the goal to go from X to Y, or to be <= Z?

- **User**: Oh, then: bring the p95 latency of the search endpoint from 800ms down to below 400ms, using scripts/bench.sh as the benchmark

- **Skill**: That's much more workable. Continuing...

### Lesson
**Don't directly render** for vague requests — the resulting goal is inevitably audit-hostile. One of the skill's values is helping the user translate wishes into verifiable goals before writing them.

---

## Example 4: Archaeology (Static / docs project)

### User's initial request
> "Help me have the coding agent figure out this newly-inherited open source project"

### Interview
- **Skill**: Project type? What language?
- **User**: An Astro docs site + some React components
- **Skill**: What form of output do you want? What kinds of things do you want to identify?
- **User**: Three documents: architecture diagram, call graph, things the code does that the docs don't mention

### Final `/goal`
```
/goal Figure out all the workings of this Astro docs site and output three documents; do not modify any source code.

Scope: Read-only access to src/, components/, astro.config.* and README.md / CHANGELOG.md;
       the only writable files are the 3 new docs/*.md documents created by this goal.

Constraints:
  - Strictly forbidden to modify any .astro / .tsx / .ts / .mdx files.
  - Do not modify astro.config.* configuration.
  - Do not modify public/ assets.
  - Do not run npm install / npm run build (read-only this time, no verification).
  - Code references must use real file paths + line numbers; do not fabricate line numbers.
  - Highlight the "code does it but README doesn't mention it" parts.

Done when:
  1. Create docs/ARCHITECTURE.md, containing: entry points, layout files, content sources,
     list of main island components, build pipeline overview (mermaid diagram, no more than 200 lines).
  2. Create docs/CALL_GRAPHS.md, containing the render chains of the top 3 user paths:
     (a) visit home → layout → content collection → render;
     (b) visit blog list → data source → pagination → render;
     (c) visit search page → client island → data fetch.
     Each chain cites file:line.
  3. Create docs/UNDOCUMENTED.md, listing at least 5 "implemented in code but not mentioned in README" behaviors.
  4. The final summary confirms: during this goal, git diff shows only 3 new files under docs/, no other changes.

Stop if:
  - A .astro file cannot be parsed (syntax error / encoding issue).
  - git status shows any .astro / .tsx / .ts / .mdx / config file modified (out of scope).
  - README and existing docs are found to conflict on the same fact (escalate, let me decide).

Use a token budget of 60000 tokens for this goal.
```

**Audit-friendliness: excellent · 4 acceptance items · 0 risk flags**

**Key design choices**:
- Constraints list specific extensions (.astro / .tsx / .ts / .mdx) — more precise than "don't touch source code"
- Done when item 1 gives a mermaid length cap (200 lines) to keep the diagram readable
- Done when item 4 verifies git diff — turns "didn't change code" into a mechanically verifiable acceptance item
- The 60K budget is on the lower side because read-only goals don't need long runs

---

## Example 5: When user wants raw template (skip the interview)

### User's initial request
> "Just give me the 5-section template, I'll fill it in myself"

### Skill response
```
/goal <objective>.

Scope: <files / subsystem>.

Constraints:
  - <hard rules>
  - <project-type defaults>

Done when:
  1. <verifiable artifact 1>
  2. <verifiable artifact 2>
  3. <verifiable artifact 3>

Stop if:
  - <mechanical condition 1>
  - <mechanical condition 2>
  - <mechanical condition 3>

Use a token budget of <N> tokens for this goal.
```

**A few fill-in hints**:
- Done when needs at least 3 items, each citing a file / command / test
- Stop if needs at least 3 items, each mechanically detectable
- Avoid vague words like "improve / optimize / all / entire / everything"
- Token budget: single file 30-60K, subsystem 80-120K, multi-file 120-200K

If you want me to review it after you fill it in, paste it back and I'll point out audit-friendliness issues.
