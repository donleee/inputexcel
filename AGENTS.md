# AGENTS.md

本仓库使用 AI Agent 协助开发。`AGENTS.md` 是入口地图，详细规则位于 `docs/HARNESS.md`。

## 开工前的强制步骤

任何代码或配置修改前，必须依次完成：

1. 阅读 `PRODUCT.md`，确认产品目标与明确排除项。
2. 阅读 `ARCHITECTURE.md`，确认技术栈、目录职责与依赖边界。
3. 阅读 `TASKS.md`，确认唯一的 Current Task、验收标准和允许范围。
4. 阅读 `docs/HARNESS.md`，确认完整工作规范。
5. 搜索现有实现、调用点和测试，保护用户已有改动。
6. 在 Windows Native PowerShell 中执行 `scripts/agent-preflight.ps1`。

未完成以上步骤，不允许修改业务代码。

## 指令与事实源优先级

发生冲突时按以下顺序处理：

1. 用户当前明确指令
2. `PRODUCT.md`
3. `TASKS.md`
4. `ARCHITECTURE.md`
5. `docs/HARNESS.md` 与本文件
6. 现有代码惯例

若高优先级目标存在明显技术风险，必须先说明风险，不得擅自改变目标。

## Windows Native 规则

- 统一使用 PowerShell，不混用 Bash 或 `cmd.exe`。
- 不嵌套 `powershell -Command` 或 `pwsh -Command`。
- 复杂命令写入 `.ps1`。
- 文件操作优先使用 `-LiteralPath`。
- 外部程序执行后必须检查 `$LASTEXITCODE`。
- 非零退出码立即停止，保留并报告 stderr。
- 相同错误禁止不分析原因就原样重试。

## 核心开发原则

- Search Before Create
- Root Cause Before Fix
- Small Diff Before Rewrite
- Verify Before Complete

未经用户明确要求，禁止更换技术栈、修改数据库 Schema、删除测试、大规模重构、改动无关代码或顺手增加功能。

## 当前任务

只执行 `TASKS.md` 中的 Current Task。范围外问题只记录为 Potential Follow-ups，不自动修改。

## 完成条件

代码修改后必须执行 `scripts/verify.ps1`。只有退出码为 `0` 才能宣布完成；失败时必须停止、分析和报告，禁止虚假声明成功。
