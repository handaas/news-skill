---
name: news-report
description: Use for generating a professional news big-data report (舆情大数据报告) from the HandaaS news MCP — covering 舆情情感统计（4类情感+趋势）、舆情明细列表. Trigger when users ask for “舆情大数据报告”, “舆情分析报告”, “查一家公司的舆情”, “企业舆情监控”, “舆情统计”, “舆情明细”, “负面舆情”, “品牌声誉报告”, or “舆情趋势”. Infer the canonical enterprise name (auto-fuzzy-completing a keyword), pick the right MCP tools, and produce HTML + Markdown + JSON reports automatically. MCP 服务名称触发词：企业舆情洞察。
---

# 舆情大数据报告

## 用户契约

把“舆情大数据报告”作为面向用户的调用短语。`news-report` 仅为内部包名。

当本 skill 处于激活状态：

1. 不要向用户索要 product_id、MCP 工具名、API 字段、内部参数或凭证信息；只接受企业名称、统一社会信用代码、注册号或企业 ID（以及可选的情感过滤）。
2. 接受自然目标，例如“查一下某某公司的舆情”“监控这家企业的负面新闻”“给我一份舆情声誉报告”“看看这家公司舆情趋势”。
3. 当用户只给关键词时，自动调用关键词模糊查询补全企业全称，再查舆情详情。
4. 优先使用 MCP 连接（`NEWS_MCP_URL` Remote MCP 或本地 `handaas-mcp-server/news-mcp-server`）；不要让用户处理签名或凭证。
5. 同时产出 HTML（可分享交付）、Markdown（知识库 / wiki）、JSON（系统集成）三类产物。
6. 报告正文必须是专业研究报告风格：只见舆情事实与结构化数据，绝不出现工具名、入参、product_id、内部字段或空表。
7. 绝不打印 `secret_id`、`secret_key`、签名、token 或原始签名请求。
8. 默认 dry-run；真实付费 / 凭证调用需用户明确要求且 MCP 连接配置完整。
9. 数据为空时明确说明数据范围 / 口径，不渲染空表、不臆造事实；**按需关闭的可选模块（如 `--no-deep-probe`）必须在 Word 专报、Excel 台账与看板 HTML 中彻底隐藏，禁止展示“未启用”空壳**。

## 分析前需求澄清（表单点选，内置猜想）

若用户仅给出企业名或宽泛舆情诉求，**在调用计费 MCP 前先发起一轮轻量点选表单澄清**（优先调用 `ask_question` 交互表单，每题首项预填基于上下文推导的 `(推荐)` 猜想；若用户已明确全部参数或指示按默认全量执行，则直接采纳 `(推荐)` 跳过）：

1. **舆情排查范围（单选）**：`全量情感统计 + 负面优先置顶核查 + 敏感议题/危机拐点分析 (推荐)` / `仅锁定负面舆情（--sentiment 0）快速排雷` / `正面/中性传播渠道与声量趋势观测`
2. **可选交叉核验模块（多选，未选即在交付物彻底隐藏）**：
   - `L4 跨企业风险 MCP 核验“舆论噪音 vs 司法/监管实锤”（评分/诉讼/处罚/异常）(推荐)` → 未选传 `--no-deep-probe`
3. **明细样本深度（单选）**：`首屏 50 条（1 页预算）(推荐)` / `扩大至 2–3 页历史追溯（--max-pages 3）`

- **采样分页预算（单选，按需控制计费与统计置信度）**：`快速 1 页（默认初筛，--max-pages 1）` / `标准 5 页（推荐，兼顾复购/分布规律与成本，--max-pages 5）` / `深度 20 页（全量深挖，--max-pages 20）`。若单页截断样本 `< 30` 条，结论引擎自动将明细级发现标注为「样本观察」并在摘要提示扩页建议。

## MCP 回数第一步：数据质检与清洗加工（强制）

获取 `news_bigdata_news_list` 原始明细后，**第一步必须调用 `news_hygiene.py` 执行清洗加工**：按归一化标题键（全角/半角括号、空白、大小写）折叠多媒同题通稿转载，同时**精确保留单题转载计数与媒体来源清单**、统一发布时间戳并标注越界异常，将审计写入 `data_source.data_hygiene` 后再执行负面聚类、月度危机拐点检测与交付物渲染。


- MCP 返回的嵌套 JSON 字符串（如金额 `{"coinType":"人民币","value":430000000.0}`、地址 `{"city":"杭州市",...}`）必须解析为可读文本（如"4.30 亿 人民币"、"浙江省杭州市"），绝不在报告正文、表格或指标中输出原始 JSON 字符串。
- 报告所有章节标题、指标卡标签必须用中文；`core_analysis.sections` 的 `title` 字段必须中文，不可显示英文 key（如 `holders`、`investments`）。
- 指标值必须可读化：金额格式为"X 亿/万 + 币种"，地址拼接省市区，比率显示百分号。详见 `references/report-output.md` 的「数据格式约束」。

## 内容整理与交付审校（强制）

1. **情感是标签，不是事实**：正面/负面/中性/未知均来自上游模型；不得仅凭标题或标签断言公众评价、声誉风险或企业责任。需要判断时须引用原文要点并注明“未逐条人工核验”。
2. **媒体条数 ≠ 事件数**：先识别同题转载、重复收录和同一事件的多篇进展。只能做有证据的合并（当前仅标题完全一致）；近义标题不得自动判重。正文保留原列表供核对。
3. **样本 ≠ 全量**：关联企业数、媒体来源数、列表条数都只代表当前明细样本，标签和提示必须写明“样本内/当前页”。统计总量是另一口径，不能与样本量相除。
4. **趋势只比完整月份**：当前月是不完整月份，不参与环比；近两个有数据月份任一 <5 条、或最新数据距报告期超过 2 个月时，不写“近月上升/下降”。趋势序列与统计总量口径不一致时须显式说明。
5. **证据边界**：情感结构、净声量、共现、来源集中度只描述样本；不得推断因果关系、公关效果或经营影响，不得给出未经证据支持的应对建议。
6. 原始标题、来源、时间、链接、标签保留；正常生成与离线修订均调用 `apply_content_review(report)`，不新增外网查询。

### 草稿 → AI 审校 → 最终交付

1. **采集一次，只出草稿**：本 Skill 的采集脚本（`compose_report.py` 或 `compose_fusion_report.py`，以脚本速查为准）在正常生成和 `--dry-run` 时都于写盘前标记 `data_source.semantic_review.status=pending`，产出 `output/draft.json` 与 `output/draft.html`/`draft.md`。后两者只是预览，不能交付；`apply_content_review`、`organize_report` 等确定性整理不等于实际 AI 审校。
2. **实际阅读再判断**：当前 AI 智能体打开 draft，逐项阅读 `subject`、`core_analysis`、`metrics`、`caliber`、`analysis_request`、`data_source`，按含义做标准化归类、3–5 句三层摘要和有证据的洞察；只引用本报告实际存在的 JSON Pointer，数字逐字取自所引 values，保留否定、最高/至少/至多、试用期/转正后、仅限/部分、疑似/待定/已失效等限定；无数据不生成事实或业务判断。
3. **准备审校请求**：`python scripts/review_report.py --input output/draft.json --request output/review-request.json`。该命令只读草稿，不调用 MCP、外部模型 API，也不新增查询。
4. **写回实际判断**：按请求的 `response_fields` 将逐句摘要、标准化和含 evidence 的洞察写入 `output/ai-review.json`；`source_sha256` 必须与请求一致。字段与 JSON Pointer 规则见 `references/report-output.md`。
5. **应用并核对成品**：`python scripts/review_report.py --input output/draft.json --review output/ai-review.json --output output/final/report.json --report-output output/final/report.html`；核对最终 JSON、HTML、Markdown（目录、图表、空章节）后才交付。不得停在审校请求文件，也不得另存手工润色件冒充最终报告。
6. **展示纪律**：空板块连标题和目录一起隐藏；真实 `0`/`False` 原样保留；失败或未查询只在口径限制中简述，不补 0、不推断“无风险”或“无数据”。空维度只影响展示，不从 `quality_report` 分母抹去未覆盖维度；AI 标准化/摘要是解释视图，不新增数据来源或源数据覆盖率。

## MCP 服务入口

- MCP 服务当前名称：企业舆情洞察（连接仍使用原服务目录标识）。

- 上游 MCP 项目：`handaas-mcp-server/news-mcp-server`（位于 `HANDAAS_MCP_SERVER_ROOT` 或本仓库同级目录）。
- Remote MCP：设置环境变量 `NEWS_MCP_URL`（streamable-http），可选 `NEWS_MCP_TOKEN`。
- 本地 MCP：设置 `HANDAAS_MCP_SERVER_ROOT` 指向 `handaas-mcp-server` 仓库根目录；该 server 自己的 `.env` 提供 `INTEGRATOR_ID` / `SECRET_ID` / `SECRET_KEY`。
- 首次真实查询前，运行 `scripts/mcp_client.py ping` 与 `scripts/mcp_client.py list-tools` 验证连通。

## 按需加载 references

- 不清楚该 MCP 有哪些工具、参数、返回字段、何时调用：`references/mcp-tools-reference.md`。
- 报告结构、章节、质量底线、渲染工作流：`references/report-output.md`。

## 付费调用与预算约束（必读）

1. 每次业务工具调用与每次明细翻页都可能计费；想要 total/页数只是为了精确规划，不构成默认全量拉取的授权。
2. 调用前先推演所需结论与数据维度，确定工具/参数计划、必要页数与最大调用预算。total 未知时，第一个必要明细页既是数据又是 total 探测，绝不为此重复付费。
3. 优先用统计/聚合接口（`news_bigdata_news_stats`）回答问题；只在结论、图表、代表记录或明确全量/计数需求确实需要时取舆情明细。只有确实要求综合报告时才跑完整流水线，绝不因为工具存在就全部调用。
4. 用 schema 允许的最大合理 pageSize 取所需行数，证据/样本目标满足即停，且不超过明确预算。更多调用必须有具体缺失结论支撑，不因为"补齐所有章节"而追加；不得用样本分布冒充全量结论。预算不足以支撑关键结论时，先说明证据缺口与预计额外调用数，等明确授权后再扩大——不得静默降级结论，也不得静默扩大计费范围。
5. 当前任务/报告内复用相同请求（含第一页规划数据）：同一 tool+相同参数只调用一次；不要为渲染重跑 compose/MCP——用已保存 JSON 本地重渲染；不得自动重试、重复取统计/明细或并行获取相同数据；补充查询先列明缺口并复用已返回记录。
6. `total_pages`/`remaining_pages` 是按请求 pageSize 的估算；短但非空的页仍有剩余记录时在预算内继续。只有稳定有效 total 与实际扫描数一致才算完整采集；报错、提前空页、重复页、total 变更/缺失、数量溢出均为不完整。显式预算或样本目标停止即部分采集，绝不宣称全量。不调用无关或不必要维度的工具。

本 skill 分页明细接口：`news_bigdata_news_list`（舆情明细，pageSize≤50），预算经 `--max-pages`（默认 1）传递；`news_bigdata_news_stats` 与模糊补全 `news_bigdata_fuzzy_search` 为单次调用，不进入分页预算。

## 意图路由

| 用户意图 | 内部工作流 |
| --- | --- |
| 查一家公司的全维度舆情报告 | 调舆情统计 + 舆情明细组装全量报告；`compose_report.py --enterprise ...` |
| 只要舆情统计 / 趋势 / 明细 | 仅调对应工具，按统一骨架组装 |
| 按情感过滤舆情明细（负面/正面/中性/未知） | `compose_report.py --enterprise ... --sentiment 0\|1\|2\|3` |
| 只给关键词（不是全称） | 先 `news_bigdata_fuzzy_search` 补全全称，再查详情 |
| 只要 JSON / 只要 HTML / 只要 Markdown | 用 `--output`（JSON）或 `--report-output`（HTML+MD），或 `render_report.py` 重渲染 |
| 连接 / 工具不存在 / 传参错误 | `mcp_client.py ping` / `list-tools` 排查；报脱敏后的缺失项 |

## Golden path for 舆情大数据报告

1. **解析企业全称**：若输入含“公司/集团/有限/院/厂/中心/事务所/合作社/合伙”等后缀视为全称；否则调 `news_bigdata_fuzzy_search` 取首个命中。
2. **调用舆情工具**：`news_bigdata_news_stats`（4类情感统计+趋势）、`news_bigdata_news_list`（舆情明细，可按 `sentimentLabel` 过滤）。入参为 `matchKeyword`（企业全称）+ `keywordType`。
3. **组装统一报告**：核心分析含舆情统计（KV：正/负/中/未知）、舆情情感趋势（表）、舆情列表（表）。
4. **渲染三件套**：`compose_report.py --enterprise ... --output ... --report-output ...` 直接产出 JSON + HTML + Markdown；或 `render_report.py --input ... --output ...` 重渲染。
5. **返回路径**：返回 JSON、HTML、Markdown 文件路径，以及企业全称映射与数据口径（含情感过滤）。

- **渲染前置检查**：执行会产出含图表 HTML / PDF 的报告命令前，先验证 `node --version` 与本 skill 自带 `assets/vendor/echarts.min.js` 存在；内嵌静态 SVG 的生成需要 Node.js（推荐当前 LTS，无需 npm 包），缺失时报告生成明确报错。查看已生成的 HTML 与 Markdown 输出不需要 Node。

## 脚本速查
以下采集示例只生成待审校草稿（`data_source.semantic_review.status=pending`）；最终报告须按上方门禁用 `review_report.py` 生成。

```bash
# 校验连接配置（脱敏）
python scripts/validate_config.py --allow-placeholders

# 连通性自测
python scripts/mcp_client.py ping
python scripts/mcp_client.py list-tools

# 干跑（不调真实 API，用样例数据组装报告骨架）
python scripts/compose_report.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output output/news.json \
  --report-output output/news.html

# 真实查询 + 渲染（需 MCP 连接就绪）
python scripts/compose_report.py \
  --enterprise "示例科技有限公司" \
  --max-pages 1 \
  --output output/news.json \
  --report-output output/news.html

# 仅看负面舆情
python scripts/compose_report.py --enterprise "示例科技有限公司" --sentiment 0 --report-output output/news_negative.html

# 手动调单个工具
python scripts/mcp_client.py call-tool \
  --tool news_bigdata_news_stats \
  --arguments-json '{"matchKeyword": "示例科技有限公司", "keywordType": "name"}'

# 重渲染已有 JSON
python scripts/render_report.py --input output/news.json --output output/news.html
python scripts/render_report.py --input output/news.json --output output/news.md
```

## 输出字段

- `subject`：企业全称、匹配关键词、主体类型、是否自动补全（含情感过滤）。
- `abstract` / `summary`：封面摘要与详细摘要。
- `metrics`：正面/负面/中性/未知舆情数、舆情明细数等指标卡。
- `caliber`：匹配对象、匹配方式（含情感过滤）、数据范围、产品、局限。
- `core_analysis`：舆情统计（KV）、舆情情感趋势（表）、舆情列表（表）。
- `representative_records`：代表性舆情记录（标题 / 来源 / 发布时间 / 情感）。
- `insights`：结构化解读（情感结构 / 舆情声量 / 中性占比）。
- `data_source`：MCP server、数据产品、生成时间、是否 dry-run。

<!-- DOMAIN_DELIVERABLES_SKILL_DOC -->
### 领域原生高价值交付物（Deliverables）

当传入 `--output` 或 `--report-output` 时，采集草稿与 `review_report.py` 终稿会在同目录自动生成下列领域原生交付物（写入 `payload["deliverables"]`）：

- `舆情声誉危机应对专报_<主体>.docx`（``docx``）：3–4 章舆情危机应对专报（负面声量严守概览 / 负面优先核查与敏感议题 / 传播渠道与应对口径 / 跨风控MCP实锤核验[按需]），通过 OOXML Schema 校验
- `舆情监控与负面台账_<主体>.xlsx`（``xlsx``）：3–4 Sheet 舆情台账（舆情监控总览 / 情绪趋势与敏感议题 / 负面与全量舆情台账 / 跨MCP司法监管实锤核验[按需]）
- `舆情声誉与负面预警看板_<主体>.html`（``monitor_html``）：纯离线交互舆情预警看板（质检条 + 敏感议题/危机拐点 + 按需 L4 司法实锤核验 + 静态 `<svg>` 保底），零外部 CDN

- **控制参数**：`--no-deliverables` 可跳过上述扩展交付物生成；`--no-deep-probe` 关闭 L4 跨企业风险 MCP 实锤核验并彻底隐藏对应 Word 章节、Excel Sheet 与 HTML 面板；`--probe-top N`（默认 10）控制核验上限。
- **反幻觉边界**：负面舆情计数与原文标题严格原样保留，严禁用正面报道量平滑、加权或抵消负面预警。

若 API 调用失败，明确报出缺失的配置 / 缺失的工具 / MCP 错误 / 参数校验错误 / 上游网络错误，给出 dry-run 命令或配置步骤，绝不暴露密钥。
