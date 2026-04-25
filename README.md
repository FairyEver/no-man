# No Man

No Man 是一个无人值守 AI 运行工具仓库。

当前仓库先落地 Codex 版本：它把长时间 AI 开发任务拆成可确认、可恢复、可审计的运行流程。用户通过自然语言和 Codex 交互，插件负责生成任务模板、合并已有 Markdown 计划、准备 run 工作区、初始化分支、记录恢复状态和生成最终报告。

## 目录结构

```text
no-man/
  codex/   # Codex 专用无人值守插件
  common/  # 未来放不同运行器共用的规范、模板或脚本
```

现在大部分内容都在 `codex/` 下，因为当前只有 Codex 运行器。以后如果做 Claude Code、Gemini CLI 或其他运行器，共用约束再移动到 `common/`。

## Codex 插件安装

不要把插件复制进业务项目。把 `codex/` 作为插件根目录链接到 Codex 插件目录即可：

```bash
mkdir -p ~/.codex/plugins
ln -s /Users/liyang/Documents/code/github/no-man/codex ~/.codex/plugins/no-man-codex
```

然后重启 Codex 或刷新插件列表。

## 使用方式

在目标项目里用自然语言触发：

```text
初始化无人值守模式。
把刚刚那个计划文件落实到无人值守模板里。
开始运行无人值守模式。
```

详细设计和命令说明见 [codex/README.md](/Users/liyang/Documents/code/github/no-man/codex/README.md)。
