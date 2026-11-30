# 科研文献 PDF 解析与结构化输出规范

## 1. 元素覆盖清单（提得全）
解析一篇科研论文 PDF 时，必须显式区分并保留以下 9 类结构元素：
1. **标题（Title）**：通常位于首页顶部、通栏、字号显著大于正文。
2. **作者与单位（Authors & Affiliations）**：保留上标角标对应关系与通讯邮箱。
3. **摘要与关键词（Abstract & Keywords）**：单独成节，不与引言合并。
4. **多级章节层级（Sections）**：保留原始编号（`1.`, `2.1`, `III.A`, `Appendix A`）与父子层级关系。
5. **正文段落（Paragraphs）**：按真实阅读顺序拼接，修复行尾软连字符断词，保留自然段边界。
6. **图表与题注（Figures / Tables & Captions）**：题注单独归入 `captions`，表格结构归入 `tables`（提供 Markdown + HTML + JSON）。
7. **公式与特殊符号（Equations & Symbols）**：按公式编号 `(1)` 索引，保留希腊字母、上下标及数学运算符；遇到字体映射损坏（`cid:` / `\ufffd`）时显式标记而不臆测。
8. **页眉页脚与脚注（Headers / Footers / Footnotes）**：页眉页脚必须从正文剥离到 `headers_footers`，页底脚注归入 `footnotes`。
9. **参考文献（References）**：保留编号/作者年份条目边界，避免串栏把左右两栏的文献条目拼成一条。

## 2. 阅读顺序判定标准（排得对）
- **通栏分带（Horizontal Banding）**：页面上跨过栏间空白谷（Column Gutter）的元素（如首页标题、摘要、通栏宽图/宽表）将页面划分为若干垂直区带。
- **区带内排序**：在每个双栏区带内，严格输出**全部左栏（从上到下）→ 全部右栏（从上到下）**，再进入下一个通栏元素。
- **跨栏/跨页续段**：若左栏末行或页末无句末标点且下一栏/下一页首行以小写字母或中文续接词开头，记录续接关系并保持各自 `bbox` 溯源。

## 3. 溯源定位格式（核得回）
- 文本块级溯源：`[p.<pdf_page> | <block_id> | <column> | bbox=[x0, top, x1, bottom]]`
- 表格级溯源：`table_id`, `pdf_page`, `bbox`, `strategy`（`lines` / `hybrid_three_line`），跨页续表同时保留 `source_tables` 与 `pages`。
- OCR 溯源：`pdf_page`, `render_png`, `mean_confidence`, `low_confidence_samples`, `needs_visual_review`。
