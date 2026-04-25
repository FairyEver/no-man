---
name: unattended-codex
description: Use this skill whenever the user mentions 无人值守模式, unattended development, autonomous Codex execution, resumable AI coding, task templates for long-running work, or asks Codex to prepare/start/resume a self-managed development run. This skill is Codex-specific and should create or use a .ai-runs workspace instead of scattering planning files in the project root.
---

# Unattended Codex

Use this skill to turn a large development request into a Codex-specific unattended run. The user should be able to drive the whole flow in natural language.

## Core idea

Do not start by writing a huge prompt. Start by creating a task template. The user may already have a separate Markdown plan/spec created before this plugin is involved; merge that document into the task template instead of asking the user to restate everything. After the template is confirmed, prepare a run workspace.

The run workspace is the durable memory:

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

Avoid root-level `task_plan.md`, `progress.md`, or `findings.md`; those names can trigger unrelated planning hooks.

## User-facing flow

Prefer natural language over exposing commands.

1. If the user asks to initialize unattended mode, create a task template first.
2. If the user references an existing Markdown plan/spec, locate it when possible and merge its content into the template.
3. If the paths are ambiguous, ask a short clarifying question; otherwise proceed.
4. Fill or update the template; do not execute code yet.
5. Let the user revise the template through normal conversation.
6. Prepare the run workspace from the confirmed template.
7. Show a short confirmation summary: goal, scope, risk budget, gates, git policy.
8. Start only after the user explicitly says to start unattended mode.
9. For resume requests, locate the run directory and restore state from `manifest.yml`.

## Script usage

Use the bundled script when available:

```bash
python3 <plugin>/scripts/unattended_codex.py init <task-slug> --project-root <repo>
python3 <plugin>/scripts/unattended_codex.py merge <source-md> <task-file> --project-root <repo>
python3 <plugin>/scripts/unattended_codex.py validate <task-file> --project-root <repo>
python3 <plugin>/scripts/unattended_codex.py prepare <task-file> --project-root <repo>
python3 <plugin>/scripts/unattended_codex.py start <run-dir> --project-root <repo>
python3 <plugin>/scripts/unattended_codex.py resume <run-dir> --project-root <repo>
python3 <plugin>/scripts/unattended_codex.py finalize <run-dir> --project-root <repo>
python3 <plugin>/scripts/unattended_codex.py status <run-dir>
```

These commands are implementation details. Do not make the user memorize them unless they ask for CLI usage.

`merge` is a drafting helper. It records the source Markdown and fills obvious sections when headings match; Codex should still read the source document and refine the template before asking the user to confirm.

## Preparation checklist

Before preparing a run, make sure the template identifies:

- Goal
- Upstream Markdown plan/spec or source documents
- Allowed edit paths
- Forbidden edit paths
- Verification commands
- Git policy
- Risk budget
- Blocked/deferred policy
- Expected final reports

## Risk budget

Treat these as explicit switches:

```yaml
risk_budget:
  allow_dependency_install: false
  allow_schema_migration: false
  allow_destructive_file_ops: false
  allow_dev_server: false
  allow_gui_smoke_test: false
  allow_network_access: false
  allow_commit: true
  allow_push: false
```

If a task requires a disabled capability, mark it deferred instead of guessing.

## Hook policy

For v0.1, do not install active global hooks. Hooks should only be added once they can be scoped to an active `.ai-runs/<run-id>` workspace.

Future hooks should support:

- `on_run_start`
- `before_task`
- `after_task_success`
- `after_task_failure`
- `on_resume`
- `on_finalize`

Never create hooks that block every Codex conversation just because a generic root file exists.

## Execution policy

When unattended execution starts:

- Use `start` to initialize git/run state when available.
- Read the task snapshot from `.ai-runs/<run-id>/input/task.md`; do not rely on chat history.
- Inspect git status before editing.
- Preserve user changes and create a dedicated work branch.
- Follow `git.pre_run_snapshot`: `require_clean`, `stash_dirty`, or `commit_dirty`.
- Commit after each major phase when commits are allowed.
- Append every checkpoint to `state/checkpoints.ndjson`.
- Update `state/heartbeat.json` and `state/PROGRESS.md` before and after significant work.
- If a task needs a disabled capability, mark it deferred.
- If a task repeatedly fails, mark it blocked and continue with the remaining tasks.
- Use `finalize` after completing the work to write final reports and close the run state.

## Completion

An unattended run is not done until it has:

- `state/PROGRESS.md`
- `reports/COMPLETION-REPORT.md`
- a clear status: `completed` or `completed_with_issues`
- commit/checkpoint summary when commits are allowed
- a list of deferred tasks
- a user review checklist
- a rollback guide
