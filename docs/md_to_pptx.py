"""Convert Marp-flavored Markdown slides into a clean, editable native PPTX."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

from PIL import Image
from pygments import lex
from pygments.lexers import get_lexer_by_name
from pygments.token import Token
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)

FONT_MAIN = "Microsoft JhengHei"
FONT_MONO = "Consolas"

COLOR_BG = RGBColor(0xFF, 0xFF, 0xFF)
COLOR_TITLE = RGBColor(0x16, 0x24, 0x3E)
COLOR_TEXT = RGBColor(0x22, 0x28, 0x31)
COLOR_MUTED = RGBColor(0x5C, 0x67, 0x7D)
COLOR_ACCENT = RGBColor(0x0B, 0x5E, 0xD7)
COLOR_CODE_INLINE = RGBColor(0xB5, 0x2A, 0x3A)
COLOR_CODE_BG = RGBColor(0x1E, 0x22, 0x2A)
COLOR_CODE_FG = RGBColor(0xE6, 0xED, 0xF3)
COLOR_TBL_HDR_BG = RGBColor(0x16, 0x24, 0x3E)
COLOR_TBL_HDR_FG = RGBColor(0xFF, 0xFF, 0xFF)
COLOR_TBL_ALT_BG = RGBColor(0xF3, 0xF6, 0xFA)


def strip_html_comments(text: str) -> tuple[str, dict[str, str]]:
    """Extract Marp local directives from HTML comments and remove comments."""
    directives: dict[str, str] = {}

    def _repl(match: re.Match[str]) -> str:
        body = match.group(1).strip()
        for line in body.splitlines():
            m = re.match(r"^_([a-zA-Z0-9_-]+)\s*:\s*(.+)$", line.strip())
            if m:
                directives[m.group(1)] = m.group(2).strip()
        return ""

    cleaned = re.sub(r"<!--(.*?)-->", _repl, text, flags=re.DOTALL)
    return cleaned, directives


def split_slides(md_text: str) -> list[str]:
    """Split Marp markdown into raw slide blocks, skipping YAML frontmatter."""
    text = md_text.replace("\r\n", "\n")
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            text = text[end + 5 :]
    parts = re.split(r"\n---\s*\n", text)
    return [p.strip() for p in parts if p.strip()]


def parse_slide_blocks(raw: str) -> dict[str, Any]:
    """Parse a single slide into structured blocks."""
    cleaned, directives = strip_html_comments(raw)
    lines = cleaned.splitlines()

    title: str | None = None
    subtitle: str | None = None
    bg_image: dict[str, Any] | None = None
    blocks: list[dict[str, Any]] = []

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            blocks.append({"type": "code", "lang": lang, "text": "\n".join(code_lines)})
            continue

        # Image line
        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if img_m:
            meta, path = img_m.group(1).strip(), img_m.group(2).strip()
            if meta.startswith("bg"):
                bg_image = {
                    "path": path,
                    "right": "right:" in meta,
                    "meta": meta,
                }
            else:
                blocks.append({"type": "image", "path": path, "meta": meta})
            i += 1
            continue

        # Table
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                row_cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                rows.append(row_cells)
                i += 1
            if len(rows) >= 2:
                blocks.append({"type": "table", "headers": rows[0], "rows": rows[2:]})
            continue

        # Headings
        if stripped.startswith("# "):
            if title is None:
                title = stripped[2:].strip()
            else:
                blocks.append({"type": "h1", "text": stripped[2:].strip()})
            i += 1
            continue
        if stripped.startswith("## "):
            if subtitle is None and title is not None and not blocks:
                subtitle = stripped[3:].strip()
            else:
                blocks.append({"type": "h2", "text": stripped[3:].strip()})
            i += 1
            continue
        if stripped.startswith("### "):
            blocks.append({"type": "h3", "text": stripped[4:].strip()})
            i += 1
            continue

        # Bullet list
        if re.match(r"^\s*[-*]\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                m = re.match(r"^(\s*)[-*]\s+(.*)$", lines[i])
                indent = len(m.group(1)) // 2
                items.append((indent, m.group(2).strip()))
                i += 1
            blocks.append({"type": "bullets", "items": items})
            continue

        # Paragraph
        para_lines = [stripped]
        i += 1
        while (
            i < len(lines)
            and lines[i].strip()
            and not lines[i].strip().startswith(("#", "```", "![", "|"))
            and not re.match(r"^\s*[-*]\s+", lines[i])
        ):
            para_lines.append(lines[i].strip())
            i += 1
        blocks.append({"type": "paragraph", "text": " ".join(para_lines)})

    return {
        "title": title,
        "subtitle": subtitle,
        "bg_image": bg_image,
        "blocks": blocks,
        "directives": directives,
    }


def add_formatted_runs(
    p: Any,
    text: str,
    base_size: int = 18,
    base_color: RGBColor = COLOR_TEXT,
    bold: bool = False,
) -> None:
    """Render inline `code` and [label](url) markdown into PowerPoint runs."""
    token_re = re.compile(r"(`[^`]+`|\[[^\]]+\]\([^)]+\))")
    pos = 0
    for m in token_re.finditer(text):
        if m.start() > pos:
            run = p.add_run()
            run.text = text[pos : m.start()]
            run.font.name = FONT_MAIN
            run.font.size = Pt(base_size)
            run.font.color.rgb = base_color
            run.font.bold = bold
        tok = m.group(0)
        if tok.startswith("`"):
            run = p.add_run()
            run.text = tok[1:-1]
            run.font.name = FONT_MONO
            run.font.size = Pt(max(11, base_size - 1))
            run.font.color.rgb = COLOR_CODE_INLINE
            run.font.bold = bold
        else:
            lm = re.match(r"^\[([^\]]+)\]\(([^)]+)\)$", tok)
            if lm:
                run = p.add_run()
                run.text = lm.group(1)
                run.font.name = FONT_MAIN
                run.font.size = Pt(base_size)
                run.font.color.rgb = COLOR_ACCENT
                run.font.underline = True
                run.hyperlink.address = lm.group(2)
        pos = m.end()
    if pos < len(text):
        run = p.add_run()
        run.text = text[pos:]
        run.font.name = FONT_MAIN
        run.font.size = Pt(base_size)
        run.font.color.rgb = base_color
        run.font.bold = bold


def set_bullet_xml(p: Any, level: int) -> None:
    """Enable native PowerPoint bullet on a paragraph with clean hanging indent."""
    pPr = p._pPr
    if pPr is None:
        pPr = p._p.get_or_add_pPr()
    for child in list(pPr):
        if child.tag in (qn("a:buNone"), qn("a:buChar")):
            pPr.remove(child)
    mar_l = 320000 + level * 360000
    pPr.set("marL", str(mar_l))
    pPr.set("indent", "-260000")
    bu = OxmlElement("a:buChar")
    bu.set("char", "•" if level == 0 else "◦")
    pPr.append(bu)
    p.level = level


def add_picture_fit(
    slide: Any, img_path: Path, left: int, top: int, max_w: int, max_h: int
) -> tuple[int, int]:
    """Insert image centered inside (left, top, max_w, max_h) preserving aspect ratio."""
    with Image.open(img_path) as im:
        iw, ih = im.size
    ratio = min(max_w / iw, max_h / ih)
    w = int(iw * ratio)
    h = int(ih * ratio)
    x = left + (max_w - w) // 2
    y = top + (max_h - h) // 2
    slide.shapes.add_picture(str(img_path), x, y, width=w, height=h)
    return w, h


def add_title_bar(slide: Any, title: str) -> int:
    """Add standard slide title and return bottom Y coordinate."""
    box = slide.shapes.add_textbox(Inches(0.65), Inches(0.32), Inches(12.0), Inches(0.9))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    add_formatted_runs(p, title, base_size=32, base_color=COLOR_TITLE, bold=True)
    return int(Inches(1.25))


def render_text_blocks(
    slide: Any,
    blocks: list[dict[str, Any]],
    left: int,
    top: int,
    width: int,
    height: int,
    base_size: int = 18,
    space_after: int = 5,
) -> None:
    """Render paragraphs, subheadings, and bullets into a single text box."""
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    first = True

    def next_p():
        nonlocal first
        if first:
            first = False
            return tf.paragraphs[0]
        return tf.add_paragraph()

    for blk in blocks:
        btype = blk["type"]
        if btype in ("h2", "h3"):
            p = next_p()
            p.space_before = Pt(10)
            p.space_after = Pt(space_after + 3)
            sz = max(28, base_size + 4) if btype == "h2" else max(26, base_size + 2)
            add_formatted_runs(p, blk["text"], base_size=sz, base_color=COLOR_TITLE, bold=True)
        elif btype == "paragraph":
            p = next_p()
            p.space_before = Pt(4)
            p.space_after = Pt(space_after + 2)
            add_formatted_runs(p, blk["text"], base_size=base_size, base_color=COLOR_TEXT)
        elif btype == "bullets":
            for level, item_text in blk["items"]:
                p = next_p()
                set_bullet_xml(p, level)
                p.space_before = Pt(3)
                p.space_after = Pt(space_after)
                sz = base_size if level == 0 else max(17, base_size - 4)
                add_formatted_runs(p, item_text, base_size=sz, base_color=COLOR_TEXT)


def render_table(
    slide: Any, headers: list[str], rows: list[list[str]], left: int, top: int, width: int, height: int
) -> None:
    """Render a native PowerPoint table."""
    n_rows = len(rows) + 1
    n_cols = len(headers)
    shape = slide.shapes.add_table(n_rows, n_cols, left, top, width, height)
    table = shape.table

    for c_idx, h_text in enumerate(headers):
        cell = table.cell(0, c_idx)
        cell.fill.solid()
        cell.fill.fore_color.rgb = COLOR_TBL_HDR_BG
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = cell.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        add_formatted_runs(p, h_text, base_size=18, base_color=COLOR_TBL_HDR_FG, bold=True)

    for r_idx, row in enumerate(rows, start=1):
        for c_idx, val in enumerate(row):
            cell = table.cell(r_idx, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = COLOR_TBL_ALT_BG if r_idx % 2 == 0 else COLOR_BG
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT
            add_formatted_runs(p, val, base_size=16, base_color=COLOR_TEXT)


def _token_color(ttype: Any) -> RGBColor:
    """Map Pygments token type to a dark-theme syntax highlight color."""
    if ttype in Token.Comment or ttype in Token.Comment.Multiline or ttype in Token.Comment.Single:
        return RGBColor(0x7F, 0x84, 0x8E)
    if ttype in Token.Keyword.Type:
        return RGBColor(0xE5, 0xC0, 0x7B)
    if ttype in Token.Keyword:
        return RGBColor(0xC6, 0x78, 0xDD)
    if ttype in Token.Literal.Number or ttype in Token.Literal.Number.Hex or ttype in Token.Literal.Number.Integer:
        return RGBColor(0xD1, 0x9A, 0x66)
    if ttype in Token.Literal.String:
        return RGBColor(0x98, 0xC3, 0x79)
    if ttype in Token.Operator or ttype in Token.Punctuation:
        return RGBColor(0x89, 0xDD, 0xFF)
    if ttype in Token.Name.Function:
        return RGBColor(0x61, 0xAF, 0xEF)
    return COLOR_CODE_FG


def render_code_block(
    slide: Any, code_text: str, lang: str, left: int, top: int, width: int, height: int, font_sz: int
) -> None:
    """Render a syntax-highlighted code block inside a rounded rectangle."""
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    shape.adjustments[0] = 0.03
    shape.fill.solid()
    shape.fill.fore_color.rgb = COLOR_CODE_BG
    shape.line.fill.background()

    tf = shape.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    tf.margin_left = Inches(0.28)
    tf.margin_right = Inches(0.28)
    tf.margin_top = Inches(0.22)
    tf.margin_bottom = Inches(0.22)

    try:
        lexer = get_lexer_by_name(lang or "c")
    except Exception:
        lexer = get_lexer_by_name("text")

    lines = code_text.splitlines()
    for idx, line in enumerate(lines):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.LEFT
        p.space_before = Pt(1)
        p.space_after = Pt(2)
        if not line:
            run = p.add_run()
            run.text = " "
            run.font.name = FONT_MONO
            run.font.size = Pt(font_sz)
            run.font.color.rgb = COLOR_CODE_FG
            continue
        for ttype, val in lex(line, lexer):
            val = val.rstrip("\r\n")
            if not val:
                continue
            run = p.add_run()
            run.text = val
            run.font.name = FONT_MONO
            run.font.size = Pt(font_sz)
            run.font.color.rgb = _token_color(ttype)


def build_pptx(md_path: Path, out_path: Path) -> None:
    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H
    blank_layout = prs.slide_layouts[6]

    raw_slides = split_slides(md_path.read_text(encoding="utf-8"))
    base_dir = md_path.parent

    for idx, raw in enumerate(raw_slides, start=1):
        data = parse_slide_blocks(raw)
        slide = prs.slides.add_slide(blank_layout)
        is_lead = data["directives"].get("class") == "lead"
        title = data["title"]
        subtitle = data["subtitle"]
        bg_image = data["bg_image"]
        blocks = data["blocks"]

        # 1. Lead slide with only title/subtitle/paragraphs -> cover slide
        if is_lead and all(b["type"] == "paragraph" for b in blocks):
            box = slide.shapes.add_textbox(Inches(1.0), Inches(1.8), Inches(11.3), Inches(4.0))
            tf = box.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            if title:
                add_formatted_runs(p, title, base_size=44, base_color=COLOR_TITLE, bold=True)
            if subtitle:
                p2 = tf.add_paragraph()
                p2.alignment = PP_ALIGN.CENTER
                p2.space_before = Pt(16)
                add_formatted_runs(p2, subtitle, base_size=28, base_color=COLOR_ACCENT, bold=False)
            for blk in blocks:
                p3 = tf.add_paragraph()
                p3.alignment = PP_ALIGN.CENTER
                p3.space_before = Pt(20)
                add_formatted_runs(p3, blk["text"], base_size=20, base_color=COLOR_MUTED, bold=False)
            continue

        # 2. Full-slide background image (e.g. main_loop_flowchart.png)
        if bg_image and not bg_image["right"] and not blocks and not title:
            img_file = base_dir / bg_image["path"]
            if img_file.exists():
                add_picture_fit(slide, img_file, Inches(0.4), Inches(0.35), Inches(12.5), Inches(6.6))
            continue

        # 3. Right-split background image (e.g. board_layout.png)
        if bg_image and bg_image["right"]:
            top_y = add_title_bar(slide, title or "")
            render_text_blocks(
                slide, blocks, Inches(0.65), top_y + Inches(0.1), Inches(6.0), Inches(5.3), base_size=20, space_after=8
            )
            slide.shapes[-1].text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            img_file = base_dir / bg_image["path"]
            if img_file.exists():
                add_picture_fit(slide, img_file, Inches(6.85), Inches(0.5), Inches(5.9), Inches(6.3))
        else:
            # 4. Standard slide layout
            is_text_only = all(b["type"] in ("h2", "h3", "paragraph", "bullets") for b in blocks)
            title_start_idx = len(slide.shapes)
            top_y = add_title_bar(slide, title or "") if title else int(Inches(0.5))
            cur_y = top_y + int(Inches(0.2 if is_text_only else 0.12))
            avail_bottom = int(Inches(6.85))
            left_x = int(Inches(0.65))
            full_w = int(Inches(12.0))

            # Separate into sequential visual blocks
            text_buf: list[dict[str, Any]] = []

            def _estimate_lines(buf: list[dict[str, Any]], font_sz: int) -> float:
                cpl = 38 if font_sz >= 24 else 48
                total = 0.0
                for b in buf:
                    if b["type"] == "bullets":
                        for _, t in b["items"]:
                            total += max(1, (len(t) + cpl - 1) // cpl)
                    else:
                        total += max(1, (len(b["text"]) + cpl - 1) // cpl) + 0.4
                return total

            def flush_text(max_h: int) -> None:
                nonlocal cur_y, text_buf
                if not text_buf:
                    return
                txt_size = 26 if is_text_only else 20
                txt_space = 12 if is_text_only else 6
                render_text_blocks(
                    slide, text_buf, left_x, cur_y, full_w, max_h, base_size=txt_size, space_after=txt_space
                )
                est_lines = _estimate_lines(text_buf, txt_size)
                line_h_in = 0.54 if is_text_only else 0.42
                cur_y += min(max_h, int(Inches(line_h_in * est_lines + 0.12)))
                text_buf = []

            for b_idx, blk in enumerate(blocks):
                btype = blk["type"]
                if btype in ("h2", "h3", "paragraph", "bullets"):
                    text_buf.append(blk)
                else:
                    # Estimate remaining blocks to share height fairly
                    has_trailing_text = any(
                        b["type"] in ("h2", "h3", "paragraph", "bullets") for b in blocks[b_idx + 1 :]
                    )
                    if text_buf:
                        flush_text(int(Inches(2.4)))
                    rem_h = avail_bottom - cur_y
                    if has_trailing_text:
                        blk_h = int(rem_h * 0.62)
                    else:
                        blk_h = rem_h

                    if btype == "image":
                        img_file = base_dir / blk["path"]
                        if img_file.exists():
                            add_picture_fit(slide, img_file, left_x, cur_y, full_w, blk_h)
                        cur_y += blk_h + int(Inches(0.15))
                    elif btype == "table":
                        tbl_h = min(blk_h, int(Inches(0.64 * (len(blk["rows"]) + 1))))
                        render_table(slide, blk["headers"], blk["rows"], left_x, cur_y, full_w, tbl_h)
                        cur_y += tbl_h + int(Inches(0.22))
                    elif btype == "code":
                        line_cnt = len(blk["text"].splitlines())
                        font_sz = 18 if line_cnt <= 7 else (16 if line_cnt <= 12 else 15)
                        line_in = (font_sz * 1.48) / 72.0
                        max_code_h = int(rem_h * 0.72) if has_trailing_text else rem_h
                        code_h = min(max_code_h, int(Inches(line_in * line_cnt + 0.52)))
                        render_code_block(
                            slide, blk["text"], blk.get("lang", "c"), left_x, cur_y, full_w, code_h, font_sz
                        )
                        cur_y += code_h + int(Inches(0.25))

            if text_buf:
                flush_text(max(int(Inches(1.0)), avail_bottom - cur_y))

            # Optically center title + body together if there is noticeable vertical space left
            leftover = avail_bottom - cur_y
            if leftover > int(Inches(0.3)):
                shift_y = int(leftover * 0.42)
                for shp in list(slide.shapes)[title_start_idx:]:
                    shp.top += shift_y

        # Page number
        if data["directives"].get("paginate") != "false":
            pg_box = slide.shapes.add_textbox(Inches(12.2), Inches(7.05), Inches(0.8), Inches(0.3))
            p = pg_box.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.RIGHT
            run = p.add_run()
            run.text = str(idx)
            run.font.name = FONT_MAIN
            run.font.size = Pt(11)
            run.font.color.rgb = COLOR_MUTED

    prs.save(str(out_path))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    build_pptx(args.input, args.output)
    print(f"Saved: {args.output}")


if __name__ == "__main__":
    main()
