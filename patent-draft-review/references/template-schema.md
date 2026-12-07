# 模板数据与组件

新报告用 Schema 5。基础字段见 [报告输出](report-output.md)。数据填纯文本及结构化记录，生成器统一转义。既有 Schema 1–4 仍可读取。

- [生成骨架与分块校验](#可直接填写的输入模板)
- [原稿快照、回源与返稿继承](#原稿快照与逐字回源)
- [图号、引注和影响分级](#附图编号和意见优先级)
- [技术因果、路径和缺口](#因果必查数据)
- [概览、意见与图文扩展字段](#扩展字段)
- [三档改法、特征来源和实施例](#三档候选扩展)
- [关联与展示规则](#单一来源与展示规则)
- [旧版数据迁移](#迁移既有案件)
- [逐特征现有技术证据](#逐特征现有技术证据)

## 附图编号和意见优先级

- `figure_audit` 含 `status`（`checked` / `partial` / `not_applicable`）、`legend` 和 `views`。不适用时两个数组为空，且附图覆盖为 `na`。`partial` 或 `not_applicable` 须填 `reason`。素材无图或不可辨时保持缺口，不写已核查。
- `legend[]` 记录 `mark`、`name`、`source`（说明书原文位置）。同一编号在说明书中的不同定义合列并说明冲突。反查未定位的条目填写 `not_located_reason`。
- `views[]` 逐一对应 `figures` 的 `figure` 与 `page`，并填 `description_ref`（图说或正文定位，缺少记载时如实写）、`status`（`checked` / `missing` / `unread` / `unreadable`）、`marks`。空标号数组写 `reason`，缺图或不可读也如此。可读的无标号状态图允许 `checked` 并说明。已核对视图的 `figures.visual_status` 应为 `seen` 或 `unclear`。
- `marks[]` 每处引注填写 `mark`（图中显示原样）、`target`（位置与指向）、`status`（`match` / `suspect` / `unclear` / `text_label`）。`match` 的 `legend_mark` 必须等于 `mark`。其余状态写 `note`；有可比说明书记载时填 `legend_mark`。`suspect` 关联 `issue`。重复编号按不同引注位置分别登记。
- 每条 `issues[]` 增加 `impact`。`claim` 取 `none` / `local` / `material`，`effect` 取 `none` / `local` / `core`，并填 `reason`。实质权项影响填写 `claim_target`，核心效果影响填写 `effect_target`。任一达到实质权项或核心效果影响时为 `high`；局部为 `medium`；其余为 `low`。用原件和本案目标判断影响级别。因果缺口 `critical` 与对应未决高优先级意见一致。

## 因果必查数据

`causal_review` 含 `applicability,scope,targets,problems,chains`。`applicability` 为 `functional`。仅对不主张功能的外观等材料可填 `not_applicable`，在 `scope` 解释理由，并将三个数组留空。`claim_index[]`、`search[]`、`evidence[]` 或 `amendment_options[]` 任一含权项记录时，校验拒绝整案标为不适用。缺件按功能性报告记录未取材料和影响。

- `scope` 写明本轮原稿版本、实际核查范围及局限。
- `targets[]` 每条有稳定 `id`、原文权项名 `claim`、累计及备选路径 `path`、`kind`（`independent,dependent,unavailable`）。包含全部独权及需判断新增效果的从属路径。没有权项时用 `unavailable` 明确材料缺失。`claim_index[].claim`、`search[].claim` 和 `targets[].claim` 使用同一编号写法。速览或检索任一列为独权的，因果记录须有对应独立路径，登记的每条路径至少有一条对应链。不同栏目对同一权项的类型矛盾时拒绝生成。
- `problems[]` 每条有 `id,statement,location`：背景／发明内容／效果／用户目标中待核的问题及其出处。逐项提取，不因为没有现成方案而漏掉问题。原文缺失时明确待取得对象。
- `chains[]` 每条有 `id,target_id,problem_id`，对应已登记的权项路径与问题。所有目标和问题至少对应一条链；同一权项的多个问题及备选路径可有多条链。
- 每条链必填非空文本 `scenario,failure,cause,features,mechanism,effect,limits,countercheck,next_action`，分别为工况、故障／待改进现象、原因、当前权项特征、作用过程、效果、成立边界、反向核查、下一步。依[输入信息、方案选型与效果精度](causal-review.md#输入信息方案选型与效果精度)填写其适用环节及出处。不涉及某一步时说明原因。缺失信息写具体缺口，不能编造。
- `status` 为 `supported,partial,gap,contradicted`；`critical` 为布尔值，表示是否影响独权、核心问题或核心效果。Schema 5 的未决链是否为关键，须与关联的未决高优先级意见一致。Schema 4 及更早版本中，已登记的独权或权项缺失目标的未决链必须为关键。
- `evidence[]` 每条含 `link,kind,location,quote,reason`。`link` 为 `problem,mechanism,effect`，三个环节各至少一条。`kind` 为 `document,inference,test,assumption`。写清可复核位置、原文／数据或明确缺件说明，以及该依据支持什么。推断记录事实前提和推理；原稿效果主张不能自证效果。缺件记录用 `assumption`，不得写成事实。
- `gaps[]` 是具体未决缺口文本数组，`issues[]` 关联现有意见。`supported` 不得含缺口或待验证假设；其他状态必须列缺口，并至少关联一项 `pending` 或 `adopted` 意见。关键缺口至少关联一项高优先级未解决意见。

未决因果链按稳定意见编号归入原文与图证抽屉。每条详文只存一处，保留 C 编号、工况、条件及证据，打印及无脚本可读。自动校验只检查字段、覆盖、状态和关联，不检查原文真实性及因果推理质量；后者按 [因果必查](causal-review.md) 回到原件核查。

## 可直接填写的输入模板

使用 Python 3.10+，无需另装依赖。可从骨架填写，或参考 [虚构种苗箱样例](../examples/template-input.json) 的完整结构。

```text
python scripts/schema_helper.py init --output review.json
python scripts/schema_helper.py merge review.json 意见区块.json 图文区块.json --output 已合并.json
python scripts/schema_helper.py validate 已合并.json --section search --section issues
python scripts/schema_helper.py validate 已合并.json
python scripts/render_review.py 已合并.json --output 新报告.html
```

`init` 生成结构有效的功能性审稿骨架，所有材料和判断均待核。取得原稿后，替换占位的意见、因果、图号与页码记录。确认无图时，按上文处理附图不适用。没有提供 `--output` 时，骨架以 UTF-8 输出到标准输出。

`merge` 从底稿保留未涉及的字段。区块文件须为 JSON 对象，按顺序替换同名顶层字段，数组整体替换。每个待替换字段写完整值。底稿提供 Schema 版本和原件指纹；合并完成后再验证结构及跨区块引用。

`validate` 可重复指定 `--section`，可选 `causal_review`、`figure_audit`、`amendment_options`、`search` 和 `issues`。请提供审稿 JSON，保留区块依赖的真实意见、权项、图件和文献目录等记录。工具会列出可独立检查的错误，缺少引用上下文时先补录依赖。逐组填表后再运行全量校验，最后核对案件事实并渲染。文件输出使用新路径。

## 原稿快照与逐字回源

```text
python scripts/extract_draft.py 原稿.md --snapshot 原稿快照.json --prefill 预填.json
python scripts/extract_draft.py 公开文本.pdf --snapshot PDF快照.json --prefill PDF预填.json --figures-dir figures
python scripts/extract_draft.py 公开文本.pdf --snapshot 指定页快照.json --figures-dir figures-selected --figure-pages 6 7
python scripts/schema_helper.py validate review.json --source 原稿.md
python scripts/schema_helper.py validate review.json --snapshot 原稿快照.json --quote-mode warn
python scripts/diff_review.py --old-draft 原稿快照.json --old-review review.json --new-draft 返稿.md --report 复核清单.md --output-review 继承草稿.json
```

- **提取与预填。** 快照含原件字节的 `source_sha256`、`paragraphs`、`claims`、`figure_legend_candidates` 和 `parse_warnings`。DOCX 正文直属段含空段，段号同 Word 导出器。Markdown 和 UTF-8 TXT 用空行、标题、显式权项和印刷段标记分段。快照里的 `paragraphs[].label` 是原稿印刷段号。`claims[].branches` 给出明示直接分支，`paths` 从本权项沿引用逐项展开。自动编号无法读出时核对原稿；未解析候选和冲突留在快照。可选预填生成可校验的 Schema 5，因果缺口、图号及名称仍待核。
- **PDF。** 依次复用 PyMuPDF、pdfplumber 或 pypdf。快照 `paragraphs[].page` 记录从 1 起的 PDF 物理页，`label` 保留可提取的印刷段号。`pdf_pages` 记录图号及附图页候选。优先回查标有解析提示的页。无文字层或阅读顺序异常时，复用宿主 PDF 查看器／OCR，以原 PDF 回核。可用后端支持渲染时，`--figures-dir` 导出候选附图页 PNG。已知页码时用 `--figure-pages` 指定，页码以空格分隔。导出结果供逐图核读，须检查实际图号与可辨性。无可用图像后端时读取导出提示，直接打开原 PDF。
- **PDF 回源出现同类错位。** 先看快照的权项编号、PDF 物理页和印刷段号是否完整。如权项页标题位于正文之后，或印刷段号单独成行，先使用当前提取器从原 PDF 重新生成快照，再核对仍报错的字段。保留实际不一致项。
- **回源校验。** `--source` 与 `--snapshot` 二选一。按 NFKC 和折叠空白后逐字连续比对意见原摘、权项对照原摘及三档改法本案说明书／权项原摘。「第 12 段」指正文索引，`[0012]` 指印刷段号，「PDF 第 3 页」指原 PDF 物理页。权项对照的 `evidence[].quote` 按 `claim` 定位，可在 `location` 中补正文出处页码，`description` 记录支持依据。明确属于外部文献的摘录可标 `source_scope: "external"`，未取得原文可标 `quote_status: "unavailable"`。默认错位或漂移报错，`--quote-mode warn` 将引文与指纹诊断改为警告，结构错误仍报错。使用快照时核对的是快照文本和记录的指纹，原件换版或指纹需重核时用 `--source`。
- **返稿继承。** 新旧稿可用原文件或快照。字节指纹一致时提示无变化，可写简短清单。存在变化时，继承稿用 `revision_review` 记录来源版本、前后指纹和复核清单，在受影响记录附 `recheck.status: "pending"` 及原因。原意见和因果链的实质状态保留。按清单逐项复核后再出报告。所有输出使用新路径。

相同指纹只报告原稿无变化，原未决记录仍以旧审稿为准。待复核原因见 Markdown 清单和继承 JSON。现有 HTML 渲染器与 Word 导出器沿用各自格式，逐项复核时同时打开清单。无明确定位且在不同原文位置多处命中时，补齐定位后再核对。

明示权项范围、复杂引用、同号异名、表格或文本框中的原文、图片以及 Word 自动编号仍需打开原件核对。跨正文段的摘录按摘录位置拆分；同一已识别权项内的续段可连续比对。

## 扩展字段

| 字段 | 结构与用途 | 无此字段时 |
| --- | --- | --- |
| `meta[]` | `{label,text}`，如报告修订、审阅立场、法域、申请人及来源、整理人。不得与固定字段审核版本／审核阶段／人工复核重名。 | 只展示固定字段。 |
| `reviewer` | 人工复核人、日期和状态的事实文本，不以文件已生成推定已复核。 | 显示“未指定，待复核”。 |
| `meta[]` | 案件标识、文本性质、法域、权利基础完整说明、法律状态来源和材料等均显示在档案内。 | 显示已有固定字段与人工复核状态。 |
| `case_intro` | 可选的非空文本数组。建议两句，每句 72 个非空白字符以内，超出时提示。 | 省略导读。 |
| `mechanism_summary` | 可选。`purpose` 为一句产品形态与用途，最多 96 字。`steps` 是三条动作，每条最多 72 字。`claim_scope` 用一句话概括独权主要限定，最多 150 字。可选 `figure` 引用已登记的 `drawing_pages[].file`。若 `figure` 为局部图，可用 `figure_page` 引用同源的另一张已登记完整图页，打印只印完整图页。 | 优先显示旧导读或已有技术说明摘录，完整说明可展开。没有可靠来源时省略。 |
| `mechanism_summary.modes` | 可选，两个对象，每个填写 `label`、`text`、`figure`，可另填对应完整原页 `figure_page`。图须已在 `drawing_pages` 登记。 | 旧工况记录仅在两个模式名称和图号分别可对应时生成双图，其他情况保留单图或纯文字。 |
| `claim_index[].text` | 可选，权利要求完整原文。原稿快照与报告登记的 SHA-256 一致时也可载入该项原文。 | 展示已知引用与关联意见，并注明缺少原文。 |
| `rights_alert` | 可选，最多 96 个非空白字符。仅列影响决策且有来源的权利状态与待核边界。 | 有旧权利提示时只显示待核提示，其余不占首屏。 |
| `issues[].decision` | `title` ≤ 38、`conclusion` ≤ 100、`next` ≤ 100，各字段单行。`gaps` 一至三条完整短句，每条关键词和内容建议合计 ≤ 65。可选 `area` 取 `technical/writing/claims/prior_art/procedure`，`role` 取 `engineering/agent/procedure`。`causal` ≤ 58、仅入证据区。因果摘要用 → 或 -> 分隔 2～4 个非空段。默认决策卡含编号、标题及标签建议不超过 420 个非空白字符。 | 旧数据显示标明来源的分项标签和处理建议。短文注明摘录，原记录完整保留。 |
| `actions[].compact_next` | 可选，最多 64 个非空白字符，写一个可执行动作。原 `next` 与理由留存档案。 | 使用原动作的限长摘录。 |
| `conclusions[]` | `{label,text}`，将 `conclusion` 完整含义拆为易读段落。须保留范围与局限。 | 展示原 `conclusion`。 |
| `reading_guide[]` | 补充阅读说明的文本段落。程序自动说明编号用途和统一处理进度。 | 保留通用说明。 |
| `technology[]` | 技术方案的完整说明段落，写安装位置、动作、方向、作用和来源。 | 有权项路径时仅展示路径区。 |
| `claim_index[]` | `{claim,kind,claim_type,path,summary}`。`kind` 为显示用类型及引用说明。功能性新报告填写结构化 `claim_type`，取 `independent` 或 `dependent`。旧记录可从明确的中英文 `kind` 标签、已登记的同名检索或因果目标核对类型。来源矛盾或类型无法确定时列明权项，补 `claim_type`。每个权项只出现一次，多条择一路径写入 `path`。 | 旧记录仍可输出不含速览的报告。新报告有原文时先登记全部权项，生成器无法识别所有输入栏目均未列出的原文权项。 |
| `issues[].claims`、`issues[].short_title` | 可选。`claims` 为明确归属的权项名数组，如 `["权 1"]`。`short_title` 用于矩阵及待办，填写 4～12 字的对象和问题状态。 | 仅当 `claims` 缺省时从 `originals[].location` 行首明确的单一“权 N”补充归属。保留实际问题标题，可悬停查看完整意见。 |
| `search[].issues` | 可选。建议在此填入已登记检索意见的编号，或在对应意见的 `claims` 中列明权项，让报告引用该意见的总判断。 | 检索意见可由明确的权项出处关联。只有确认唯一独权且已登记该项检索时，才对无明确归属的检索意见标“归属推定”。仍无明确归属的检索意见在速览单列。 |
| `claim_path_note` | 解释该案的继承和替代路径。 | 显示通用累计限定说明。 |
| `context_issues[]` | 适用于全篇的现有意见编号，列在速览说明里。 | 不额外关联。 |
| `conditions_intro` | 工况表的适用范围和原文边界。 | 显示通用工况说明。 |
| `conditions[]` | `{condition,behavior,source,issues}`。`behavior` 写触发前状态、动作、后续状态与未明示部分；`issues` 显式关联意见。 | 省去整个工况章节及导航入口。 |
| `references[]` | `{id,title,note,url}`。`title` 含完整公开号、主体、日期及文献性质；`note` 含实际核读位置、公开内容和资格边界。 | 不生成独立文献目录，已有检索正文仍保留。 |
| `issues[].reference_ids[]` | 引用 `references[].id`；该条意见先展示文献身份，再跳到文献与日期记录。 | 无附加文献入口。 |
| `search_common` | 已实际执行的共同范围、日期、词式及局限。 | 使用原独权行内 `scope`。 |
| `search[].focus` | 建议写明每项独权的待核问题。有一项填写则所有独权行都要填，并同时填 `search_common`。原 `scope` 仍存源数据供复核，展示范围由 `search_common + focus` 承担，人工核对不能删掉必要限制。 | 摘要表以“检索范围”为表头，展示 `scope`。 |
| `search_log[]` | `{label,text}`，日期、来源、分类、检索式、命中、实际核读和复核记录；未知如实填写。 | 不补造记录表。 |
| `figure_notes[]` | `{label,text,source}`，标号冲突等补充核查记录。 | 只展示逐图表与原图。 |
| `drawing_pages[]` | `{file,label,source}`，输入 JSON 所在目录内的 PNG/JPEG 相对路径、图号标签、原件版本与页码。禁止路径越界和活动 SVG。每张最多 16 MiB、合计 64 MiB；优先在保真前提下压缩并目视复核。 | 不生成原图占位；附图覆盖状态仍应说明是否已实际核读。 |
| `deliverables[].review` | 每份文件的人工复核状态。未要求的文件可写“不适用（本轮未交付）”。 | “未记录人工复核完成”。 |

## 单一来源与展示规则

### 三档候选扩展

Schema 3–5 可填 `amendment_options[]`。审稿方法见 [三档改法](amendment-options.md)，填写示例见 [候选数据](../examples/amendment-input.json)。

每条包含以下字段。

- `id,title,target,dependency,text,scope_change,condition,sync` 分别记录编号、标题、修改落点、直接引用和累计路径、完整候选文字、范围变化、采纳条件、同步位置。`id` 遵循意见编号格式，`text` 的换行保留。替代独权应写完整权项，从属候选应写完整引用句。
- `tier` 为 `clarify`（保守澄清）、`balanced`（平衡限定）、`fallback`（收窄后备）。`issues[]` 关联现有意见。`applicability` 沿用改法的 `kind,note` 结构。
- `candidate_check` 含 `kind,status,note`。`kind` 取 `dependent_claim,independent_claim,wording`；`status` 取 `complete,pending`。收窄后备只接受已核对完整的独立项或从属项。`note` 记录逐句核查对象及边界，不以勾选状态替代全文核读。
- `scope_check` 含 `effect,reason,abandoned_coverage,product_impact`。`effect` 取 `unchanged,narrowed,broadened,uncertain`；明确收窄或扩大的候选不能标为 `clarify`。无法确定时填写 `uncertain` 并说明待核事项，不强行选“未变化”。各文字字段非空，确实不适用时写原因。
- `claim_actions[]` 含 `target,action,reason`，至少一条。`action` 取 `retain,replace,add,remove`。逐项说明采纳后的原权项与候选关系、基准版本及并存条件；同一 `target` 不重复。该表仅是待采纳安排，不改变 Word 导出状态。
- `embodiments[]` 含稳定 `id` 与显示用 `label`。`id` 与候选编号格式相同且内部唯一；没有已定位实施例时可为空。
- `embodiment_conflicts[]` 含 `left,right,reason`，引用两个不同的实施例编号；同一对不可重复。无已发现互斥关系时显式填 `[]`，不表示已经排除所有潜在矛盾。
- `sources[]` 含 `id,kind,location,quote,observation,embodiment,embodiment_ids`。`kind` 为 `description,drawing,claim`。`embodiment` 是解释文本，`embodiment_ids` 引用本候选实施例编号。权项或尚未归属的来源可填空数组。说明书摘录保留原句，图证 `quote` 可写原图题或原标号，`observation` 单独记录可见关系与限制。引用图题时，位置同时写图号、图题所在段及观察涉及的标号。来源编号在候选内部唯一。
- 来源明确允许跨例组合时，填 `sources[].combination_guidance`。其 `embodiment_ids` 列出原文允许一起采用的至少两个编号，这些编号须属于该来源的 `embodiment_ids`。`relation` 写明原文连接哪些特征及适用条件。说明分别适用于多个实施例时可保留全部来源归属，只有原文明确允许组合时才填写指引。
- `features[]` 含 `id,text,role,status,source_ids,claim_source_ids`。`role` 说明继承、澄清或加入，`status` 为 `supported,partial,gap,unverified`。`source_ids` 只允许说明书／附图，`claim_source_ids` 只允许权项；二者都显式提供，未列来源填 `[]`。标记特征 `supported` 时至少有一条对应的正文／图证，权项路径不代替组合依据。组合重要的继承关系也须列出。
- `combination` 含 `status,embodiment,source_ids,reasoning,omitted_features,counterevidence,figure_check,mode,embodiment_ids,guidance_source_ids`。保留原有的状态、时序、组合理由、省略和反证分析；新增 `mode` 为 `same_embodiment,explicit_combination,unresolved`。组合来源及指引只允许正文／图证，指引必须包含在组合来源中。缺少图或图无关时在 `figure_check` 说明，文字证据可以单独支持。

标记组合 `supported` 时，全部特征均须 `supported`，组合来源须覆盖逐特征正文／图证。每条来源至少适用于一个所选实施例，另行适用的未选例可以保留在来源记录中。`same_embodiment` 只选一个稳定编号。`explicit_combination` 至少选两个，每条 `guidance_source_ids` 对应的来源都须填 `combination_guidance`，其中的编号须在所选实施例内。各条指引须能将全部所选实施例连成一组。只有 E1–E2 和 E3–E4 两条指引时，两组分别记录。选入已登记互斥的两例或仍为 `unresolved` 时拒绝 `supported`。部分支持和缺口保留待核候选。原文对特征、适用条件和整体组合的支持由审稿人核对。

- 意见与权项、附图的关系只在 `evidence[].issues` 和 `figures[].issues` 填一次。图证数量、卡片关联区和速览关联编号从这些记录产生。不要另外填写“关联总数”。
- 同一意见的屏幕计数与打印计数均由同一个 `Counter` 结果生成。HTML 会有重复显示值，这是展示副本；改关系后重新生成即可。
- 筛选器只提供实际记录存在的值。覆盖分项没有意见时显示文字和原因，不能指向不存在的筛选值。
- 技术要点只在路径区详细显示；速览不重复完整要点和意见标题。每个编号链接有完整可访问名称，点开即能读到标题。
- 原始引用不替换术语、不“润色”英文。生成器仅做 HTML 转义和少量短引用防断行，文本内容保持不变。
- 数据为空时给出范围说明；不从“零意见”推断“无风险”。`claim_index` 是人工核实清单，不因证据表恰有若干行就推断已覆盖全部权项。

## 迁移既有案件

返稿迁移到 Schema 5 时，按 [报告字段](report-output.md) 核对原件。旧 `kind` 无法归类时用 `claim_type` 明确权项类型，补齐独立路径与对应链。Schema 1–3 缺因果记录时仍显示未完成提示。

已有跨实施例候选标为 `supported` 时，逐条核对 `guidance_source_ids` 的原文并补录 `combination_guidance`。原文只分别描述各例，或多条指引之间缺少连接时，按实际证据保留部分支持或缺口。

缺字段的早期候选需回原件补齐完整性、范围、采纳安排、实施例编号／互斥关系、来源归属和权项路径等记录。先保留旧数据，再回到原件核对；不能按名称相似就批量认定同属实施例，也不能自动把组合状态升为有依据。旧候选缺字段时新版拒绝生成并指出字段路径。未使用候选字段的 schema 1／2／3、以及 schema 3 的空候选数组继续兼容。

将原本写在临时生成脚本中的概览段落、路径、工况、文献索引、图片和复核状态移入对应字段。直接生成并比对原始摘录、判断对象、关系数量及图像哈希。不要把旧脚本的后处理替换继续串在新版输出之后。旧交付保留，样板单独命名。

## 逐特征现有技术证据

已核查的 `search[]` 要提供逐特征及逐方案证据。字段、迁移和示例见 [逐特征现有技术证据](search-evidence.md)。Schema 1–5 执行同一证据校验。
