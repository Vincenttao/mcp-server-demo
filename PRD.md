# MCP 多工具跨 Agent 平台验证 Demo

## 目标
- 验证：一个 MCP 服务可同时暴露多个“专用工具（tools）”，不同 Agent 开发平台（如 LangChain、OpenAI Realtime、字节火山引擎 Agent Builder 等）都能调用。
- 验证：工具可以以“可单独安装/启用”的形式交付，Agent 平台只需加载需要的部分。
- 输出：一套 Demo + 文档，展示从工具安装、MCP 注册到多平台调用的完整链路。

## 核心思路
1. **工具即插件**：把每个工具独立封装成 Python 包（或子模块），包含：工具逻辑、Pydantic Schema、依赖声明、README。可通过 `pip install tool-x` 或 `uv add tool-x` 安装。
2. **MCP 工具路由器**：提供一个“工具管理器”层，动态发现本地已安装的工具包（例如通过 Python entry point / 配置文件），并将它们注册到 FastMCP 服务器。
3. **多协议暴露**：FastMCP 支持 stdio / SSE / Streamable HTTP；在 Demo 中默认跑 HTTP，另外提供 stdio 以兼容 IDE 插件（如 Cursor / Claude Desktop）。
4. **多 Agent 平台对接**：准备至少 3 个调用示例：
   - 平台 A：Open-source Agent（如 LangChain）通过 Streamable HTTP 调用 MCP。
   - 平台 B：某云平台 Agent（如 OpenAI Realtime API + MCP 连接器）。
   - 平台 C：IDE 内置 Agent（如 Claude Desktop 自定义 MCP）。
5. **验证路径**：
   - 单独安装工具 → MCP 发现 → 平台调用。
   - 卸载某个工具 → 重新启动服务 → 平台侧工具列表自动更新。

## 功能设计
### 工具类型
示例准备 3 款工具：
1. `vision_violation`：图像违规检测（已有 demo 逻辑）。
2. `report_generator`：输入巡检记录，输出日报 Markdown。
3. `alert_dispatcher`：模拟向第三方系统推送报警（仅打印 + 返回结果）。

每个工具各自提供：
- `setup.py` / `pyproject.toml`：声明自身依赖。
- `tool.py`：暴露 `register(server)` 方法，将工具注册到传入的 FastMCP 实例。
- `manifest.json`（可选）：描述工具元信息，供 UI 展示或安装器读取。

### 工具管理器（Tool Manager）
- 启动参数中指定“工具安装目录”或“启用列表”。
- 加载步骤：
  1. 扫描配置 → import 工具包。
  2. 调用工具包的 `register(server)`。
  3. server.run(...)
- 允许热插拔：
  - CLI 提供 `python manage_tools.py enable tool_a` / `disable tool_b`，底层更新配置文件。

### 多平台接入脚本
1. **LangChain 示例**：
   - 使用 `mcp-sdk` 提供的 Python 客户端连接 HTTP MCP。
   - 在 Agent Chain 中将 MCP 工具映射为 LangChain 工具。
2. **OpenAI Realtime / Function Calling 示例**：
   - 使用官方 MCP Connector（若有）或自建桥接器，将 MCP 工具暴露成 OpenAI Functions。
   - Demo：用户语音输入 → 调度 `vision_violation`，返回 JSON。
3. **IDE MCP 插件示例**：
   - 以 Claude Desktop 为例：配置 `serverCommand` 指向 `uv run python mcp_server_vision_violation.py --transport stdio`。
   - 截图记录工具列表与调用结果。

## 验证流程
1. **准备环境**：
   - `uv sync` 安装核心依赖。
   - 单独安装某些工具包（如 `uv add ./tools/vision_violation`）。
2. **启动服务**：
   - `uv run python mcp_server.py --transport streamable-http --tools vision_violation,report_generator`。
3. **平台调用**：
   - 依次在三个 Agent 平台上执行调用，记录输出。
4. **工具热插拔测试**：
   - 新增安装 `alert_dispatcher` → 重启服务 → 观察工具列表变化。
5. **文档产出**：
   - PRD + 架构图 + 操作手册 + 录屏/截图。

## 成功判定
- MCP 服务在工具增删后能正确对外声明工具列表。
- 至少三种 Agent 平台均成功列出并调用指定工具。
- 工具以独立包形式安装 / 卸载，MCP 不需额外修改即可加载。
- 全部流程有可复用的脚本 / 文档，供后续团队扩展更多工具使用。

## 后续扩展
- 工具市场：参考 VSCode extension marketplace，制作简单的 JSON 索引，支持在线查找工具。
- 权限 & 计费：为每个工具增加鉴权钩子，实现授权控制或用量统计。
- 观测性：接入 OpenTelemetry，记录工具调用链路，便于后续优化。
