# 企业舆情监测、多品牌对标与公开记录对照（`news-skill`）

支持企业舆情监测、多品牌比较（`--compare`）和负面报道核查（`--mode risk_verify`）。报告将报道与公开司法、行政处罚及经营异常记录对照，标明时间和相关性。交付可编辑 Word 报告和结构化 `data.json`。

## 一句话安装

### 给智能体的一句话安装指引（旷湖 SKILL 平台）

将下方整段复制给你的 AI 智能体，仅替换最后一行的 Token 即可完成安装、配置并按需正式执行真实查询：

```text
请帮我安装并配置 news-skill：
1. 阅读并遵循本 Skill 的 SKILL.md 与 README.md，仓库地址按网络环境二选一：
   国外环境：https://github.com/handaas/news-skill
   国内环境：https://gitee.com/handaas/news-skill
   按当前环境规范安装到实际包含 SKILL.md 的目录；保留已有配置，不默认全局注册。
2. 使用旷湖 SKILL 平台在线 MCP：配置 NEWS_MCP_URL（默认地址 https://mcp.handaas.com/news/news_bigdata，平台返回地址优先）；不部署本地 MCP，不索要 INTEGRATOR_ID / SECRET_ID / SECRET_KEY。
3. 将下方提供的完整 NEWS_MCP_TOKEN 仅作为本 Skill 专属环境变量 NEWS_MCP_TOKEN 注入运行 Python 的进程，不要配置或复用其他共享或跨 Skill 令牌变量；环境变量必须真正到达该进程，原样保留逗号等字符，不拆分、不解码、不放进 URL、不手动加 Bearer，不写入仓库、README、SKILL.md、示例配置、报告或终端历史，也不回显 Token 或原始鉴权错误。
4. 按本指引正式执行真实查询：使用 collect_data.py --build 按业务场景生成 Word 专报（.docx）、结构化 data.json，并通过 verify_gate.py 完成交付质量验收。安装依赖后在 Skill 目录运行 scripts/install_charts.py 校验离线 ECharts（隔离网络可用 --from-dir 指定本地资源目录），生成离线图表需要 Node.js，Word 高清图谱嵌入需本机可用 Chromium / Chrome / Edge。
5. 仅返回脱敏结果：安装目录、服务连接与工具元数据状态、真实查询数据范围与交付文件路径；缺少地址或 Token 时明确指出缺失项。

NEWS_MCP_TOKEN：<在此粘贴本人在旷湖 SKILL 平台获取的 news-skill 专属完整 Token>
```

### 命令行手动安装与环境变量配置

```bash
python3 -m pip install -r news-skill/requirements.txt
python3 news-skill/scripts/install_charts.py

# （可选）配置远程在线 MCP 服务地址与专属令牌；未配置时自动连接本地 handaas-mcp-server
export NEWS_MCP_URL="https://mcp.handaas.com/news/news_bigdata"
export NEWS_MCP_TOKEN="<你的专属令牌>"
```

独立检出时从 Skill 根目录运行同一组命令，路径去掉前面的 `news-skill/` 前缀即可。隔离网络可用 `python3 scripts/install_charts.py --from-dir <本地图表资源目录>` 校验并安装 ECharts 及许可证；图表生成和成品查看均支持离线。

> **令牌安全提示**：专属 `NEWS_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 运行环境与接入说明

- **运行依赖**：Python 3.10+（核心依赖见 [requirements.txt](requirements.txt)）；Node.js（推荐当前 LTS，用于本地 ECharts 静态 SVG 预渲染及 HTML 内联脚本校验；查看已生成成品无需 Node.js）；Word 专报依赖 `python-docx` 与 `Pillow`（本地生成 A4 场景封面插图），2x 高清图表通过 Playwright Chromium 或本机 Chrome / Edge 确定性软件渲染；若尚未安装浏览器，可执行 `python3 -m playwright install chromium`。
- **远程在线接入（推荐）**：在运行 Python 的进程中注入 `NEWS_MCP_URL` 与 `NEWS_MCP_TOKEN`；客户端直接读取进程环境变量，不从 Skill 目录配置文件读取密钥。接入后可运行 `python3 scripts/validate_config.py --allow-placeholders` 与 `python3 scripts/mcp_client.py ping` 核验连通与工具元数据。
- **本地 STDIO 联调（可选）**：未配置远程 URL 时，通过 `scripts/mcp_server_wrapper.py` 自动拉起相邻仓库 `handaas-mcp-server` 下的专属服务；网关凭据保留在服务端 `.env` 中（可用 `HANDAAS_MCP_SERVER_ROOT` 与 `HANDAAS_UNIFIED_ENV` 指定路径），本 Skill 不读取、不复制、不打印密钥。
- **查询边界与质量口径**：传入 `--dry-run` 仅使用离线样例验证链路、不消耗接口额度；省略 `--dry-run` 且连接配置就绪时将发起真实业务查询。所有示例命令中的 `output/` 路径均为本机输出目录，不包含在远端 Git 仓库中；`data.json` 在 `data_source.quality_report` 中分列章节覆盖率（`section_coverage_pct`）、各范围明细覆盖（`detail_coverage`）与字段完整率（`field_completeness`），并在 `data_source.call_usage` 记录调用统计与 `BILLING_UNKNOWN` 保护状态；分页与断点环境变量支持 `HANDAAS_TAIL_PAGES`（0–10，调整满足条件时的尾页补采上限）、`HANDAAS_STRATIFIED_PAGES=1`（超百页大样本场景按位置分段抽样）、`HANDAAS_CHECKPOINT_BATCH`（同自然日同条件复用已校验分页断点，存放在本机 `output/.page-checkpoints/`）。
- **Word 跨平台版式与零截断门禁**：Word 专报采用场景化 A4 全出血封面、跨平台无衬线字体回退链（`微软雅黑` → `PingFang SC` / `Noto Sans CJK SC`，避免 macOS/Linux 字体变形）与分句完整性保护；每次构建由 `scripts/verify_gate.py` 自动核验文件组合、图文一致、括号闭合、无截断残尾与零内部工程术语泄露。

## 使用方法

### 1. 离线样例快速验证（不消耗接口额度）

```bash
# 单企监测样例
python3 news-skill/scripts/collect_data.py \
  --enterprise "示例科技有限公司" --dry-run \
  --output-dir news-skill/output/dry_demo --build

# 多品牌对标样例
python3 news-skill/scripts/collect_data.py \
  --compare "示例品牌A有限公司,示例品牌B有限公司" --dry-run \
  --output-dir news-skill/output/dry_compare --build

# 负面报道核查样例
python3 news-skill/scripts/collect_data.py \
  --enterprise "示例环保科技股份有限公司" --mode risk_verify --dry-run \
  --output-dir news-skill/output/dry_verify --build
```

### 2. 单企真实舆情监测（多页近期 + 负面切片 + 风险记录对照）

```bash
python3 news-skill/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --max-pages 6 \
  --output-dir news-skill/output/news_case \
  --build
```

### 3. 多品牌舆情与风控底数横向对标（`--compare`）

```bash
python3 news-skill/scripts/collect_data.py \
  --compare "比亚迪股份有限公司,小米科技有限责任公司,宁德时代新能源科技股份有限公司" \
  --max-pages 4 \
  --output-dir news-skill/output/news_compare_ev_brands \
  --build
```

每家企业至少保留一页综合明细。若负面明细只差一两页，则根据首屏返回的总量调整剩余页数，采集仍在设定上限内。例如每页 50 条、负面总量为 156 条时，五页预算可涵盖一页综合和四页负面，四页预算可取得至多 150 条负面明细。

需要加深指定企业的综合明细时，可重复传入 `--compare-news-pages '比亚迪股份有限公司=103'`、`--compare-news-pages '小米科技有限责任公司=119'`。名称须与对标列表一致，页数为 1–200，包含首屏；达到来源总量或出现异常即停止。被指定企业的明细预算由该值单独控制，综合报道中的负面记录照常纳入分析。其余企业仍按 `--max-pages` 分配综合和负面明细。舆情汇总和公开风险核验维持原有范围。

### 4. 负面舆情与司法及监管记录对照（`--mode risk_verify`）

```bash
python3 news-skill/scripts/collect_data.py \
  --enterprise "北京碧水源科技股份有限公司" \
  --mode risk_verify \
  --max-pages 6 \
  --output-dir news-skill/output/news_verify_bishuiyuan \
  --build
```

### 5. 交付质量检查（支持位置参数与 `--dir`）

```bash
python3 news-skill/scripts/verify_gate.py news-skill/output/news_case
```

## 输出文件

全部场景均仅产出两项最终交付物（严格零 `.html` / `.xlsx` / `.md` / `.pdf` 冗余文件），并通过 `verify_gate.py` 内置交付质量校验：

- **可编辑 Word 专报（`.docx`）**：
  - 默认单企：`舆情声誉危机应对专报_<企业>.docx`
  - 多品牌对标：`多品牌舆情声誉对标专报_<短名>.docx`
  - 公开记录对照：`负面报道与公开记录对照专报_<企业>.docx`
  - 采用独立 A4 报告封面（首页隐藏页眉页脚，采用场景插图）、中文字体使用微软雅黑，语言设为 `zh-CN`、核心 KPI 概览、顶部「数据洞察」、2x 高清嵌入统计图表、双轨核验矩阵、负面清单，以及文末两个附录（`附录一：口径与边界` + `附录二：指标口径与专业术语注释`）。
- **结构化数据包（`data.json`）**：完整结构化分析数据、`data_insights`、`quality_report` 与 `risk_dual_track`。

### 快速查看示例交付物

全部业务场景示例成品已整理在 [examples/README.md](examples/README.md)，点击下方链接可直接快速查看：

| 示例场景 | 模式 | 快速查看 |
| --- | --- | --- |
| 比亚迪 vs 小米 vs 宁德时代 多品牌舆情对标分析报告 | `compare` | [Word](examples/news_compare_ev_brands/多品牌舆情声誉对标专报_比亚迪_vs_小米_vs_宁德时代.docx) · [JSON](examples/news_compare_ev_brands/data.json) · [说明](examples/news_compare_ev_brands/README.md) |
| 恒大地产集团有限公司 舆情大数据报告 | `enterprise` | [Word](examples/news_evergrande/舆情声誉危机应对专报_恒大地产集团有限公司.docx) · [JSON](examples/news_evergrande/data.json) · [说明](examples/news_evergrande/README.md) |
| 北京碧水源科技股份有限公司 负面舆情实锤核验报告 | `risk_verify` | [Word](examples/news_verify_bishuiyuan/负面报道与公开记录对照专报_北京碧水源科技股份有限公司.docx) · [JSON](examples/news_verify_bishuiyuan/data.json) · [说明](examples/news_verify_bishuiyuan/README.md) |

## 目录结构与延伸阅读

```text
news-skill/
├── README.md                      # 安装、配置与使用指南
├── PRODUCT_README.md              # 面向业务用户的产品介绍与场景说明
├── SKILL.md                       # 智能体使用契约、场景路由与写作规范
├── requirements.txt               # 本 Skill 独立运行依赖
├── agents/openai.yaml             # 智能体元数据定义
├── assets/config.example.json     # 脱敏示例配置
├── examples/                      # 业务场景示例交付物与说明（见 examples/README.md）
├── references/
│   ├── deliverable-spec.md        # 交付物规格说明
│   └── mcp-tools-reference.md     # MCP 工具参考 — news-mcp-server
└── scripts/
    ├── collect_data.py            # 数据采集、清洗、建模与 data.json 生成
    ├── build_deliverables.py      # 按场景清单离线编译交付物
    ├── verify_gate.py             # 交付物结构、图文、零截断与防泄露门禁
    ├── install_charts.py          # 离线 ECharts 校验与安装
    ├── mcp_client.py              # 专属单域 MCP 客户端
    ├── validate_config.py         # 环境与配置自检
    └── mcp_server_wrapper.py      # 本地 STDIO 服务安全启动器
```

- [使用流程、意图路由与执行契约（SKILL.md）](SKILL.md)
- [产品介绍与业务场景说明（PRODUCT_README.md）](PRODUCT_README.md)
- [业务场景示例交付物总览（examples/README.md）](examples/README.md)
- [交付物规格说明（`news-skill`）](references/deliverable-spec.md)
- [MCP 工具参考 — news-mcp-server](references/mcp-tools-reference.md)
