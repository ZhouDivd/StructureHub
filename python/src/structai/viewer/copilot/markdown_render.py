"""Pure-Python Markdown-to-HTML renderer compatible with Qt QTextBrowser/QTextDocument."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class _Palette:
    text: str
    muted: str
    heading: str
    table_header: str
    table_row: str
    table_row_alt: str
    code_bg: str
    code_text: str
    border: str
    blockquote_bg: str
    accent: str


_DARK_PALETTE = _Palette(
    text="#e6edf3",
    muted="#94a3b8",
    heading="#e6edf3",
    table_header="#1e293b",
    table_row="#0f172a",
    table_row_alt="#162032",
    code_bg="#0b1018",
    code_text="#e6edf3",
    border="#283548",
    blockquote_bg="#111827",
    accent="#38bdf8",
)

_LIGHT_PALETTE = _Palette(
    text="#0f172a",
    muted="#475569",
    heading="#0f172a",
    table_header="#e2e8f0",
    table_row="#ffffff",
    table_row_alt="#f8fafc",
    code_bg="#f1f5f9",
    code_text="#0f172a",
    border="#cbd5e1",
    blockquote_bg="#f8fafc",
    accent="#0284c7",
)

_FENCE_OPEN_RE = re.compile(r"^\s*```([A-Za-z0-9_+\-.#]*)\s*$")
_FENCE_CLOSE_RE = re.compile(r"^\s*```\s*$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_HR_RE = re.compile(r"^\s*(?:-\s*){3,}$|^\s*(?:\*\s*){3,}$|^\s*(?:_\s*){3,}$")
_BLOCKQUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
_UL_ITEM_RE = re.compile(r"^\s*[-*]\s+(.+)$")
_OL_ITEM_RE = re.compile(r"^\s*\d+\.\s+(.+)$")
_SEP_CELL_RE = re.compile(r"^:?-{1,}:?$")

_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_BOLD_RE = re.compile(r"\*\*(?!\s)(.+?)(?<!\s)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\s|\*)(.+?)(?<!\s|\*)\*(?!\*)")


def _unique_sentinel(text: str, base: str = "\x00SC") -> str:
    token = base
    while token in text:
        token += "X"
    return token


def _render_inline(text: str, palette: _Palette) -> str:
    """Escape prose HTML and apply inline formatting while protecting code spans."""
    if not text:
        return ""

    sentinel = _unique_sentinel(text)
    code_spans: list[str] = []
    code_style = (
        f"font-family: Consolas, 'Courier New', monospace; "
        f"background-color: {palette.code_bg}; "
        f"color: {palette.code_text}; "
        f"border: 1px solid {palette.border}; "
        f"padding: 1px 4px;"
    )

    def _stash_code(match: re.Match[str]) -> str:
        idx = len(code_spans)
        escaped_code = html.escape(match.group(1), quote=True)
        code_spans.append(f'<code style="{code_style}">{escaped_code}</code>')
        return f"{sentinel}{idx}{sentinel}"

    protected = _INLINE_CODE_RE.sub(_stash_code, text)
    escaped = html.escape(protected, quote=True)
    escaped = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    escaped = _ITALIC_RE.sub(r"<em>\1</em>", escaped)

    for idx, code_html in enumerate(code_spans):
        escaped = escaped.replace(f"{sentinel}{idx}{sentinel}", code_html)
    return escaped


def _split_table_row(line: str) -> list[str]:
    """Split a Markdown pipe-table row into cell strings, respecting backticks."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]

    cells: list[str] = []
    buf: list[str] = []
    in_code = False
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n and s[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            buf.append(ch)
        elif ch == "|" and not in_code:
            cells.append("".join(buf).strip())
            buf.clear()
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _parse_alignments(sep_line: str) -> list[str] | None:
    """Return column alignments if ``sep_line`` is a valid pipe-table separator row."""
    if "|" not in sep_line:
        return None
    cells = _split_table_row(sep_line)
    if not cells:
        return None
    aligns: list[str] = []
    for cell in cells:
        token = cell.strip()
        if not token or not _SEP_CELL_RE.match(token):
            return None
        left = token.startswith(":")
        right = token.endswith(":")
        if left and right:
            aligns.append("center")
        elif right:
            aligns.append("right")
        else:
            aligns.append("left")
    return aligns


def _is_table_start(lines: list[str], idx: int) -> list[str] | None:
    """Check whether ``lines[idx]`` and ``lines[idx + 1]`` start a Markdown table."""
    if idx + 1 >= len(lines):
        return None
    header = lines[idx]
    sep = lines[idx + 1]
    if "|" not in header:
        return None
    return _parse_alignments(sep)


def _render_code_block(code_lines: list[str], lang: str, palette: _Palette) -> str:
    escaped_code = html.escape("\n".join(code_lines), quote=True)
    pre_style = (
        f"white-space: pre-wrap; "
        f"font-family: Consolas, 'Courier New', monospace; "
        f"background-color: {palette.code_bg}; "
        f"color: {palette.code_text}; "
        f"border: 1px solid {palette.border}; "
        f"padding: 8px 10px; "
        f"margin: 0;"
    )
    pre_html = f'<pre style="{pre_style}"><code>{escaped_code}</code></pre>'
    clean_lang = lang.strip()
    if clean_lang:
        escaped_lang = html.escape(clean_lang, quote=True)
        label_style = (
            f"font-size: 11px; "
            f"font-family: Consolas, 'Courier New', monospace; "
            f"color: {palette.muted}; "
            f"margin-bottom: 2px;"
        )
        return (
            f'<div style="margin: 6px 0;">'
            f'<div style="{label_style}">{escaped_lang}</div>'
            f"{pre_html}"
            f"</div>"
        )
    return f'<div style="margin: 6px 0;">{pre_html}</div>'


def _render_table(
    headers: list[str],
    aligns: list[str],
    body_rows: list[list[str]],
    palette: _Palette,
) -> str:
    num_cols = max(len(headers), len(aligns))
    norm_aligns = (aligns + ["left"] * num_cols)[:num_cols]
    norm_headers = (headers + [""] * num_cols)[:num_cols]

    table_style = (
        f"border-collapse: collapse; "
        f"margin: 6px 0; "
        f"border: 1px solid {palette.border}; "
        f"color: {palette.text};"
    )
    th_parts: list[str] = []
    for cell, align in zip(norm_headers, norm_aligns):
        th_style = (
            f"background-color: {palette.table_header}; "
            f"color: {palette.text}; "
            f"border: 1px solid {palette.border}; "
            f"text-align: {align}; "
            f"font-weight: 600; "
            f"padding: 5px 8px;"
        )
        th_parts.append(
            f'<th align="{align}" style="{th_style}">'
            f"{_render_inline(cell, palette)}</th>"
        )
    thead_html = f"<thead><tr>{''.join(th_parts)}</tr></thead>"

    tr_parts: list[str] = []
    for row_idx, raw_row in enumerate(body_rows):
        row = (raw_row + [""] * num_cols)[:num_cols]
        row_bg = palette.table_row_alt if row_idx % 2 == 1 else palette.table_row
        td_parts: list[str] = []
        for cell, align in zip(row, norm_aligns):
            td_style = (
                f"background-color: {row_bg}; "
                f"color: {palette.text}; "
                f"border: 1px solid {palette.border}; "
                f"text-align: {align}; "
                f"padding: 5px 8px;"
            )
            td_parts.append(
                f'<td align="{align}" style="{td_style}">'
                f"{_render_inline(cell, palette)}</td>"
            )
        tr_parts.append(f'<tr style="background-color: {row_bg};">{"".join(td_parts)}</tr>')

    tbody_html = f"<tbody>{''.join(tr_parts)}</tbody>"
    return (
        f'<table width="100%" cellspacing="0" cellpadding="5" style="{table_style}">'
        f"{thead_html}{tbody_html}</table>"
    )


def _is_block_boundary(lines: list[str], idx: int) -> bool:
    line = lines[idx]
    if not line.strip():
        return True
    if _FENCE_OPEN_RE.match(line):
        return True
    if _HR_RE.match(line):
        return True
    if _HEADING_RE.match(line):
        return True
    if _BLOCKQUOTE_RE.match(line):
        return True
    if _UL_ITEM_RE.match(line) or _OL_ITEM_RE.match(line):
        return True
    if _is_table_start(lines, idx) is not None:
        return True
    return False


def _render_blocks(lines: list[str], palette: _Palette) -> str:
    blocks: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        # 1. Fenced code block
        fence_match = _FENCE_OPEN_RE.match(line)
        if fence_match:
            lang = fence_match.group(1)
            code_lines: list[str] = []
            i += 1
            while i < n and not _FENCE_CLOSE_RE.match(lines[i]):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1  # consume closing fence
            blocks.append(_render_code_block(code_lines, lang, palette))
            continue

        # 2. Markdown pipe table
        table_aligns = _is_table_start(lines, i)
        if table_aligns is not None:
            headers = _split_table_row(lines[i])
            i += 2  # skip header + separator
            body_rows: list[list[str]] = []
            while i < n:
                row_line = lines[i]
                if not row_line.strip() or "|" not in row_line:
                    break
                if _FENCE_OPEN_RE.match(row_line) or _HEADING_RE.match(row_line):
                    break
                body_rows.append(_split_table_row(row_line))
                i += 1
            blocks.append(_render_table(headers, table_aligns, body_rows, palette))
            continue

        # 3. Horizontal rule (checked before list items so '***' is an hr)
        if _HR_RE.match(line):
            blocks.append(
                f'<hr style="border: none; border-top: 1px solid {palette.border}; margin: 8px 0;"/>'
            )
            i += 1
            continue

        # 4. Heading (#, ##, ###)
        heading_match = _HEADING_RE.match(line)
        if heading_match:
            level = min(len(heading_match.group(1)), 3)
            raw_title = re.sub(r"\s+#+\s*$", "", heading_match.group(2)).strip()
            sizes = {1: "17px", 2: "15px", 3: "14px"}
            h_style = (
                f"color: {palette.heading}; "
                f"font-size: {sizes[level]}; "
                f"font-weight: 600; "
                f"margin: 10px 0 4px 0;"
            )
            blocks.append(
                f'<h{level} style="{h_style}">{_render_inline(raw_title, palette)}</h{level}>'
            )
            i += 1
            continue

        # 5. Blockquote
        if _BLOCKQUOTE_RE.match(line):
            quote_lines: list[str] = []
            while i < n:
                qm = _BLOCKQUOTE_RE.match(lines[i])
                if not qm:
                    break
                quote_lines.append(qm.group(1))
                i += 1
            inner_html = _render_blocks(quote_lines, palette)
            bq_style = (
                f"border-left: 3px solid {palette.accent}; "
                f"background-color: {palette.blockquote_bg}; "
                f"color: {palette.muted}; "
                f"margin: 6px 0; "
                f"padding: 6px 10px;"
            )
            blocks.append(f'<blockquote style="{bq_style}">{inner_html}</blockquote>')
            continue

        # 6. Unordered / Ordered lists
        ul_match = _UL_ITEM_RE.match(line)
        ol_match = _OL_ITEM_RE.match(line) if not ul_match else None
        if ul_match or ol_match:
            is_ordered = ol_match is not None
            tag = "ol" if is_ordered else "ul"
            item_re = _OL_ITEM_RE if is_ordered else _UL_ITEM_RE
            items: list[str] = []
            while i < n:
                m = item_re.match(lines[i])
                if not m:
                    break
                item_parts = [m.group(1).strip()]
                i += 1
                while (
                    i < n
                    and lines[i].strip()
                    and re.match(r"^\s{2,}\S", lines[i])
                    and not _is_block_boundary(lines, i)
                ):
                    item_parts.append(lines[i].strip())
                    i += 1
                items.append(f"<li>{_render_inline(' '.join(item_parts), palette)}</li>")
            list_style = "margin: 4px 0 6px 0; padding-left: 20px;"
            blocks.append(f'<{tag} style="{list_style}">{"".join(items)}</{tag}>')
            continue

        # 7. Paragraph
        para_lines: list[str] = [line]
        i += 1
        while i < n and not _is_block_boundary(lines, i):
            para_lines.append(lines[i])
            i += 1
        rendered_lines = [_render_inline(pl, palette) for pl in para_lines]
        blocks.append(
            f'<p style="margin: 4px 0; line-height: 1.45;">{"<br/>".join(rendered_lines)}</p>'
        )

    return "".join(blocks)


def render_markdown_to_html(text: str, *, light: bool = False) -> str:
    """Render Markdown prose, code fences, and pipe tables to Qt-compatible HTML."""
    if not text or not text.strip():
        return ""
    palette = _LIGHT_PALETTE if light else _DARK_PALETTE
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    body = _render_blocks(normalized.split("\n"), palette)
    if not body:
        return ""
    return f'<div style="color: {palette.text};">{body}</div>'
