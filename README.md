# FitMirror

男装店 AI 穿搭顾问与虚拟试穿工具：顾客用手机打开 H5，填写身高体重（可选上传全身照），Agent 结合店内真实服装数据推荐 2~3 套搭配，并可调用 AI 试衣模型把选定搭配「穿」到顾客身上生成效果图。

> 当前状态：**开发中** — M0、M1、M2、M3 已完成（真实 Aidge 试衣出图验证通过：约 15~25 秒/张，0.4 元/张）；下一步 M4（打磨与上线自检）。店铺私有数据仅保存在本地 `data/`，不纳入版本控制。

## 文档索引

| 文档 | 内容 |
|---|---|
| [01 · 需求与范围](docs/01-需求与范围.md) | 项目定位、用户旅程、功能清单、默认假设、待确认问题（已确认） |
| [02 · 架构设计](docs/02-架构设计.md) | 架构图、技术选型、模块与目录、核心时序、关键决策、配置项、成本 |
| [03 · Agent 与推荐设计](docs/03-Agent与推荐设计.md) | 工具定义、照片预检、尺码规则、推荐 JSON 结构、校验降级、评测用例 |
| [04 · 数据设计](docs/04-数据设计.md) | 商品字段 / CSV 模板、尺码表、商品图规范、SQLite 表结构、隐私与清理 |
| [05 · 接口与界面设计](docs/05-接口与界面设计.md) | REST 接口、试衣状态机、H5 页面、管理页、错误码 |
| [06 · 里程碑与验收标准](docs/06-里程碑与验收标准.md) | M0–M4 交付与验收、风险与应对、评审确认点 |

## 核心链路（一句话版）

商品 CSV 导入 → 顾客填身高体重（可选传全身照，视觉模型预检）→ Agent 结合店内商品推荐 2~3 套（含尺码、理由、价格）→ 顾客点击「生成上身效果」→ 阿里云 Aidge `AiTryOn` 虚拟试衣出图（OSS 临时签名链接中转，用完即删）。

## 技术栈（已定）

- 后端：Python 3.11+ / FastAPI / SQLite / httpx / Pydantic v2（项目内 `.venv`）
- 模型：阿里云百炼 `qwen3.5-plus`（推荐）、`qwen3.7-flash`（看照片，默认关闭深度思考 `QWEN_ENABLE_THINKING=false`）；虚拟试衣用阿里云 Aidge `AiTryOn`（`TRYON_PROVIDER=aidge`，`mock` 可离线联调）；百炼 `aitryon-plus` 经实测已不可用（404 Model not exist）
- 前端：原生 HTML/CSS/JS H5 单页，由 FastAPI 托管，无构建步骤
- 存储：本地 `data/`（gitignore）+ 阿里云 OSS 临时签名链接（供试衣 API 拉图，任务后即删）

## 快速开始（开发）

```powershell
# 1. 创建项目内虚拟环境并安装依赖
uv venv .venv --python 3.11
uv pip install -r requirements.txt --python .venv

# 2. 生成虚拟测试商品数据（CSV + 占位商品图，写入 data/）并导入本地库
.\.venv\Scripts\python.exe scripts\seed_mock_data.py

# 3. 启动服务
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
# 管理页：http://127.0.0.1:8000/admin    健康检查：http://127.0.0.1:8000/api/health
# 手机（同 WiFi）：http://<电脑局域网IP>:8000/admin

# 4. 运行测试
.\.venv\Scripts\python.exe -m pytest -q
```

`.env` 从 `.env.example` 复制后填写：`DASHSCOPE_API_KEY`（百炼，北京地域，用于推荐与照片预检）、`OSS_*`（临时签名图片链接）、`AIDGE_API_KEY`（Aidge AiTryOn 试衣）；`TRYON_PROVIDER=mock` 可离线联调试衣流程（不花钱）。未配置 `DASHSCOPE_API_KEY` 时照片预检自动降级为「未检查」，推荐走规则引擎降级。

## 目录

```text
app/         FastAPI 应用（api/ 路由、services/ 业务、static/ 前端页面）
docs/        设计文档
templates/   商品导入 CSV 模板
scripts/     工具脚本（seed_mock_data.py 生成虚拟测试数据）
tests/       pytest 单测
data/        本地私有数据（不进 Git）
```
