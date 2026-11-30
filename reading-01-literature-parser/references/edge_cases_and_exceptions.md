# 复杂版式与异常 PDF 处置手册

## 1. 加密或损坏 PDF
- `pdf_preflight.py` 会先尝试空密码解密；若仍加密或文件头损坏，立即返回 `status: "encrypted"` 或 `"corrupted"`。
- **禁止**输出任何臆造的文档内容；在 `result.json` 中诚实写明 `status: "blocked"` 及具体错误原因，告知需提供密码或完整文件。

## 2. 无文字层扫描版 PDF
- 判定条件：单页 `char_count < 30` 且存在嵌入图像对象（`image_count > 0`）。
- 处置流程：
  1. `extract_tables_and_ocr.py` 自动以 300 DPI 调用 `pdftoppm` 渲染为高分辨率 PNG；
  2. 执行灰度化 + 自动对比度增强（`PIL.ImageOps.autocontrast`）；
  3. 调用 `tesseract ... tsv` 获取逐词文本、边界框与置信度；
  4. 对 `conf < 65` 的词或 `mean_confidence < 75` 的页面显式标记 `needs_visual_review: true`，保留 PNG 路径供人工或视觉模型二次校对。

## 3. 乱码字体 / CID 缺失映射（ToUnicode 损坏）
- 判定条件：提取文本中 `(cid:\d+)`、替换字符 `\ufffd` 或 Unicode 私用区（`U+E000..U+F8FF`）字符占比 > 3%。
- 处置流程：
  1. 在预检与块级元数据中标注 `garbled_font_suspected` / `garbled_glyph_detected`；
  2. 自动将该页纳入 300 DPI 渲染与 OCR 交叉核对队列；
  3. 对数学公式中无法还原的特殊符号显式标注 `[UNREADABLE_SYMBOL: p.X bbox=...]`，绝不凭记忆替换。

## 4. 无线框三线表与图片型表格
- **三线表**（学术论文最常见）：先尝试 `lines` 策略，未检出时自动切换 `hybrid_three_line`（`vertical_strategy="text"`, `horizontal_strategy="lines"`）。
- **跨页续表**：连续两页中前页底部表格与后页顶部表格列数一致时，自动生成合并视图（去重重复表头），同时保留原分表 `table_id` 与页码。
- **图片型表格**：若表格本质为位图，渲染该页 PNG 并记录 `image_table_requires_ocr_or_visual_review`，不虚构单元格数值。

## 5. 物理页码与印刷页码不一致
- 统一以 1-based `pdf_page` 作为机器主键；若页眉/页脚中识别到印刷页码（如期刊卷期页码 `142–158`），单独记录在 `headers_footers`，避免引用错页。
