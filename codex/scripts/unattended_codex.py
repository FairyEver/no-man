#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
from pathlib import Path


IGNORED_MARKDOWN_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".ai-runs",
    ".ai-unattended",
    "node_modules",
    "dist",
    "build",
    ".next",
    ".nuxt",
    ".venv",
    "venv",
}


def slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = re.sub(r"-{2,}", "-", value).strip("-")
    if not value:
        raise SystemExit("task slug must contain at least one letter or number")
    return value


def now_stamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def iso_now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def project_root_from_arg(value: str | None) -> Path:
    return Path(value).expanduser().resolve() if value else Path.cwd().resolve()


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def append_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)


def append_jsonl(path: Path, payload: dict[str, object]) -> None:
    append_text(path, json.dumps(payload, ensure_ascii=False) + "\n")


def resolve_path(value: str, root: Path) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = root / path
    return path.resolve()


def yaml_double_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def read_frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end == -1:
        return {}
    payload: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" not in line or line.startswith(" "):
            continue
        key, value = line.split(":", 1)
        payload[key.strip()] = value.strip().strip('"').strip("'")
    return payload


def parse_scalar(value: str) -> object:
    value = value.strip()
    if value in {"null", "Null", "NULL", "~"}:
        return None
    if value.lower() == "true":
        return True
    if value.lower() == "false":
        return False
    if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
        return value[1:-1]
    return value


def parse_simple_yaml(text: str) -> dict[str, object]:
    result: dict[str, object] = {}
    stack: list[tuple[int, dict[str, object]]] = [(-1, result)]
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        if raw_line.strip().startswith("- "):
            continue
        if ":" not in raw_line:
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        key, raw_value = raw_line.strip().split(":", 1)
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        value = raw_value.strip()
        if not value:
            child: dict[str, object] = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = parse_scalar(value)
    return result


def frontmatter_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return ""
    end = text.find("\n---", 4)
    if end == -1:
        return ""
    return text[4:end]


def read_task_config(path: Path) -> dict[str, object]:
    return parse_simple_yaml(frontmatter_text(path))


def read_manifest_config(path: Path) -> dict[str, object]:
    return parse_simple_yaml(path.read_text(encoding="utf-8"))


def nested_get(data: dict[str, object], path: str) -> object:
    current: object = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def nested_has(data: dict[str, object], path: str) -> bool:
    current: object = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    return True


def value_is_placeholder(value: object) -> bool:
    if value is None:
        return False
    if not isinstance(value, str):
        return False
    markers = ["[填写", "[说明", "[目标", "[这次明确", "[验收标准", "[风险点", "[resolve"]
    return not value.strip() or any(marker in value for marker in markers)


def is_placeholder_block(value: str) -> bool:
    stripped = value.strip()
    if not stripped:
        return True
    markers = ["[填写", "[说明", "[目标", "[这次明确", "[验收标准", "[风险点"]
    return any(marker in stripped for marker in markers)


def first_markdown_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        match = re.match(r"^#\s+(.+?)\s*$", line)
        if match:
            return match.group(1).strip()
    return fallback


def update_frontmatter_value(text: str, key: str, value: str) -> str:
    if not text.startswith("---\n"):
        return text
    end = text.find("\n---", 4)
    if end == -1:
        return text
    frontmatter = text[:end]
    rest = text[end:]
    pattern = re.compile(rf"^({re.escape(key)}:\s*).*$", re.MULTILINE)
    if pattern.search(frontmatter):
        frontmatter = pattern.sub(lambda match: f"{match.group(1)}{value}", frontmatter)
    return frontmatter + rest


def section_body(text: str, heading: str) -> str | None:
    pattern = re.compile(
        rf"^## {re.escape(heading)}\s*\n(?P<body>.*?)(?=^## |\Z)",
        re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    return match.group("body") if match else None


def replace_section(text: str, heading: str, body: str, *, overwrite: bool) -> str:
    current = section_body(text, heading)
    if current is None:
        return text
    if not overwrite and not is_placeholder_block(current):
        return text
    pattern = re.compile(
        rf"(^## {re.escape(heading)}\s*\n)(?P<body>.*?)(?=^## |\Z)",
        re.MULTILINE | re.DOTALL,
    )
    normalized_body = body.strip() + "\n\n"
    return pattern.sub(lambda match: f"{match.group(1)}\n{normalized_body}", text, count=1)


def markdown_sections(text: str) -> list[tuple[str, str]]:
    matches = list(re.finditer(r"^(#{1,3})\s+(.+?)\s*$", text, re.MULTILINE))
    sections: list[tuple[str, str]] = []
    if not matches:
        stripped = text.strip()
        return [("全文", stripped)] if stripped else []
    preface = text[: matches[0].start()].strip()
    if preface:
        sections.append(("前言", preface))
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        title = match.group(2).strip()
        body = text[start:end].strip()
        if body:
            sections.append((title, body))
    return sections


def normalize_heading(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r"^[0-9一二三四五六七八九十]+[\.、\s-]*", "", value)
    return value


def find_section_content(sections: list[tuple[str, str]], keywords: list[str]) -> str | None:
    matched: list[str] = []
    for heading, body in sections:
        normalized = normalize_heading(heading)
        if any(keyword in normalized for keyword in keywords):
            matched.append(body.strip())
    return "\n\n".join(matched) if matched else None


def markdown_candidates(root: Path) -> list[Path]:
    candidates: list[Path] = []
    for path in root.rglob("*.md"):
        if any(part in IGNORED_MARKDOWN_DIRS for part in path.parts):
            continue
        if path.name.endswith(".task.md"):
            continue
        if path.is_file():
            candidates.append(path)
    return sorted(candidates, key=lambda item: item.stat().st_mtime, reverse=True)


def latest_task_template(root: Path) -> Path:
    task_dir = root / ".ai-unattended" / "tasks"
    candidates = sorted(task_dir.glob("*.task.md"), key=lambda item: item.stat().st_mtime, reverse=True)
    if not candidates:
        raise SystemExit(f"no task template found under: {task_dir}")
    return candidates[0].resolve()


def latest_source_markdown(root: Path) -> Path:
    candidates = markdown_candidates(root)
    if not candidates:
        raise SystemExit(f"no source markdown found under: {root}")
    return candidates[0].resolve()


def latest_run(root: Path) -> Path:
    runs_dir = root / ".ai-runs"
    candidates = [path for path in runs_dir.iterdir() if path.is_dir()] if runs_dir.exists() else []
    candidates = sorted(candidates, key=lambda item: item.stat().st_mtime, reverse=True)
    if not candidates:
        raise SystemExit(f"no run directory found under: {runs_dir}")
    return candidates[0].resolve()


def validate_task_file(task_file: Path) -> tuple[list[str], list[str]]:
    if not task_file.exists():
        return [f"task file not found: {task_file}"], []

    text = task_file.read_text(encoding="utf-8")
    config = read_task_config(task_file)
    issues: list[str] = []
    warnings: list[str] = []

    required_fields = [
        "task_id",
        "title",
        "project_root",
        "git.work_branch",
        "git.commit_policy",
        "git.pre_run_snapshot",
        "risk_budget.allow_commit",
        "risk_budget.allow_push",
        "limits.max_task_attempts",
        "gates.typecheck",
        "gates.test",
        "gates.lint",
        "gates.build",
    ]
    for field in required_fields:
        value = nested_get(config, field)
        if not nested_has(config, field):
            issues.append(f"missing required field: {field}")
        elif value_is_placeholder(value):
            issues.append(f"field still contains placeholder: {field}")

    for heading in [
        "1. 背景",
        "2. 目标",
        "5. 允许修改范围",
        "6. 禁止修改范围",
        "7. 任务拆分要求",
        "8. 验收标准",
        "10. Blocked 策略",
        "11. 最终产物",
    ]:
        body = section_body(text, heading)
        if body is None:
            issues.append(f"missing section: {heading}")
        elif is_placeholder_block(body):
            issues.append(f"section still contains placeholder: {heading}")

    gate_values = [
        nested_get(config, "gates.typecheck"),
        nested_get(config, "gates.test"),
        nested_get(config, "gates.lint"),
        nested_get(config, "gates.build"),
    ]
    explicit_gates = [value for value in gate_values if isinstance(value, str) and value.strip().lower() not in {"", "null"}]
    if not explicit_gates:
        warnings.append("all gates are null or empty; final verification will rely on manual review")

    if nested_get(config, "risk_budget.allow_push") is True:
        warnings.append("allow_push is true; unattended runs should usually avoid pushing")

    snapshot_policy = nested_get(config, "git.pre_run_snapshot")
    if snapshot_policy not in {"require_clean", "stash_dirty", "commit_dirty"}:
        issues.append("git.pre_run_snapshot must be one of: require_clean, stash_dirty, commit_dirty")

    return issues, warnings


def print_validation(task_file: Path, issues: list[str], warnings: list[str]) -> None:
    print(f"task: {task_file}")
    if not issues and not warnings:
        print("status: valid")
        return
    if issues:
        print("issues:")
        for issue in issues:
            print(f"- {issue}")
    if warnings:
        print("warnings:")
        for warning in warnings:
            print(f"- {warning}")


def set_top_level_yaml_value(text: str, key: str, value: object) -> str:
    serialized = "null" if value is None else str(value)
    pattern = re.compile(rf"^({re.escape(key)}:\s*).*$", re.MULTILINE)
    if pattern.search(text):
        return pattern.sub(lambda match: f"{match.group(1)}{serialized}", text, count=1)
    return text


def set_nested_yaml_value(text: str, section: str, key: str, value: object) -> str:
    serialized = "null" if value is None else str(value)
    pattern = re.compile(
        rf"(^{re.escape(section)}:\s*\n(?:^  .*\n)*?^  {re.escape(key)}:\s*).*$",
        re.MULTILINE,
    )
    if pattern.search(text):
        return pattern.sub(lambda match: f"{match.group(1)}{serialized}", text, count=1)
    return text


def update_manifest(run_dir: Path, *, status: str | None = None, phase: str | None = None, current_task: str | None = None, git_updates: dict[str, object] | None = None) -> None:
    manifest_path = run_dir / "manifest.yml"
    text = manifest_path.read_text(encoding="utf-8")
    text = set_top_level_yaml_value(text, "updated_at", iso_now())
    if status is not None:
        text = set_top_level_yaml_value(text, "status", status)
    if phase is not None:
        text = set_top_level_yaml_value(text, "phase", phase)
    if current_task is not None:
        text = set_top_level_yaml_value(text, "current_task", current_task)
    for key, value in (git_updates or {}).items():
        text = set_nested_yaml_value(text, "git", key, value)
    write_text(manifest_path, text)


def write_heartbeat(run_dir: Path, status: str, **extra: object) -> None:
    payload = {"status": status, "updated_at": iso_now(), **extra}
    write_text(run_dir / "state" / "heartbeat.json", json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def run_git(root: Path, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=check,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def require_git_root(root: Path) -> Path:
    result = run_git(root, ["rev-parse", "--show-toplevel"])
    git_root = Path(result.stdout.strip()).resolve()
    if git_root != root.resolve():
        raise SystemExit(f"project root must be the git root: expected {git_root}, got {root}")
    return git_root


def git_output(root: Path, args: list[str]) -> str:
    return run_git(root, args).stdout.strip()


def git_has_changes(root: Path) -> bool:
    return bool(git_output(root, ["status", "--porcelain"]))


def git_changed_paths(root: Path) -> list[str]:
    paths: list[str] = []
    for line in git_output(root, ["status", "--porcelain"]).splitlines():
        if not line:
            continue
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        paths.append(path)
    return paths


def is_unattended_state_path(path: str) -> bool:
    return path.startswith(".ai-runs/") or path.startswith(".ai-unattended/")


def branch_exists(root: Path, branch: str) -> bool:
    result = run_git(root, ["rev-parse", "--verify", "--quiet", branch], check=False)
    return result.returncode == 0


def resolve_run_dir(value: str | None, root: Path) -> Path:
    return resolve_path(value, root) if value else latest_run(root)


def project_root_for_run(run_dir: Path, fallback: Path) -> Path:
    manifest_path = run_dir / "manifest.yml"
    config = read_manifest_config(manifest_path)
    project_root = config.get("project_root")
    return Path(str(project_root)).expanduser().resolve() if project_root else fallback.resolve()


def task_template(task_slug: str, project_root: Path) -> str:
    task_id = slugify(task_slug)
    return f"""---
schema_version: 1
task_id: {task_id}
title: "[填写任务标题]"
project_root: {project_root}

mode: unattended
language: zh-CN

git:
  base_branch: "[填写当前基线分支]"
  work_branch: codex/unattended-{task_id}
  commit_policy: commit_per_task
  pre_run_snapshot: require_clean
  push_allowed: false

risk_budget:
  allow_dependency_install: false
  allow_schema_migration: false
  allow_destructive_file_ops: false
  allow_dev_server: false
  allow_gui_smoke_test: false
  allow_network_access: false
  allow_commit: true
  allow_push: false

limits:
  max_task_attempts: 3
  max_audit_rounds: 10
  heartbeat_interval_seconds: 60

gates:
  typecheck: "[填写类型检查命令，缺失则写 null]"
  test: "[填写测试命令，缺失则写 null]"
  lint: "[填写 lint 命令，缺失则写 null]"
  build: "[填写构建命令，缺失则写 null]"
---

# 无人值守任务模板

## 1. 背景

[说明为什么要做这件事。]

## 2. 目标

- [目标 1]
- [目标 2]
- [目标 3]

## 3. 非目标

- [这次明确不做什么]

## 4. 输入文档

- 上游任务 Markdown: `[填写路径，例如 docs/xxx-plan.md；没有则写 null]`
- SPEC: `[填写路径；没有则写 null]`
- 项目约束: `[填写路径，例如 AGENTS.md]`
- 其他参考: `[填写路径；没有则写 null]`

## 4.1 上游 Markdown 合并摘要

[如果本模板来自已有 Markdown，在这里概括：原始文档的核心诉求、已采纳内容、未采纳内容和原因。]

## 5. 允许修改范围

- `[填写目录或文件]`

## 6. 禁止修改范围

- `[填写目录或文件]`

## 7. 任务拆分要求

[说明希望如何拆 Phase、拆原子任务。]

## 8. 验收标准

- [验收标准 1]
- [验收标准 2]

## 9. 风险点

- [风险点 1]
- [风险点 2]

## 10. Blocked 策略

单任务失败 3 次后标记 blocked，写入报告，继续后续任务。需要被禁用能力支持的任务应 deferred，不要硬做。

## 11. 最终产物

- `reports/COMPLETION-REPORT.md`
- `reports/SELF-AUDIT.md`
- `reports/FOLLOW-UP-PLAN.md`
- `state/PROGRESS.md`
"""


def init(args: argparse.Namespace) -> None:
    root = project_root_from_arg(args.project_root)
    task_id = slugify(args.task_slug)
    task_file = root / ".ai-unattended" / "tasks" / f"{task_id}.task.md"
    if task_file.exists() and not args.force:
        raise SystemExit(f"task template already exists: {task_file}")
    write_text(task_file, task_template(task_id, root))
    print(task_file)


def merged_template_text(task_text: str, source_file: Path, source_text: str, *, overwrite: bool) -> str:
    title = first_markdown_title(source_text, source_file.stem)
    sections = markdown_sections(source_text)
    merged_at = iso_now()

    if '"[填写任务标题]"' in task_text:
        task_text = update_frontmatter_value(task_text, "title", yaml_double_quote(title))

    input_docs = f"""- 上游任务 Markdown: `{source_file}`
- SPEC: `[填写路径；没有则写 null]`
- 项目约束: `[填写路径，例如 AGENTS.md]`
- 其他参考: `[填写路径；没有则写 null]`"""
    task_text = replace_section(task_text, "4. 输入文档", input_docs, overwrite=True)

    merge_summary = f"""- 来源: `{source_file}`
- 来源标题: {title}
- 合并时间: {merged_at}
- 合并状态: draft_merge
- 说明: 已根据常见 Markdown 标题试填模板章节；请继续由 Codex 和用户确认目标、范围、验收标准、风险预算和 gates。"""
    task_text = replace_section(task_text, "4.1 上游 Markdown 合并摘要", merge_summary, overwrite=True)

    mappings = [
        ("1. 背景", ["背景", "现状", "问题", "原因", "context"]),
        ("2. 目标", ["目标", "目的", "需求", "要做", "交付", "goal"]),
        ("3. 非目标", ["非目标", "不做", "排除", "暂不", "out of scope"]),
        ("5. 允许修改范围", ["允许修改", "修改范围", "涉及文件", "涉及目录", "scope"]),
        ("6. 禁止修改范围", ["禁止修改", "不能修改", "不要改", "禁改", "forbidden"]),
        ("7. 任务拆分要求", ["任务", "步骤", "阶段", "计划", "实施", "phase"]),
        ("8. 验收标准", ["验收", "测试", "验证", "检查", "acceptance"]),
        ("9. 风险点", ["风险", "注意", "隐患", "risk"]),
    ]
    for heading, keywords in mappings:
        content = find_section_content(sections, keywords)
        if content:
            task_text = replace_section(task_text, heading, content, overwrite=overwrite)

    return task_text


def merge(args: argparse.Namespace) -> None:
    root = project_root_from_arg(args.project_root)
    source_file: Path
    task_file: Path

    first_arg = args.source_md
    second_arg = args.task_file
    if first_arg and first_arg.endswith(".task.md") and not second_arg:
        task_file = resolve_path(first_arg, root)
        source_file = latest_source_markdown(root)
    else:
        source_file = resolve_path(first_arg, root) if first_arg else latest_source_markdown(root)
        task_file = resolve_path(second_arg, root) if second_arg else latest_task_template(root)

    if not source_file.exists():
        raise SystemExit(f"source markdown not found: {source_file}")
    if not task_file.exists():
        raise SystemExit(f"task template not found: {task_file}")
    if source_file == task_file:
        raise SystemExit("source markdown and task template must be different files")

    source_text = source_file.read_text(encoding="utf-8")
    task_text = task_file.read_text(encoding="utf-8")
    merged_text = merged_template_text(task_text, source_file, source_text, overwrite=args.overwrite)

    if args.dry_run:
        print(merged_text)
        return

    if args.backup:
        backup_file = task_file.with_suffix(task_file.suffix + f".bak-{now_stamp()}")
        shutil.copyfile(task_file, backup_file)
    write_text(task_file, merged_text)
    print(task_file)


def validate(args: argparse.Namespace) -> None:
    root = project_root_from_arg(args.project_root)
    task_file = resolve_path(args.task_file, root) if args.task_file else latest_task_template(root)
    issues, warnings = validate_task_file(task_file)
    if args.json:
        print(json.dumps({"task": str(task_file), "issues": issues, "warnings": warnings}, ensure_ascii=False, indent=2))
    else:
        print_validation(task_file, issues, warnings)
    if issues:
        raise SystemExit(1)


def manifest(run_id: str, task_file: Path, root: Path, meta: dict[str, object]) -> str:
    title = str(meta.get("title") or "[未命名任务]")
    task_id = str(meta.get("task_id") or run_id)
    git_meta = meta.get("git") if isinstance(meta.get("git"), dict) else {}
    work_branch = str(git_meta.get("work_branch") or f"codex/unattended-{task_id}") if isinstance(git_meta, dict) else f"codex/unattended-{task_id}"
    commit_policy = str(git_meta.get("commit_policy") or "commit_per_task") if isinstance(git_meta, dict) else "commit_per_task"
    push_allowed = str(git_meta.get("push_allowed") or "false").lower() if isinstance(git_meta, dict) else "false"
    return f"""schema_version: 1
mode: unattended
runtime: codex
run_id: {run_id}
task_id: {task_id}
title: {yaml_double_quote(title)}
project_root: {root}
created_at: {iso_now()}
updated_at: {iso_now()}

status: prepared
phase: ready
current_task: null

source_task_template: {task_file}

git:
  base_branch: "[resolve during start]"
  work_branch: {work_branch}
  base_commit: "[resolve during start]"
  head_commit: null
  commit_policy: {commit_policy}
  push_allowed: {push_allowed}

state:
  progress: state/PROGRESS.md
  heartbeat: state/heartbeat.json
  decisions: state/decisions.ndjson
  blocked: state/blocked.ndjson
  checkpoints: state/checkpoints.ndjson

reports:
  completion: reports/COMPLETION-REPORT.md
  self_audit: reports/SELF-AUDIT.md
  follow_up: reports/FOLLOW-UP-PLAN.md
"""


def start_prompt(run_id: str) -> str:
    return f"""# START-PROMPT

You are running an unattended Codex development task.

Run directory: `.ai-runs/{run_id}`

Read `manifest.yml`, `input/task.md`, and `state/PROGRESS.md` first. Do not rely on chat history. Execute only within the risk budget described by the task template and manifest.

Core rules:

1. Do not push.
2. Do not modify the input task snapshot.
3. Keep state in the run directory.
4. Inspect git status and preserve the current working tree before editing.
5. Create or switch to the configured unattended work branch.
6. Update heartbeat and progress before and after each task.
7. Commit after each major phase according to manifest git policy.
8. Append every commit checkpoint to `state/checkpoints.ndjson`.
9. Mark blocked work and continue when the task policy allows it.
10. Mark work deferred when it needs a disabled capability.
11. Finish with reports/COMPLETION-REPORT.md and a user review checklist.
"""


def resume_prompt(run_id: str) -> str:
    return f"""# RESUME-PROMPT

Resume unattended Codex run `.ai-runs/{run_id}`.

Read `manifest.yml`, `state/heartbeat.json`, `state/PROGRESS.md`, and git status. Reconcile git commits with checkpoints before doing new work. Append a recovery entry to `logs/recovery.log` and `reports/COMPLETION-REPORT.md`.
"""


def prepare(args: argparse.Namespace) -> None:
    root = project_root_from_arg(args.project_root)
    task_file = Path(args.task_file).expanduser().resolve()
    if not task_file.exists():
        raise SystemExit(f"task file not found: {task_file}")
    issues, warnings = validate_task_file(task_file)
    if warnings:
        for warning in warnings:
            print(f"warning: {warning}")
    if issues and not args.allow_incomplete:
        print_validation(task_file, issues, warnings)
        raise SystemExit("task template is incomplete; pass --allow-incomplete only for debugging")

    meta = read_task_config(task_file)
    task_id = slugify(str(meta.get("task_id") or task_file.stem.replace(".task", "")))
    run_id = f"{task_id}-{now_stamp()}"
    run_dir = root / ".ai-runs" / run_id
    if run_dir.exists():
        raise SystemExit(f"run directory already exists: {run_dir}")

    for subdir in [
        "prompts",
        "input",
        "state",
        "reports",
        "logs",
        "artifacts/patches",
        "artifacts/diff-stats",
        "tmp",
    ]:
        (run_dir / subdir).mkdir(parents=True, exist_ok=True)

    shutil.copyfile(task_file, run_dir / "input" / "task.md")
    write_text(run_dir / "manifest.yml", manifest(run_id, task_file, root, meta))
    write_text(run_dir / "prompts" / "START-PROMPT.md", start_prompt(run_id))
    write_text(run_dir / "prompts" / "RESUME-PROMPT.md", resume_prompt(run_id))
    write_text(run_dir / "state" / "PROGRESS.md", f"# Progress\n\n- status: prepared\n- run_id: {run_id}\n")
    write_text(
        run_dir / "state" / "heartbeat.json",
        json.dumps({"status": "prepared", "run_id": run_id, "updated_at": iso_now()}, ensure_ascii=False, indent=2) + "\n",
    )
    write_text(run_dir / "state" / "decisions.ndjson", "")
    write_text(run_dir / "state" / "blocked.ndjson", "")
    write_text(run_dir / "state" / "checkpoints.ndjson", "")
    write_text(run_dir / "reports" / "COMPLETION-REPORT.md", f"# Completion Report\n\nRun: `{run_id}`\n")
    print(run_dir)


def start(args: argparse.Namespace) -> None:
    root = project_root_from_arg(args.project_root)
    run_dir = resolve_run_dir(args.run_dir, root)
    manifest_path = run_dir / "manifest.yml"
    if not manifest_path.exists():
        raise SystemExit(f"manifest not found: {manifest_path}")

    root = project_root_for_run(run_dir, root)
    require_git_root(root)
    config = read_manifest_config(manifest_path)
    status_value = str(config.get("status") or "")
    if status_value not in {"prepared", "paused", "resumable"} and not args.force:
        raise SystemExit(f"run status must be prepared/paused/resumable before start, got: {status_value}")

    task_file = run_dir / "input" / "task.md"
    issues, warnings = validate_task_file(task_file)
    if warnings:
        for warning in warnings:
            print(f"warning: {warning}")
    if issues and not args.allow_incomplete:
        print_validation(task_file, issues, warnings)
        raise SystemExit("run task snapshot is incomplete; pass --allow-incomplete only for debugging")

    git_config = config.get("git") if isinstance(config.get("git"), dict) else {}
    work_branch = str(git_config.get("work_branch") or f"codex/unattended-{config.get('task_id', 'run')}") if isinstance(git_config, dict) else "codex/unattended-run"
    base_branch = git_output(root, ["branch", "--show-current"]) or "detached"
    base_commit = git_output(root, ["rev-parse", "HEAD"])

    task_config = read_task_config(task_file)
    snapshot_policy = nested_get(task_config, "git.pre_run_snapshot")
    snapshot_mode = args.snapshot_mode
    if snapshot_mode is None:
        snapshot_mode = {
            "require_clean": "refuse",
            "stash_dirty": "stash",
            "commit_dirty": "commit",
        }.get(str(snapshot_policy), "refuse")
    changed_paths = git_changed_paths(root)
    outside_state_paths = [path for path in changed_paths if not is_unattended_state_path(path)]
    if outside_state_paths:
        if snapshot_mode == "refuse":
            paths = "\n".join(f"- {path}" for path in outside_state_paths[:20])
            raise SystemExit(f"working tree has uncommitted non-unattended changes; use --snapshot-mode stash or commit before starting\n{paths}")
        if snapshot_mode == "stash":
            run_git(root, ["stash", "push", "-u", "-m", f"no-man-codex pre-run snapshot {config.get('run_id', run_dir.name)}", "--", *outside_state_paths])
            append_jsonl(run_dir / "state" / "decisions.ndjson", {"time": iso_now(), "type": "pre_run_snapshot", "mode": "stash"})
        elif snapshot_mode == "commit":
            run_git(root, ["add", "--", *outside_state_paths])
            run_git(root, ["commit", "-m", f"chore(unattended): pre-run snapshot {config.get('run_id', run_dir.name)}"])
            append_jsonl(run_dir / "state" / "decisions.ndjson", {"time": iso_now(), "type": "pre_run_snapshot", "mode": "commit"})

    if branch_exists(root, work_branch):
        run_git(root, ["checkout", work_branch])
    else:
        run_git(root, ["checkout", "-b", work_branch])

    head_commit = git_output(root, ["rev-parse", "HEAD"])
    update_manifest(
        run_dir,
        status="running",
        phase="started",
        current_task="null",
        git_updates={"base_branch": base_branch, "base_commit": base_commit, "head_commit": head_commit},
    )
    write_heartbeat(run_dir, "running", run_id=str(config.get("run_id") or run_dir.name), branch=work_branch)
    append_text(run_dir / "state" / "PROGRESS.md", f"\n## Started {iso_now()}\n\n- branch: `{work_branch}`\n- base: `{base_branch}` `{base_commit}`\n")
    append_jsonl(run_dir / "state" / "checkpoints.ndjson", {"time": iso_now(), "type": "start", "branch": work_branch, "commit": head_commit})
    print(run_dir / "prompts" / "START-PROMPT.md")


def resume(args: argparse.Namespace) -> None:
    root = project_root_from_arg(args.project_root)
    run_dir = resolve_run_dir(args.run_dir, root)
    manifest_path = run_dir / "manifest.yml"
    if not manifest_path.exists():
        raise SystemExit(f"manifest not found: {manifest_path}")

    root = project_root_for_run(run_dir, root)
    require_git_root(root)
    config = read_manifest_config(manifest_path)
    branch = git_output(root, ["branch", "--show-current"]) or "detached"
    head = git_output(root, ["rev-parse", "HEAD"])
    status_output = git_output(root, ["status", "--short"])
    write_heartbeat(run_dir, "resumable", run_id=str(config.get("run_id") or run_dir.name), branch=branch, head=head)
    append_text(
        run_dir / "logs" / "recovery.log",
        f"\n## Resume {iso_now()}\n\nbranch: {branch}\nhead: {head}\nstatus:\n{status_output or '(clean)'}\n",
    )
    append_jsonl(run_dir / "state" / "decisions.ndjson", {"time": iso_now(), "type": "resume", "branch": branch, "head": head})
    print(run_dir / "prompts" / "RESUME-PROMPT.md")


def completion_report(run_dir: Path, status_value: str, summary: str) -> str:
    checkpoints_path = run_dir / "state" / "checkpoints.ndjson"
    blocked_path = run_dir / "state" / "blocked.ndjson"
    checkpoints = checkpoints_path.read_text(encoding="utf-8").strip().splitlines() if checkpoints_path.exists() else []
    blocked = blocked_path.read_text(encoding="utf-8").strip().splitlines() if blocked_path.exists() else []
    summary_text = summary or "请根据本次运行的提交、检查结果和 blocked/deferred 记录补充摘要。"
    return f"""# Completion Report

Status: `{status_value}`
Finished at: `{iso_now()}`
Run: `{run_dir.name}`

## Summary

{summary_text}

## Checkpoints

- checkpoint entries: {len([line for line in checkpoints if line.strip()])}

## Blocked / Deferred

- blocked entries: {len([line for line in blocked if line.strip()])}

## User Review Checklist

- Review the final diff on the unattended branch.
- Run or inspect the verification gates listed in the task template.
- Check any blocked or deferred items before merging.
"""


def finalize(args: argparse.Namespace) -> None:
    root = project_root_from_arg(args.project_root)
    run_dir = resolve_run_dir(args.run_dir, root)
    manifest_path = run_dir / "manifest.yml"
    if not manifest_path.exists():
        raise SystemExit(f"manifest not found: {manifest_path}")

    status_value = args.status
    report_path = run_dir / "reports" / "COMPLETION-REPORT.md"
    write_text(report_path, completion_report(run_dir, status_value, args.summary or ""))
    write_text(run_dir / "reports" / "SELF-AUDIT.md", f"# Self Audit\n\n- status: `{status_value}`\n- generated_at: `{iso_now()}`\n")
    write_text(run_dir / "reports" / "FOLLOW-UP-PLAN.md", "# Follow Up Plan\n\n- Review the completion report checklist.\n")
    update_manifest(run_dir, status=status_value, phase="finalized", current_task="null")
    write_heartbeat(run_dir, status_value, run_id=run_dir.name)
    append_jsonl(run_dir / "state" / "checkpoints.ndjson", {"time": iso_now(), "type": "finalize", "status": status_value})

    if args.commit:
        root = project_root_for_run(run_dir, root)
        require_git_root(root)
        if git_output(root, ["diff", "--cached", "--name-only"]):
            raise SystemExit("refusing to commit because unrelated staged changes already exist")
        run_git(root, ["add", str(run_dir.relative_to(root))])
        if run_git(root, ["diff", "--cached", "--quiet"], check=False).returncode != 0:
            run_git(root, ["commit", "-m", f"chore(unattended): finalize {run_dir.name}"])
    print(report_path)


def status(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    manifest_path = run_dir / "manifest.yml"
    heartbeat_path = run_dir / "state" / "heartbeat.json"
    if not manifest_path.exists():
        raise SystemExit(f"manifest not found: {manifest_path}")
    print(manifest_path.read_text(encoding="utf-8"))
    if heartbeat_path.exists():
        print("--- heartbeat ---")
        print(heartbeat_path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Unattended Codex workspace helper")
    sub = parser.add_subparsers(dest="command", required=True)

    init_parser = sub.add_parser("init", help="create a task template")
    init_parser.add_argument("task_slug")
    init_parser.add_argument("--project-root")
    init_parser.add_argument("--force", action="store_true")
    init_parser.set_defaults(func=init)

    merge_parser = sub.add_parser("merge", help="merge an existing markdown plan into a task template")
    merge_parser.add_argument("source_md", nargs="?", help="source markdown plan/spec; defaults to the newest markdown file")
    merge_parser.add_argument("task_file", nargs="?", help="task template; defaults to the newest .ai-unattended task")
    merge_parser.add_argument("--project-root")
    merge_parser.add_argument("--overwrite", action="store_true", help="overwrite already-filled template sections")
    merge_parser.add_argument("--dry-run", action="store_true", help="print the merged template without writing it")
    merge_parser.add_argument("--no-backup", dest="backup", action="store_false", help="do not create a backup file")
    merge_parser.set_defaults(func=merge, backup=True)

    validate_parser = sub.add_parser("validate", help="validate a task template before preparing a run")
    validate_parser.add_argument("task_file", nargs="?", help="task template; defaults to the newest .ai-unattended task")
    validate_parser.add_argument("--project-root")
    validate_parser.add_argument("--json", action="store_true")
    validate_parser.set_defaults(func=validate)

    prepare_parser = sub.add_parser("prepare", help="prepare a run workspace from a task template")
    prepare_parser.add_argument("task_file")
    prepare_parser.add_argument("--project-root")
    prepare_parser.add_argument("--allow-incomplete", action="store_true", help="prepare even if validation reports issues")
    prepare_parser.set_defaults(func=prepare)

    start_parser = sub.add_parser("start", help="initialize git branch and state for an unattended run")
    start_parser.add_argument("run_dir", nargs="?", help="run directory; defaults to the newest .ai-runs entry")
    start_parser.add_argument("--project-root")
    start_parser.add_argument("--snapshot-mode", choices=["refuse", "stash", "commit"], help="override git.pre_run_snapshot")
    start_parser.add_argument("--allow-incomplete", action="store_true")
    start_parser.add_argument("--force", action="store_true")
    start_parser.set_defaults(func=start)

    resume_parser = sub.add_parser("resume", help="record recovery context and print the resume prompt path")
    resume_parser.add_argument("run_dir", nargs="?", help="run directory; defaults to the newest .ai-runs entry")
    resume_parser.add_argument("--project-root")
    resume_parser.set_defaults(func=resume)

    finalize_parser = sub.add_parser("finalize", help="write final reports and finalize run state")
    finalize_parser.add_argument("run_dir", nargs="?", help="run directory; defaults to the newest .ai-runs entry")
    finalize_parser.add_argument("--project-root")
    finalize_parser.add_argument("--status", choices=["completed", "completed_with_issues", "failed"], default="completed")
    finalize_parser.add_argument("--summary", default="")
    finalize_parser.add_argument("--commit", action="store_true", help="commit run reports/state if git is clean enough")
    finalize_parser.set_defaults(func=finalize)

    status_parser = sub.add_parser("status", help="print run manifest and heartbeat")
    status_parser.add_argument("run_dir")
    status_parser.set_defaults(func=status)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
