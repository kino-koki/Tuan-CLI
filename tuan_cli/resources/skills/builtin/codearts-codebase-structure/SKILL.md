---
name: codebase-structure
description: "Only the bug-fix sub-agent can use this skill to analyze a project and generate or improve the codebase-structure.md required by the bug-fix workflow. Use this skill when a structured project overview is needed, including tech stack, directory structure, build/test commands, and key modules. Supports Java, TypeScript, JavaScript, Python, C, and C++. Do NOT use for general code documentation or README generation."
x-origin: CodeArts Agent (华为)
x-source-path: codebase-structure
---

# Codebase Structure Document Generation

## Overview

Generates a `codebase-structure.md` (and optional sub-documents) that captures a project's tech stack, directory hierarchy, and verified dev commands. Supports Java, TypeScript, JavaScript, Python, C, and C++. The output is always documentation — never source code.

## Quick Reference

| Situation | Action |
|-----------|--------|
| Single module, primary source tree ≤ 40 lines when expanded | One file: `codebase-structure.md` |
| Single module, primary source tree > 40 lines when expanded | Main doc + `codebase-docs/[project]-src-structure.md` |
| Multi-module (≥ 3 modules) OR any module > 40 lines | Main doc + one sub-doc per oversized module |
| Existing `codebase-structure.md` found at `$ARGUMENTS` path | Improve in place, preserve existing accurate content |

---

## Step 0 — Detect Project Language

- **YOU MUST complete this step before any other step. YOU MUST NOT assume a language without checking the filesystem for the decisive files listed below.**

Before anything else, identify the project's primary language by checking for the presence of these files, in priority order. A project may have secondary languages (e.g., a Java backend with JS frontend); document both but designate one as primary.

| Language | Decisive Files |
|----------|---------------|
| **Java** | `pom.xml`, `build.gradle`, `build.gradle.kts` |
| **TypeScript** | `tsconfig.json` + `package.json` |
| **JavaScript** | `package.json` (no `tsconfig.json`), `.js` entry points |
| **Python** | `pyproject.toml`, `setup.py`, `setup.cfg`, `poetry.lock`, `Pipfile` |
| **C++** | `CMakeLists.txt` with `CXX`/`cpp`, `*.cpp`/`*.cc` files in `src/` |
| **C** | `CMakeLists.txt` with C only, `Makefile`, `*.c` files in `src/`, no `*.cpp` |

If multiple indicators exist (e.g., `package.json` + `tsconfig.json`), treat it as TypeScript. If a `Makefile` exists alongside a `CMakeLists.txt`, prefer CMake as the authoritative build system.

---

## Step 1 — Gather Project Facts

- **YOU MUST collect every fact listed below directly from project files before writing any output. YOU MUST NOT infer or fabricate version numbers, dependencies, or commands — mark any fact not found in project files as "unknown".**

Collect these facts per language **before writing anything**. Never infer — if a fact cannot be found in project files, mark it as unknown.

### Java

```
pom.xml / build.gradle        → exact Java version, framework/dependency versions
README.md / README.adoc       → build/test/run commands (highest priority)
Makefile / Taskfile           → secondary command source
.github/workflows/            → fallback command source
src/main/java/**              → full package tree (folders only, no .java files)
src/main/resources/           → resource types (do NOT expand sub-dirs)
src/test/java/                → test coverage scope
```

### TypeScript / JavaScript

```
package.json (root + all sub-packages)
                              → exact Node version (engines field), all dependencies,
                                 scripts block (primary command source for each package)
tsconfig.json                 → TS version, target/module/strict settings (TS only)
.nvmrc / .node-version        → Node version override
vite.config.* / webpack.config.* / next.config.* / nuxt.config.*
                              → bundler / framework version
jest.config.* / vitest.config.* → test framework
src/ or app/ or lib/          → full directory tree (folders only, no .ts/.js files)
tests/ or __tests__ or spec/  → test coverage scope
```

> **README Multi-Path Scanning (TypeScript / JavaScript Specific)**
>
> TypeScript/JavaScript projects may have README files scattered across multiple directories. **YOU MUST** check each of the following locations in order, and aggregate dev commands from all found READMEs — do not read only the root README:
>
> 1. Project root: `README.md` / `README.adoc` / `README.rst`
> 2. Sub-package / workspace roots (e.g., `packages/*/README.md`, `apps/*/README.md`, `libs/*/README.md`)
> 3. Documentation directory: `docs/README.md`, `docs/development.md`, `docs/getting-started.md` (and any Markdown files at the same level containing keywords "build", "dev", "start", "run", "deploy")
> 4. `.github/CONTRIBUTING.md`
>
> When reading each README, focus on extracting lines or code blocks containing these keywords: `install`, `build`, `dev`, `start`, `test`, `lint`, `run`, `deploy`, `compile`, `generate`. If multiple READMEs provide commands of the same type (e.g., both have build), use the **README closest to the corresponding source directory** as authoritative, and note the source path in comments.

> **JSON File Command Extraction (TypeScript / JavaScript Specific)**
>
> TypeScript/JavaScript projects often distribute executable commands and build configurations across multiple JSON files. **YOU MUST** check all of the following JSON files and extract script and command definitions from them — **do not miss any**:
>
> | File | Extraction Target |
> |------|-------------------|
> | `package.json` (root) | All key-value pairs under `scripts`; `engines.node` / `engines.npm` |
> | `packages/*/package.json` (each workspace sub-package) | Independent `scripts` fields per sub-package; note differences from root `scripts` |
> | `apps/*/package.json` / `libs/*/package.json` | Same as above |
> | `nx.json` | Target commands defined in `targetDefaults`, `namedInputs`, `tasksRunnerOptions` |
> | `turbo.json` | `dependsOn`, `outputs`, `command` for each task under `pipeline` (or `tasks`) |
> | `lerna.json` | Script references in `command.run.npmClient`, `command.bootstrap` |
> | `angular.json` / `project.json` (Nx Angular) | `projects.[name].architect.[target].options.scripts` and `builder` fields |
> | `.vscode/tasks.json` | `tasks[].command` / `tasks[].script` |
>
> Extraction rules:
> - **Must** record the full invocation of each command (e.g., `npm run build:prod`, `npx nx build my-app`, `npx turbo run test`)
> - **Must** annotate the source file and field path in comments (e.g., `Source: turbo.json > pipeline.build`)
> - If multiple JSON files define tasks with the same name (e.g., `build`), use the following priority for the final command: orchestration layer (`turbo.json` / `nx.json`) > sub-package `package.json` > root `package.json`
> - When `scripts` reference other scripts (e.g., `"build": "npm run clean && npm run compile"`), **must** trace and expand all reference chains until the actual executable commands are obtained

### Python

```
pyproject.toml                → Python version (requires-python), all dependencies,
                                 build backend (setuptools / poetry / hatchling / flit)
setup.py / setup.cfg          → legacy metadata, version, packages
poetry.lock / Pipfile.lock    → locked dependency versions
requirements*.txt             → runtime / dev / test dependencies
tox.ini / pytest.ini / .flake8 → test and lint configuration
src/[package]/ or [package]/  → full package tree (folders only, no .py files)
tests/ or test/               → test coverage scope
```

### C / C++

```
CMakeLists.txt (root)         → cmake_minimum_required, project() name, language,
                                 CMAKE_CXX_STANDARD / CMAKE_C_STANDARD,
                                 find_package() calls (external libs)
Makefile                      → targets and compiler flags (if no CMake)
meson.build                   → project name, language, dependency() calls
conanfile.txt / conanfile.py  → third-party library versions
vcpkg.json                    → manifest-mode dependency versions
README.md / INSTALL           → build/test/run commands (highest priority)
.github/workflows/ etc.       → fallback command source
src/ or source/ or lib/       → full directory tree (folders only, no source files)
include/                      → public header layout (folders only)
tests/ or test/               → test framework and coverage scope
```

---

## Step 2 — Apply Directory Tree Rules

- **YOU MUST NOT include any source filenames (`.java`, `.ts`, `.py`, `.cpp`, `.h`, `.c`, etc.) anywhere in the directory tree.**
- **YOU MUST write a business-context comment on every folder node; a generic label alone (e.g., "controllers") is not acceptable.**
- **YOU MUST NOT expand `resources/`, `assets/`, `static/`, or `public/` sub-directories — write a one-line summary only.**

### Primary Source Path per Language

| Language | Primary Source Path | Header Path | Test Path |
|----------|--------------------|-----------|----|
| Java | `src/main/java/` | — | `src/test/java/` |
| TypeScript / JS | `src/` (or `app/`, `lib/`) | — | `tests/` or `src/__tests__/` |
| Python | `src/[package]/` or `[package]/` | — | `tests/` or `test/` |
| C++ | `src/` or `source/` | `include/` | `tests/` |
| C | `src/` or `source/` | `include/` | `tests/` |

### TypeScript / JavaScript Specific — Actual Hierarchy Expansion Rules

**YOU MUST** base expansion on the project's **current actual** directory hierarchy, not on a preset template. Specific rules:

1. **Follow the actual structure**: First scan the real directory layout using `find . -maxdepth 3 -type d -not -path '*/node_modules/*' -not -path '*/.git/*'` (or equivalent), and expand according to the **actually existing hierarchy**. **Do not** assume a standard monorepo layout (e.g., `packages/` / `apps/` / `libs/`) must exist, and **do not** fill in directories that don't actually exist based on templates
2. **Git submodules / sub-repositories**: If the project includes external repository content via `git submodule`, `git subtree`, or `.gitmodules`, and this content resides within the main project source paths and serves business purposes (not just third-party dependencies), **must** expand according to its actual hierarchy
3. **Workspace-pulled external repositories**: If a monorepo links or pulls content from other git repositories into the main project directory via `pnpm workspace` / `yarn workspaces` / `turbo` / `lerna`, and these directories contain business source code, **must** expand
4. **Criterion for "whether to expand"**: Based on whether the directory **contains business code maintained or integrated by the project itself** — not the directory's origin (self-owned / git-pulled / third-party). As long as it serves a business purpose, it must be expanded
5. **Mandatory non-expansion**: The following directories are **forbidden** from expansion — one-line summary only:
   - `node_modules/`, `.git/`, `.pnpm-store/`
   - Build artifacts: `dist/` / `build/` / `out/` / `.next/` / `.nuxt/` / `.turbo/` / `.svelte-kit/`
   - Cache and coverage: `coverage/` / `.cache/` / `.parcel-cache/` / `.vite/`
6. **Multi-layer workspace nesting**: If a monorepo sub-package contains another workspace (e.g., `packages/foo/packages/bar`), **must** expand layer by layer to the actual leaf nodes — do not truncate at intermediate layers

### ✅ Correct — folders only, with business-context comments

```
├── controller/        # RESTful endpoints for user auth, order management, and product search
├── service/           # Business logic for the above domains
│   └── impl/         # Concrete implementations of service interfaces
```

```
├── components/        # Reusable UI widgets: Button, Modal, DataTable, FormField
├── pages/             # Route-level views: Dashboard, UserProfile, Settings
│   └── auth/         # Login, Register, and password-reset flows
```

```
├── src/
│   ├── handlers/      # Request validation: user, order, and inventory endpoints
│   ├── models/        # Include: User, Order, Product header declarations
│   └── utils/         # String processing, date formatting, error helpers
├── include/           # Public API headers exposed to downstream consumers
```

### ❌ Wrong — listing source files

```
├── controller/
│   ├── UserController.java     ← NEVER
│   ├── user_controller.py      ← NEVER
│   └── userController.ts       ← NEVER
```

**Rules:**
- Primary source path → expand every directory level, folders only, each with a detailed business-context comment
- `resources/`, `assets/`, `static/`, `public/` → single line, one-sentence summary, do NOT expand sub-dirs
- `include/` (C/C++) → expand folder levels, describe what the headers expose, no filenames
- Comments must describe **business content** ("user auth, role assignment, permission checks"), not generic labels ("controllers")

---

## Step 3 — Decide Split Strategy

- **YOU MUST count the expanded primary source tree lines before writing any output. YOU MUST split when the count exceeds 40 lines, and YOU MUST NOT split when it is 40 lines or fewer.**

Evaluate the expanded **primary source path** tree line count **before writing**:

```
≤ 40 lines  →  no split, include inline in main doc
> 40 lines  →  split: main doc shows summary + pointer, full tree goes to sub-doc
```

**Multi-module / multi-package project** (≥ 3 top-level modules or any module > 40 lines):
- Each oversized module → `codebase-docs/[module-name]-structure.md`
- Main doc shows one-liner + `# 📄 See: codebase-docs/[module-name]-structure.md`

**Single-module with oversized source tree:**

```
├── src/           # Core business code spanning N domains (user/order/payment…)
│   # 📄 Full directory structure see: codebase-docs/[project]-src-structure.md
```

> ⚠️ Do NOT split modules/packages whose expanded tree is ≤ 40 lines.

---

## Step 4 — Extract Dev Commands

- **YOU MUST follow the priority order below and stop at the first level that yields results. YOU MUST annotate every command with its source file and section. YOU MUST NOT write any command absent from project files — use the "Not provided" placeholder instead.**
- **YOU MUST NEVER write the following commands unless they appear verbatim in the project's own documentation: `mvn clean install`, `java -jar target/app.jar`, `npm start`, `node index.js`, `python main.py`, `python -m [package]`, `./configure && make`, `make all`.**

Priority order — stop at the first level that yields results:

| Priority | Java | TypeScript / JS | Python | C / C++ |
|----------|------|----------------|--------|---------|
| 1 (highest) | `README.md` / `README.adoc` | READMEs in all directories (see scanning rules below) | `README.md` | `README.md` / `INSTALL` |
| 2 | `Makefile` / `Taskfile` | `scripts` fields from all `package.json` (root + sub-packages) | `Makefile` / `Taskfile` / `tox.ini` | `Makefile` / `CMakeLists.txt` comments |
| 3 | `pom.xml` / `build.gradle` plugin goals | Orchestration JSON: `turbo.json` / `nx.json` / `lerna.json` / `angular.json` etc. | `pyproject.toml` `[tool.taskipy]` / `[tool.poe]` | CI files |
| 4 | CI files | `vite/webpack/next` config files | CI files | — |
| 5 (lowest) | — | CI files | — | — |

### TypeScript / JavaScript — Command Extraction Details

**YOU MUST** complete all of the following actions before determining commands — do not skip any:

#### A. README Multi-Path Scanning

1. List all `README.md` / `README.adoc` file paths in the project (`find . -iname "readme*" -not -path "*/node_modules/*"`)
2. Sort by "proximity to source directory, nearest first": sub-package README > root README > docs/ README
3. Extract code blocks or lines containing keywords `install`, `build`, `dev`, `start`, `test`, `lint`, `run`, `deploy`, `compile`, `generate` from each README
4. When multiple sources exist for the same command type, use the **README closest to the corresponding source code** as authoritative
5. Each command annotation must include the full source path, e.g.: `Source: packages/web/README.md > Development`

#### B. JSON File Command Extraction

Read each of the following files in order and extract all executable command definitions:

| Check Order | File | Extraction Fields |
|------------|------|-------------------|
| 1 | Root `package.json` | `scripts.*`, `engines.node` |
| 2 | `packages/*/package.json` | `scripts.*` (each workspace sub-package) |
| 3 | `apps/*/package.json`, `libs/*/package.json` | `scripts.*` |
| 4 | `turbo.json` | `command`, `dependsOn` under `pipeline.*` (or `tasks.*`) |
| 5 | `nx.json` | `targetDefaults.*`, `tasksRunnerOptions` |
| 6 | `lerna.json` | `command.run`, `command.bootstrap` |
| 7 | `angular.json` / `project.json` | `projects.*.architect.*.options` |
| 8 | `.vscode/tasks.json` | `tasks[].command` / `tasks[].script` |

Extraction rules:
- Record the **full invocation** of each command (`npm run build`, `npx nx build my-app`, `npx turbo run test --filter=...`)
- Trace reference chains in `scripts` (e.g., `"build": "npm run clean && npm run compile"`), expand to actual executable commands
- Same-name task priority: orchestration layer (`turbo.json` / `nx.json`) > sub-package `package.json` > root `package.json`
- Annotation example: `Source: turbo.json > pipeline.build`, `Source: packages/api/package.json > scripts.test`

#### C. Command Cross-Verification (Correctness Confirmation for Build and Test Commands)

When steps A and B find **different versions of the same command type** from **multiple sources** (README, root `package.json`, sub-package `package.json`, `turbo.json` / `nx.json`, CI config, etc.), **YOU MUST** execute the following cross-verification process — do not directly adopt a single source:

**1. Build Command Verification**

- List all candidate build commands and their sources (typical: root `package.json scripts.build`, sub-package `package.json scripts.build`, `turbo.json pipeline.build`, `nx.json targetDefaults.build`, README build instructions at various levels, CI build jobs)
- Check for an orchestration layer (`turbo.json` / `nx.json` / `lerna.json`): if a build pipeline exists, **the orchestration layer command is typically the true entry point**
- Check whether root `scripts.build` actually invokes the orchestration tool (e.g., `"build": "turbo run build"`, `"build": "nx run-many -t build"`) — if so, **record the orchestration command as the authoritative command**
- Consult CI config (`.github/workflows/*.yml`, `.gitlab-ci.yml`, `circleci/config.yml`, etc.) as the **final authoritative verification source**: the command actually executed in CI is the runnable truth
- If README / `package.json` disagrees with CI, **prefer CI**, and note in comments: `Cross-verified with .github/workflows/[file].yml > [job]`

**2. Test Command Verification**

- List all candidate test commands and their sources
- Check test orchestration: `turbo.json pipeline.test`, test target in `nx.json`
- Read test configuration files to confirm the actual test framework and invocation method: `jest.config.*`, `vitest.config.*`, `playwright.config.*`, `cypress.config.*`, `mocharc.*`
- Check the actual test steps executed in CI as authoritative verification
- If **multiple test levels** exist (e.g., unit tests / integration tests / E2E), **must** list each level's command and source separately — do not list only one
- When README disagrees with CI, **prefer CI**

**3. Conflict Resolution and Annotation**

- After verification, must append a verification marker to the final command annotation
- Example:
  ```bash
  # Build (Source: turbo.json > pipeline.build; cross-verified with .github/workflows/ci.yml > build job)
  npx turbo run build

  # Unit tests (Source: packages/api/package.json > scripts.test; cross-verified with .github/workflows/ci.yml > test job)
  npm run test --workspace=packages/api

  # E2E tests (Source: playwright.config.ts + .github/workflows/e2e.yml)
  npx playwright test
  ```
- If commands from multiple sources are independently runnable (e.g., full build or single-package build in a monorepo), **must** list all and annotate their applicable scenarios

**4. Non-Verifiable Scenarios**

- If the project has **no CI config** and README conflicts with JSON commands, **must** explicitly annotate:
  ```bash
  # Source conflict unverified: [Source X] gives [Command A], [Source Y] gives [Command B]
  # Suggest trying [recommended option] first, fallback [alternative option]
  ```
- **Do not** hide conflicts or silently choose one option based on subjective judgment

**Mandatory annotation** — every command must cite its source:

```bash
# Install dependencies (Source: README.md > Quick Start)
npm install

# Build (Source: packages/web/README.md > Build > Production; cross-verified with .github/workflows/ci.yml)
npm run build:prod

# Dev server (Source: root package.json > scripts.dev)
npm run dev

# Test (Source: turbo.json > pipeline.test; cross-verified with CI)
npx turbo run test --filter=...

# Build (Source: README.md > Building)
cmake -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build

# Test (Source: pyproject.toml > [tool.pytest.ini_options])
pytest tests/ -v
```

**If a command type is not found anywhere:**

```bash
# Not provided in documentation, please refer to [relevant config file] to confirm
```

**Never write** undocumented default commands, including:
- `mvn clean install`, `java -jar target/app.jar`
- `npm start`, `node index.js`
- `python main.py`, `python -m [package]`
- `./configure && make`, `make all`

---

## Output Template

- **YOU MUST strictly generate the output according to this template. YOU MUST fill every `[placeholder]` with values sourced from project files, delete all tech-stack rows that do not apply to this project, and add no sections or content outside the template structure.**

> Copy this template verbatim. Fill every `[placeholder]`. Delete language rows in the tech-stack that do not apply. Delete "Sub-document Index" if no split occurred.

````markdown
# [ProjectName] Codebase Document

> 📁 This document is a project overview. Modules with complex directory structures have been split into independent sub-documents — see section notes for details.

## 1. Tech Stack

<!-- Java project -->
- **Java [exact version]** (from pom.xml `java.version` / build.gradle `sourceCompatibility`)
- **Build tool**: Maven [version] / Gradle [version]
- **Core framework**: [Spring Boot / Quarkus / Micronaut / other] [exact version]
- **Database**: [DB name] + [MyBatis / JPA / Hibernate] [version]
- **Security**: [Spring Security / Shiro / other] [version] (if applicable)
- **Testing**: [JUnit 5 / TestNG] [version]

<!-- TypeScript / JavaScript project -->
- **Node.js [exact version]** (from package.json `engines` / `.nvmrc`)
- **Language**: TypeScript [exact version] (from package.json `devDependencies`) / JavaScript
- **Runtime / Framework**: [Next.js / Nuxt / Express / NestJS / Vite / other] [exact version]
- **Package manager**: [npm / yarn / pnpm] [version]
- **Monorepo tool**: [Turborepo / Nx / Lerna / none] (if applicable)
- **Testing**: [Jest / Vitest / Mocha] [version]
- **Lint / Formatting**: [ESLint / Biome / Prettier] [version] (if applicable)

<!-- Python project -->
- **Python [exact version]** (from pyproject.toml `requires-python` / `.python-version`)
- **Package manager / Build backend**: [pip + setuptools / Poetry / uv + hatchling / Flit] [version]
- **Core framework**: [FastAPI / Django / Flask / other] [exact version] (if applicable)
- **Database**: [DB name] + [SQLAlchemy / Django ORM / other] [version] (if applicable)
- **Testing**: [pytest / unittest] [version]
- **Lint / Formatting**: [Ruff / Black / Flake8 / mypy] [version] (if applicable)

<!-- C / C++ project -->
- **Language standard**: [C11 / C17 / C++17 / C++20 / other] (from CMakeLists.txt `CMAKE_CXX_STANDARD` / `CMAKE_C_STANDARD`)
- **Build system**: [CMake [version] / Make / Meson [version]]
- **Compiler**: [GCC [version] / Clang [version] / MSVC [version]] (from CI or README)
- **Core dependencies**: [Boost / Qt / OpenCV / other] [version] (from find_package / vcpkg.json / conanfile)
- **Test framework**: [Google Test / Catch2 / CTest] [version] (if applicable)

## 2. Project Directory Structure

> 💡 Modules that have been split into sub-documents are marked with `📄 See: [path]` in the directory tree and are not expanded here.
> 💡 TS/JS projects: Must expand according to **actual** directory hierarchy (including git submodule / workspace-pulled business source directories) — do not fill in non-existent levels based on templates.

```
[root directory]/
├── [unsplit sub-module — Java example]/
│   ├── src/
│   │   ├── main/
│   │   │   ├── java/
│   │   │   │   └── com/xxx/
│   │   │   │       ├── controller/        # [Business description]
│   │   │   │       ├── service/           # [Business description]
│   │   │   │       │   └── impl/
│   │   │   │       ├── repository/        # [Business description]
│   │   │   │       ├── entity/            # [Business description]
│   │   │   │       ├── config/            # [Business description]
│   │   │   │       └── util/              # [Business description]
│   │   │   └── resources/                 # [One-line summary: config files, SQL migration scripts, static assets, etc.]
│   │   └── test/
│   │       └── java/
│   │           └── com/xxx/               # [Test coverage scope: unit tests, integration tests, etc.]
│   └── pom.xml
├── [unsplit sub-module — TypeScript/JS example]/
│   ├── src/
│   │   ├── components/                    # [Business description]
│   │   ├── pages/                         # [Business description]
│   │   ├── services/                      # [Business description]
│   │   ├── hooks/                         # [Business description] (if applicable)
│   │   └── utils/                         # [Business description]
│   ├── tests/                             # [Test coverage scope]
│   ├── public/                            # [Static assets summary]
│   └── package.json
├── [unsplit sub-module — Python example]/
│   ├── [package_name]/
│   │   ├── api/                           # [Business description]
│   │   ├── models/                        # [Business description]
│   │   ├── services/                      # [Business description]
│   │   └── utils/                         # [Business description]
│   ├── tests/                             # [Test coverage scope]
│   └── pyproject.toml
├── [unsplit sub-module — C/C++ example]/
│   ├── src/
│   │   ├── core/                          # [Business description]
│   │   ├── network/                       # [Business description]
│   │   └── utils/                         # [Business description]
│   ├── include/
│   │   └── [project]/                     # [Public API header description]
│   ├── tests/                             # [Test coverage scope]
│   └── CMakeLists.txt
├── [notation for oversized src — single module]/
│   ├── src/                               # Core business code covering [X] top-level packages/modules (user/order/payment, etc.)
│   │   # 📄 Full directory structure see: codebase-docs/[project-name]-src-structure.md
│   └── [config file]
├── [split sub-module 1]/                  # [One-line responsibility summary]
│   # 📄 See: codebase-docs/[module-name]-structure.md
```

## 3. Dev Commands (Core)

> ⚠️ All commands are sourced from project documentation. Each command is annotated with its source.
> ⚠️ TS/JS projects: If build / test commands come from multiple sources, they must undergo Step 4-C cross-verification, with verification markers noted in comments.

### Build Commands
```bash
# [command] (Source: [file > section][; cross-verified with CI])
```

### Test Commands
```bash
# [command] (Source: [file > section][; cross-verified with CI])
# Or: Not provided in documentation, please refer to [file] to confirm
```

### Run / Start Commands
```bash
# [command] (Source: [file > section])
# Or: Not provided in documentation, please refer to [file] to confirm
```

## 4. Dev Environment (Brief)

### Prerequisites

<!-- Java -->
- JDK [exact version]
- Maven [version] or Gradle [version]
- [Database, Redis, etc. if required]

<!-- TypeScript / JavaScript -->
- Node.js [exact version] (nvm recommended for version management)
- [npm / yarn / pnpm] [version]

<!-- Python -->
- Python [exact version]
- [pip / Poetry / uv] [version]
- [virtualenv / venv (implicit)]

<!-- C / C++ -->
- [GCC [version] / Clang [version] / MSVC [version]]
- CMake [version] or Make [version]
- [vcpkg / Conan [version]] (if dependency management is used)

### Configuration Notes (Optional)

[Key configuration files and their purposes, e.g., application.yml, .env.example, config.toml; omit this section if no special notes]

## 5. Sub-document Index

> The following sub-documents were auto-generated by this split. **Delete this section if no split occurred.**

| Document | Corresponding Module / Business Domain | Responsibility Summary |
|----------|---------------------------------------|------------------------|
| [module-structure.md](codebase-docs/[module]-structure.md) | [module] | [One-line summary] |
| [project-src-structure.md](codebase-docs/[project]-src-structure.md) | `src/` full structure | [One-line summary] |
````

---

## Sub-document Template (when split is required)

- **YOU MUST use this template for every sub-document and include the "Parent Project" and "Related Main Document" back-links in every sub-document header.**

### TypeScript / JavaScript Specific — Sub-document Simplification Rules

For **TS/JS projects** (including monorepo / workspace structures), sub-documents **only retain** the following two sections:

1. Module responsibility / source structure overview (2–4 sentences)
2. Full directory structure (folders only, each node with business-context comment)

**YOU MUST NOT** generate the following sections in TS/JS sub-documents:

- ❌ "Key Packages / Module Descriptions"
- ❌ "Key Directory Descriptions"
- ❌ Any form of "Key Code Paths" paragraph or table (i.e., sections that provide additional highlighting / emphasis on specific paths)

Rationale: TS/JS project business context is sufficiently expressed through directory tree comments; additional key path descriptions would be redundant. Java / Python / C / C++ sub-documents still follow the full template below.

### Module-level split (Java / Python / C / C++)

````markdown
# [ModuleName] Directory Structure Details

> Parent Project: [MainProjectName]
> Document Location: codebase-docs/[filename].md
> Related Main Document: codebase-structure.md

## Module Responsibility

[2–4 sentences: overall responsibility, exposed capabilities, dependencies on other modules]

## Directory Structure

```
[full expanded tree — folders only, detailed business-context comments]
```

## Key Packages / Module Descriptions

[2–4 most important directories, 1–3 sentences each explaining their concrete business role]
````

### Module-level split (TypeScript / JavaScript)

````markdown
# [ModuleName] Directory Structure Details

> Parent Project: [MainProjectName]
> Document Location: codebase-docs/[filename].md
> Related Main Document: codebase-structure.md

## Module Responsibility

[2–4 sentences: overall responsibility, exposed capabilities, dependencies on other modules]

## Directory Structure

```
[full expanded tree — folders only, detailed business-context comments;
 must follow actual project hierarchy, including git submodule / workspace-pulled business source directories]
```
````

### Single-module src split (Java / Python / C / C++)

````markdown
# [ProjectName] src Directory Structure Details

> Parent Project: [ProjectName]
> Document Location: codebase-docs/[project]-src-structure.md
> Related Main Document: codebase-structure.md

## Source Structure Overview

[2–4 sentences: business scope, top-level directory partitioning logic, overall architectural layering]

## Full Directory Structure

```
[language-appropriate root]/
├── [full tree starting here — folders only, detailed comments]
```

## Key Directory Descriptions

[3–6 most important directories, 1–3 sentences each]
````

### Single-module src split (TypeScript / JavaScript)

````markdown
# [ProjectName] src Directory Structure Details

> Parent Project: [ProjectName]
> Document Location: codebase-docs/[project]-src-structure.md
> Related Main Document: codebase-structure.md

## Source Structure Overview

[2–4 sentences: business scope, top-level directory partitioning logic, overall architectural layering]

## Full Directory Structure

```
[language-appropriate root]/
├── [full tree starting here — folders only, detailed comments;
   must follow actual project hierarchy, including git submodule / workspace-pulled business source directories]
```
````

---

## Output Order

When multiple files are produced, always output them in this order:
1. `codebase-structure.md` (main document)
2. Module sub-documents, in the order they appear in the main doc
3. `[project]-src-structure.md` (src split doc, if any) — always last

---

## Critical Rules (summary)

- **YOU MUST NOT include any source filenames** (`.java`, `.ts`, `.py`, `.cpp`, `.h`, `.c`) anywhere in any directory tree
- **YOU MUST fully expand the primary source tree** at every directory level, unless the split rule applies
- **YOU MUST NOT expand** `resources/`, `assets/`, `static/`, `public/` — one-line summary only
- **YOU MUST expand `include/` (C/C++) at folder level only** — no header filenames
- **YOU MUST write a business-context comment for every folder node** — generic labels alone are not acceptable
- **YOU MUST annotate every dev command with its source** — no undocumented defaults
- **YOU MUST apply the 40-line split threshold exactly** — do not split below, do not skip above
- **YOU MUST run language detection (Step 0) before any other step** — do not assume Java
- **YOU MUST delete all inapplicable tech-stack rows** — never leave unfilled placeholder rows
- **YOU MUST scan all README files across all directories for TS/JS projects** — do not read only the root README
- **YOU MUST check all JSON files (package.json, turbo.json, nx.json, etc.) for TS/JS command definitions** — do not rely on root package.json alone
- **YOU MUST cross-verify TS/JS build and test commands across all sources** (README / `package.json` / orchestration JSON / CI) when multiple writings exist, and prefer CI as the final ground truth
- **YOU MUST expand TS/JS directories according to actual project hierarchy**, including git-pulled / workspace-linked business directories — do not assume template structures
- **YOU MUST NOT generate "Key Packages/Module Descriptions" or "Key Directory Descriptions" sections in TS/JS sub-documents** — these sections are reserved for Java / Python / C / C++ sub-documents only