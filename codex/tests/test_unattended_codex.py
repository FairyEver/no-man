import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "unattended_codex.py"


def run_cmd(args, cwd=None, check=True):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        check=check,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def git(args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def valid_task(project_root: Path) -> str:
    return f"""---
schema_version: 1
task_id: demo
title: "Demo task"
project_root: {project_root}

mode: unattended
language: zh-CN

git:
  base_branch: main
  work_branch: codex/unattended-demo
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
  typecheck: null
  test: null
  lint: null
  build: null
---

# 无人值守任务模板

## 1. 背景

需要验证无人值守工作流。

## 2. 目标

- 生成 run 工作区。
- 初始化运行分支。

## 3. 非目标

- 不修改业务代码。

## 4. 输入文档

- 上游任务 Markdown: null
- SPEC: null
- 项目约束: `AGENTS.md`
- 其他参考: null

## 4.1 上游 Markdown 合并摘要

- 合并状态: not_applicable

## 5. 允许修改范围

- `.ai-unattended/`
- `.ai-runs/`

## 6. 禁止修改范围

- `src/`

## 7. 任务拆分要求

- 准备 run。
- 初始化 start 状态。

## 8. 验收标准

- validate 通过。
- start 生成 running heartbeat。

## 9. 风险点

- 无业务风险。

## 10. Blocked 策略

单任务失败 3 次后标记 blocked，写入报告，继续后续任务。

## 11. 最终产物

- `reports/COMPLETION-REPORT.md`
- `reports/SELF-AUDIT.md`
- `reports/FOLLOW-UP-PLAN.md`
- `state/PROGRESS.md`
"""


class UnattendedCodexTests(unittest.TestCase):
    def test_init_template_is_not_valid_until_filled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = run_cmd(["init", "demo", "--project-root", str(root)])
            task_file = Path(result.stdout.strip())
            self.assertTrue(task_file.exists())

            validation = run_cmd(["validate", str(task_file), "--project-root", str(root)], check=False)
            self.assertNotEqual(validation.returncode, 0)
            self.assertIn("field still contains placeholder", validation.stdout)

    def test_merge_dry_run_records_source_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "docs" / "plan.md"
            source.parent.mkdir()
            source.write_text("# Login Refactor\n\n## 目标\n\n- 整理登录流程。\n", encoding="utf-8")
            task_file = Path(run_cmd(["init", "login", "--project-root", str(root)]).stdout.strip())

            result = run_cmd(["merge", str(source), str(task_file), "--project-root", str(root), "--dry-run"])
            self.assertIn("title: \"Login Refactor\"", result.stdout)
            self.assertIn("合并状态: draft_merge", result.stdout)
            self.assertIn(str(source), result.stdout)

    def test_prepare_start_resume_finalize_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(["init", "-b", "main"], root)
            git(["config", "user.email", "test@example.invalid"], root)
            git(["config", "user.name", "Unattended Codex Test"], root)
            (root / "README.md").write_text("# Demo\n", encoding="utf-8")
            git(["add", "README.md"], root)
            git(["commit", "-m", "initial"], root)

            task_dir = root / ".ai-unattended" / "tasks"
            task_dir.mkdir(parents=True)
            task_file = task_dir / "demo.task.md"
            task_file.write_text(valid_task(root), encoding="utf-8")

            run_cmd(["validate", str(task_file), "--project-root", str(root)])
            run_dir = Path(run_cmd(["prepare", str(task_file), "--project-root", str(root)]).stdout.strip().splitlines()[-1])
            self.assertTrue((run_dir / "manifest.yml").exists())

            start = run_cmd(["start", str(run_dir), "--project-root", str(root)])
            self.assertIn("START-PROMPT.md", start.stdout)
            self.assertEqual(git(["branch", "--show-current"], root).stdout.strip(), "codex/unattended-demo")

            resume = run_cmd(["resume", str(run_dir), "--project-root", str(root)])
            self.assertIn("RESUME-PROMPT.md", resume.stdout)

            final = run_cmd(["finalize", str(run_dir), "--project-root", str(root), "--status", "completed_with_issues"])
            self.assertIn("COMPLETION-REPORT.md", final.stdout)
            self.assertIn("completed_with_issues", (run_dir / "manifest.yml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
