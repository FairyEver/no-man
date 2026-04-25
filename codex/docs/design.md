# Unattended Codex Design

## Scope

This plugin targets Codex only.

Do not hide Claude Code compatibility inside this plugin. If a Claude Code version is needed later, create a sibling plugin such as `unattended-claude-code`.

## Repository placement

This plugin should live under the No Man repository's Codex runner directory. It is infrastructure for Codex itself, not product business code.

Recommended layout:

```text
/Users/liyang/Documents/code/github/no-man/codex/  # Codex plugin source workspace
~/.codex/plugins/                                  # installed/cache/runtime plugins
```

Installation can be handled by symlinking `no-man/codex` into the Codex plugin marketplace flow.

## User flow

The natural flow should be conversational:

```text
User: 先和任意 AI 讨论任务，并生成 docs/xxx-plan.md。

User: 初始化无人值守模式。
Codex: creates .ai-unattended/tasks/<task>.task.md

User: 把刚刚的 docs/xxx-plan.md 落实到无人值守模板里。
Codex: merges the existing Markdown into the task template, but does not execute.

User: 继续调整模板约束。
Codex: updates the task template only.

User: 确认，准备 run。
Codex: prepares .ai-runs/<run-id>/ and shows a summary.

User: 确认，开始无人值守。
Codex: starts the run.
```

CLI commands exist for implementation and debugging, but the user should not need to memorize them.

## Why task templates come before runs

The task template is editable intent. The run directory is executable state.

```text
.ai-unattended/tasks/<task>.task.md  # user/AI editable
.ai-runs/<run-id>/                   # immutable-ish runtime state
```

This separation lets the user refine the work with any AI before creating a formal run.

## Markdown-to-template merge

The plugin should assume the first useful artifact may be a normal Markdown file created outside the plugin. Merging that file into the unattended template is a reasoning task, not a copy operation.

The merge should extract:

- background and goal
- non-goals
- allowed and forbidden edit scope
- phase breakdown
- verification commands
- risk budget
- blocked/deferred policy
- expected final reports

If the user gives both paths, use them directly. If the user gives only one path or says "刚刚那个文件", Codex should search recent likely Markdown files and the latest `.ai-unattended/tasks/*.task.md`; ask only when multiple plausible choices remain.

After merging, Codex must stop and ask the user to confirm the template before preparing or starting a run.

Current MVP support:

```bash
unattended_codex.py merge <source-md> <task-file>
```

The command performs a conservative draft merge: record the source document, fill obvious template sections from matching Markdown headings, and create a backup before writing. It is not a substitute for Codex reviewing the source document and confirming the final template with the user.

## Start execution contract

When the user explicitly starts unattended mode, Codex should:

- read `.ai-runs/<run-id>/input/task.md`, not chat history
- inspect git status
- preserve the current working tree according to the task's git policy
- create the configured work branch
- execute phase by phase
- commit after each major phase when commits are allowed
- write checkpoints to `state/checkpoints.ndjson`
- keep heartbeat and progress current
- mark repeatedly failing work as blocked and continue
- mark work requiring disabled capabilities as deferred
- run gates at the end
- generate the completion report and user review checklist
- make a final commit for reports and state

## Hook strategy

Version 0.1 intentionally ships with no active hooks:

```json
{ "hooks": {} }
```

Reason: always-on hooks can become noisy and block unrelated conversations. The installed `planning-with-files` hooks already demonstrate the failure mode: when a project root has `task_plan.md`, the Stop hook blocks completion and asks Codex to continue the plan.

Unattended Codex should only add hooks when they can be scoped to an active run.

Future hook requirements:

- A hook must check `.ai-runs/<run-id>/manifest.yml` before doing anything.
- A hook must not trigger from generic root files such as `task_plan.md`.
- A hook must not block conversation stop unless the active run explicitly says it owns the session.
- A hook must write any decision to `state/*.ndjson` or `logs/`.

## Minimal future hooks

The first useful hook set should be:

| Hook | Purpose |
|---|---|
| SessionStart | Offer to resume stale active run |
| UserPromptSubmit | Detect phrases like "恢复无人值守" and load run context |
| PreToolUse | If active run exists, verify command is allowed by risk budget |
| PostToolUse | Record command result summary |
| Stop | If active run is running and not finalized, require checkpoint before final response |

Stop hook is the riskiest. Implement it last.

## Runtime files

Each run owns:

```text
.ai-runs/<run-id>/
  manifest.yml
  prompts/
  input/
  state/
  reports/
  logs/
  artifacts/
  tmp/
```

`manifest.yml` is the control plane. `state/*.ndjson` is machine-readable append-only state. `reports/*.md` is user-readable output.

## Current script

`scripts/unattended_codex.py` supports:

```bash
init <task-slug>
merge <source-md> <task-file>
validate <task-file>
prepare <task-file>
start <run-dir>
resume <run-dir>
finalize <run-dir>
status <run-dir>
```

Still missing by design in v0.1:

- active scoped hooks
- command execution wrappers for every gate/tool call
- full git reconciliation across interrupted sessions
- background daemon execution

The current CLI prepares durable state and prompts; Codex still performs the actual code changes in the foreground session.
