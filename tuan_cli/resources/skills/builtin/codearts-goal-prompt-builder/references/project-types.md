# Project Type Defaults

This file is loaded by the `goal-prompt-builder` skill once the project type is known. Each section provides:

- **Test command**: full xcodebuild/npm/cargo invocation, no abbreviations
- **Build / type-check command**: same
- **Default Stop-if bullets**: what to add to every Stop-if for this project type
- **False-completion traps**: known ways the project type lets the model "pass" audit while still being broken
- **AGENTS.md / CLAUDE.md probe questions**: type-specific things to look for

Use the section matching the user's project type. Don't blend sections.

---

## Node / TypeScript

### Test command
```
npm test
```
or if more specific:
```
npm test -- <path-pattern>
```
For CI mode (no watch):
```
npm test -- --watchAll=false
```

### Build / type-check
```
npx tsc --noEmit
```
or if there's a build script:
```
npm run build
```

### Default Stop-if bullets
- A new dependency needs to be added to `package.json` (`npm install` would be required)
- `node_modules/` is corrupted and `rm -rf node_modules && npm ci` is needed to continue
- Existing tests start failing (regression — do not 'fix' by editing tests / adding `.skip`)
- New `any` types appear under TypeScript strict mode (if tsconfig has strict enabled)

### False-completion traps
- Jest's `it.skip` / `describe.skip` is accepted as "tests passing" by default — the goal should explicitly state "skip count must be 0"
- If the project uses jiti / esbuild-loader / ts-node caching: after changing `.ts`, you must clear the cache before running tests (`rm -rf node_modules/.cache`), otherwise the old version runs
- In a monorepo, `npm test` may only run the current workspace; confirm whether `--workspaces` is in effect

### Probe questions for AGENTS.md / CLAUDE.md
- Is a Node version pinned (`engines` field, `.nvmrc`)?
- Are certain npm packages banned (deny list in the lock file)?
- Are commit messages required to follow a specific format (conventional commits)?

---

## Python

### Test command
```
pytest -q
```
or for a specific path:
```
pytest -q tests/<path>
```
or with coverage:
```
pytest -q --cov=<package> --cov-fail-under=80
```

### Build / type-check
```
mypy <package>
```
or for ruff users:
```
ruff check . && ruff format --check .
```

### Default Stop-if bullets
- A new `requirements.txt` / `pyproject.toml` dependency needs to be added (`pip install` would be required)
- The Python version requirement needs to be modified (`python_requires`)
- Existing tests start failing (regression — do not skip via `@pytest.mark.skip`)
- Global state that could leak is introduced (modifying module-level variables)

### False-completion traps
- `pytest.mark.skip` / `pytest.mark.xfail` is counted as "tests passing" by default — the goal should explicitly state "skipped count must be 0"
- Async tests are silently skipped if `pytest-asyncio` is not installed — the goal should explicitly state "async tests actually executed count >= N"
- Modifying `conftest.py` may affect other tests but won't error immediately — the goal should forbid modifying `conftest.py` unless explicitly needed

### Probe questions
- What Python version manager is used (pyenv / conda / uv)?
- Are there `pre-commit` hooks enforcing lint / format?
- Are dev / prod dependencies separated?

---

## Swift / iOS

### Test command
```
xcodebuild -project <project>.xcodeproj -scheme <scheme> \
  -destination 'platform=iOS Simulator,name=iPhone 17' \
  test -only-testing:<TestTarget>
```
For Swift Package Manager projects:
```
swift test
```

### Build
```
xcodebuild -project <project>.xcodeproj -scheme <scheme> \
  -destination 'platform=iOS Simulator,name=iPhone 17' build
```

### Default Stop-if bullets
- Modifying `<project>.xcodeproj/project.pbxproj` (if the project uses PBXFileSystemSynchronizedRootGroup, manual edits are absolutely forbidden)
- Introducing a new Swift Package (for projects that follow a "zero dependencies" principle)
- A nonisolated modifier is required (if the project sets SWIFT_DEFAULT_ACTOR_ISOLATION = MainActor, stop first and report why it's needed)
- The iPhone 17 simulator is unavailable (run `xcrun simctl list devices available` first; let the user decide which destination to switch to)
- Existing tests start failing (regression — do not edit tests)

### False-completion traps
- Swift Testing's `@Test(.disabled())` doesn't count as a failure but also no longer executes — the goal should explicitly state "no new disabled tests"
- XCTest's `XCTSkip` is the same
- iOS tests sometimes "hang" instead of failing due to simulator launch failure — the goal should require pasting the full test summary rather than only checking the exit code
- xcodebuild's stdout is extremely long, and the model tends to only read the tail — the goal should require citing test names rather than "all passed"

### Probe questions
- What is the Xcode beta version number?
- Test framework: Swift Testing (`@Test`) or XCTest (`XCTestCase`)? The two directories may use different ones
- Is SWIFT_DEFAULT_ACTOR_ISOLATION = MainActor enabled?
- Are third-party dependencies forbidden (a common iron rule in READMEs)?

---

## Go

### Test command
```
go test ./...
```
For a specific package:
```
go test ./<pkg>/...
```
With race detector:
```
go test -race ./...
```

### Build
```
go build ./...
```
Or for vet/lint:
```
go vet ./... && staticcheck ./...
```

### Default Stop-if bullets
- `go.mod` needs to be modified to add a new dependency (`go get` would be required)
- `go.sum` changes unexpectedly (other than adding an agreed dependency)
- Existing tests start failing (regression — do not resolve via `t.Skip`)
- A data race is introduced (a new race detected by `go test -race`)

### False-completion traps
- `t.Skip` is counted as "passing" by default — the goal should explicitly state "skipped count must be 0"
- Commenting out a case in a table-driven test looks like passing — the goal should forbid "commenting out test cases to make yourself pass"
- Modifying helper functions in `_test.go` may affect multiple tests without erroring immediately

### Probe questions
- What's the Go version (first line of `go.mod`)?
- Is a clean `gofmt` required?
- Are generics used (Go 1.18+)?
- Are there internal packages (`internal/`) that should avoid being exposed?

---

## Rust

### Test command
```
cargo test --all-features
```
For a specific crate in the workspace:
```
cargo test -p <crate-name>
```

### Build
```
cargo check --all-targets
```
Stricter:
```
cargo clippy --all-targets -- -D warnings
```

### Default Stop-if bullets
- `Cargo.toml` needs to be modified to add a new dependency (`cargo add` would be required)
- `Cargo.lock` changes unexpectedly
- Existing tests start failing (regression — do not resolve via `#[ignore]`)
- An `unsafe` block is introduced (if project policy forbids it)
- clippy warnings increase (if the project uses `-D warnings`)

### False-completion traps
- The `#[ignore]` attribute makes a test skip but still counts as "test result: ok" — the goal should explicitly state "ignored count must be 0"
- A mock implementation under `cfg(test)` may let tests pass while production code is broken — the goal should require at least one integration test
- In a Cargo workspace, `cargo test` without `-p` runs all crates, which takes a long time

### Probe questions
- Rust version (`rust-toolchain.toml`)?
- Is `#![forbid(unsafe_code)]` set?
- Are nightly features enabled?
- Are there any `no_std` crates?

---

## Static / docs projects

### Test / Build commands
- Usually only markdown lint or link-check
```
markdownlint **/*.md
```
or:
```
npx markdown-link-check README.md
```

### Default Stop-if bullets
- Modifying any `.svg` / `.png` / `.gif` assets (unless the goal explicitly requires it)
- Existing markdown rendering fails (if there's a build pipeline)
- A broken link is introduced
- frontmatter / metadata fields are unintentionally modified

### False-completion traps
- The model may "fix" terms it thinks are typos but are actually intentional project spellings (e.g., brand names, abbreviations)
- Markdown table alignment changes make git diff look large but there's no actual content change — the goal should distinguish "content change" vs "formatting change"
- Bilingual docs (README.md + README_CN.md) easily end up with only one side updated

### Probe questions
- Is there a style guide (wording, glossary)?
- Is it bilingual? Which is the primary?
- Does it use a static site generator like mkdocs / docusaurus / vitepress?

---

## Other / Unknown

If the project type isn't in the list above, at least ask:

1. How do you run tests? (please give the full command)
2. How do you build / type-check? (please give the full command)
3. What files does the project most dread having modified?
4. Is there an AGENTS.md / CLAUDE.md / CONTRIBUTING.md that already documents the rules?

Stuff these answers directly into Constraints and Stop-if; don't try to infer.
