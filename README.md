# Job Agent 求职助手

Job Agent 是一个基于 LangGraph 构建的本地 AI 求职助手。它围绕“简历 + 目标 JD”这一核心场景，提供简历解析、JD 提取、匹配分析、定向简历优化和模拟面试等能力。

这个项目的定位是一个可展示的 AI Agent 产品 Demo：用户可以上传 PDF/DOCX 简历、粘贴目标岗位 JD，并在一个轻量 Web 界面中和 Agent 多轮沟通，逐步得到更贴近岗位、更符合个人偏好的求职材料。

## 核心功能

- 解析 PDF/DOCX 简历，转换为 Markdown，并生成候选人画像。
- 从用户粘贴的 JD 中提取岗位职责、硬性要求、加分项和关键表达。
- 基于简历证据和 JD 要求做匹配分析，输出优势、差距和优化建议。
- 支持直接润色简历，或依据目标 JD 做定向改写。
- 支持用户对简历草稿继续反馈，Agent 会围绕当前草稿多轮修改。
- 支持基于简历和 JD 的模拟面试，包括出题、追问和最终复盘。
- 使用 SQLite 在本地持久化会话状态、简历版本和长期偏好。

## 架构设计

项目采用 **supervisor-centered** 的 LangGraph 架构。

- `supervisor`：系统入口，负责理解用户意图、调用工具、检查材料状态，并决定路由。
- `match_analyzer`：分析简历与 JD 的匹配关系，强调“有证据才判断”。
- `resume_editor`：交互式简历优化子图，负责生成草稿、接收反馈、继续修改和保存版本。
- `interview_coach`：交互式模拟面试子图，负责生成问题、追问、评估回答和复盘。
- `FastAPI`：提供上传、对话、恢复中断、查询状态等接口。
- `web/`：前端静态页面，用于展示聊天、文件上传、历史会话和结构化结果。

架构相关素材：

- `output/prd-supervisor-agent-architecture.svg`
- `output/prd-supervisor-core-flow.svg`
- `output/graph/job-agent-graph.png`

## 技术栈

- Python 3.11+
- LangGraph、LangChain、`langchain-openai`
- FastAPI + Uvicorn
- SQLite checkpointer / store
- `pdfplumber`、`python-docx`
- Vanilla HTML / CSS / JavaScript
- DeepSeek OpenAI-compatible API

## 快速启动

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
py -3 -m pip install -r requirements.txt
Copy-Item .env.example .env
```

在 `.env` 中填写 `DEEPSEEK_API_KEY`，然后启动服务：

```powershell
py -3 api.py
```

浏览器打开：

```text
http://127.0.0.1:8000
```

也可以用命令行模式体验：

```powershell
py -3 main.py --fresh
```

## Demo 模式

前端内置了几个本地演示场景，不需要真实简历文件也可以查看主要交互效果：

```text
http://127.0.0.1:8000/?demo=welcome
http://127.0.0.1:8000/?demo=match
http://127.0.0.1:8000/?demo=optimize
http://127.0.0.1:8000/?demo=interview
```

## 本地验证

运行离线 smoke check：

```powershell
py -3 scripts/smoke_check.py
```

编译 Python 文件：

```powershell
py -3 -m compileall api.py main.py graph.py state.py agents storage scripts
```

## 安全说明

这个仓库只用于展示源码和产品能力，不包含本地运行数据。请不要提交：

- `.env` 或任何 API Key
- 本地 SQLite 数据库
- 用户上传的真实简历
- 包含真实候选人信息的截图、HTML 或 JSON 文件

`.gitignore` 已默认排除这些本地文件。
