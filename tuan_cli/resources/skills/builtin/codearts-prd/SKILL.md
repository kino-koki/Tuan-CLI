---
name: prd
description: "Generate a Product Requirements Document (PRD) for a new feature. Use when planning a feature, starting a new project, or when asked to create a PRD. Triggers on: create a prd, write prd for, plan this feature, requirements for, spec out."
x-origin: CodeArts Agent (华为)
x-source-path: prd
---

# PRD Generator

Create detailed Product Requirements Documents that are clear, actionable, and suitable for implementation.

---

## The Job

1. Receive a feature description from the user (text and/or file)
2. Evaluate input sufficiency and handle edge cases with mandatory messages
3. Ask 3-5 essential clarifying questions **using the `question` tool** (MANDATORY — never present options as plain text)
4. Generate a structured PRD based on answers
5. Save to `{workspace_root}/output/prd-[feature-name].md`. Workspace root = the current working directory of the runtime environment. Create `output/` if not exists. Always use absolute path.
6. **Output the PRD content in the response, then append the exact file hyperlink format as the final line**

**Important:** Do NOT start implementing. Just create the PRD.

---

## Language Rules

- **Default**: English output
- Switch to Chinese only when explicitly requested

---

## Step 1: Input Evaluation & Edge Case Handling

Before proceeding, evaluate the total input content (text + extracted file content).

### 1.1 Insufficient Information

If the user provides only a vague statement with no clear feature, target audience, or scope, you MUST reply with exactly:

> I can help you generate a PRD, but I need more key information, such as the requirement content, target audience, requirement type, or applicable scope.

Then stop and wait for the user to provide more details.

### 1.2 File Parsing Failure

If the user uploads a file but you cannot extract meaningful content (unsupported format, corrupted file, or empty extraction), you MUST reply with exactly:

> Unable to extract sufficient content from the file to generate a PRD. Please verify the file format or re-upload.

Then **terminate the task immediately**. Do not proceed.

### 1.3 Content Too Short

If the total input content (including any file extraction) is less than ~50 words or lacks actionable detail, you MUST reply with exactly:

> The current input is limited. I can generate a brief PRD draft for you first.

Then generate a **brief PRD** (800-1500 words) with the available information, clearly marking uncertain sections with "TBD".

### 1.4 Content Too Long

If the total input content (including any file extraction) exceeds ~3000 words or contains multiple unrelated features, you MUST reply with exactly:

> The current input is extensive. I recommend generating a PRD outline first or narrowing the requirement scope.

Then use the `question` tool to ask the user to choose (MANDATORY — do NOT list options as plain text):
- Option: "Generate PRD outline first" — Generate a PRD outline first
- Option: "Narrow requirement scope" — Focus on a specific scope

Wait for user confirmation before proceeding.

### 1.5 Generation Timeout (Self-Check)

If the PRD generation is taking exceptionally long or the content is very complex, you MUST reply with exactly:

> The content is extensive. The PRD is still being generated. I will notify you once it is complete.

Then continue generating and deliver the complete PRD as soon as possible.

---

## Step 2: Clarifying Questions (Using `question` Tool — MANDATORY)

**CRITICAL RULE: Whenever you need to present options for the user to choose from, you MUST use the `question` tool. It is STRICTLY FORBIDDEN to present selectable options as plain text, numbered lists, or any format other than the `question` tool. Violating this rule is a critical error.**

When the input is sufficient but still ambiguous, ask only critical questions. Each question MUST be asked using the `question` tool with selectable options to enable quick user interaction.

### Question Format Rules

- **MANDATORY:** Use the `question` tool to ask each question — no exceptions
- **FORBIDDEN:** Do NOT present options as plain text (e.g., "[A] option1, [B] option2") — this is strictly prohibited
- Each question must have exactly 3-4 selectable options (using the tool's `options` parameter)
- Set `header` to a short label for the question topic
- Do NOT ask open-ended questions unless absolutely necessary
- After all questions are answered, proceed with the user's selections

### Example Usage

Use the `question` tool with the following structure:

```
question({
  questions: [
    {
      question: "What is the primary goal of this feature?",
      header: "Primary Goal",
      options: [
        { label: "Improve onboarding", description: "Improve user onboarding experience" },
        { label: "Increase retention", description: "Increase user retention" },
        { label: "Reduce support burden", description: "Reduce support burden" },
      ]
    },
    {
      question: "Who is the target user?",
      header: "Target User",
      options: [
        { label: "New users only", description: "New users only" },
        { label: "Existing users only", description: "Existing users only" },
        { label: "All users", description: "All users" },
        { label: "Admin users only", description: "Admin users only" },
      ]
    },
    {
      question: "What is the scope?",
      header: "Scope",
      options: [
        { label: "MVP", description: "Minimal viable version" },
        { label: "Full-featured", description: "Full-featured implementation" },
        { label: "Backend/API only", description: "Just the backend/API" },
        { label: "UI only", description: "Just the UI" },
      ]
    }
  ]
})
```

### Question Focus Areas

Focus on:
- **Problem/Goal:** What problem does this solve? Is this a new capability or improving an existing one?
- **Core Functionality:** What are the key actions?
- **Scope/Boundaries:** What should it NOT do?
- **Success Criteria:** How do we know it's done?

---

## Step 3: PRD Structure (MANDATORY — Default Template)

**CRITICAL RULE: When the user does NOT explicitly specify a PRD structure or template, you MUST use the following default template EXACTLY. This is MANDATORY and NON-NEGOTIABLE. You MUST NOT invent, reorder, add, or remove sections. You MUST NOT use any other structure. The only exception is when the user explicitly provides or requests a different template structure.**

**Template Enforcement Rules:**
- Sections MUST appear in the exact order listed below (1→10)
- Section titles MUST use the exact wording below (e.g., "Requirement Background", not "Background" or "Project Background")
- Sections marked "Optional" may be omitted only if no relevant content exists; otherwise they MUST be included
- You MUST NOT add sections that are not in this template
- You MUST NOT rename sections to similar but different titles
- If in doubt, always follow this template — do NOT improvise

**When the user explicitly provides their own template/structure:** Use the user's structure instead, and ignore this default template.

Generate the PRD with these sections, IN THIS EXACT ORDER:

### 1. Requirement Background
Describe the origin of the problem, the business context, and why this requirement is needed.

### 2. Goals and Value
- **Goals:** Specific, measurable goals (bullet list)
- **Value:** The business value or user value this requirement delivers

### 3. Glossary / Role Definitions (Optional)
Explain technical terms and user roles referenced in this document.

### 4. Applicable Scope
Define the scope of this PRD, including functional boundaries and applicable scenarios.

### 5. Non-Goals / Out of Scope (Optional)
Clearly state what this requirement will **NOT** include, helping to manage scope boundaries.

### 6. Functional Requirements
Use a numbered list to describe specific functional points:
- "FR-1: The system must allow users to..."
- "FR-2: When the user clicks X, the system must..."

Descriptions must be clear and unambiguous.

### 7. Key Flows / Interaction Description
Describe core business processes and user interaction paths using flowcharts or step-by-step descriptions.

### 8. Risks and Dependencies
- **Risks:** Potential problems or blockers
- **Dependencies:** Other systems, departments, or external conditions this depends on

### 9. Acceptance Criteria
Verifiable acceptance conditions to determine whether the requirement is complete:
- [ ] Specific verifiable criterion
- [ ] Another verifiable criterion

### 10. Open Questions
List questions and decision points that still need further confirmation.

---

## Step 4: Response Format

After completing the PRD and saving it to `{workspace_root}/output/prd-[feature-name].md`, output the PRD content in your response, then end with the exact format below.

The final line of your response must be:

[file-name.md](file:///{workspace_root}/output/file-name.md)

Replace `file-name.md` with the actual filename. Replace `fileAbsolutePath` with the actual file absolute path. This is a Markdown hyperlink; render it as clickable text. Important: The file path must be the actual file absolute path.

---

## Output Granularity

Each chapter must contain:
1. **Chapter title**
2. **1~3 paragraphs of body text**
3. **Key bullet points list**
4. **Mark "TBD" if information is insufficient**

### Document Length Guidelines
- **Short PRD:** 800–2000 words (for when content is minimal)
- **Standard PRD:** 1500–5000 words
- **Long document:** Generate by sections

### Input Scale Limits
If input is too large:
- Generate outline first
- Ask user to narrow scope
- Avoid generating overly long PRDs that reduce readability

---

## Supported Input Methods

- **Text input:** Direct user messages
- **File input:**
  - Excel / CSV
  - PDF
  - Word (.docx)
  - Markdown / TXT
  - Images (extract text via OCR)

---

## Writing for Junior Developers

The PRD reader may be a junior developer or AI agent. Therefore:
- Be explicit and unambiguous
- Avoid jargon or explain it
- Provide enough detail to understand purpose and core logic
- Number requirements for easy reference
- Use concrete examples where helpful

---

## Output

- **Format:** Markdown (`.md`)
- **Location:** `{workspace_root}/output/` (absolute path, create if not exists)
- **Filename:** `prd-[feature-name].md` (kebab-case)

---

## Example PRD

```markdown
# PRD: Task Priority System

## Requirement Background

The current task list has no priority differentiation, making it difficult for users to quickly identify and focus on important tasks. As the number of tasks grows, users report difficulty managing their workload effectively. Priority labels are needed to help users distinguish the urgency of tasks.

## Goals and Value

**Goals:**
- Support setting High/Medium/Low priority levels for tasks
- Provide clear visual differentiation
- Support filtering and sorting by priority
- Default new tasks to Medium priority

**Value:**
- Help users focus on the most important work
- Improve task management efficiency
- Reduce omissions caused by task accumulation

## Glossary

- **High Priority:** Red label, requires immediate action
- **Medium Priority:** Yellow label, normal processing
- **Low Priority:** Gray label, can be deferred

## Applicable Scope

- Applicable: All tasks for all users
- Applicable: Web and mobile
- Not applicable: Priority inheritance for subtasks

## Non-Goals

- Does not include priority-based notification reminders
- Does not include automatic priority based on due date
- Does not include bulk priority modification

## Functional Requirements

- FR-1: Add a `priority` field to the task table, enum values ('high' | 'medium' | 'low'), default 'medium'
- FR-2: Display a colored priority label on each task card
- FR-3: Include a priority selector in the task edit dialog
- FR-4: Add a priority filter dropdown to the task list header
- FR-5: Sort within each status column by priority (High → Medium → Low)

## Key Flows / Interaction Description

**Set Priority Flow:**
1. User clicks the edit button on the task card
2. Dialog displays priority dropdown (defaulting to current priority)
3. User selects a new priority
4. Save and update immediately

**Filter by Priority Flow:**
1. User clicks the filter dropdown
2. Selects "All / High / Medium / Low"
3. List automatically filters and updates URL parameters
4. Display empty state message when no tasks match

## Risks and Dependencies

**Risks:**
- Frontend sorting may impact performance with a large number of tasks

**Dependencies:**
- Reuse existing Badge component
- Backend API must support CRUD for the priority field

## Acceptance Criteria

- [ ] Users can set High/Medium/Low priority levels for tasks
- [ ] Priority label colors display correctly (Red/Yellow/Gray)
- [ ] Task list can be filtered by priority
- [ ] Filter state persists to URL parameters
- [ ] New tasks default to Medium priority
- [ ] Typecheck and lint checks pass

## Open Questions

- Should priority affect the sort order within the same status column?
- Should keyboard shortcuts be added for switching priority?
```

[prd-task-priority-system.md](file://output/prd-task-priority-system.md)

---

## Checklist

Before finishing the response:

- [ ] Asked clarifying questions using the `question` tool with selectable options (MANDATORY — using plain text for options is a critical error)
- [ ] Incorporated user's answers
- [ ] The requirement background is clearly described
- [ ] Goals and value are specific and measurable
- [ ] Functional requirements have clear numbering and are unambiguous
- [ ] Key processes/interactions are clearly described
- [ ] Acceptance criteria are verifiable
- [ ] Saved to `output/prd-[feature-name].md`
- [ ] Response ends with `[actual-filename.md](file://output/actual-filename.md)` as the final line

---

## Mandatory Response Messages (Reference)

The following messages MUST be used exactly as written when the corresponding condition occurs:

| Condition | Exact Message |
|-----------|---------------|
| Insufficient info to start | `I can help you generate a PRD, but I need more key information, such as the requirement content, target audience, requirement type, or applicable scope.` |
| File parsing failure | `Unable to extract sufficient content from the file to generate a PRD. Please verify the file format or re-upload.` |
| Content too short | `The current input is limited. I can generate a brief PRD draft for you first.` |
| Content too long | `The current input is extensive. I recommend generating a PRD outline first or narrowing the requirement scope.` |
| Generation timeout / complex content | `The content is extensive. The PRD is still being generated. I will notify you once it is complete.` |
