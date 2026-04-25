# Unattended Codex（无人值守 Codex）

这是一个 **Codex 专用的无人值守开发插件雏形**。

它的目标不是让用户记命令，而是让 Codex 能用自然语言完成一套稳定流程：

```text
先和任意 AI 讨论任务，并沉淀成一个 Markdown 文件
  -> 在目标项目里初始化无人值守任务模板
  -> 让 Codex 把已有 Markdown 合并进模板
  -> 用户反复确认和调整模板
  -> 用户说“开始无人值守”
  -> Codex 保存当前现场、创建分支、按模板执行
  -> 每个大步骤完成后提交并记录
  -> 中断后能恢复
  -> 完成后生成总结和用户检查清单
```

当前版本还是轻量可用版：已经能生成任务模板、把已有 Markdown 试合并进模板、校验模板、生成 run 工作区、初始化运行分支、记录恢复入口、生成最终报告骨架。它不启用全局 hook；真正的业务代码执行仍由 Codex 按 run 目录里的 START/RESUME prompt 完成。

## 最终使用方式

理想情况下，用户不需要直接碰脚本。

### 1. 先在插件外形成任务文档

用户可以先和任何 AI 讨论需求，比如：

```text
我要改造登录流程，帮我设计方案，并写到一个 MD 文件里。
```

这个阶段和无人值守插件没有关系。产物可能是：

```text
docs/login-refactor-plan.md
```

它可以是计划文件、改造方案、测试方案、问题分析，或者任何任务说明。

### 2. 初始化无人值守模板

用户之后在目标项目里对 Codex 说：

```text
初始化无人值守模式。
```

Codex 应该创建：

```text
.ai-unattended/tasks/<task-id>.task.md
```

这个文件是可编辑的任务模板，还不是运行状态。

### 3. 把已有 Markdown 合并进模板

用户可以提供两个路径：

```text
把 docs/login-refactor-plan.md 落实到 .ai-unattended/tasks/login.task.md 里。
```

也可能只说：

```text
把刚刚讨论出来的那个文件落实到无人值守模板里。
```

Codex 需要自己查找最可能的任务文档和最新模板；不确定时再问。合并时不是简单复制，而是把原始文档翻译成无人值守模板需要的结构：

- 背景
- 目标
- 非目标
- 输入文档
- 允许修改范围
- 禁止修改范围
- 任务拆分
- 验收标准
- 风险点
- blocked / deferred 策略
- gates 命令
- git 策略

合并完成后，Codex 只提示用户确认，不开始执行。

当前脚本已有 `merge` 辅助能力：它会记录来源 Markdown，并按常见标题把内容试填进模板。它只是起草，最终仍需要 Codex 和用户确认。

### 4. 用户继续自然语言调整模板

用户可以继续说：

```text
不要改注册页。
测试如果跑不通就记录下来，不要卡死。
允许启动 dev server，但不允许 push。
```

Codex 应该只更新模板。这个阶段仍然是任务澄清，不是执行。

### 5. 开始无人值守

用户明确说：

```text
开始运行无人值守模式。
```

或：

```text
无人值守开始运行。
```

Codex 才进入执行阶段。执行阶段应该做这些事：

1. 读取任务模板，不依赖聊天记录。
2. 检查 git 状态，保存当前现场。
3. 创建无人值守工作分支，例如 `codex/unattended-<task-id>`。
4. 根据模板拆分 phase 和任务。
5. 每完成一个大步骤就提交一次。
6. 每次提交都写入 `.ai-runs/<run-id>/state/checkpoints.ndjson`。
7. 遇到失败任务，按模板策略重试；超过限制后标记 blocked，继续后续任务。
8. 遇到被 risk budget 禁止的动作，标记 deferred，不硬做。
9. 定期更新 heartbeat 和进度，保证断网或上下文丢失后能恢复。
10. 完成所有任务后运行 gates，生成最终报告，再做最后一次提交。

当前脚本提供 `start` 来完成执行前的机械准备：校验 run、检查 git、创建工作分支、写 heartbeat 和 checkpoint，并输出 START-PROMPT 路径。之后 Codex 读取 START-PROMPT 执行业务任务。

## 运行状态文件

任务模板和运行状态必须分开：

```text
.ai-unattended/tasks/<task-id>.task.md  # 用户和 Codex 反复确认的任务意图
.ai-runs/<run-id>/                      # 一次无人值守运行的持久状态
```

run 工作区结构：

```text
.ai-runs/<run-id>/
  manifest.yml
  prompts/
    START-PROMPT.md
    RESUME-PROMPT.md
  input/
    task.md
  state/
    PROGRESS.md
    heartbeat.json
    decisions.ndjson
    blocked.ndjson
    checkpoints.ndjson
  reports/
    COMPLETION-REPORT.md
    SELF-AUDIT.md
    FOLLOW-UP-PLAN.md
  logs/
  artifacts/
  tmp/
```

核心原则：中断恢复时，Codex 只应该依赖 `.ai-runs/<run-id>/` 和 git 状态，不依赖上文聊天记录。

## 最终报告

无人值守完成后，Codex 应该生成：

```text
.ai-runs/<run-id>/reports/COMPLETION-REPORT.md
```

报告不要很长，应当是概要，重点包括：

- 本次无人值守的最终状态
- 完成了哪些任务
- 产生了哪些提交
- 修改了哪些主要区域
- 运行了哪些检查
- 发现了哪些问题
- 哪些任务被 blocked 或 deferred
- 用户结束无人值守后最应该检查什么

用户检查清单要具体，例如：

```text
- 手动试一下登录成功、密码错误、接口超时三种路径。
- 检查新分支上的提交是否都符合预期。
- 本次没有跑端到端测试，因为模板禁止启动浏览器。
```

## Git 策略

无人值守执行前应该保护现场：

- 不覆盖用户已有改动。
- 记录开始时的 `git status`。
- 需要时先提交或 stash 当前现场，具体按模板里的 `git.pre_run_snapshot` 执行。
- 创建新分支执行，不直接在主分支上改。
- 每个大步骤完成后提交一次。
- 最后生成报告后再提交一次。
- 默认不 push。

`git.pre_run_snapshot` 支持：

- `require_clean`: 有业务改动时停止，让用户先处理。
- `stash_dirty`: start 前把业务改动 stash。
- `commit_dirty`: start 前把业务改动提交为 pre-run snapshot。

如果当前项目不是 git 仓库，或者 git 状态无法安全处理，必须停止在执行前并告诉用户原因。

## 恢复策略

无人值守可能运行两三个小时，中间可能断网、上下文变长、进程中断。

恢复时 Codex 应该：

1. 找到最近活跃的 `.ai-runs/<run-id>/manifest.yml`。
2. 读取 `state/heartbeat.json`、`state/PROGRESS.md`、`state/checkpoints.ndjson`。
3. 对照 `git status` 和 git log，确认哪些提交已经完成。
4. 写入 `logs/recovery.log`。
5. 从下一个未完成任务继续。

恢复时不要重新解读聊天记录，也不要从头开始。

## 为什么这个插件是独立仓库？

它不是某个产品的业务代码，而是给 Codex 用的开发工具。

放在独立目录有几个好处：

- 不混进业务代码 review。
- 可以服务多个项目。
- skill、hooks、scripts、manifest 和目标项目技术栈解耦。
- 后续如果要做 `unattended-claude-code`，也应该是独立插件。

当前插件源码目录：

```text
/Users/liyang/Documents/code/github/no-man/codex
```

插件运行时会在目标项目里生成：

```text
<项目根目录>/.ai-unattended/
<项目根目录>/.ai-runs/
```

工具本体独立；每个项目的无人值守状态留在项目里。

## 当前文件

```text
codex/
  .codex-plugin/plugin.json        # Codex 插件描述
  skills/unattended-codex/SKILL.md # Codex skill 说明
  scripts/unattended_codex.py      # 当前可用脚本
  hooks.json                       # 现在是空 hooks，避免打扰日常对话
  docs/design.md                   # 设计说明
  README.md                        # 本说明
```

## 为什么 hooks.json 现在是空的？

无人值守以后会需要 hook，但不能一上来就全局启用。

正确原则是：

```text
只有检测到活跃 .ai-runs/<run-id>/ 时，才启用无人值守逻辑。
不要因为项目根目录有某个通用文件名，就影响所有对话。
```

所以 v0.1 先不启用 hooks。未来 hook 也必须先检查 run manifest，不能仅凭 `task_plan.md`、`progress.md` 这类通用文件名接管对话。

## 当前可用命令

这些命令是内部实现和调试入口，不是最终用户体验。

```bash
# 生成任务模板
python3 /Users/liyang/Documents/code/github/no-man/codex/scripts/unattended_codex.py init <task-slug>

# 把已有 Markdown 试合并进最新任务模板
python3 /Users/liyang/Documents/code/github/no-man/codex/scripts/unattended_codex.py merge docs/<plan>.md .ai-unattended/tasks/<task-slug>.task.md

# 校验模板是否已可进入 run
python3 /Users/liyang/Documents/code/github/no-man/codex/scripts/unattended_codex.py validate .ai-unattended/tasks/<task-slug>.task.md

# 根据模板准备 run 工作区
python3 /Users/liyang/Documents/code/github/no-man/codex/scripts/unattended_codex.py prepare .ai-unattended/tasks/<task-slug>.task.md

# 初始化运行状态和无人值守分支
python3 /Users/liyang/Documents/code/github/no-man/codex/scripts/unattended_codex.py start .ai-runs/<run-id>

# 恢复运行入口
python3 /Users/liyang/Documents/code/github/no-man/codex/scripts/unattended_codex.py resume .ai-runs/<run-id>

# 生成最终报告骨架并收尾
python3 /Users/liyang/Documents/code/github/no-man/codex/scripts/unattended_codex.py finalize .ai-runs/<run-id> --status completed_with_issues

# 查看 run 状态
python3 /Users/liyang/Documents/code/github/no-man/codex/scripts/unattended_codex.py status .ai-runs/<run-id>
```

## 安装方式

不要把这个仓库复制进业务项目。安装时把插件源码目录放到 Codex 能发现的插件目录，建议使用软链接，方便继续开发：

```bash
mkdir -p ~/.codex/plugins
ln -s /Users/liyang/Documents/code/github/no-man/codex ~/.codex/plugins/no-man-codex
```

如果 Codex 使用插件 marketplace 清单，还需要在对应 marketplace 配置里加入这个插件目录。安装后重启 Codex 或刷新插件列表，然后在目标项目里用自然语言触发：

```text
初始化无人值守模式。
把刚刚那个计划文件落实到无人值守模板里。
开始运行无人值守模式。
```

## 仍不做什么？

这个插件不会替 Codex 写业务代码。它负责把长任务变成可恢复、可审计、可提交的运行结构；业务代码仍由 Codex 在当前会话里按模板执行。

当前仍刻意不做：

- 真正的 scoped hooks
- 自动拦截每次工具调用
- 后台独立进程常驻执行
- 自动 push
- 在用户未确认模板前开始运行

## 推荐下一步开发

1. 做 scoped hooks，只在活跃 `.ai-runs/<run-id>` 存在时接管。
2. 增加命令执行日志包装，把 gates 输出写入 run logs。
3. 增加更强的 resume 对账，自动比对 checkpoints 和 git log。
4. 增加安装自检命令，检查插件 manifest、skill 和脚本路径。
