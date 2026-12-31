"""Conservative natural-language formatting requirement recognition."""
import re

from .guideline_extract import Segment

NUMBER = r"(\d+(?:\.\d+)?)"
CM = r"(cm|mm|厘米|毫米|公分|inches|inch|in|英寸)"
PT = r"(?:pt|points?|磅)"
SCOPE = [
    (r"^(?:第?([1-9])级标题|([一二三四五六七八九])级标题|heading\s*([1-9]))", "heading"),
    (r"^(?:论文标题|论文题目|文章标题|document title|title)\b|^(?:论文标题|论文题目|文章标题)", "title"),
    (r"^(?:正文|body(?: text)?)", "body"),
    (r"^(?:摘要|abstract)", "abstract"),
    (r"^(?:关键词|关键字|keywords?)", "keywords"),
    (r"^(?:图表题注|图题|表题|题注|captions?|figure captions?|table captions?)", "caption"),
    (r"^(?:参考文献|references|bibliography)", "references"),
    (r"^(?:表格|tables?)", "table"),
    (r"^(?:页面|纸张|page(?: layout)?|paper size|margins?)", "page"),
]
EXCEPTION = re.compile(r"除.{0,30}(?:外|之外)|例外|但(?:是|不得|可|须|应)|特殊情况|unless|except|however|where applicable|if necessary", re.IGNORECASE)
AMBIGUOUS = re.compile(r"适当|酌情|尽量|原则上|一般(?:为|采用)|不宜|不少于|不超过|至少|至多|约\s*\d|可选|任选|(?:或|或者|or)\s*(?:\d|[A-Za-z一二三四五六七八九小])|at least|at most|approximately|recommended|preferably|up to", re.IGNORECASE)
PROHIBITION = re.compile(r"不得|禁止|不(?:应|可|能|许|使用|采用|建议)|避免|must not|shall not|should not|do not|not allowed|avoid", re.IGNORECASE)
RANGE = re.compile(r"\d+(?:\.\d+)?\s*(?:[-–—~～至到]|to)\s*\d+(?:\.\d+)?", re.IGNORECASE)
NORMATIVE = re.compile(r"应|须|必须|要求|规定|采用|建议|字号|字体|行距|缩进|边距|格式|对齐|纸张|加粗|斜体|shall|must|should|font|margin|spacing|align|indent|size|border|bold|italic", re.IGNORECASE)
SIZES = {"初号": 42, "小初": 36, "一号": 26, "小一": 24, "二号": 22, "小二": 18,
         "三号": 16, "小三": 15, "四号": 14, "小四": 12, "五号": 10.5, "小五": 9,
         "六号": 7.5, "小六": 6.5, "七号": 5.5, "八号": 5}
CHINESE_FONTS = ("宋体", "黑体", "仿宋", "楷体", "微软雅黑", "华文宋体", "思源宋体", "思源黑体")
LATIN_FONTS = ("Times New Roman", "Arial", "Calibri", "Cambria", "Helvetica", "Century Gothic", "Georgia")


def cm(number, unit):
    factor = 0.1 if unit.lower() in {"mm", "毫米"} else 2.54 if unit.lower() in {"in", "inch", "inches", "英寸"} else 1
    return round(float(number) * factor, 6)


def scope_for(text):
    clean = re.sub(r"^\s*(?:[#>*-]+\s*|\d+(?:\.\d+)*(?:[.)]\s+|、\s*))", "", text).strip()
    for pattern, scope in SCOPE:
        match = re.match(pattern, clean, re.IGNORECASE)
        if match:
            if scope == "heading":
                number = next(x for x in match.groups() if x is not None)
                level = int(number) if number.isdigit() else "一二三四五六七八九".index(number) + 1
                return f"headings.{level}", clean[match.end():]
            return scope, clean[match.end():]
    return None, clean


def parse_segment(segment: Segment):
    """Candidates contain only explicitly matched source values."""
    original = segment.text
    # Map a standalone manuscript-wide spacing sentence only to the subset
    # we can address safely. Never infer the scope of a conditional clause.
    spacing = re.fullmatch(
        r"\s*(?:manuscript text|main text) (?:should|must|shall) be (double|single)[ -]spaced\.?\s*",
        original, re.IGNORECASE,
    )
    if spacing:
        return [{"path": "body.line_spacing", "value": 2.0 if spacing[1].lower() == "double" else 1.0,
                 "matched_text": spacing.group().strip(), "confidence": 0.85, "issue": None,
                 "note": "Partial coverage: ordinary body paragraphs only. Check all other text manually."}]
    records = []
    # Keep original location and entire source line; do not infer context across
    # separate lines/pages, where table reading order can be uncertain.
    clauses = re.split(r"[；;。，,]|(?<!\d)\.(?=\s)|\s*\|\s*", original)
    inherited_scope = None
    for clause in clauses:
        if not clause.strip():
            continue
        scope, text = scope_for(clause)
        if scope:
            inherited_scope = scope
        else:
            scope = inherited_scope
        # Exception or ambiguity affects all matching values in this clause.
        # A condition elsewhere in the source line is also conservatively flagged.
        issue = None
        if EXCEPTION.search(original):
            issue = "exception"
        elif PROHIBITION.search(original):
            issue = "prohibition"
        elif AMBIGUOUS.search(original) or RANGE.search(original):
            issue = "ambiguous"
        elif scope == "caption" and re.search(r"^\s*(?:图题|表题|figure captions?|table captions?)", clause, re.IGNORECASE):
            issue = "narrow_caption_scope"
        elif scope == "abstract" and re.search(r"摘要(?:标题|正文|内容)|abstract (?:heading|body)", original, re.IGNORECASE):
            issue = "narrow_abstract_scope"
        values = []

        # Called synchronously in this iteration. The issue may change between matches.
        def add(path, value, matched, confidence=0.95, note=None, *, values=values):
            values.append({"path": path, "value": value, "matched_text": matched,
                           "confidence": confidence if issue is None else 0.4,  # noqa: B023
                           "issue": issue, "note": note})  # noqa: B023

        if re.search(r"(?<![A-Za-z0-9])A4(?![A-Za-z0-9])", text, re.IGNORECASE) and re.search(r"纸|页面|page|paper|size|A4", clause, re.IGNORECASE):
            match = re.search(r"(?<![A-Za-z0-9])A4(?![A-Za-z0-9])", text, re.IGNORECASE)
            # A4 alone supplies nominal dimensions, while orientation may be
            # unspecified; default ordering is a candidate requiring confirmation.
            landscape = bool(re.search(r"landscape|横向", original, re.IGNORECASE))
            if not re.search(r"landscape|portrait|横向|纵向|竖向", original, re.IGNORECASE):
                issue = issue or "orientation_unspecified"
            add("page.width_cm", 29.7 if landscape else 21.0, match.group(), 0.95, "A4 nominal dimensions; confirm orientation")
            add("page.height_cm", 21.0 if landscape else 29.7, match.group(), 0.95, "A4 nominal dimensions; confirm orientation")
        dimension_patterns = {
            "width_cm": r"(?:页面宽度|纸张宽度|page width|paper width|width)",
            "height_cm": r"(?:页面高度|纸张高度|page height|paper height|height)",
            "top_cm": r"(?:上边距|上页边距|top margin|margin top|margin\s*\(top\)|上)",
            "bottom_cm": r"(?:下边距|下页边距|bottom margin|margin bottom|下)",
            "left_cm": r"(?:左边距|左页边距|left margin|margin left|左)",
            "right_cm": r"(?:右边距|右页边距|right margin|margin right|右)",
        }
        if scope == "page" or re.search(r"边距|margins?|纸张|page (?:width|height)", clause, re.IGNORECASE):
            for field, pattern in dimension_patterns.items():
                for match in re.finditer(pattern + r"\s*(?:为|是|[:：=])?\s*" + NUMBER + r"\s*" + CM, clause, re.IGNORECASE):
                    add(f"page.{field}", cm(*match.groups()), match.group())
            for match in re.finditer(r"(?:四边(?:页)?边距|上下左右(?:边距)?|all(?: four)? margins)\s*(?:均|为|为均|[:：=])?\s*" + NUMBER + r"\s*" + CM, clause, re.IGNORECASE):
                for side in ("top", "bottom", "left", "right"):
                    add(f"page.{side}_cm", cm(*match.groups()), match.group())
        if scope and scope not in {"page", "table"}:
            for match in re.finditer("|".join(map(re.escape, sorted(CHINESE_FONTS, key=len, reverse=True))), text):
                add(f"{scope}.east_asia_font", match.group(), match.group())
            for match in re.finditer(r"\b(?:" + "|".join(map(re.escape, LATIN_FONTS)) + r")\b", text, re.IGNORECASE):
                font = next(value for value in LATIN_FONTS if value.casefold() == match.group().casefold())
                add(f"{scope}.font_name", font, match.group())
            for match in re.finditer(r"(?:字号|font size)\s*(?:为|[:：=])?\s*" + NUMBER + r"\s*" + PT, text, re.IGNORECASE):
                add(f"{scope}.font_size_pt", float(match.group(1)), match.group())
            if re.fullmatch(r"\s*[:：]?\s*" + NUMBER + r"\s*" + PT + r"\s*", text, re.IGNORECASE):
                match = re.search(NUMBER + r"\s*" + PT, text, re.IGNORECASE)
                add(f"{scope}.font_size_pt", float(match.group(1)), match.group(), 0.85,
                    "Isolated point size in an explicit paragraph scope")
            for match in re.finditer(r"(?<![\w])" + NUMBER + r"\s*" + PT + r"\s*(?:字号|font\b)", text, re.IGNORECASE):
                add(f"{scope}.font_size_pt", float(match.group(1)), match.group())
            for match in re.finditer("|".join(sorted(SIZES, key=len, reverse=True)), text):
                add(f"{scope}.font_size_pt", SIZES[match.group()], match.group(), 0.9,
                    "Conventional Chinese typographic size conversion; confirm source intent")
            for match in re.finditer(r"(?:行距|line spacing)\s*(?:为|[:：=])?\s*" + NUMBER + r"\s*(?:倍|times\b|x\b)", text, re.IGNORECASE):
                add(f"{scope}.line_spacing", float(match.group(1)), match.group())
            for match in re.finditer(NUMBER + r"\s*倍\s*行距", text):
                add(f"{scope}.line_spacing", float(match.group(1)), match.group())
            for pattern, value in [(r"单倍行距|single[- ]spaced|single line spacing", 1.0), (r"双倍行距|double[- ]spaced|double line spacing", 2.0)]:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    add(f"{scope}.line_spacing", value, match.group())
            for field, pattern in (
                ("space_before_pt", r"(?:段前|space before|spacing before)"),
                ("space_after_pt", r"(?:段后|space after|spacing after)"),
                ("first_line_indent_pt", r"(?:首行缩进|first[- ]line indent(?:ation)?)"),
            ):
                for match in re.finditer(pattern + r"\s*(?:为|[:：=])?\s*" + NUMBER + r"\s*" + PT, text, re.IGNORECASE):
                    add(f"{scope}.{field}", float(match.group(1)), match.group())
            for match in re.finditer(r"(?:悬挂缩进|hanging indent(?:ation)?)\s*(?:为|[:：=])?\s*" + NUMBER + r"\s*" + PT, text, re.IGNORECASE):
                add(f"{scope}.first_line_indent_pt", -float(match.group(1)), match.group())
        if scope == "table" and re.search(r"单元格|表内文字|表格文字|cell(?:s| text| content)", clause, re.IGNORECASE):
            issue = issue or "unsupported_cell_format"
        if scope and scope != "page":
            for pattern, value in [(r"两端对齐|justified|justify", "both"), (r"居中|cent(?:er|re)(?:ed|d)?", "center"),
                                   (r"左对齐|left[- ]align(?:ed)?|align left", "left"), (r"右对齐|right[- ]align(?:ed)?|align right", "right")]:
                for match in re.finditer(pattern, text, re.IGNORECASE):
                    add(f"{scope}.alignment", value, match.group())
        if scope == "table":
            for pattern, value in [(r"无边框|no borders?", "none"), (r"单线边框|single(?:[- ]line)? borders?", "single")]:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    add("table.border", value, match.group())
            for match in re.finditer(r"(?:边框(?:宽度|线宽)|border width)\s*(?:为|[:：=])?\s*" + NUMBER + r"\s*" + PT, text, re.IGNORECASE):
                add("table.border_width_pt", float(match.group(1)), match.group())
        if not values and (NORMATIVE.search(clause) or issue):
            values.append({"path": None, "value": None, "matched_text": clause,
                           "confidence": 0.0, "issue": issue or "unparsed",
                           "note": "No supported unambiguous value extracted"})
        # Preserve requirements that are specifically outside the executable schema,
        # even if another requirement in the same clause was recognized.
        if values and re.search(r"(?:首行缩进|缩进)\s*\d+\s*(?:个?字符|字)|固定值|exactly\s*\d+\s*pt|三线表|three[- ]line table", clause, re.IGNORECASE):
            values.append({"path": None, "value": None, "matched_text": clause,
                           "confidence": 0.0, "issue": "unsupported",
                           "note": "Character-based indentation, fixed line spacing or selective table borders are unsupported"})
        records.extend(values)
    return records





