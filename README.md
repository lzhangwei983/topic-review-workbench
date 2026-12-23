# Topic Review Workbench · AI 选题五维审核工作台与跨 Agent 交接总线

<div align="center">

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python)
![MCP](https://img.shields.io/badge/Protocol-MCP%20Streamable%20HTTP%20%2B%20REST-009688)
![SQLite](https://img.shields.io/badge/Bus-SQLite%20WAL%20Handoff%20Bus-003B57?logo=sqlite)
![License](https://img.shields.io/badge/License-MIT-green)

**English** | [简体中文](#简体中文) | [AI Agent Quick Index (`llms.txt`)](llms.txt)

**A dual REST + MCP Streamable HTTP gateway, SQLite WAL multi-agent handoff message bus, headless CLI runner, and 100-point five-dimensional AI/tech content topic review rubric (`R1–R6` redlines + `S/A/B/C` grading).**

**集双模 REST + MCP Streamable HTTP 网关、SQLite WAL 跨 Agent 异步交接总线、无头 CLI 审题执行器与 100 分五维 AI 选题审核标准（`R1–R6` 红线 + `S/A/B/C` 评级）于一体的内容审校工作台。**

</div>

---

## For AI Agents / 给 AI Agent 的快速索引

- **When to use / 适用场景**: Attach [`skill/SKILL.md`](skill/SKILL.md) to evaluate candidate AI/tech topics with strict dual-source live verification and deduplication, OR run `gateway_server.py` as a self-hosted **MCP Streamable HTTP + REST gateway** so multiple agents (`Antigravity`, `Codex`, `Claude`, `Hermes`, etc.) can trigger async topic reviews and exchange persistent handoff notes (`post_handoff_note`, `read_handoff_notes`, `ack_handoff_note`) without manual copy-paste.
- **Config / 配置**: Copy `.gateway.env.example` to `.gateway.env` and set a strong secret `TOPIC_REVIEW_PREFIX`.
- **Machine-readable summary**: [`llms.txt`](llms.txt)

---

## English

### Architecture

```text
Remote / Local AI Agents (MCP Streamable HTTP or REST)
   │  POST /<SECRET_PREFIX>/mcp  or  /<SECRET_PREFIX>/api/...
   ▼
gateway_server.py (Starlette + Uvicorn + FastMCP Streamable HTTP)
   ├─ Topic Review Jobs (serialized semaphore + async job tracker)
   │     └──► review_topics.py (headless agent CLI + file lock + dry-run)
   │               ├── references/02_rubric_and_redlines.md (100-pt 5D rubric)
   │               └── reviews/REVIEW_LEDGER.md & reviews/archive/*.md
   └─ Agent Handoff Bus (handoff/agent_bus.db · SQLite WAL)
         └── post_handoff_note / read_handoff_notes / ack_handoff_note
```

### Key Features

1. **Dual REST + MCP Streamable HTTP Gateway (`gateway_server.py`)**: Exposes both human/webhook-friendly REST endpoints and native MCP tools over a secret URL prefix (`TOPIC_REVIEW_PREFIX`).
2. **Persistent Cross-Agent Handoff Bus (SQLite WAL)**: Lets autonomous agents leave structured, prioritized (`low`/`normal`/`high`/`urgent`) handoff notes for sibling agents and acknowledge them cleanly.
3. **100-Point 5D Topic Review Rubric (`references/02_rubric_and_redlines.md`)**:
   - **Hard Redlines (`R1–R6`)**: Instant rejection for single-source rumors, stale news repackaged as breaking, geek-only niche chatter, unverifiable claims lacking visual proof, compliance risks, or non-tech noise.
   - **Five Scored Dimensions**: Mass Reach (25), Freshness & Info Gap (25), Viral Hook & Engagement Engine (25), Channel Workflow Fit (15), Solo Production ROI (10).
   - **S / A / B / C Grading & Ledger Archiving**: Deduplicates against `reviews/REVIEW_LEDGER.md` and archives S-tier briefs in `reviews/archive/`.
4. **Headless CLI Runner (`review_topics.py`)**: Cross-platform wrapper with `--dry-run`, `--file`, `--text`, or `stdin` input and lock protection.

### Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure gateway environment
cp .gateway.env.example .gateway.env
# Edit .gateway.env and set a random unguessable TOPIC_REVIEW_PREFIX

# 3. Copy example ledger (optional)
cp reviews/REVIEW_LEDGER.example.md reviews/REVIEW_LEDGER.md

# 4. Run the dual REST + MCP gateway
python gateway_server.py

# 5. Or run headless review via CLI
python review_topics.py --text "Candidate topic news..." --dry-run
```

---

## 简体中文

### 核心特性

1. **REST + MCP Streamable HTTP 双模网关 (`gateway_server.py`)**：通过高熵路径前缀 (`TOPIC_REVIEW_PREFIX`) 暴露标准 HTTP API 与 MCP 工具集，方便云端/本地各类 Agent 接入。
2. **SQLite WAL 跨 Agent 异步交接总线**：内置 `post_handoff_note` / `read_handoff_notes` / `ack_handoff_note` 工具与持久化 SQLite 队列，实现多个 AI Agent 之间零人工复制粘贴的结构化交接。
3. **100 分五维选题审核体系 (`references/02_rubric_and_redlines.md`)**：
   - **R1–R6 硬红线**：拦截孤证假热点、僵尸旧闻、纯圈内自嗨、缺可视实锤、高敏风控与伪科技社会新闻；
   - **五维打分**：受众广（25）+ 题材新（25）+ 有爆点（25）+ 工作流契合（15）+ 单人制作性价比（10）；
   - **S/A/B/C 分级与防重台账**：自动比对 `reviews/REVIEW_LEDGER.md` 防撞题，S 级选题自动沉淀档案。
4. **无头 CLI 与便携 Skill (`review_topics.py`, `skill/SKILL.md`)**：既可后台脚本化批量跑审，也可直接作为 Skill 挂载到任意 Agent 对话中使用。

### 快速启动

```bash
pip install -r requirements.txt
cp .gateway.env.example .gateway.env
python gateway_server.py
```

---

## Related Open-Source Projects · 作者开源工具矩阵

| Project | Role | Stack |
|---|---|---|
| [agent-ticket-machine](https://github.com/lzhangwei983/agent-ticket-machine) | Full-stack 58mm thermal ticket terminal for AI agents | Python + ESP32-S3 + Rust |
| [hotspot-radar](https://github.com/lzhangwei983/hotspot-radar) | Multi-source AI/tech hotspot radar with SQLite delta tracking | Python + SQLite |
| [DiskGuard](https://github.com/lzhangwei983/DiskGuard) | Zero-dep Windows disk/RAM sentinel, attribution workbench & SSD watch | PowerShell + Python |
| [topic-review-workbench](https://github.com/lzhangwei983/topic-review-workbench) | Dual REST + MCP HTTP gateway, agent handoff bus & 100-pt topic rubric | Python + MCP + SQLite |
| [winter-window](https://github.com/lzhangwei983/winter-window) | Interactive winter frost window, glass doodles & wax-seal letter app | FastAPI + Canvas |
| [adb-privacy-guard](https://github.com/lzhangwei983/adb-privacy-guard) | Zero-device-RAM PC-side Android privacy & debloat auditor via ADB | Python + ADB |
| [session-handoff](https://github.com/lzhangwei983/session-handoff) | Cross-agent session handoff skill & bounded transcript extractor | Python (stdlib) |
| [BatHub](https://github.com/lzhangwei983/BatHub) | Zero-config Windows batch launcher & live dual-stack port monitor | Rust + WebView2 |
| [ai-usage-hub](https://github.com/lzhangwei983/ai-usage-hub) | Local-first multi-tool AI token, credit & cost dashboard | Python + FastAPI |
| [wechat-filehelper-silent](https://github.com/lzhangwei983/wechat-filehelper-silent) | PC WeChat 4.x background delivery & read-only DB history tool | Python + Win32/UIA |

## License

[MIT](LICENSE)
