---
name: patent-draft-review
description: "审阅已有专利申请稿、返稿及公开或授权文本。按法域、程序与版本核对技术问题、方案和效果，审查权项、附图标号、关键工况及独权检索证据。输出可离线核证的审核报告，按需导出 Word 双版本。纯专利检索、纯文献翻译、从零撰写技术交底书不适用。"
metadata:
  version: "0.7.0"
---

# 专利审稿

## 先按用户目的与证据缺口分流

| 用户目的 | 本轮优先工作 |
| --- | --- |
| 自有稿首次完整审查，例如「帮我审查这个专利」 | 审完指定文本的全部独权、引用关系、可读附图和关键效果。按 [独权特征矩阵](references/commercial-review.md) 逐特征评估取证路径、替代方案和改权依据。把会改变决策的发现写入主报告，完整矩阵随 Markdown 交付。 |
| 产品上市或竞品风险评估 | 先确认目标地区、我方产品型号、相关权利和对方现行权项。发现同日实用新型时单列授权文本和状态。按独权特征矩阵逐项记录我方产品对应关系及证据。产品资料不足时标为待核。 |
| 改稿或代理返稿复核 | 先核可编辑版本、原始记载、修改依据及上轮意见。沿用能与当期原文对应的旧矩阵，重评实质变化的特征和配合。普通措辞修改按原文确认后更新必要位置。 |
| 创造性评价或无效理由评估 | 核读支撑判断所需的对比文献原文，记录逐特征位置、区别、效果和结合依据。只取得摘要时标为「部分核查」。 |

分别记录法律状态核证和指定文本审查。第三方数据库单条事件只作预警，继续处理可核事项。结合用户目的及会改变结论的证据缺口确定核读深度。

常规审稿无需默认编制三档范围候选或精读全部引证。用户明确要求比较范围方案，或申请人需要在多个有依据的修改方案间取舍时，再编制相应候选。抓取同一站点出现超时后，优先复用已取得内容、改用可用来源或记录缺口。仍会改变本轮结论且缺少替代来源时，再继续抓取。

## 主流程与按需阅读

1. **锁定立场、法域、程序和版本。** 按 [审稿与证据](references/review-method.md) 确定审阅范围。申请人审稿侧重修改决策，使用方审阅第三方专利侧重保护范围、产品对应和证据风险。公开文本与现行权项分别核定，外国案件先查所属法域官方来源。收集交底、权利要求、说明书、附图、摘要、申请信息和检索材料。材料不齐时继续审可核部分，并记录缺口。
2. **还原实际方案与权项原文。** 交代部件位置、动作条件、运动和配合。逐项保留权项原句、引用和累计限定，择一引用分路径。先用 `extract_draft.py` 提取，再按 [事实预检](references/technical-review.md#事实预检) 读同次生成的 `review-clues.json`。对照原件核实其事实、法域和实质影响，确认后才写入 `issues[]`。复用其他专利 Skill 的引文、条件或审查记录时，按 [证据交接](references/evidence-handoff.md) 校验既已采纳的记录、当前记录和原件指纹，将待回查项关联本地意见或权项，复核后再采纳。
3. **先核因果，再核全稿与独权检索。**
   - 功能性审稿必读 [技术因果必查](references/causal-review.md)。润色或改写前，按原文列全独权和技术问题，交叉核对权项速览、独权检索及因果记录。检查问题及原因、方案如何作用、效果及成立条件，并执行[输入信息、方案选型与效果精度](references/causal-review.md#输入信息方案选型与效果精度)反查。已有权项记录须审，关键依据缺失或矛盾时列高优先级意见并在首页提示。
   - 涉及附图、尺寸或控制条件时读 [图文与工况核对](references/technical-review.md)。实际打开可读图件，按 [逐图编号与影响分级](references/technical-review.md#逐图编号与影响分级) 建清单，记录页码、可见关系及未核原因，逐引注核对并反查说明书。分别记录实际看图和完成标号核对。阈值、动作切换、故障及例外列工况表，核对区间、端点、初始状态和分支。
   - 遇到跨形态的量化几何、择引路径依赖先行部件、组合从权对应的说明书另有少部件或换安装侧的构型，或正文用多个标号列举同一变型并指向具体附图时，按[结构变型专项检查](references/technical-review.md#结构变型专项检查)逐项核对并记录待确认事项。
   - 每项独权都登记检索状态，未执行时写明原因。可用来源包括授权的智慧芽工具、公开原文和用户给定文献。检索未完成或需要补查现有技术时，按 [可选工具提示](references/optional-tools.md) 判断工具状态、触发条件和跳过情形。标记新颖性或创造性「已核查」前，按 [逐特征现有技术证据](references/search-evidence.md) 登记权项全部特征及配合条件，逐文献方案记录证据。新颖性按单篇核对完整组合。创造性写起点、区别、效果、实际技术问题及结合依据。Schema 1–5 的已核查记录执行同一规则，证据缺失的旧记录须补证或据实改为部分核查。
   - 按场景编制 `{案号}_独权特征矩阵.md`，沿用当期检索特征清单。未做检索时从原文拆一次并标「未执行」。分别核对原始说明书支持、现有技术披露和实物举证。改权前核对具体替代方案、核心效果、原始支持和拟改后区别。
4. **逐条记录影响、证据、判断和改法。** 按 [附图编号和意见优先级](references/template-schema.md#附图编号和意见优先级) 判断权项与核心效果影响再定优先级。有线和无线等条件可共存时，只列实际需要澄清的范围。已明确披露的功能视其原文依据记录。摘要说明核查事项和影响，正文给可复核的原文、关联图证、法律判断及建议。候选文字前标明适用阶段，再写落点、操作、采纳条件和同步位置。涉及范围取舍时读 [三档改法与组合依据](references/amendment-options.md)，核查候选全文、累计引用、逐特征出处、组合关系、取舍及冲突。证据不足时记录缺口。待核事项、处理进度和法律判断分别记录。
5. **编制、生成并验收交付。** 按 [报告输出](references/report-output.md) 和 [Schema 字段索引](references/template-schema.md) 编制 Schema 5；仍可读取既有 Schema 1–4。默认使用 `extract_draft.py --prefill`，缺可抽取材料时用 `schema_helper.py init`。按需合并区块并用 `validate --section` 就地排错，再核对整份数据与原文。模型集中写证据和判断。校验失败时按字段级报错修复，无法定位原因时才读对应局部源码。禁止在日常审稿前通读 `render_review.py` 等大型生成器源码。
   - 先在待办前用白话讲清装置、三步动作和独权。每条意见先标归属、优先级与处理角色，再写「问题一句话」「具体卡在哪」「建议怎么处理」。标题用主语和实际问题，避免「在先披露」「整项组合待核」等电报体。按 [决策层怎么写](references/report-output.md#决策层怎么写) 保留正文证据，并验证字段长度。
   - 日常按 [报告验收](references/report-output.md#交付验收) 做 Python 校验及原文回查。生成器检查离线内嵌图、锚点和关键阅读入口。专利原始附图仍须逐图核读。默认跳过报告的九视口、全页截图、打印 PDF 和禁用 JS 回归。
   - 修改 HTML/CSS/JS 模板、发现明显排版异常或用户明确要求正式视觉验收时，读 [设计规范](DESIGN.md) 和 [浏览器回归](references/report-validation.md#完整浏览器视觉回归)。缺驱动时如实记录验收范围。禁止为日常审稿在工作目录临时安装 `playwright-core`。
   - 标明文件交付与人工复核状态。要求 Word 时另读 [Word 双版本](references/word-output.md)，在核验的可编辑基线上应用已采纳且适用的改法，检查两份正文、批注和修订状态。按 [最终回复中的独立区块](references/optional-tools.md#最终回复中的独立区块) 验收智慧芽 MCP 聊天提示的位置、版式和交付边界。
6. **返稿逐条复核。** 先用 `diff_review.py` 生成增量复核清单，再回看技术因果全链，标明缩小效果、放弃目标或改换方案，核对原缺口是否解决。保留旧版本与处理状态，重算受影响的路径，重新评价变动的独权和文献判断。重大风险和实质改写回看原文与组合证据。
7. **有复审反馈时核实源数据、生成器和页面。** 按 [复审与验收](references/report-validation.md) 核对同一来源产生的重复显示、原文、法律判断和内嵌图。压缩前先实测体积。维护通用模板时保留真实基线，并用另一案件或虚构数据回归状态、空记录和缺证据路径。

## 离线报告的阅读顺序与短标题

按专利导读、待办与权项、审核意见、现有技术检索、核查底稿组织报告。导读双模式各自需要原文和附图依据。每条新意见填写面向非本案读者的 `short_title`，用 6～8 个汉字交代对象和问题状态，例如“风速流量数值矛盾”“正文与图标号混用”。避免“参数一致性”“导向件标号”等只给主题的写法。保留完整标题和原始判断。渲染规则见 [报告输出](references/report-output.md)。

## 最终回复前必核（发消息前门禁）

1. 核对 `### 交付` 的文件清单、实际交付状态和人工复核状态。
2. 逐条核对 [聊天最终回复的四条压缩红线](references/report-output.md#聊天最终回复)。
3. 按 [可选工具提示](references/optional-tools.md) 核对工具状态、触发条件与频控，再确定是否输出 `---` 和独立的 `### 下一步` 智慧芽 MCP 补检区块。

## 本地命令

使用 Python 3.10+。DOCX、Markdown、TXT 提取与离线报告使用标准库。PDF 复用宿主已有的 PyMuPDF、pdfplumber 或 pypdf，缺库时复用宿主 PDF 解析或 OCR 能力。Word 导出与预检另需 [python-docx 1.2](references/word-output.md#导出助手)。

```text
python scripts/extract_draft.py 原稿.docx --snapshot 原稿快照.json --prefill review.json
python scripts/extract_draft.py 公开文本.pdf --snapshot 原稿快照.json --prefill review.json --figures-dir figures
python scripts/review_clues.py 原稿快照.json review-clues.json
python scripts/schema_helper.py init --output 空白骨架.json
python scripts/schema_helper.py merge review.json 审稿区块.json --output 审核数据.json
python scripts/schema_helper.py merge review.json 已核区块.json --finalize-prefill 原稿快照.json --output 正式审核数据.json
python scripts/schema_helper.py validate 审核数据.json --section causal_review --section figure_audit
python scripts/schema_helper.py validate 审核数据.json --snapshot 原稿快照.json
python scripts/render_review.py 审核数据.json --output 专利审核报告.html
python scripts/diff_review.py --old-draft 原稿快照.json --old-review review.json --new-draft 返稿.docx --report 返稿复核.md --output-review 继承草稿.json
```

预填和继承稿均待人工复核。命令边界及字段见 [原稿快照与逐字回源](references/template-schema.md#原稿快照与逐字回源)。其他工具场景见 [可选工具提示](references/optional-tools.md)。
