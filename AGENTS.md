# patent-review-kit 项目协作地图与开发规范

本仓库维护 **专利审稿技能（`patent-draft-review`）** 源码、离线交互报告渲染器、WorkBuddy 分发打包工具与公开试用页。本文件仅作全局地图、按任务文档路由与通用红线入口，业务细则统一在下方路由指向的单源文档维护。

## 核心目录与按任务规范路由

动手修改前，按任务类型只读加载对应单源文档，不在本文件重复抄写审稿细则：

| 目录 / 任务场景 | 核心职责与必读单源规范 |
| --- | --- |
| [`patent-draft-review/`](patent-draft-review/) | 核心 Skill 包目录（随 `npx skills` 与 WorkBuddy 分发） |
| 审稿分流、流程与回复口径 | 先读 [`patent-draft-review/SKILL.md`](patent-draft-review/SKILL.md) 与 [`patent-draft-review/references/review-method.md`](patent-draft-review/references/review-method.md) |
| 技术因果、图文标号与检索证据 | 按需读 [`causal-review.md`](patent-draft-review/references/causal-review.md)、[`technical-review.md`](patent-draft-review/references/technical-review.md)、[`search-evidence.md`](patent-draft-review/references/search-evidence.md)、[`amendment-options.md`](patent-draft-review/references/amendment-options.md)、[`commercial-review.md`](patent-draft-review/references/commercial-review.md)、[`evidence-handoff.md`](patent-draft-review/references/evidence-handoff.md) |
| 审核数据 JSON Schema 与原稿回源 | 先读 [`patent-draft-review/references/template-schema.md`](patent-draft-review/references/template-schema.md) |
| 离线 HTML 报告排版、样式与视觉回归 | 先读 [`patent-draft-review/DESIGN.md`](patent-draft-review/DESIGN.md)、[`report-output.md`](patent-draft-review/references/report-output.md) 与 [`report-validation.md`](patent-draft-review/references/report-validation.md) |
| Word 批注版与清洁版双版本导出 | 先读 [`patent-draft-review/references/word-output.md`](patent-draft-review/references/word-output.md) |
| [`tools/`](tools/) 分发打包与校验 | 先读 [`tools/package_workbuddy.py`](tools/package_workbuddy.py)；WorkBuddy 包内路径仅支持根目录或一层子目录，且 `SKILL.md` 顶层字段仅允许 `name`、`description`、`metadata` |
| [`docs/`](docs/) 与 [`downloads/`](downloads/) | `docs/` 为 GitHub Pages 公开试用页与示例报告静态站点；`downloads/` 存放已构建的版本化发布压缩包 |

## 全局协作与发布红线

1. **单源维护与包内引用合法**：新增或调整审稿规则直接改 `patent-draft-review/references/` 对应专题文档；修改 `patent-draft-review/` 内 Markdown 链接或命令路径后，须保证 `tools/package_workbuddy.py` 引用校验零报错。
2. **Schema 向后兼容**：演进审核数据格式（当前 Schema 5）或修改 `render_review.py` / `schema_helper.py` 时，必须保持对既有 Schema 1–4 数据的兼容读取与退化提示。
3. **零重型依赖污染**：原稿提取（DOCX/MD/TXT）与离线 HTML 渲染仅依赖 Python 3.10+ 标准库（Word 导出按需用 `python-docx>=1.2`）；严禁在仓库或工作区临时安装 `playwright-core` 等浏览器驱动包，冒烟生成的临时 HTML/ZIP 输出到系统临时目录而非留在工作区根目录。
4. **并行工作树隔离与人工确认合入**：多任务并行改造走独立 Git Worktree，执行 Agent 不自行 `git commit` 或 `git push`；合入主干、覆盖 `docs/` 公开演示页或生成 `downloads/` 正式发版包前须经人工确认。
5. **测试分层控频**：编码途中不反复空跑全量测试或浏览器回归；代码写完先跑关联局部快测，仅在改到 HTML/CSS/JS 模板或排版异常时按需跑 `browser_review.cjs`，合并前统一跑一次门禁。

## 高频入口命令速查

- 单文件局部单测：`python -B -m unittest discover -s patent-draft-review/tests -p "test_schema_helper.py"`
- 全量 Python 单测：`python -B -m unittest discover -s patent-draft-review/tests -p "test_*.py"`
- WorkBuddy 打包器单测：`python -B -m unittest discover -s tools -p "test_*.py"`
- 示例报告渲染冒烟（输出至临时文件）：`python patent-draft-review/scripts/render_review.py patent-draft-review/examples/seedling-box/review.json --output <临时路径>/demo-local.html`
- WorkBuddy 分发包构建与死链核验：`python tools/package_workbuddy.py <尚不存在的临时输出路径.zip>`

## 开发约定（oil-dev）

- 快测：`python -B -m unittest discover -s patent-draft-review/tests -p "{target}"`
- 重测：`node patent-draft-review/tests/browser_review.cjs`
- 门禁：`python -B -m unittest discover -s patent-draft-review/tests -p "test_*.py"`、`python -B -m unittest discover -s tools -p "test_*.py"`
- 高风险：`patent-draft-review/SKILL.md`、`patent-draft-review/references/template-schema.md`、`patent-draft-review/scripts/render_review.py`、`patent-draft-review/scripts/extract_draft.py`、`patent-draft-review/scripts/schema_helper.py`、`tools/package_workbuddy.py`
- 禁改：`downloads/`
