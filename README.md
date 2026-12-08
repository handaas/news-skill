# 企业舆情监测与声誉风险核查（`news-skill`）

面向公关、风控与合规团队，统计企业全网新闻声量、情感占比、月度趋势与敏感议题，并对照公开司法与行政处罚记录，输出舆情监测看板、A4 PDF 报告、带封面与统计图的 Word 声誉专报、Excel 舆情台账、文字速报与 `data.json`。

## 一句话安装

```bash
pip install -r news-skill/requirements.txt

# （可选）配置远端舆情 MCP 服务地址与令牌；未配置时自动连接本地 handaas-mcp-server
export NEWS_MCP_URL="https://mcp.handaas.com/news/news_bigdata"
export NEWS_MCP_TOKEN="<你的专属令牌>"
```

> **令牌安全提示**：专属 `NEWS_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，请勿写入 URL、代码仓库、日志或对话记录中，如发生泄露请立即轮换。

## 使用方法

### 1. 离线样例快速验证（不消耗接口额度）

```bash
python3 news-skill/scripts/collect_data.py \
  --enterprise "示例科技有限公司" \
  --dry-run \
  --output-dir news-skill/output/v2/dry_demo \
  --build
```

### 2. 真实企业舆情监测（含 PDF 与 Word 专报）

```bash
python3 news-skill/scripts/collect_data.py \
  --enterprise "<企业全称>" \
  --max-pages 1 \
  --output-dir news-skill/output/v2/news_case \
  --build --pdf
```

### 3. 交付质量检查

```bash
python3 news-skill/scripts/verify_gate.py \
  --dir news-skill/output/v2/news_case
```

## 输出文件

- `舆情监控预警看板_<企业>.html` / `.pdf`：含情感分布、月度声量趋势与敏感议题图表。
- `舆情声誉危机应对专报_<企业>.docx`：含独立单页封面、执行摘要与嵌入式高清统计图。
- `舆情监控与负面台账_<企业>.xlsx`：4 张工作表（监控总览、趋势与敏感议题、负面与全量台账、司法监管实锤核验）。
- `舆情危机速报_<企业>.md`：精简结论与核心指标表。
- `data.json`：结构化清洗数据包。
