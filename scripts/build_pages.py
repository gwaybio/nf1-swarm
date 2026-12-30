#!/usr/bin/env python3
"""Build the static GitHub Pages site for nf1-swarm from README.md.

Single source of truth: README.md supplies the title, lead description,
live hero KPI stats (between <!-- STATS_START --> and <!-- STATS_END -->),
and full body documentation. Pure Python stdlib — zero external dependencies.

Usage:
    uv run python scripts/build_pages.py --output _site
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import math
import random
import re
import shutil
import sys
import urllib.parse
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_README = REPO_ROOT / "README.md"
DEFAULT_TEMPLATE = REPO_ROOT / "site" / "template.html"
DEFAULT_LANDING_TEMPLATE = REPO_ROOT / "site" / "landing.html"
DEFAULT_GAME_TEMPLATE = REPO_ROOT / "site" / "game.html"
DEFAULT_GRAPH_TEMPLATE = REPO_ROOT / "site" / "graph.html"
DEFAULT_CHAT_TEMPLATE = REPO_ROOT / "site" / "chat.html"
DEFAULT_CITY_TEMPLATE = REPO_ROOT / "site" / "city.html"
DEFAULT_AUTHORS_TEMPLATE = REPO_ROOT / "site" / "authors.html"
DEFAULT_ASSETS = REPO_ROOT / "site" / "assets"
DEFAULT_OUTPUT = REPO_ROOT / "_site"
DEFAULT_REPO = "gwaybio/nf1-swarm"

STATS_BLOCK_RE = re.compile(
    r"<!--\s*STATS_START\s*-->(.*?)<!--\s*STATS_END\s*-->",
    re.DOTALL,
)
GRAPH_STATS_BLOCK_RE = re.compile(
    r"<!--\s*GRAPH_STATS_START\s*-->(.*?)<!--\s*GRAPH_STATS_END\s*-->",
    re.DOTALL,
)
FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([^\s`~]*).*$")
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+\s*)?$")
HR_RE = re.compile(r"^ {0,3}([-*_])(?:\s*\1){2,}\s*$")
TABLE_DELIM_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
UL_ITEM_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
OL_ITEM_RE = re.compile(r"^(\s*)(\d+)\.\s+(.*)$")
STANDALONE_IMAGE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"([^\"]*)\")?\)\s*$")
HTML_COMMENT_SINGLE_RE = re.compile(r"^\s*<!--.*?-->\s*$")
LEADING_EMOJI_RE = re.compile(r"^[^\w]+", re.UNICODE)

IMAGE_EXTENSIONS = {".png", ".svg", ".jpg", ".jpeg", ".webp", ".gif"}

FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="8" fill="#0d1117"/>'
    '<line x1="16" y1="16" x2="9" y2="10" stroke="#39c5cf" stroke-width="2" stroke-linecap="round"/>'
    '<line x1="16" y1="16" x2="23.5" y2="10.5" stroke="#58a6ff" stroke-width="2" stroke-linecap="round"/>'
    '<line x1="16" y1="16" x2="10.5" y2="23" stroke="#bc8cff" stroke-width="2" stroke-linecap="round"/>'
    '<line x1="16" y1="16" x2="23" y2="22" stroke="#3fb950" stroke-width="2" stroke-linecap="round"/>'
    '<circle cx="9" cy="10" r="2.7" fill="#39c5cf"/>'
    '<circle cx="23.5" cy="10.5" r="2.7" fill="#58a6ff"/>'
    '<circle cx="10.5" cy="23" r="2.5" fill="#bc8cff"/>'
    '<circle cx="23" cy="22" r="2.5" fill="#3fb950"/>'
    '<circle cx="16" cy="16" r="3.6" fill="#f0f6fc" stroke="#39c5cf" stroke-width="1.6"/>'
    "</svg>"
)


@dataclass(frozen=True)
class StatItem:
    label: str
    value: str
    raw_value: str
    is_numeric: bool


@dataclass(frozen=True)
class TocItem:
    slug: str
    title: str


@dataclass(frozen=True)
class RenderedDocument:
    title: str
    lead_markdown: str
    lead_plain: str
    stats: list[StatItem]
    toc: list[TocItem]
    body_html: str
    local_images: list[str]


def make_favicon_data_uri() -> str:
    """Return a compact inline SVG data URI for the site favicon."""
    return "data:image/svg+xml," + urllib.parse.quote(FAVICON_SVG, safe="")


def strip_inline_markdown(text: str) -> str:
    """Convert inline markdown to clean plain text (for titles, meta tags, slugs)."""
    result = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    result = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", result)
    result = re.sub(r"`([^`]+)`", r"\1", result)
    result = re.sub(r"\*\*(.+?)\*\*", r"\1", result)
    result = re.sub(r"__(.+?)__", r"\1", result)
    result = re.sub(r"\*(.+?)\*", r"\1", result)
    result = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"\1", result)
    result = re.sub(r"~~(.+?)~~", r"\1", result)
    return re.sub(r"\s+", " ", result).strip()


def slugify(text: str, seen: dict[str, int] | None = None) -> str:
    """Generate a GitHub-compatible heading slug with optional deduplication."""
    plain = strip_inline_markdown(text).lower()
    cleaned = re.sub(r"[^\w\s-]", "", plain)
    base = re.sub(r"\s+", "-", cleaned).strip("-") or "section"
    if seen is None:
        return base
    count = seen.get(base, 0)
    seen[base] = count + 1
    return base if count == 0 else f"{base}-{count}"


def _split_table_row(line: str) -> list[str]:
    """Split a GFM pipe table row into cells, respecting backticks and escapes."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith(r"\|"):
        stripped = stripped[:-1]

    cells: list[str] = []
    buf: list[str] = []
    in_code = False
    i = 0
    n = len(stripped)
    while i < n:
        ch = stripped[i]
        if ch == "\\" and i + 1 < n and stripped[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            buf.append(ch)
            i += 1
            continue
        if ch == "|" and not in_code:
            cells.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _parse_alignments(delim_line: str) -> list[str | None]:
    """Parse GFM table alignment indicators from a delimiter row."""
    alignments: list[str | None] = []
    for cell in _split_table_row(delim_line):
        token = cell.strip()
        left = token.startswith(":")
        right = token.endswith(":")
        if left and right:
            alignments.append("center")
        elif right:
            alignments.append("right")
        elif left:
            alignments.append("left")
        else:
            alignments.append(None)
    return alignments


def _clean_stat_label(raw_label: str) -> str:
    """Strip decorative leading emoji from a stats header cell."""
    plain = strip_inline_markdown(raw_label).strip()
    cleaned = LEADING_EMOJI_RE.sub("", plain).strip()
    return cleaned or plain


def parse_stats_block(markdown_text: str) -> tuple[list[StatItem], str]:
    """Extract KPI stat items from <!-- STATS_START -->...<!-- STATS_END --> and remove the block."""
    match = STATS_BLOCK_RE.search(markdown_text)
    if not match:
        return [], markdown_text

    inner_lines = [ln.strip() for ln in match.group(1).splitlines() if ln.strip()]
    table_lines = [ln for ln in inner_lines if "|" in ln]

    stats: list[StatItem] = []
    if len(table_lines) >= 3 and TABLE_DELIM_RE.match(table_lines[1]):
        headers = _split_table_row(table_lines[0])
        values = _split_table_row(table_lines[2])
        for raw_label, raw_value in zip(headers, values):
            label = _clean_stat_label(raw_label)
            val_clean = strip_inline_markdown(raw_value).strip()
            if re.fullmatch(r"\d+", val_clean):
                formatted = f"{int(val_clean):,}"
                is_numeric = True
            else:
                formatted = val_clean
                is_numeric = False
            stats.append(
                StatItem(
                    label=label,
                    value=formatted,
                    raw_value=val_clean,
                    is_numeric=is_numeric,
                )
            )

    stripped_md = (
        markdown_text[: match.start()].rstrip("\n")
        + "\n\n"
        + markdown_text[match.end() :].lstrip("\n")
    )
    return stats, stripped_md


def extract_hero(markdown_text: str) -> tuple[str, str, str]:
    """Extract the top # Title and immediately following lead paragraph from README markdown."""
    lines = markdown_text.splitlines()
    n = len(lines)
    idx = 0

    while idx < n and (
        not lines[idx].strip()
        or HTML_COMMENT_SINGLE_RE.match(lines[idx])
        or lines[idx].lstrip().startswith("[![")
    ):
        idx += 1

    title = "nf1-swarm"
    if idx < n:
        m = HEADING_RE.match(lines[idx])
        if m and len(m.group(1)) == 1:
            title = m.group(2).strip()
            idx += 1

    while idx < n and (
        not lines[idx].strip() or lines[idx].lstrip().startswith("[![")
    ):
        idx += 1

    lead_lines: list[str] = []
    while idx < n:
        line = lines[idx]
        if not line.strip():
            break
        if _starts_special_block(lines, idx):
            break
        lead_lines.append(line.strip())
        idx += 1

    lead_md = " ".join(lead_lines).strip()
    remaining = "\n".join(lines[idx:]).lstrip("\n")
    return title, lead_md, remaining


def rewrite_link_url(url: str, repo: str) -> tuple[str, bool]:
    """Rewrite relative non-anchor links to GitHub blob URLs.

    Returns (resolved_url, is_external).
    """
    cleaned = url.strip()
    if cleaned.startswith("#"):
        return cleaned, False
    if re.match(r"^(?:https?://|mailto:)", cleaned, re.IGNORECASE):
        return cleaned, True
    rel = cleaned.lstrip("./")
    if rel.startswith("/"):
        rel = rel.lstrip("/")
    return f"https://github.com/{repo}/blob/main/{rel}", True


def _resolve_image_src(src: str, local_images: list[str]) -> str:
    """Record relative image paths for asset copying and return clean src."""
    cleaned = src.strip()
    if re.match(r"^(?:https?://|data:|/)", cleaned, re.IGNORECASE):
        return cleaned
    rel = cleaned[2:] if cleaned.startswith("./") else cleaned
    if rel not in local_images:
        local_images.append(rel)
    return rel


def _apply_emphasis(escaped_text: str) -> str:
    """Apply GFM inline emphasis rules to already HTML-escaped text."""
    text = re.sub(r"\*\*(?!\s)(.+?)(?<!\s)\*\*", r"<strong>\1</strong>", escaped_text)
    text = re.sub(r"(?<!\w)__(?!\s)(.+?)(?<!\s)__(?!\w)", r"<strong>\1</strong>", text)
    text = re.sub(r"~~(?!\s)(.+?)(?<!\s)~~", r"<del>\1</del>", text)
    text = re.sub(r"(?<!\*)\*(?!\s)([^\*]+?)(?<!\s)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"(?<!\w)_(?!\s)([^_]+?)(?<!\s)_(?!\w)", r"<em>\1</em>", text)
    return text


def render_inline(
    text: str,
    repo: str = DEFAULT_REPO,
    local_images: list[str] | None = None,
) -> str:
    """Render inline GFM syntax (code, images, links, bold, italic, strike) safely."""
    if local_images is None:
        local_images = []

    tokens: list[str] = []

    def stash(html_snippet: str) -> str:
        idx = len(tokens)
        tokens.append(html_snippet)
        return f"\x00TOK{idx}\x00"

    # 1. Protect inline code spans first (double backticks, then single backticks)
    def replace_code(match: re.Match[str]) -> str:
        code_body = match.group(2)
        if code_body.startswith(" ") and code_body.endswith(" ") and code_body.strip():
            code_body = code_body[1:-1]
        return stash(f"<code>{html.escape(code_body, quote=False)}</code>")

    working = re.sub(r"(`+)(.+?)\1", replace_code, text)

    # 2. Inline images: ![alt](src)
    def replace_image(match: re.Match[str]) -> str:
        alt = html.escape(match.group(1), quote=True)
        src = html.escape(_resolve_image_src(match.group(2), local_images), quote=True)
        return stash(f'<img src="{src}" alt="{alt}" loading="lazy" />')

    working = re.sub(
        r"!\[([^\]]*)\]\(((?:[^\s()]+|\([^\s()]*\))+)(?:\s+\"[^\"]*\")?\)",
        replace_image,
        working,
    )

    # 3. Markdown links: [label](url)
    def replace_link(match: re.Match[str]) -> str:
        raw_label = match.group(1)
        raw_url = match.group(2)
        resolved_url, is_external = rewrite_link_url(raw_url, repo)
        escaped_url = html.escape(resolved_url, quote=True)
        formatted_label = _apply_emphasis(html.escape(raw_label, quote=False))
        attrs = ' target="_blank" rel="noopener noreferrer"' if is_external else ""
        return stash(f'<a href="{escaped_url}"{attrs}>{formatted_label}</a>')

    working = re.sub(
        r"\[([^\]]+)\]\(((?:[^\s()]+|\([^\s()]*\))+)(?:\s+\"[^\"]*\")?\)",
        replace_link,
        working,
    )

    # 4. Angle-bracket autolinks: <https://...>
    def replace_autolink(match: re.Match[str]) -> str:
        url = match.group(1)
        escaped = html.escape(url, quote=True)
        return stash(f'<a href="{escaped}" target="_blank" rel="noopener noreferrer">{escaped}</a>')

    working = re.sub(r"<(https?://[^>\s]+)>", replace_autolink, working)

    # 5. Escape raw HTML in remaining text and apply emphasis
    escaped = html.escape(working, quote=False)
    rendered = _apply_emphasis(escaped)

    # 6. Restore stashed tokens (loop handles tokens nested inside links)
    token_pattern = re.compile(r"\x00TOK(\d+)\x00")
    while "\x00TOK" in rendered:
        rendered = token_pattern.sub(lambda m: tokens[int(m.group(1))], rendered)

    return rendered


def _is_table_start(lines: list[str], idx: int) -> bool:
    if idx + 1 >= len(lines):
        return False
    return "|" in lines[idx] and bool(TABLE_DELIM_RE.match(lines[idx + 1]))


def _starts_special_block(lines: list[str], idx: int) -> bool:
    line = lines[idx]
    if not line.strip():
        return False
    if HTML_COMMENT_SINGLE_RE.match(line) or line.lstrip().startswith("<!--"):
        return True
    if FENCE_OPEN_RE.match(line):
        return True
    if HEADING_RE.match(line):
        return True
    if HR_RE.match(line):
        return True
    if line.lstrip().startswith(">"):
        return True
    if UL_ITEM_RE.match(line) or OL_ITEM_RE.match(line):
        return True
    if STANDALONE_IMAGE_RE.match(line.strip()):
        return True
    if _is_table_start(lines, idx):
        return True
    return False


class MarkdownRenderer:
    """Line-based GFM Markdown-to-HTML renderer tailored for nf1-swarm Pages."""

    def __init__(self, repo: str = DEFAULT_REPO) -> None:
        self.repo = repo
        self.toc: list[TocItem] = []
        self.local_images: list[str] = []
        self._slugs_seen: dict[str, int] = {}

    def render_blocks(self, text: str, *, wrap_sections: bool = False) -> str:
        lines = text.splitlines()
        n = len(lines)
        idx = 0
        out: list[str] = []
        section_open = False

        def close_section() -> None:
            nonlocal section_open
            if section_open:
                out.append("</section>")
                section_open = False

        while idx < n:
            line = lines[idx]

            # Blank lines
            if not line.strip():
                idx += 1
                continue

            # HTML comments (single or multi-line)
            if line.lstrip().startswith("<!--"):
                if "-->" in line:
                    idx += 1
                    continue
                idx += 1
                while idx < n and "-->" not in lines[idx]:
                    idx += 1
                idx += 1
                continue

            # Fenced code blocks & Mermaid diagrams
            fence_match = FENCE_OPEN_RE.match(line)
            if fence_match:
                fence_chars = fence_match.group(1)
                fence_char = fence_chars[0]
                fence_len = len(fence_chars)
                lang = fence_match.group(2).strip().lower()
                idx += 1
                code_lines: list[str] = []
                close_re = re.compile(rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_len},}}\s*$")
                while idx < n and not close_re.match(lines[idx]):
                    code_lines.append(lines[idx])
                    idx += 1
                if idx < n:
                    idx += 1  # consume closing fence
                out.append(self._render_code_fence("\n".join(code_lines), lang))
                continue

            # Headings
            heading_match = HEADING_RE.match(line)
            if heading_match:
                level = len(heading_match.group(1))
                raw_title = heading_match.group(2).strip()
                plain_title = strip_inline_markdown(raw_title)
                slug = slugify(plain_title, self._slugs_seen)
                if wrap_sections and level == 2:
                    close_section()
                    out.append(f'<section class="doc-section" aria-labelledby="{slug}">')
                    section_open = True
                    self.toc.append(TocItem(slug=slug, title=plain_title))
                inline_html = render_inline(raw_title, self.repo, self.local_images)
                escaped_plain = html.escape(plain_title, quote=True)
                out.append(
                    f'<h{level} id="{slug}" class="doc-heading">'
                    f"{inline_html}"
                    f'<a class="heading-anchor" href="#{slug}" '
                    f'aria-label="Link to section {escaped_plain}">#</a>'
                    f"</h{level}>"
                )
                idx += 1
                continue

            # Horizontal rule
            if HR_RE.match(line):
                if wrap_sections:
                    close_section()
                out.append('<hr class="section-divider" />')
                idx += 1
                continue

            # GFM Pipe Table
            if _is_table_start(lines, idx):
                table_html, idx = self._parse_table(lines, idx)
                out.append(table_html)
                continue

            # Blockquote
            if line.lstrip().startswith(">"):
                bq_lines: list[str] = []
                while idx < n and lines[idx].lstrip().startswith(">"):
                    stripped = lines[idx].lstrip()[1:]
                    if stripped.startswith(" "):
                        stripped = stripped[1:]
                    bq_lines.append(stripped)
                    idx += 1
                inner_html = self.render_blocks("\n".join(bq_lines), wrap_sections=False)
                out.append(f'<blockquote class="callout">\n{inner_html}\n</blockquote>')
                continue

            # Standalone figure image
            img_match = STANDALONE_IMAGE_RE.match(line.strip())
            if img_match:
                alt_raw = img_match.group(1).strip()
                src_raw = img_match.group(2).strip()
                resolved_src = _resolve_image_src(src_raw, self.local_images)
                escaped_src = html.escape(resolved_src, quote=True)
                escaped_alt = html.escape(alt_raw, quote=True)
                caption_html = f"\n  <figcaption>{escaped_alt}</figcaption>" if alt_raw else ""
                out.append(
                    '<figure class="figure-card">\n'
                    f'  <button class="figure-trigger" type="button" '
                    f'data-lightbox-src="{escaped_src}" data-lightbox-alt="{escaped_alt}" '
                    f'aria-label="Zoom image: {escaped_alt}">\n'
                    f'    <img src="{escaped_src}" alt="{escaped_alt}" loading="lazy" />\n'
                    '    <span class="figure-zoom-badge">Click to zoom</span>\n'
                    "  </button>"
                    f"{caption_html}\n"
                    "</figure>"
                )
                idx += 1
                continue

            # Lists (unordered or ordered)
            if UL_ITEM_RE.match(line) or OL_ITEM_RE.match(line):
                list_html, idx = self._parse_list(lines, idx)
                out.append(list_html)
                continue

            # Paragraph
            para_lines: list[str] = []
            while idx < n and lines[idx].strip() and not _starts_special_block(lines, idx):
                para_lines.append(lines[idx].strip())
                idx += 1
            para_text = " ".join(para_lines)
            out.append(f"<p>{render_inline(para_text, self.repo, self.local_images)}</p>")

        if wrap_sections:
            close_section()

        return "\n".join(out)

    def _render_code_fence(self, code: str, lang: str) -> str:
        if lang == "mermaid":
            escaped_attr = html.escape(code, quote=True)
            escaped_body = html.escape(code, quote=False)
            return (
                '<div class="mermaid-card">\n'
                '  <div class="mermaid-card-header">\n'
                '    <span class="code-lang">mermaid</span>\n'
                '    <span class="mermaid-hint">Interactive diagram</span>\n'
                "  </div>\n"
                '  <div class="mermaid-stage">\n'
                f'    <pre class="mermaid" data-mermaid="{escaped_attr}">{escaped_body}</pre>\n'
                "  </div>\n"
                "</div>"
            )

        lang_label = html.escape(lang or "text", quote=False)
        lang_class = re.sub(r"[^a-z0-9_-]", "", lang) or "text"
        escaped_code = html.escape(code, quote=False)
        return (
            '<div class="code-block">\n'
            '  <div class="code-header">\n'
            f'    <span class="code-lang">{lang_label}</span>\n'
            '    <button class="copy-btn" type="button" aria-label="Copy code">Copy</button>\n'
            "  </div>\n"
            f'  <pre><code class="language-{lang_class}">{escaped_code}</code></pre>\n'
            "</div>"
        )

    def _parse_table(self, lines: list[str], idx: int) -> tuple[str, int]:
        headers = _split_table_row(lines[idx])
        alignments = _parse_alignments(lines[idx + 1])
        idx += 2

        rows: list[list[str]] = []
        while idx < len(lines):
            row_line = lines[idx]
            if not row_line.strip() or "|" not in row_line:
                break
            if HEADING_RE.match(row_line) or FENCE_OPEN_RE.match(row_line):
                break
            rows.append(_split_table_row(row_line))
            idx += 1

        def align_attr(col_idx: int) -> str:
            if col_idx < len(alignments) and alignments[col_idx]:
                return f' style="text-align:{alignments[col_idx]}"'
            return ""

        thead_cells = "".join(
            f"<th{align_attr(i)}>{render_inline(cell, self.repo, self.local_images)}</th>"
            for i, cell in enumerate(headers)
        )
        tbody_rows: list[str] = []
        for row in rows:
            padded = row + [""] * max(0, len(headers) - len(row))
            tds = "".join(
                f"<td{align_attr(i)}>{render_inline(cell, self.repo, self.local_images)}</td>"
                for i, cell in enumerate(padded[: len(headers)])
            )
            tbody_rows.append(f"      <tr>{tds}</tr>")

        tbody_html = "\n".join(tbody_rows)
        table_html = (
            '<div class="table-wrap">\n'
            "  <table>\n"
            f"    <thead>\n      <tr>{thead_cells}</tr>\n    </thead>\n"
            f"    <tbody>\n{tbody_html}\n    </tbody>\n"
            "  </table>\n"
            "</div>"
        )
        return table_html, idx

    def _parse_list(self, lines: list[str], idx: int) -> tuple[str, int]:
        first_ul = UL_ITEM_RE.match(lines[idx])
        first_ol = OL_ITEM_RE.match(lines[idx])
        is_ordered = first_ol is not None
        base_indent = len((first_ol or first_ul).group(1))  # type: ignore[union-attr]
        start_num = int(first_ol.group(2)) if first_ol else 1

        items: list[list[str]] = []
        n = len(lines)

        while idx < n:
            line = lines[idx]
            if is_ordered:
                m = OL_ITEM_RE.match(line)
                if not m or len(m.group(1)) != base_indent:
                    break
                content_indent = len(m.group(1)) + len(m.group(2)) + 2
                item_lines = [m.group(3)]
            else:
                m = UL_ITEM_RE.match(line)
                if not m or len(m.group(1)) != base_indent:
                    break
                content_indent = len(m.group(1)) + 2
                item_lines = [m.group(2)]
            idx += 1

            # Collect indented continuation lines and check for loose-list blank lines
            while idx < n:
                nxt = lines[idx]
                if not nxt.strip():
                    # Look ahead past blank lines
                    look = idx
                    while look < n and not lines[look].strip():
                        look += 1
                    if look >= n:
                        idx = look
                        break
                    after = lines[look]
                    # Same-level sibling item continues the list
                    if is_ordered:
                        sib = OL_ITEM_RE.match(after)
                        if sib and len(sib.group(1)) == base_indent:
                            idx = look
                            break
                    else:
                        sib = UL_ITEM_RE.match(after)
                        if sib and len(sib.group(1)) == base_indent:
                            idx = look
                            break
                    # Indented continuation paragraph or nested block belongs to this item
                    leading_spaces = len(after) - len(after.lstrip(" "))
                    if leading_spaces >= min(content_indent, base_indent + 2):
                        item_lines.append("")
                        idx = look
                        continue
                    # Otherwise list has ended
                    idx = look
                    items.append(item_lines)
                    return self._format_list_html(items, is_ordered, start_num), idx

                # Non-blank line: is it a new item at base_indent?
                if is_ordered:
                    sib = OL_ITEM_RE.match(nxt)
                    if sib and len(sib.group(1)) == base_indent:
                        break
                else:
                    sib = UL_ITEM_RE.match(nxt)
                    if sib and len(sib.group(1)) == base_indent:
                        break

                leading_spaces = len(nxt) - len(nxt.lstrip(" "))
                if leading_spaces > base_indent:
                    strip_n = min(leading_spaces, content_indent)
                    item_lines.append(nxt[strip_n:])
                    idx += 1
                elif not _starts_special_block(lines, idx):
                    # Lazy continuation line
                    item_lines.append(nxt.strip())
                    idx += 1
                else:
                    break

            items.append(item_lines)

        return self._format_list_html(items, is_ordered, start_num), idx

    def _format_list_html(
        self,
        items: list[list[str]],
        is_ordered: bool,
        start_num: int,
    ) -> str:
        tag = "ol" if is_ordered else "ul"
        open_tag = f'<ol start="{start_num}">' if is_ordered and start_num != 1 else f"<{tag}>"
        rendered_items: list[str] = []
        for item_lines in items:
            has_nested_block = any(
                not ln.strip()
                or UL_ITEM_RE.match(ln)
                or OL_ITEM_RE.match(ln)
                or FENCE_OPEN_RE.match(ln)
                or ln.lstrip().startswith(">")
                for ln in item_lines[1:]
            )
            if has_nested_block:
                inner = self.render_blocks("\n".join(item_lines), wrap_sections=False)
                rendered_items.append(f"  <li>\n{inner}\n  </li>")
            else:
                joined = " ".join(ln.strip() for ln in item_lines if ln.strip())
                rendered_items.append(
                    f"  <li>{render_inline(joined, self.repo, self.local_images)}</li>"
                )
        return f"{open_tag}\n" + "\n".join(rendered_items) + f"\n</{tag}>"


def render_markdown_document(markdown_text: str, repo: str = DEFAULT_REPO) -> RenderedDocument:
    """Parse README markdown into hero metadata, KPI stats, TOC, and body HTML."""
    stats, without_stats = parse_stats_block(markdown_text)
    title, lead_md, body_md = extract_hero(without_stats)
    renderer = MarkdownRenderer(repo=repo)
    body_html = renderer.render_blocks(body_md, wrap_sections=True)
    return RenderedDocument(
        title=title,
        lead_markdown=lead_md,
        lead_plain=strip_inline_markdown(lead_md),
        stats=stats,
        toc=renderer.toc,
        body_html=body_html,
        local_images=renderer.local_images,
    )


def render_hero_stats_html(stats: list[StatItem]) -> str:
    """Render glassmorphic KPI stat cards for the hero band."""
    if not stats:
        return ""
    cards: list[str] = []
    for idx, stat in enumerate(stats):
        val_cls = "kpi-value" if stat.is_numeric else "kpi-value kpi-value-text"
        cards.append(
            f'      <div class="kpi-card kpi-accent-{idx % 5}">\n'
            '        <div class="kpi-label">\n'
            '          <span class="kpi-dot" aria-hidden="true"></span>\n'
            f"          <span>{html.escape(stat.label, quote=False)}</span>\n"
            "        </div>\n"
            f'        <div class="{val_cls}">{html.escape(stat.value, quote=False)}</div>\n'
            "      </div>"
        )
    return (
        '    <div class="kpi-grid" aria-label="Live swarm progress">\n'
        + "\n".join(cards)
        + "\n    </div>"
    )


def render_toc_html(toc: list[TocItem]) -> tuple[str, str]:
    """Return (desktop_toc_html, mobile_toc_html) for ## headings."""
    if not toc:
        return "", ""

    desktop_items = "\n".join(
        f'          <li><a class="toc-link" href="#{html.escape(item.slug, quote=True)}">'
        f"{html.escape(item.title, quote=False)}</a></li>"
        for item in toc
    )
    desktop_toc = (
        '    <aside class="toc-rail" aria-label="On this page">\n'
        '      <p class="toc-title">On this page</p>\n'
        '      <ul class="toc-list">\n'
        f"{desktop_items}\n"
        "      </ul>\n"
        "    </aside>"
    )

    mobile_items = "\n".join(
        f'          <li><a href="#{html.escape(item.slug, quote=True)}">'
        f"{html.escape(item.title, quote=False)}</a></li>"
        for item in toc
    )
    mobile_toc = (
        '      <details class="mobile-toc">\n'
        "        <summary>On this page</summary>\n"
        '        <ul class="mobile-toc-list">\n'
        f"{mobile_items}\n"
        "        </ul>\n"
        "      </details>"
    )
    return desktop_toc, mobile_toc


def derive_site_url(repo: str) -> str:
    """Derive the canonical GitHub Pages URL for an owner/repo slug."""
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner}.github.io/{name}/"
    return f"https://{repo}.github.io/"


def extract_landing_stats(markdown_text: str, claim_stats: list[StatItem]) -> dict[str, str]:
    """Extract live KPI values from README.md for the lofi 8-bit landing page."""
    vals = {
        "accepted_claims": "—",
        "papers_processed": "—",
        "papers_pct": "0.0",
        "papers_level": "1",
        "total_nodes": "—",
        "total_edges": "—",
        "updated_date": "2026",
    }

    for item in claim_stats:
        lbl = item.label.lower()
        if "accepted" in lbl:
            vals["accepted_claims"] = item.value
        elif "papers" in lbl:
            m_num = re.search(r"([\d,]+)", item.raw_value)
            if m_num:
                raw_n = m_num.group(1).replace(",", "")
                vals["papers_processed"] = f"{int(raw_n):,}" if raw_n.isdigit() else m_num.group(1)
            m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", item.raw_value)
            if m_pct:
                pct_val = float(m_pct.group(1))
                vals["papers_pct"] = f"{pct_val:.1f}"
                vals["papers_level"] = str(max(1, int(pct_val)))
        elif "updated" in lbl:
            vals["updated_date"] = item.value

    gmatch = GRAPH_STATS_BLOCK_RE.search(markdown_text)
    if gmatch:
        table_lines = [ln.strip() for ln in gmatch.group(1).strip().splitlines() if ln.strip().startswith("|")]
        if len(table_lines) >= 3:
            headers = _split_table_row(table_lines[0])
            row_vals = _split_table_row(table_lines[2])
            for h_raw, v_raw in zip(headers, row_vals):
                h_clean = LEADING_EMOJI_RE.sub("", strip_inline_markdown(h_raw)).strip().lower()
                v_clean = strip_inline_markdown(v_raw).strip()
                fmt = f"{int(v_clean):,}" if v_clean.isdigit() else v_clean
                if "total nodes" in h_clean:
                    vals["total_nodes"] = fmt
                elif "total edges" in h_clean:
                    vals["total_edges"] = fmt

    return vals


def collect_overworld_claims(
    source_root: Path,
    repo_url: str,
    max_per_node: int = 12,
) -> dict[str, list[dict[str, object]]]:
    """Collect real accepted claims from claims/accepted/ for the 5 Overworld Map nodes."""
    buckets: dict[str, list[dict[str, object]]] = {
        "nf1": [],
        "protein": [],
        "ras": [],
        "tumor": [],
        "drug": [],
    }
    seen_pmids: dict[str, set[str]] = {k: set() for k in buckets}
    accepted_dir = source_root / "claims" / "accepted"
    if not accepted_dir.is_dir():
        return buckets

    def _classify(data: dict) -> list[str]:
        text = (data.get("claim_text") or "").lower()
        triple = data.get("semantic_triple") or {}
        node_ids = {
            str(n.get("identifier") or "")
            for n in (data.get("related_nodes") or [])
            if isinstance(n, dict)
        }
        if isinstance(triple, dict):
            node_ids.add(str(triple.get("subject_id") or ""))
            node_ids.add(str(triple.get("object_id") or ""))
        hits: list[str] = []
        if "selumetinib" in text or "CHEBI:90227" in node_ids or "PUBCHEM.COMPOUND:10127622" in node_ids:
            hits.append("drug")
        if "plexiform neurofibroma" in text or "HP:0009732" in node_ids:
            hits.append("tumor")
        if any(tok in text for tok in ("ras/mapk", "ras-gtp", "mapk", "mek1", "mek2", "erk1", "erk2", "ras activation", "ras signaling")):
            hits.append("ras")
        if "neurofibromin" in text or "UniProtKB:P21359" in node_ids:
            hits.append("protein")
        if "NCBIGene:4763" in node_ids or "nf1 gene" in text or "nf1 mutation" in text:
            hits.append("nf1")
        return hits

    # Scan early foundational claims first, then stride across the corpus for era diversity
    all_files = sorted(accepted_dir.glob("C*.json"))
    if not all_files:
        return buckets
    n = len(all_files)
    ordered_indices: list[int] = list(range(min(400, n)))
    if n > 400:
        step = max(1, (n - 400) // 1600)
        ordered_indices.extend(range(400, n, step))

    for idx in ordered_indices:
        if all(len(v) >= max_per_node for v in buckets.values()):
            break
        fpath = all_files[idx]
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        cid = str(data.get("claim_id") or fpath.stem)
        ctext = str(data.get("claim_text") or "").strip()
        if not ctext or len(ctext) > 420:
            continue
        strength = int(data.get("evidence_strength") or 2)
        if strength < 3:
            continue
        pmid_raw = str(data.get("source_pmid") or "").replace("PMID:", "").strip()
        year = data.get("source_year") or ""
        quote = str(data.get("source_quote") or "").strip()
        if len(quote) > 220:
            quote = quote[:217].rstrip() + "..."
        hits = _classify(data)
        for key in hits:
            if len(buckets[key]) >= max_per_node:
                continue
            if pmid_raw and pmid_raw in seen_pmids[key]:
                continue
            if pmid_raw:
                seen_pmids[key].add(pmid_raw)
            buckets[key].append(
                {
                    "id": cid,
                    "text": ctext,
                    "quote": quote,
                    "strength": strength,
                    "year": str(year),
                    "pmid": pmid_raw,
                    "url": f"{repo_url}/blob/main/claims/accepted/{fpath.name}",
                }
            )
            break  # Keep each sampled claim in one primary bucket for variety

    return buckets


CORE_ENTITY_LABELS: dict[str, str] = {
    "MONDO:0018975": "Neurofibromatosis type 1",
    "NCBIGene:4763": "NF1 (human)",
    "NCBIGene:18015": "Nf1 (mouse)",
    "NCBIGene:43149": "Nf1 (fly)",
    "MONDO:0003304": "Plexiform neurofibroma",
    "UniProtKB:P21359": "Neurofibromin (human)",
    "UniProtKB:Q04690": "Neurofibromin (mouse)",
    "CHEBI:90227": "Selumetinib",
    "CHEBI:88249": "Mirdametinib (PD-0325901)",
    "HP:0001067": "Neurofibroma (HP)",
    "HP:0009732": "Plexiform neurofibroma (HP)",
    "HP:0000957": "Cafe-au-lait spot",
    "HP:0009734": "Optic nerve glioma (HP)",
    "HP:0100697": "MPNST (HP)",
    "REACT:R-HSA-5673001": "RAF/MAP kinase cascade",
    "PUBCHEM.COMPOUND:131987029": "LLS30",
}


def _infer_entity_type(curie: str, explicit_type: str = "") -> str:
    if explicit_type:
        return explicit_type
    if curie.startswith(("NCBIGene:", "HGNC:")):
        return "Gene"
    if curie.startswith("UniProtKB:"):
        return "Protein"
    if curie.startswith("MONDO:"):
        return "Disease"
    if curie.startswith("HP:"):
        return "Phenotype"
    if curie.startswith(("CHEBI:", "PUBCHEM", "UNII:", "CHEMBL", "DRUGBANK:")):
        return "Drug"
    if curie.startswith(("GO:", "REACT:")):
        return "Pathway"
    return "Other"


def collect_graph_explorer_data(
    source_root: Path,
    repo_url: str,
    *,
    spring_hub_count: int = 120,
) -> dict[str, object]:
    """Export the full typed biological subgraph with deterministic 3D coordinates for graph.html."""
    names: dict[str, str] = {}
    names_csv = source_root / "knowledge-graph" / "seeds" / "entity_names.csv"
    if names_csv.is_file():
        try:
            with names_csv.open(newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    cid = (row.get("id") or row.get("curie") or row.get("entity_id") or "").strip()
                    nm = (row.get("name") or row.get("label") or "").strip()
                    if cid and nm:
                        names[cid] = nm
        except Exception:
            pass
    names.update(CORE_ENTITY_LABELS)

    accepted_dir = source_root / "claims" / "accepted"
    edge_claims: dict[tuple[str, str, str], list[dict[str, object]]] = defaultdict(list)
    node_types: dict[str, str] = {}
    node_deg: Counter[str] = Counter()
    total_triple_claims = 0

    if accepted_dir.is_dir():
        for fpath in sorted(accepted_dir.glob("C*.json")):
            try:
                data = json.loads(fpath.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            st = data.get("semantic_triple")
            if not isinstance(st, dict):
                continue
            s = str(st.get("subject_id") or st.get("subject") or "").strip()
            p = str(st.get("predicate") or "").strip()
            o = str(st.get("object_id") or st.get("object") or "").strip()
            if not (s and p and o) or s == o:
                continue
            total_triple_claims += 1
            if st.get("subject_type"):
                node_types[s] = str(st["subject_type"])
            if st.get("object_type"):
                node_types[o] = str(st["object_type"])
            cid = str(data.get("claim_id") or data.get("id") or fpath.stem)
            pmid = str(data.get("source_pmid") or "").replace("PMID:", "").strip()
            strength = int(data.get("evidence_strength") or 2)
            txt = str(data.get("claim_text") or "").strip()
            quote = str(data.get("source_quote") or "").strip()
            if len(txt) > 190:
                txt = txt[:187].rstrip() + "..."
            if len(quote) > 190:
                quote = quote[:187].rstrip() + "..."
            edge_claims[(s, p, o)].append(
                {
                    "id": cid,
                    "pm": pmid,
                    "st": strength,
                    "tx": txt,
                    "q": quote,
                }
            )
            node_deg[s] += 1
            node_deg[o] += 1

    if not edge_claims:
        return {
            "meta": {
                "total_nodes": 0,
                "total_edges": 0,
                "total_triple_claims": 0,
                "repo_url": repo_url,
            },
            "nodes": [],
            "edges": [],
        }

    # Order nodes by descending degree so index < K naturally slices the top K hubs
    nodes_list = [n for n, _ in node_deg.most_common()]
    idx_map = {n: i for i, n in enumerate(nodes_list)}
    n_total = len(nodes_list)
    n_hubs = min(spring_hub_count, n_total)

    # Build normalized edge list sorted by claim count desc
    edges_raw: list[tuple[int, int, str, int, dict[str, object]]] = []
    strongest_neighbor: dict[int, tuple[int, int]] = {}
    for (s, p, o), clist in sorted(edge_claims.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        si, oi = idx_map[s], idx_map[o]
        clist.sort(key=lambda c: (-int(c["st"]), str(c["id"])))
        top_c = clist[0]
        cnt = len(clist)
        edges_raw.append((si, oi, p, cnt, top_c))
        if oi >= n_hubs and si < n_hubs:
            prev = strongest_neighbor.get(oi)
            if prev is None or cnt > prev[1]:
                strongest_neighbor[oi] = (si, cnt)
        if si >= n_hubs and oi < n_hubs:
            prev = strongest_neighbor.get(si)
            if prev is None or cnt > prev[1]:
                strongest_neighbor[si] = (oi, cnt)

    # 1. Deterministic 3D spring-repulsion on top hubs
    pos: list[list[float]] = [[0.0, 0.0, 0.0] for _ in range(n_total)]
    golden = math.pi * (1.0 + 5.0**0.5)
    for i in range(n_hubs):
        phi = math.acos(1.0 - 2.0 * (i + 0.5) / max(n_hubs, 1))
        theta = golden * i
        rad = 0.22 if i < 5 else (0.52 if i < 25 else 0.92)
        pos[i] = [
            rad * math.sin(phi) * math.cos(theta),
            rad * math.sin(phi) * math.sin(theta),
            rad * math.cos(phi),
        ]

    hub_edges = [(si, oi, cnt) for si, oi, _, cnt, _ in edges_raw if si < n_hubs and oi < n_hubs]
    for it in range(45):
        disp = [[0.0, 0.0, 0.0] for _ in range(n_hubs)]
        for i in range(n_hubs):
            xi, yi, zi = pos[i]
            for j in range(i + 1, n_hubs):
                dx = xi - pos[j][0]
                dy = yi - pos[j][1]
                dz = zi - pos[j][2]
                d2 = dx * dx + dy * dy + dz * dz + 0.012
                f = 0.045 / d2
                fx, fy, fz = dx * f, dy * f, dz * f
                disp[i][0] += fx
                disp[i][1] += fy
                disp[i][2] += fz
                disp[j][0] -= fx
                disp[j][1] -= fy
                disp[j][2] -= fz
        for si, oi, cnt in hub_edges:
            dx = pos[oi][0] - pos[si][0]
            dy = pos[oi][1] - pos[si][1]
            dz = pos[oi][2] - pos[si][2]
            d = math.sqrt(dx * dx + dy * dy + dz * dz) + 1e-4
            w = 0.06 * (1.0 + 0.15 * min(cnt, 10))
            f = w * (d - 0.34)
            fx, fy, fz = (dx / d) * f, (dy / d) * f, (dz / d) * f
            disp[si][0] += fx
            disp[si][1] += fy
            disp[si][2] += fz
            disp[oi][0] -= fx
            disp[oi][1] -= fy
            disp[oi][2] -= fz
        step = 0.22 * (1.0 - it / 55.0)
        for i in range(n_hubs):
            disp[i][0] -= pos[i][0] * 0.05
            disp[i][1] -= pos[i][1] * 0.05
            disp[i][2] -= pos[i][2] * 0.05
            mag = math.sqrt(disp[i][0] ** 2 + disp[i][1] ** 2 + disp[i][2] ** 2) + 1e-6
            s_len = min(mag, step)
            pos[i][0] += (disp[i][0] / mag) * s_len
            pos[i][1] += (disp[i][1] / mag) * s_len
            pos[i][2] += (disp[i][2] / mag) * s_len

    # Normalize hub positions into [-0.72, 0.72]
    max_hub_r = max((math.sqrt(p[0] ** 2 + p[1] ** 2 + p[2] ** 2) for p in pos[:n_hubs]), default=1.0) or 1.0
    for i in range(n_hubs):
        pos[i] = [c / max_hub_r * 0.72 for c in pos[i]]

    # 2. Place remaining peripheral entities on local 3D shells around their primary hub
    rng = random.Random(42)
    hub_child_counts: Counter[int] = Counter()
    for i in range(n_hubs, n_total):
        parent_info = strongest_neighbor.get(i)
        if parent_info is not None:
            p_idx = parent_info[0]
            k = hub_child_counts[p_idx]
            hub_child_counts[p_idx] += 1
            phi = math.acos(1.0 - 2.0 * ((k % 37) + 0.5) / 37.0)
            theta = golden * (k + 1)
            shell_r = 0.16 + 0.04 * (k // 37) + rng.uniform(0.0, 0.05)
            pos[i] = [
                pos[p_idx][0] + shell_r * math.sin(phi) * math.cos(theta),
                pos[p_idx][1] + shell_r * math.sin(phi) * math.sin(theta),
                pos[p_idx][2] + shell_r * math.cos(phi),
            ]
        else:
            k = i - n_hubs
            phi = math.acos(1.0 - 2.0 * ((k % 97) + 0.5) / 97.0)
            theta = golden * (k + 1)
            shell_r = 0.88 + rng.uniform(0.0, 0.12)
            pos[i] = [
                shell_r * math.sin(phi) * math.cos(theta),
                shell_r * math.sin(phi) * math.sin(theta),
                shell_r * math.cos(phi),
            ]

    max_all_r = max((math.sqrt(p[0] ** 2 + p[1] ** 2 + p[2] ** 2) for p in pos), default=1.0) or 1.0
    out_nodes = [
        {
            "id": cid,
            "l": names.get(cid, cid),
            "t": _infer_entity_type(cid, node_types.get(cid, "")),
            "d": node_deg[cid],
            "x": round(pos[i][0] / max_all_r, 3),
            "y": round(pos[i][1] / max_all_r, 3),
            "z": round(pos[i][2] / max_all_r, 3),
        }
        for i, cid in enumerate(nodes_list)
    ]
    out_edges = [
        {
            "s": si,
            "t": oi,
            "p": pred,
            "n": cnt,
            "id": top_c["id"],
            "pm": top_c["pm"],
            "st": top_c["st"],
            "tx": top_c["tx"],
            "q": top_c["q"],
        }
        for si, oi, pred, cnt, top_c in edges_raw
    ]

    return {
        "meta": {
            "total_nodes": len(out_nodes),
            "total_edges": len(out_edges),
            "total_triple_claims": total_triple_claims,
            "repo_url": repo_url,
        },
        "nodes": out_nodes,
        "edges": out_edges,
    }


def collect_assertion_board_data(
    source_root: Path,
    repo_url: str,
    *,
    max_questions: int = 40,
) -> dict[str, object]:
    """Collect curated Assertions, Knowledge Gaps (insufficient), and mined Open Questions."""
    verdict_order = ("established", "supported", "conflicting", "refuted", "insufficient")
    counts: dict[str, int] = {v: 0 for v in verdict_order}
    assertions: list[dict[str, object]] = []
    gaps: list[dict[str, object]] = []

    acc_root = source_root / "assertions" / "accepted"
    if acc_root.is_dir():
        for verdict in verdict_order:
            vdir = acc_root / verdict
            if not vdir.is_dir():
                continue
            for fpath in sorted(vdir.glob("A*.json")):
                try:
                    data = json.loads(fpath.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                counts[verdict] += 1
                aid = str(data.get("assertion_id") or fpath.stem)
                arg = data.get("argument") or []
                role_counts: dict[str, int] = {"supports": 0, "qualifies": 0, "contradicts": 0, "context": 0}
                first_support: dict[str, str] | None = None
                first_nuance: dict[str, str] | None = None
                for item in arg:
                    if not isinstance(item, dict):
                        continue
                    role = str(item.get("role") or "").lower()
                    if role in role_counts:
                        role_counts[role] += 1
                    cid = str(item.get("claim_id") or "")
                    contrib = str(item.get("contribution") or "").strip()
                    if len(contrib) > 220:
                        contrib = contrib[:217].rstrip() + "..."
                    if role == "supports" and first_support is None and cid:
                        first_support = {"id": cid, "role": role, "text": contrib, "url": f"{repo_url}/blob/main/claims/accepted/{cid}.json"}
                    elif role in ("qualifies", "contradicts") and first_nuance is None and cid:
                        first_nuance = {"id": cid, "role": role, "text": contrib, "url": f"{repo_url}/blob/main/claims/accepted/{cid}.json"}

                stmt = str(data.get("statement") or "").strip()
                scope = str(data.get("scope") or "").strip()
                if len(stmt) > 460:
                    stmt = stmt[:457].rstrip() + "..."
                if len(scope) > 320:
                    scope = scope[:317].rstrip() + "..."

                entry = {
                    "id": aid,
                    "verdict": verdict,
                    "question": str(data.get("question") or "").strip(),
                    "statement": stmt,
                    "scope": scope,
                    "studies": int(data.get("independent_study_count") or 0),
                    "claim_count": len(arg),
                    "roles": role_counts,
                    "sample_support": first_support,
                    "sample_nuance": first_nuance,
                    "url": f"{repo_url}/blob/main/assertions/accepted/{verdict}/{fpath.name}",
                }
                if verdict == "insufficient":
                    gaps.append(entry)
                else:
                    assertions.append(entry)

    # Collect open scientific questions from questions/backlog.jsonl
    open_questions: list[dict[str, object]] = []
    backlog_path = source_root / "questions" / "backlog.jsonl"
    if backlog_path.is_file():
        for line in backlog_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                q = json.loads(line)
            except Exception:
                continue
            if not isinstance(q, dict):
                continue
            status = str(q.get("status") or "").lower()
            if status in ("merged", "rejected", "duplicate", "done", "answered"):
                continue
            qtext = str(q.get("question") or "").strip()
            if not qtext:
                continue
            quote = str(q.get("discussion_quote") or "").strip()
            if len(quote) > 220:
                quote = quote[:217].rstrip() + "..."
            pmid = str(q.get("source_pmid") or "").replace("PMID:", "").strip()
            ents = [
                str(e.get("name") or "")
                for e in (q.get("target_entities") or [])
                if isinstance(e, dict) and e.get("name")
            ][:4]
            open_questions.append(
                {
                    "id": str(q.get("question_id") or ""),
                    "question": qtext,
                    "quote": quote,
                    "pmid": pmid,
                    "year": str(q.get("source_year") or ""),
                    "status": status or "ready",
                    "claims": int(q.get("corpus_claim_count") or 0),
                    "papers": int(q.get("corpus_pmid_count") or 0),
                    "entities": ents,
                    "url": f"{repo_url}/blob/main/questions/backlog.jsonl",
                }
            )
    open_questions = open_questions[:max_questions]

    counts["total"] = sum(counts[v] for v in verdict_order)
    counts["open_questions"] = len(open_questions)
    return {
        "counts": counts,
        "assertions": assertions,
        "gaps": gaps,
        "questions": open_questions,
    }


def _trim_text(text: str, limit: int) -> str:
    """Trim whitespace and truncate cleanly to at most limit characters."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def collect_assertions_data(
    source_root: Path,
    repo_url: str,
) -> dict[str, object]:
    """Export all curated Assertions from assertions/accepted/*/*.json for client search."""
    verdict_order = ("established", "supported", "conflicting", "refuted", "insufficient")
    role_priority = {"supports": 0, "contradicts": 1, "qualifies": 2, "context": 3}
    by_verdict: dict[str, int] = {v: 0 for v in verdict_order}
    items: list[dict[str, object]] = []
    accepted_claims_dir = source_root / "claims" / "accepted"
    claim_cache: dict[str, dict[str, object] | None] = {}

    def _load_claim(cid: str) -> dict[str, object] | None:
        if cid in claim_cache:
            return claim_cache[cid]
        cpath = accepted_claims_dir / f"{cid}.json"
        if not cpath.is_file():
            claim_cache[cid] = None
            return None
        try:
            raw = json.loads(cpath.read_text(encoding="utf-8"))
        except Exception:
            claim_cache[cid] = None
            return None
        claim_cache[cid] = raw if isinstance(raw, dict) else None
        return claim_cache[cid]

    acc_root = source_root / "assertions" / "accepted"
    if acc_root.is_dir():
        for verdict in verdict_order:
            vdir = acc_root / verdict
            if not vdir.is_dir():
                continue
            for fpath in sorted(vdir.glob("A*.json")):
                try:
                    data = json.loads(fpath.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                by_verdict[verdict] += 1
                aid = str(data.get("assertion_id") or fpath.stem)
                arg = data.get("argument") or []
                claim_ids: list[str] = []
                seen_cids: set[str] = set()
                ordered_entries: list[tuple[int, int, str, str]] = []
                for idx_e, entry in enumerate(arg):
                    if not isinstance(entry, dict):
                        continue
                    cid = str(entry.get("claim_id") or "").strip()
                    if cid and cid not in seen_cids:
                        seen_cids.add(cid)
                        claim_ids.append(cid)
                        role = str(entry.get("role") or "supports").strip().lower()
                        ordered_entries.append((role_priority.get(role, 4), idx_e, cid, role))

                ordered_entries.sort(key=lambda t: (t[0], t[1]))
                top_claims: list[dict[str, object]] = []
                for _, _, cid, role in ordered_entries:
                    if len(top_claims) >= 3:
                        break
                    cdata = _load_claim(cid)
                    if not cdata:
                        continue
                    pmid = str(cdata.get("source_pmid") or "").replace("PMID:", "").strip()
                    year = str(cdata.get("source_year") or "").strip()
                    strength = int(cdata.get("evidence_strength") or 2)
                    quote = _trim_text(str(cdata.get("source_quote") or ""), 240)
                    if not quote:
                        quote = _trim_text(str(cdata.get("claim_text") or ""), 240)
                    top_claims.append(
                        {
                            "id": cid,
                            "pmid": pmid,
                            "year": year,
                            "strength": strength,
                            "role": role,
                            "quote": quote,
                            "url": f"{repo_url}/blob/main/claims/accepted/{cid}.json",
                        }
                    )

                items.append(
                    {
                        "id": aid,
                        "question": str(data.get("question") or "").strip(),
                        "verdict": verdict,
                        "statement": str(data.get("statement") or "").strip(),
                        "scope": str(data.get("scope") or "").strip(),
                        "still_open": str(data.get("still_open") or "").strip(),
                        "independent_study_count": int(data.get("independent_study_count") or 0),
                        "claim_ids": claim_ids,
                        "top_claims": top_claims,
                        "url": f"{repo_url}/blob/main/assertions/accepted/{verdict}/{fpath.name}",
                    }
                )

    return {
        "meta": {
            "total": len(items),
            "by_verdict": by_verdict,
        },
        "assertions": items,
    }


def collect_claims_index(
    source_root: Path,
    repo_url: str,
    *,
    max_claims: int = 1500,
) -> dict[str, object]:
    """Export a compact, diverse, deterministic index of accepted claims for client BM25 fallback."""
    accepted_dir = source_root / "claims" / "accepted"
    if not accepted_dir.is_dir():
        return {"meta": {"indexed": 0, "total_accepted": 0}, "claims": []}

    total_accepted = 0
    best_by_pmid: dict[str, tuple[int, int, str, dict[str, object]]] = {}
    extras_high: list[tuple[int, str, dict[str, object]]] = []

    for fpath in sorted(accepted_dir.glob("C*.json")):
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        total_accepted += 1

        cid = str(data.get("claim_id") or fpath.stem).strip()
        text = _trim_text(str(data.get("claim_text") or ""), 230)
        if not text:
            continue
        quote = _trim_text(str(data.get("source_quote") or ""), 190)
        pmid = str(data.get("source_pmid") or "").replace("PMID:", "").strip()
        year = str(data.get("source_year") or "").strip()
        strength = int(data.get("evidence_strength") or 2)
        entry: dict[str, object] = {
            "id": cid,
            "text": text,
            "quote": quote,
            "pmid": pmid,
            "year": year,
            "strength": strength,
            "url": f"{repo_url}/blob/main/claims/accepted/{fpath.name}",
        }
        has_quote = 1 if quote else 0
        key = pmid or cid
        prev = best_by_pmid.get(key)
        if prev is None or (strength, has_quote) > (prev[0], prev[1]):
            if prev is not None and prev[0] >= 4:
                extras_high.append((prev[0], prev[2], prev[3]))
            best_by_pmid[key] = (strength, has_quote, cid, entry)
        elif strength >= 4:
            extras_high.append((strength, cid, entry))

    tier_high: list[tuple[int, str, dict[str, object]]] = []
    tier_three: list[tuple[int, str, dict[str, object]]] = []
    tier_low: list[tuple[int, str, dict[str, object]]] = []

    for strength, _has_q, cid, entry in best_by_pmid.values():
        if strength >= 4:
            tier_high.append((strength, cid, entry))
        elif strength == 3:
            tier_three.append((strength, cid, entry))
        else:
            tier_low.append((strength, cid, entry))

    tier_high.sort(key=lambda t: (-t[0], t[1]))
    tier_three.sort(key=lambda t: t[1])
    tier_low.sort(key=lambda t: (-t[0], t[1]))
    extras_high.sort(key=lambda t: (-t[0], t[1]))

    selected: list[dict[str, object]] = []
    selected_ids: set[str] = set()

    def _add_evenly(pool: list[tuple[int, str, dict[str, object]]], limit: int) -> None:
        if limit <= 0 or not pool:
            return
        if len(pool) <= limit:
            chosen = pool
        else:
            step = len(pool) / float(limit)
            chosen = [pool[int(i * step)] for i in range(limit)]
        for _st, cid, entry in chosen:
            if cid not in selected_ids and len(selected) < max_claims:
                selected_ids.add(cid)
                selected.append(entry)

    # 1. Prioritize unique-PMID claims with strength >= 4
    _add_evenly(tier_high, max_claims)
    # 2. Spread evenly across unique-PMID claims with strength == 3 for broad topic/era coverage
    _add_evenly(tier_three, max_claims - len(selected))
    # 3. Fill any remaining capacity with extra strength >= 4 claims, then strength <= 2
    _add_evenly(extras_high, max_claims - len(selected))
    _add_evenly(tier_low, max_claims - len(selected))

    return {
        "meta": {
            "indexed": len(selected),
            "total_accepted": total_accepted,
        },
        "claims": selected,
    }


# Ordered longest-first glossary for deterministic, zero-LLM lay-speech translation.
# Each tuple is (compiled_regex, plain_replacement, skip_if_present_substring_lower).
_LAY_SPEECH_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"\bplexiform neurofibromas\b", re.IGNORECASE),
        "benign nerve-sheath tumors (plexiform neurofibromas)",
        "benign nerve-sheath tumor",
    ),
    (
        re.compile(r"\bplexiform neurofibroma\b", re.IGNORECASE),
        "benign nerve-sheath tumor (plexiform neurofibroma)",
        "benign nerve-sheath tumor",
    ),
    (
        re.compile(r"\bcutaneous neurofibromas\b", re.IGNORECASE),
        "skin-level nerve tumors",
        "skin-level nerve tumor",
    ),
    (
        re.compile(r"\bcutaneous neurofibroma\b", re.IGNORECASE),
        "skin-level nerve tumor",
        "skin-level nerve tumor",
    ),
    (
        re.compile(r"\bmalignant peripheral nerve sheath tumors\b", re.IGNORECASE),
        "aggressive nerve-sheath cancers (MPNSTs)",
        "aggressive nerve-sheath cancer",
    ),
    (
        re.compile(r"\bmalignant peripheral nerve sheath tumor\b", re.IGNORECASE),
        "aggressive nerve-sheath cancer (MPNST)",
        "aggressive nerve-sheath cancer",
    ),
    (
        re.compile(r"\bMPNSTs\b"),
        "aggressive nerve-sheath cancers (MPNSTs)",
        "aggressive nerve-sheath cancer",
    ),
    (
        re.compile(r"\bMPNST\b"),
        "aggressive nerve-sheath cancer (MPNST)",
        "aggressive nerve-sheath cancer",
    ),
    (
        re.compile(r"\boptic pathway gliomas\b", re.IGNORECASE),
        "optic-nerve tumors",
        "optic-nerve tumor",
    ),
    (
        re.compile(r"\boptic pathway glioma\b", re.IGNORECASE),
        "optic-nerve tumor",
        "optic-nerve tumor",
    ),
    (
        re.compile(r"\bOPGs\b"),
        "optic-nerve tumors",
        "optic-nerve tumor",
    ),
    (
        re.compile(r"\bOPG\b"),
        "optic-nerve tumor",
        "optic-nerve tumor",
    ),
    (
        re.compile(r"\bneurofibromin\b", re.IGNORECASE),
        "the NF1 protein (neurofibromin)",
        "nf1 protein",
    ),
    (
        re.compile(r"\bcaf[eé]-au-lait macules\b", re.IGNORECASE),
        "light-brown birthmarks (café-au-lait spots)",
        "light-brown birthmark",
    ),
    (
        re.compile(r"\bcaf[eé]-au-lait macule\b", re.IGNORECASE),
        "light-brown birthmark (café-au-lait spot)",
        "light-brown birthmark",
    ),
    (
        re.compile(r"\bprogression-free survival\b", re.IGNORECASE),
        "time without tumor growth",
        "time without tumor growth",
    ),
    (
        re.compile(r"\boverall survival\b", re.IGNORECASE),
        "how long patients live",
        "how long patients live",
    ),
    (
        re.compile(r"\bautosomal dominant\b", re.IGNORECASE),
        "inherited from one parent",
        "inherited from one parent",
    ),
    (
        re.compile(r"\bhaploinsufficiency\b", re.IGNORECASE),
        "having only one working gene copy",
        "only one working gene copy",
    ),
    (
        re.compile(r"\bloss-of-function\b", re.IGNORECASE),
        "loss of normal gene function",
        "loss of normal gene function",
    ),
    (
        re.compile(r"\bhyperactivation\b", re.IGNORECASE),
        "over-activity",
        "over-activity",
    ),
    (
        re.compile(r"\btumorigenesis\b", re.IGNORECASE),
        "tumor development",
        "tumor development",
    ),
    (
        re.compile(r"\bproliferation\b", re.IGNORECASE),
        "rapid cell growth",
        "rapid cell growth",
    ),
    (
        re.compile(r"\bapoptosis\b", re.IGNORECASE),
        "programmed cell death",
        "programmed cell death",
    ),
    (
        re.compile(r"\bangiogenesis\b", re.IGNORECASE),
        "new blood-vessel growth",
        "new blood-vessel growth",
    ),
    (
        re.compile(r"\bSchwann cells\b", re.IGNORECASE),
        "nerve-insulating Schwann cells",
        "nerve-insulating schwann",
    ),
    (
        re.compile(r"\bSchwann cell\b", re.IGNORECASE),
        "nerve-insulating Schwann cell",
        "nerve-insulating schwann",
    ),
    (
        re.compile(r"\bRAS/MAPK\b", re.IGNORECASE),
        "the RAS cell-growth pathway",
        "ras cell-growth pathway",
    ),
    (
        re.compile(r"\bMEK1/2\b", re.IGNORECASE),
        "the MEK growth signal",
        "mek growth signal",
    ),
    (
        re.compile(r"\bupregulates\b", re.IGNORECASE),
        "boosts",
        "",
    ),
    (
        re.compile(r"\bupregulate\b", re.IGNORECASE),
        "boost",
        "",
    ),
    (
        re.compile(r"\bdownregulates\b", re.IGNORECASE),
        "reduces",
        "",
    ),
    (
        re.compile(r"\bdownregulate\b", re.IGNORECASE),
        "reduce",
        "",
    ),
    (
        re.compile(r"\binhibits\b", re.IGNORECASE),
        "blocks or slows",
        "",
    ),
    (
        re.compile(r"\binhibit\b", re.IGNORECASE),
        "block or slow",
        "",
    ),
    (
        re.compile(r"\bactivates\b", re.IGNORECASE),
        "switches on",
        "",
    ),
    (
        re.compile(r"\bactivate\b", re.IGNORECASE),
        "switch on",
        "",
    ),
]


def to_lay_speech(text: str) -> str:
    """Deterministically translate dense NF1 biomedical phrasing into everyday English.

    Uses token stashing so replacements from earlier rules are never double-translated,
    and avoids repeating parenthetical explanations when already present in the input.
    """
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return ""

    lower_orig = cleaned.lower()
    stashed: list[str] = []
    working = cleaned

    for pattern, replacement, skip_hint in _LAY_SPEECH_RULES:
        if skip_hint and skip_hint in lower_orig:
            continue

        def _sub(match: re.Match[str], repl: str = replacement) -> str:
            matched = match.group(0)
            start = match.start()
            at_sentence_start = start == 0 or (
                start >= 2 and working[start - 2 : start] in (". ", "! ", "? ")
            )
            out = repl
            if at_sentence_start and matched and matched[0].isupper() and out and out[0].islower():
                out = out[0].upper() + out[1:]
            idx = len(stashed)
            stashed.append(out)
            return f"\x00LAY{idx}\x00"

        working = pattern.sub(_sub, working)

    if stashed:
        tok_re = re.compile(r"\x00LAY(\d+)\x00")
        working = tok_re.sub(lambda m: stashed[int(m.group(1))], working)

    return re.sub(r"\s+", " ", working).strip()


def _clean_sentence(text: str, max_chars: int = 420) -> str:
    """Return clean, uncut text respecting sentence boundaries (never chopping mid-word)."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    min_boundary = int(max_chars * 0.45)
    best_end = -1
    for match in re.finditer(r"[.!?](?=\s|$)", cleaned[: max_chars + 1]):
        end_pos = match.end()
        if end_pos >= min_boundary:
            best_end = end_pos
    if best_end != -1:
        return cleaned[:best_end].strip()
    cutoff = max(1, max_chars - 3)
    chunk = cleaned[:cutoff]
    if " " in chunk:
        chunk = chunk.rsplit(" ", 1)[0]
    chunk = chunk.rstrip(" ,;:-")
    return f"{chunk}..."


_STRENGTH_LAY_DESCRIPTIONS: dict[int, str] = {
    5: "Strongest clinical/mechanistic consensus (S5/5)",
    4: "Strong multi-assay or clinical evidence (S4/5)",
    3: "Solid experimental or cohort evidence (S3/5)",
    2: "Preliminary or observational evidence (S2/5)",
    1: "Case report or early signal (S1/5)",
}


def to_lay_bullets(
    claim_text: str,
    subject: str,
    predicate: str,
    obj: str,
    strength: int,
    year: str,
) -> list[str]:
    """Return 3 deterministic, uncut plain-English bullets for a scientific claim."""
    finding = to_lay_speech(_clean_sentence(claim_text, 420))
    subj_clean = re.sub(r"\s+", " ", (subject or "")).strip()
    obj_clean = re.sub(r"\s+", " ", (obj or "")).strip()
    pred_lay = _predicate_to_lay(predicate)
    connection = f"{subj_clean} {pred_lay} {obj_clean}".strip()
    if connection and connection[-1] not in ".!?":
        connection = f"{connection}."
    strength_desc = _STRENGTH_LAY_DESCRIPTIONS.get(
        int(strength),
        f"Scientific evidence (S{strength}/5)",
    )
    year_clean = str(year or "").strip()
    evidence = f"{strength_desc} · {year_clean}" if year_clean else strength_desc
    return [finding, connection, evidence]


CITY_BOROUGHS: list[dict[str, object]] = [
    {
        "id": "clinical_outcome",
        "label": "Clinical Borough",
        "name": "Clinical Borough",
        "icon": "🏥",
        "color": "#38bdf8",
        "short": "Clinical",
    },
    {
        "id": "drug_response",
        "label": "Therapeutics Borough",
        "name": "Therapeutics Borough",
        "icon": "💊",
        "color": "#2ee57b",
        "short": "Therapeutics",
    },
    {
        "id": "molecular_function",
        "label": "Molecular Borough",
        "name": "Molecular Borough",
        "icon": "🧬",
        "color": "#a78bfa",
        "short": "Molecular",
    },
    {
        "id": "pathway_interaction",
        "label": "Pathways Borough",
        "name": "Pathways Borough",
        "icon": "⚡",
        "color": "#ffcf48",
        "short": "Pathways",
    },
    {
        "id": "genetic_association",
        "label": "Genetics Borough",
        "name": "Genetics Borough",
        "icon": "🧫",
        "color": "#fb7185",
        "short": "Genetics",
    },
    {
        "id": "phenotype_association",
        "label": "Phenotypes Borough",
        "name": "Phenotypes Borough",
        "icon": "🩺",
        "color": "#ff5252",
        "short": "Phenotypes",
    },
    {
        "id": "model_validation",
        "label": "Model Systems Borough",
        "name": "Model Systems Borough",
        "icon": "🧪",
        "color": "#5ce1e6",
        "short": "Models",
    },
]

# Backwards-compatible alias for the 7 canonical claim_type boroughs
CITY_DISTRICTS: list[dict[str, object]] = CITY_BOROUGHS

_CITY_BOROUGH_BY_ID: dict[str, dict[str, object]] = {
    str(b["id"]): b for b in CITY_BOROUGHS
}
_BOROUGH_ORDER_INDEX: dict[str, int] = {
    str(b["id"]): idx for idx, b in enumerate(CITY_BOROUGHS)
}

_PREDICATE_LAY_MAP: dict[str, str] = {
    "TREATS": "treats",
    "AFFECTS": "affects",
    "ASSOCIATED_WITH": "is linked with",
    "INHIBITS": "blocks or slows",
    "NEGATIVELY_REGULATES": "slows down",
    "ACTIVATES": "switches on",
    "POSITIVELY_REGULATES": "boosts",
    "CAUSES": "causes",
    "CONTRIBUTES_TO": "contributes to",
    "ENCODES": "encodes",
    "INTERACTS_WITH": "interacts with",
    "PART_OF": "is part of",
    "EXPRESSED_IN": "is active in",
    "LOCATED_IN": "is found in",
    "PREDICTS": "predicts",
    "PREDISPOSES": "increases risk of",
    "MEASURED_BY": "is measured by",
    "MODELS": "models",
}


def _predicate_to_lay(predicate: str) -> str:
    key = (predicate or "").strip().upper()
    if key in _PREDICATE_LAY_MAP:
        return _PREDICATE_LAY_MAP[key]
    return key.lower().replace("_", " ") or "connects to"


def _dominant_borough(counts: Counter[str], fallback: str = "molecular_function") -> str:
    valid = [(ct, cnt) for ct, cnt in counts.items() if ct in _CITY_BOROUGH_BY_ID and cnt > 0]
    if not valid:
        return fallback
    valid.sort(key=lambda kv: (-kv[1], _BOROUGH_ORDER_INDEX.get(kv[0], 99)))
    return valid[0][0]


def _enriched_borough(
    counts: Counter[str],
    global_type_counts: Counter[str],
    global_total: int,
    *,
    shrinkage: float = 1.5,
    fallback: str = "molecular_function",
) -> str:
    """Assign an entity to its most enriched canonical claim_type borough.

    Uses smoothed lift (entity share / corpus share, damped by c / (c + shrinkage))
    so rarer boroughs (clinical_outcome, molecular_function, model_validation) are not
    drowned out by corpus-dominant types while single-claim noise is gently damped.
    """
    valid = [(ct, cnt) for ct, cnt in counts.items() if ct in _CITY_BOROUGH_BY_ID and cnt > 0]
    if not valid:
        return fallback
    n_e = sum(cnt for _, cnt in valid)
    denom_global = max(global_total, 1)

    def _sort_key(item: tuple[str, int]) -> tuple[float, int, int]:
        ct, cnt = item
        entity_share = cnt / n_e
        corpus_share = max(global_type_counts.get(ct, 0) / denom_global, 1e-4)
        enrichment = (cnt / (cnt + shrinkage)) * (entity_share / corpus_share)
        return (-enrichment, -cnt, _BOROUGH_ORDER_INDEX.get(ct, 99))

    valid.sort(key=_sort_key)
    return valid[0][0]


def _classify_assertion_borough_fallback(text: str) -> str:
    low = (text or "").lower()
    if any(tok in low for tok in ("selumetinib", "mirdametinib", "cabozantinib", "inhibitor", "drug", "therapy", "treatment", "trial", "chemotherapy", "response", "dosage", "tinib")):
        return "drug_response"
    if any(tok in low for tok in ("mouse", "mice", "murine", "zebrafish", "xenograft", "organoid", "model", "cell line", "pig", "swine")):
        return "model_validation"
    if any(tok in low for tok in ("pathway", "signaling", "cascade", "ras/mapk", "mapk", "mek", "erk", "mtor", "pi3k", "akt")):
        return "pathway_interaction"
    if any(tok in low for tok in ("mutation", "variant", "allele", "genotype", "microdeletion", "germline", "somatic", "loh", "exon", "codon")):
        return "genetic_association"
    if any(tok in low for tok in ("cafe-au-lait", "café-au-lait", "freckling", "lisch", "neurofibroma", "phenotype", "symptom", "scoliosis", "macrocephaly", "cognitive")):
        return "phenotype_association"
    if any(tok in low for tok in ("catalytic", "gap-related", "binding", "domain", "protein", "neurofibromin", "enzymatic", "ubiquitin")):
        return "molecular_function"
    return "clinical_outcome"


def _load_literature_authors(
    source_root: Path,
) -> tuple[dict[str, dict[str, str]], dict[str, list[str]]]:
    """Load author directory and paper-to-author mappings if present (gracefully empty otherwise)."""
    authors_path = source_root / "literature" / "authors.jsonl"
    paper_authors_path = source_root / "literature" / "paper_authors.jsonl"
    if not (authors_path.is_file() and paper_authors_path.is_file()):
        return {}, {}

    authors_by_id: dict[str, dict[str, str]] = {}
    try:
        with authors_path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if not isinstance(rec, dict) or rec.get("opt_out"):
                    continue
                aid = str(rec.get("author_id") or "").strip()
                name = str(rec.get("display_name") or "").strip()
                if not (aid and name):
                    continue
                orcid = str(rec.get("orcid") or "").strip()
                if not orcid and aid.startswith("ORCID:"):
                    orcid = aid[6:].strip()
                orcid_url = f"https://orcid.org/{orcid}" if orcid else ""
                authors_by_id[aid] = {
                    "name": name,
                    "author_id": aid,
                    "orcid_url": orcid_url,
                }
    except Exception:
        return {}, {}

    pmid_to_authors: dict[str, list[str]] = {}
    try:
        with paper_authors_path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if not isinstance(rec, dict):
                    continue
                pmid = str(rec.get("pmid") or "").replace("PMID:", "").strip()
                if not pmid:
                    continue
                raw_authors = rec.get("authors")
                if not isinstance(raw_authors, list):
                    continue
                seen_aids: set[str] = set()
                aids: list[str] = []
                for entry in raw_authors:
                    if not isinstance(entry, dict):
                        continue
                    aid = str(entry.get("author_id") or "").strip()
                    if aid and aid in authors_by_id and aid not in seen_aids:
                        seen_aids.add(aid)
                        aids.append(aid)
                if aids:
                    pmid_to_authors[pmid] = aids
    except Exception:
        return authors_by_id, {}

    return authors_by_id, pmid_to_authors


def _sprawl_offset(k: int, lot_step: float = 19.0, park_gap: float = 8.0) -> float:
    """Grid coordinate offset with wider avenue/park gaps every 3 blocks."""
    if k >= 0:
        return k * lot_step + (k // 3) * park_gap
    return k * lot_step - ((-k) // 3) * park_gap


def write_city_building_shards(
    output_dir: Path,
    shards: dict[str, dict[str, object]],
) -> Path:
    """Write per-building lazy-loaded JSON shards into output_dir/city_buildings/<slug>.json."""
    shards_dir = output_dir / "city_buildings"
    shards_dir.mkdir(parents=True, exist_ok=True)
    for slug in sorted(shards.keys()):
        (shards_dir / f"{slug}.json").write_text(
            json.dumps(shards[slug], ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
    return shards_dir


def collect_city_graph_and_shards(
    source_root: Path,
    repo_url: str,
    *,
    max_nodes: int = 240,
    max_edges: int = 900,
) -> tuple[dict[str, object], dict[str, dict[str, object]]]:
    """Build deterministic 3D NF1 Block City data + per-building claim shards across 7 boroughs."""
    names: dict[str, str] = {}
    names_csv = source_root / "knowledge-graph" / "seeds" / "entity_names.csv"
    if names_csv.is_file():
        try:
            with names_csv.open(newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    cid = (row.get("id") or row.get("curie") or row.get("entity_id") or "").strip()
                    nm = (row.get("name") or row.get("label") or "").strip()
                    if cid and nm:
                        names[cid] = nm
        except Exception:
            pass
    names.update(CORE_ENTITY_LABELS)

    accepted_dir = source_root / "claims" / "accepted"
    node_deg: Counter[str] = Counter()
    node_pmids: dict[str, set[str]] = defaultdict(set)
    node_pmid_counts: dict[str, Counter[str]] = defaultdict(Counter)
    node_types: dict[str, str] = {}
    claim_type_counts: dict[str, Counter[str]] = defaultdict(Counter)
    global_type_counts: Counter[str] = Counter()
    claim_to_type: dict[str, str] = {}
    raw_claims_store: list[dict[str, object]] = []
    entity_claim_indices: dict[str, list[int]] = defaultdict(list)
    pair_preds: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    claim_to_nodes: dict[str, tuple[str, str]] = {}
    all_pmids: set[str] = set()
    total_claims = 0

    if accepted_dir.is_dir():
        for fpath in sorted(accepted_dir.glob("C*.json")):
            try:
                data = json.loads(fpath.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            cid = str(data.get("claim_id") or data.get("id") or fpath.stem).strip()
            claim_type = str(data.get("claim_type") or "").strip()
            if claim_type in _CITY_BOROUGH_BY_ID:
                claim_to_type[cid] = claim_type

            st = data.get("semantic_triple")
            if not isinstance(st, dict):
                continue
            s = str(st.get("subject_id") or st.get("subject") or "").strip()
            p = str(st.get("predicate") or "").strip()
            o = str(st.get("object_id") or st.get("object") or "").strip()
            if not (s and p and o) or s == o:
                continue

            total_claims += 1
            if st.get("subject_type"):
                node_types[s] = str(st["subject_type"])
            if st.get("object_type"):
                node_types[o] = str(st["object_type"])
            if st.get("subject") and s not in names:
                names[s] = str(st["subject"]).strip()
            if st.get("object") and o not in names:
                names[o] = str(st["object"]).strip()

            if claim_type in _CITY_BOROUGH_BY_ID:
                global_type_counts[claim_type] += 1
                claim_type_counts[s][claim_type] += 1
                claim_type_counts[o][claim_type] += 1

            pmid = str(data.get("source_pmid") or "").replace("PMID:", "").strip()
            year = str(data.get("source_year") or "").strip()
            year_int = int(year) if year.isdigit() else 0
            strength = int(data.get("evidence_strength") or 2)
            raw_text = _clean_sentence(str(data.get("claim_text") or ""), 420)
            quote = _clean_sentence(str(data.get("source_quote") or ""), 360)

            node_deg[s] += 1
            node_deg[o] += 1
            if pmid:
                node_pmids[s].add(pmid)
                node_pmids[o].add(pmid)
                node_pmid_counts[s][pmid] += 1
                node_pmid_counts[o][pmid] += 1
                all_pmids.add(pmid)

            u, v = (s, o) if s < o else (o, s)
            pair_preds[(u, v)][p] += 1
            claim_to_nodes[cid] = (s, o)

            if raw_text:
                c_idx = len(raw_claims_store)
                raw_claims_store.append(
                    {
                        "id": cid,
                        "s": s,
                        "p": p,
                        "o": o,
                        "scientific": raw_text,
                        "quote": quote,
                        "pmid": pmid,
                        "year": year,
                        "year_int": year_int,
                        "strength": strength,
                        "url": f"{repo_url}/blob/main/claims/accepted/{fpath.name}",
                    }
                )
                entity_claim_indices[s].append(c_idx)
                entity_claim_indices[o].append(c_idx)

    # Select top max_nodes entities deterministically
    selected_ids = [
        cid for cid, _ in sorted(node_deg.items(), key=lambda kv: (-kv[1], kv[0]))[:max_nodes]
    ]
    selected_set = set(selected_ids)

    # Deterministic URL-safe slug for every selected building shard
    used_slugs: set[str] = set()
    node_slug: dict[str, str] = {}
    for cid in selected_ids:
        base = re.sub(r"[^a-z0-9]+", "-", cid.lower()).strip("-") or "node"
        slug = base
        dup_n = 2
        while slug in used_slugs:
            slug = f"{base}-{dup_n}"
            dup_n += 1
        used_slugs.add(slug)
        node_slug[cid] = slug

    # Lazily format claims touching selected_set once (cached by raw_claims_store index)
    formatted_claim_cache: dict[int, dict[str, object]] = {}

    def _get_formatted_claim(c_idx: int) -> dict[str, object]:
        cached = formatted_claim_cache.get(c_idx)
        if cached is not None:
            return cached
        rec = raw_claims_store[c_idx]
        sci = str(rec["scientific"])
        subj_lbl = names.get(str(rec["s"]), str(rec["s"]))
        obj_lbl = names.get(str(rec["o"]), str(rec["o"]))
        bullets = to_lay_bullets(
            sci,
            subj_lbl,
            str(rec["p"]),
            obj_lbl,
            int(rec["strength"]),
            str(rec["year"]),
        )
        out_c: dict[str, object] = {
            "id": rec["id"],
            "lay": bullets[0],
            "bullets": bullets,
            "scientific": sci,
            "quote": rec["quote"],
            "pmid": rec["pmid"],
            "year": rec["year"],
            "strength": rec["strength"],
            "url": rec["url"],
        }
        formatted_claim_cache[c_idx] = out_c
        return out_c

    # Load OpenAlex / ORCID author directory for the Top-Floor Founders' Suite
    authors_by_id, pmid_to_authors = _load_literature_authors(source_root)

    # Precompute 7-borough spacious radial centers (ring radius = 148)
    ring_radius = 148.0
    borough_geom: dict[str, dict[str, float]] = {}
    for idx_b, b in enumerate(CITY_BOROUGHS):
        bid = str(b["id"])
        angle = idx_b * (2.0 * math.pi / len(CITY_BOROUGHS))
        ux = math.cos(angle)
        uz = math.sin(angle)
        tx = -uz
        tz = ux
        cx = round(ring_radius * ux, 2)
        cz = round(ring_radius * uz, 2)
        park_x = round(cx - 30.0 * ux, 2)
        park_z = round(cz - 30.0 * uz, 2)
        borough_geom[bid] = {
            "angle": round(angle, 5),
            "ux": ux,
            "uz": uz,
            "tx": tx,
            "tz": tz,
            "cx": cx,
            "cz": cz,
            "park_x": park_x,
            "park_z": park_z,
        }

    # Build top edges between selected nodes
    edge_records: list[dict[str, object]] = []
    neighbor_weights: dict[str, Counter[str]] = defaultdict(Counter)
    for (u, v), pcounts in pair_preds.items():
        if u not in selected_set or v not in selected_set:
            continue
        weight = sum(pcounts.values())
        top_pred = sorted(pcounts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        edge_records.append(
            {
                "source": u,
                "target": v,
                "weight": weight,
                "top_predicate": top_pred,
                "lay_relation": _predicate_to_lay(top_pred),
            }
        )
        neighbor_weights[u][v] += weight
        neighbor_weights[v][u] += weight

    edge_records.sort(key=lambda e: (-int(e["weight"]), str(e["source"]), str(e["target"])))
    edge_records = edge_records[:max_edges]

    # Bucket selected nodes by normalized-enrichment claim_type borough
    global_type_total = max(sum(global_type_counts.values()), 1)
    borough_buckets: dict[str, list[str]] = defaultdict(list)
    node_borough: dict[str, str] = {}
    for cid in selected_ids:
        bid = _enriched_borough(
            claim_type_counts.get(cid, Counter()),
            global_type_counts,
            global_type_total,
            fallback="molecular_function",
        )
        node_borough[cid] = bid
        borough_buckets[bid].append(cid)

    # Precompute spacious candidate skyscraper lots per borough radiating outward from (cx, cz)
    borough_lots: dict[str, list[tuple[float, float]]] = {}
    for b in CITY_BOROUGHS:
        bid = str(b["id"])
        g = borough_geom[bid]
        cx, cz = g["cx"], g["cz"]
        ux, uz, tx, tz = g["ux"], g["uz"], g["tx"], g["tz"]
        candidates: list[tuple[float, float, float, float]] = []
        for kr in range(-5, 11):
            off_r = _sprawl_offset(kr, lot_step=19.0, park_gap=8.0)
            for kt in range(-8, 9):
                off_t = _sprawl_offset(kt, lot_step=19.0, park_gap=8.0)
                # Reserve local Assertion Park on plaza-facing side of borough downtown
                if -54.0 <= off_r <= -10.0 and abs(off_t) <= 28.0:
                    continue
                wx = round(cx + off_r * ux + off_t * tx, 2)
                wz = round(cz + off_r * uz + off_t * tz, 2)
                # Keep outside central City Plaza [-28..28] and within world bounds [-340..340]
                if abs(wx) <= 28.0 and abs(wz) <= 28.0:
                    continue
                if abs(wx) > 340.0 or abs(wz) > 340.0:
                    continue
                # Voronoi sector check: stay cleanly inside this borough's territory
                own_d2 = (wx - cx) ** 2 + (wz - cz) ** 2
                in_sector = True
                for obid, og in borough_geom.items():
                    if obid == bid:
                        continue
                    other_d2 = (wx - og["cx"]) ** 2 + (wz - og["cz"]) ** 2
                    if other_d2 + 420.0 < own_d2:
                        in_sector = False
                        break
                if not in_sector:
                    continue
                candidates.append((off_r * off_r + off_t * off_t, abs(off_r) + abs(off_t), wx, wz))
        candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
        borough_lots[bid] = [(item[2], item[3]) for item in candidates]

    occupied_points: list[tuple[float, float]] = []

    def _is_clear(x: float, z: float, min_dist: float) -> bool:
        md2 = min_dist * min_dist
        for ox, oz in occupied_points:
            if (x - ox) ** 2 + (z - oz) ** 2 < md2:
                return False
        return True

    node_by_id: dict[str, dict[str, object]] = {}
    nodes_out: list[dict[str, object]] = []
    building_shards: dict[str, dict[str, object]] = {}
    borough_max_h: dict[str, float] = {str(b["id"]): 0.0 for b in CITY_BOROUGHS}

    for b in CITY_BOROUGHS:
        bid = str(b["id"])
        b_label = str(b["label"])
        lots = borough_lots[bid]
        members = borough_buckets.get(bid, [])
        lot_cursor = 0
        g = borough_geom[bid]
        for cid in members:
            wx, wz = 0.0, 0.0
            placed = False
            while lot_cursor < len(lots):
                cand_x, cand_z = lots[lot_cursor]
                lot_cursor += 1
                if _is_clear(cand_x, cand_z, 12.5):
                    wx, wz = cand_x, cand_z
                    placed = True
                    break
            if not placed:
                # Deterministic outer suburb ring fallback, guaranteed collision-free
                step_i = 0
                while True:
                    r_fb = 248.0 + (step_i // 5) * 19.0
                    t_fb = ((step_i % 5) - 2) * 19.0
                    cand_x = round(r_fb * g["ux"] + t_fb * g["tx"], 2)
                    cand_z = round(r_fb * g["uz"] + t_fb * g["tz"], 2)
                    step_i += 1
                    if _is_clear(cand_x, cand_z, 12.5):
                        wx, wz = cand_x, cand_z
                        break
            occupied_points.append((wx, wz))

            deg = node_deg[cid]
            label = names.get(cid, cid)
            height = round(min(84.0, 4.0 + (deg ** 0.48) * 2.15), 2)
            width = round(min(8.6, 3.0 + math.log2(deg + 1) * 0.48), 2)
            if height > borough_max_h[bid]:
                borough_max_h[bid] = height

            top_neighbors = [
                {
                    "id": nid,
                    "label": names.get(nid, nid),
                    "weight": w,
                }
                for nid, w in sorted(neighbor_weights[cid].items(), key=lambda kv: (-kv[1], kv[0]))[:6]
            ]
            top_n_names = [str(n["label"]) for n in top_neighbors[:3]]
            if deg >= 50:
                role_phrase = "A major hub"
            elif deg >= 15:
                role_phrase = "An active building"
            else:
                role_phrase = "A neighborhood block"
            papers_n = len(node_pmids.get(cid, set()))
            conn_tail = (
                f", most often connected to {', '.join(top_n_names)}."
                if top_n_names
                else "."
            )
            lay_summary = (
                f"{role_phrase} in the {b_label} with {deg:,} scientific "
                f"link{'s' if deg != 1 else ''} across {papers_n:,} "
                f"paper{'s' if papers_n != 1 else ''}{conn_tail}"
            )

            # ALL claims for this building, sorted deterministically by (-strength, -year_int, id)
            c_indices = entity_claim_indices.get(cid, [])
            c_indices_sorted = sorted(
                c_indices,
                key=lambda i: (
                    -int(raw_claims_store[i]["strength"]),
                    -int(raw_claims_store[i]["year_int"]),
                    str(raw_claims_store[i]["id"]),
                ),
            )
            all_claims_out = [_get_formatted_claim(i) for i in c_indices_sorted]
            top_claims_out = all_claims_out[:4]
            slug = node_slug[cid]
            claim_floors = math.ceil(len(all_claims_out) / 6) if all_claims_out else 0

            building_shards[slug] = {
                "id": cid,
                "name": label,
                "slug": slug,
                "borough": bid,
                "total_claims": len(all_claims_out),
                "claims": all_claims_out,
            }

            # Top 6 contributing NF1 scientists for the Top-Floor Founders' Suite
            top_authors_out: list[dict[str, object]] = []
            if pmid_to_authors:
                auth_papers: dict[str, set[str]] = defaultdict(set)
                auth_claims: Counter[str] = Counter()
                for pmid_k, c_cnt in node_pmid_counts.get(cid, Counter()).items():
                    for aid in pmid_to_authors.get(pmid_k, ()):
                        auth_papers[aid].add(pmid_k)
                        auth_claims[aid] += c_cnt
                ranked_authors = sorted(
                    auth_claims.keys(),
                    key=lambda aid: (
                        -len(auth_papers[aid]),
                        -auth_claims[aid],
                        authors_by_id[aid]["name"],
                        aid,
                    ),
                )[:6]
                for aid in ranked_authors:
                    info = authors_by_id[aid]
                    top_authors_out.append(
                        {
                            "name": info["name"],
                            "author_id": aid,
                            "orcid_url": info["orcid_url"],
                            "papers": len(auth_papers[aid]),
                            "claims": int(auth_claims[aid]),
                        }
                    )

            node_obj: dict[str, object] = {
                "id": cid,
                "label": label,
                "slug": slug,
                "shard": f"city_buildings/{slug}.json",
                "total_claims": len(all_claims_out),
                "claim_floors": claim_floors,
                "district": bid,
                "borough": bid,
                "degree": deg,
                "papers": papers_n,
                "x": wx,
                "z": wz,
                "w": width,
                "h": height,
                "lay_summary": lay_summary,
                "neighbors": top_neighbors,
                "claims": top_claims_out,
                "top_authors": top_authors_out,
                "assertions": [],
                "under_construction": False,
            }
            node_by_id[cid] = node_obj
            nodes_out.append(node_obj)

    # Keep nodes_out sorted by degree desc for predictable indexing/search
    nodes_out.sort(key=lambda n: (-int(n["degree"]), str(n["id"])))

    # Collect Assertions and assign each to its matching claim_type borough
    verdict_order = ("established", "supported", "conflicting", "refuted", "insufficient")
    built_verdicts = {"established", "supported"}
    built_assertions: list[dict[str, object]] = []
    wip_assertions: list[dict[str, object]] = []
    borough_built_totals: Counter[str] = Counter()
    borough_wip_totals: Counter[str] = Counter()

    # Precompile word-boundary regexes for top 100 hub labels for fallback text matching
    hub_matchers: list[tuple[str, re.Pattern[str]]] = []
    for n in nodes_out[:100]:
        lbl = str(n["label"])
        base_lbl = re.sub(r"\s*\([^)]*\)\s*", "", lbl).strip()
        if len(base_lbl) >= 3:
            hub_matchers.append((str(n["id"]), re.compile(rf"\b{re.escape(base_lbl)}\b", re.IGNORECASE)))

    acc_root = source_root / "assertions" / "accepted"
    if acc_root.is_dir():
        for verdict in verdict_order:
            vdir = acc_root / verdict
            if not vdir.is_dir():
                continue
            for fpath in sorted(vdir.glob("A*.json")):
                try:
                    data = json.loads(fpath.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                aid = str(data.get("assertion_id") or fpath.stem).strip()
                question = _clean_sentence(str(data.get("question") or ""), 240)
                statement = _clean_sentence(str(data.get("statement") or ""), 420)
                lay_stmt = _clean_sentence(to_lay_speech(statement), 420)
                studies = int(data.get("independent_study_count") or 0)
                arg = data.get("argument") or []
                status = "built" if verdict in built_verdicts else "under_construction"
                url = f"{repo_url}/blob/main/assertions/accepted/{verdict}/{fpath.name}"

                # Match linked hub nodes & determine dominant claim_type borough
                linked_counts: Counter[str] = Counter()
                assertion_ct_counts: Counter[str] = Counter()
                for item in arg:
                    if not isinstance(item, dict):
                        continue
                    c_id = str(item.get("claim_id") or "").strip()
                    ct = claim_to_type.get(c_id)
                    if ct:
                        assertion_ct_counts[ct] += 1
                    pair = claim_to_nodes.get(c_id)
                    if pair:
                        if pair[0] in selected_set:
                            linked_counts[pair[0]] += 1
                        if pair[1] in selected_set:
                            linked_counts[pair[1]] += 1

                if len(linked_counts) < 4:
                    haystack = f"{question} {statement}"
                    for nid, pat in hub_matchers:
                        if nid not in linked_counts and pat.search(haystack):
                            linked_counts[nid] += 1
                            if len(linked_counts) >= 8:
                                break

                linked_node_ids = [
                    nid for nid, _ in sorted(linked_counts.items(), key=lambda kv: (-kv[1], -node_deg[kv[0]], kv[0]))[:8]
                ]

                if assertion_ct_counts:
                    a_borough = _dominant_borough(assertion_ct_counts, fallback="clinical_outcome")
                elif linked_node_ids:
                    nb_counts = Counter(node_borough[nid] for nid in linked_node_ids if nid in node_borough)
                    a_borough = _dominant_borough(nb_counts, fallback=_classify_assertion_borough_fallback(f"{question} {statement}"))
                else:
                    a_borough = _classify_assertion_borough_fallback(f"{question} {statement}")

                a_entry: dict[str, object] = {
                    "id": aid,
                    "borough": a_borough,
                    "verdict": verdict,
                    "status": status,
                    "question": question,
                    "lay_statement": lay_stmt,
                    "statement": statement,
                    "studies": studies,
                    "claim_count": len(arg),
                    "url": url,
                    "linked_node_ids": linked_node_ids,
                }
                if status == "built":
                    built_assertions.append(a_entry)
                    borough_built_totals[a_borough] += 1
                else:
                    wip_assertions.append(a_entry)
                    borough_wip_totals[a_borough] += 1

                # Attach summary to matched skyscrapers (up to 4 per building)
                a_summary = {
                    "id": aid,
                    "borough": a_borough,
                    "verdict": verdict,
                    "status": status,
                    "question": _clean_sentence(question, 220),
                    "lay_statement": _clean_sentence(lay_stmt, 320),
                    "url": url,
                }
                for nid in linked_node_ids[:4]:
                    n_obj = node_by_id.get(nid)
                    if n_obj is None:
                        continue
                    if status == "under_construction":
                        n_obj["under_construction"] = True
                    alist = n_obj["assertions"]
                    assert isinstance(alist, list)
                    if len(alist) < 4:
                        alist.append(a_summary)

    # Count active open questions in questions/backlog.jsonl
    open_questions_count = 0
    backlog_path = source_root / "questions" / "backlog.jsonl"
    if backlog_path.is_file():
        for line in backlog_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                q = json.loads(line)
            except Exception:
                continue
            if not isinstance(q, dict):
                continue
            qstat = str(q.get("status") or "").lower()
            if qstat not in ("merged", "rejected", "duplicate", "done", "answered") and str(q.get("question") or "").strip():
                open_questions_count += 1

    # Select up to 84 monuments: prioritize all built + balanced under_construction across all 7 boroughs
    verdict_rank = {"established": 0, "supported": 1, "conflicting": 0, "refuted": 1, "insufficient": 2}
    built_assertions.sort(key=lambda a: (verdict_rank.get(str(a["verdict"]), 9), -int(a["studies"]), str(a["id"])))
    wip_assertions.sort(key=lambda a: (verdict_rank.get(str(a["verdict"]), 9), -int(a["studies"]), -int(a["claim_count"]), str(a["id"])))

    max_monuments = 84
    if wip_assertions:
        built_cap = min(len(built_assertions), 56)
    else:
        built_cap = min(len(built_assertions), max_monuments)
    chosen_built = built_assertions[:built_cap]

    # Round-robin WIP assertions across the 7 boroughs for balanced construction sites everywhere
    wip_by_borough: dict[str, list[dict[str, object]]] = defaultdict(list)
    for w in wip_assertions:
        wip_by_borough[str(w["borough"])].append(w)

    chosen_wip: list[dict[str, object]] = []
    wip_need = max_monuments - len(chosen_built)
    borough_ids_order = [str(b["id"]) for b in CITY_BOROUGHS]
    rr_idx = {bid: 0 for bid in borough_ids_order}
    while len(chosen_wip) < wip_need:
        progressed = False
        for bid in borough_ids_order:
            if len(chosen_wip) >= wip_need:
                break
            blist = wip_by_borough.get(bid, [])
            if rr_idx[bid] < len(blist):
                chosen_wip.append(blist[rr_idx[bid]])
                rr_idx[bid] += 1
                progressed = True
        if not progressed:
            break

    chosen_monuments = chosen_built + chosen_wip

    # Place each Assertion monument inside its matching borough's spacious Assertion Park / Construction Yard
    park_slots_by_borough: dict[str, list[tuple[float, float]]] = {}
    for b in CITY_BOROUGHS:
        bid = str(b["id"])
        g = borough_geom[bid]
        cx, cz = g["cx"], g["cz"]
        ux, uz, tx, tz = g["ux"], g["uz"], g["tx"], g["tz"]
        slots: list[tuple[float, float, float]] = []
        for r_off in (-52.0, -44.5, -37.0, -29.5, -22.0, -14.5):
            for t_off in (-24.0, -17.2, -10.4, -3.6, 3.6, 10.4, 17.2, 24.0):
                mx = round(cx + r_off * ux + t_off * tx, 2)
                mz = round(cz + r_off * uz + t_off * tz, 2)
                if abs(mx) <= 28.0 and abs(mz) <= 28.0:
                    continue
                dist_park = (r_off + 30.0) ** 2 + t_off ** 2
                slots.append((dist_park, mx, mz))
        slots.sort(key=lambda item: (item[0], item[1], item[2]))
        park_slots_by_borough[bid] = [(item[1], item[2]) for item in slots]

    park_cursor = {bid: 0 for bid in borough_ids_order}
    assertion_monuments: list[dict[str, object]] = []
    for mon in chosen_monuments:
        bid = str(mon["borough"])
        slots = park_slots_by_borough[bid]
        mx, mz = 0.0, 0.0
        placed = False
        while park_cursor[bid] < len(slots):
            cand_x, cand_z = slots[park_cursor[bid]]
            park_cursor[bid] += 1
            if _is_clear(cand_x, cand_z, 5.8):
                mx, mz = cand_x, cand_z
                placed = True
                break
        if not placed:
            # Overflow spiral around borough Assertion Park, guaranteed collision-free
            g = borough_geom[bid]
            step_i = 0
            while True:
                r_fb = -58.0 - (step_i // 7) * 6.5
                t_fb = ((step_i % 7) - 3) * 6.5
                cand_x = round(g["cx"] + r_fb * g["ux"] + t_fb * g["tx"], 2)
                cand_z = round(g["cz"] + r_fb * g["uz"] + t_fb * g["tz"], 2)
                step_i += 1
                if not (abs(cand_x) <= 28.0 and abs(cand_z) <= 28.0) and _is_clear(cand_x, cand_z, 5.8):
                    mx, mz = cand_x, cand_z
                    break
        occupied_points.append((mx, mz))
        assertion_monuments.append({**mon, "x": mx, "z": mz})

    # Build enriched borough descriptors with live counts, center coordinates & max_tower_h
    boroughs_out: list[dict[str, object]] = []
    for b in CITY_BOROUGHS:
        bid = str(b["id"])
        g = borough_geom[bid]
        boroughs_out.append(
            {
                "id": bid,
                "label": str(b["label"]),
                "name": str(b["label"]),
                "icon": str(b["icon"]),
                "color": str(b["color"]),
                "short": str(b["short"]),
                "center_x": g["cx"],
                "center_z": g["cz"],
                "park_x": g["park_x"],
                "park_z": g["park_z"],
                "angle": g["angle"],
                "max_tower_h": round(borough_max_h.get(bid, 0.0), 2),
                "node_count": len(borough_buckets.get(bid, [])),
                "assertion_built": int(borough_built_totals.get(bid, 0)),
                "assertion_under_construction": int(borough_wip_totals.get(bid, 0)),
            }
        )

    total_assertions = len(built_assertions) + len(wip_assertions)
    city_graph = {
        "meta": {
            "total_nodes": len(nodes_out),
            "total_edges": len(edge_records),
            "total_claims": total_claims,
            "total_papers": len(all_pmids),
            "repo_url": repo_url,
        },
        "districts": boroughs_out,
        "boroughs": boroughs_out,
        "plaza": {
            "total_assertions": total_assertions,
            "built_count": len(built_assertions),
            "under_construction_count": len(wip_assertions),
            "open_questions_count": open_questions_count,
        },
        "nodes": nodes_out,
        "edges": edge_records,
        "assertion_monuments": assertion_monuments,
    }
    return city_graph, building_shards


def collect_city_graph_data(
    source_root: Path,
    repo_url: str,
    *,
    max_nodes: int = 240,
    max_edges: int = 900,
) -> dict[str, object]:
    """Build deterministic 3D NF1 Block City data across 7 claim_type boroughs & embedded Assertions."""
    city_graph, _ = collect_city_graph_and_shards(
        source_root,
        repo_url,
        max_nodes=max_nodes,
        max_edges=max_edges,
    )
    return city_graph


def collect_authors_explorer_data(
    source_root: Path,
    repo_url: str,
    *,
    max_authors: int = 240,
    max_edges: int = 1200,
) -> dict[str, object]:
    """Build deterministic NF1 Authorship Observatory payload from OpenAlex/ORCID + claims + assertions."""
    boroughs_out = [
        {
            "id": str(b["id"]),
            "label": str(b["label"]),
            "icon": str(b["icon"]),
            "color": str(b["color"]),
        }
        for b in CITY_BOROUGHS
    ]
    verdict_order = ("established", "supported", "conflicting", "refuted", "insufficient")

    empty_payload: dict[str, object] = {
        "meta": {
            "total_authors": 0,
            "total_papers_matched": 0,
            "total_institutions": 0,
            "total_countries": 0,
            "orcid_pct": 0.0,
            "top_authors_exported": 0,
        },
        "boroughs": boroughs_out,
        "authors": [],
        "coauthor_edges": [],
        "assertion_independence": [],
        "geo": {
            "countries": [],
            "country_links": [],
            "top_institutions": [],
        },
        "generations": {
            "mentorship_arcs": [],
            "rising_first_authors": [],
        },
        "trends": {
            "team_size_by_year": [],
            "independence_by_verdict": [
                {"verdict": v, "count": 0, "mean_papers": 0.0, "mean_lab_clusters": 0.0}
                for v in verdict_order
            ],
        },
    }

    paper_authors_path = source_root / "literature" / "paper_authors.jsonl"
    authors_path = source_root / "literature" / "authors.jsonl"
    institutions_path = source_root / "literature" / "institutions.jsonl"
    if not (paper_authors_path.is_file() and authors_path.is_file()):
        return empty_payload

    # 1. Load institutions directory
    institutions_by_id: dict[str, dict[str, str]] = {}
    if institutions_path.is_file():
        try:
            with institutions_path.open(encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    iid = str(rec.get("id") or "").strip()
                    iname = str(rec.get("name") or "").strip()
                    icountry = str(rec.get("country") or "").strip().upper()
                    if iid and iname:
                        institutions_by_id[iid] = {
                            "id": iid,
                            "name": iname,
                            "country": icountry,
                        }
        except Exception:
            pass

    # 2. Load authors directory (respecting opt_out)
    authors_by_id: dict[str, dict[str, object]] = {}
    try:
        with authors_path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if not isinstance(rec, dict) or rec.get("opt_out"):
                    continue
                aid = str(rec.get("author_id") or "").strip()
                name = str(rec.get("display_name") or "").strip()
                if not (aid and name):
                    continue
                orcid = str(rec.get("orcid") or "").strip()
                if not orcid and aid.startswith("ORCID:"):
                    orcid = aid[6:].strip()
                orcid_url = f"https://orcid.org/{orcid}" if orcid else ""
                affs = [
                    str(x).strip()
                    for x in (rec.get("affiliation_ids") or [])
                    if isinstance(x, str) and x.strip()
                ]
                authors_by_id[aid] = {
                    "id": aid,
                    "name": name,
                    "orcid_url": orcid_url,
                    "affiliation_ids": affs,
                }
    except Exception:
        return empty_payload

    # 3. Load paper_authors.jsonl and accumulate per-author, per-institution, per-country, and yearly team-size stats
    pmid_to_authors: dict[str, list[str]] = {}
    author_papers: dict[str, set[str]] = defaultdict(set)
    author_first_papers: dict[str, set[str]] = defaultdict(set)
    author_last_papers: dict[str, set[str]] = defaultdict(set)
    author_recent_first_papers: dict[str, set[str]] = defaultdict(set)
    author_years: dict[str, list[int]] = defaultdict(list)
    author_first_years: dict[str, list[int]] = defaultdict(list)
    author_last_years: dict[str, list[int]] = defaultdict(list)
    author_inst_counts: dict[str, Counter[str]] = defaultdict(Counter)

    country_papers: dict[str, set[str]] = defaultdict(set)
    country_authors: dict[str, set[str]] = defaultdict(set)
    country_insts: dict[str, set[str]] = defaultdict(set)
    country_decade_papers: dict[str, dict[str, set[str]]] = defaultdict(
        lambda: {"1990s": set(), "2000s": set(), "2010s": set(), "2020s": set()}
    )
    country_pair_counts: Counter[tuple[str, str]] = Counter()

    inst_papers: dict[str, set[str]] = defaultdict(set)
    inst_authors: dict[str, set[str]] = defaultdict(set)
    team_sizes_by_year: dict[int, list[int]] = defaultdict(list)

    try:
        with paper_authors_path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if not isinstance(rec, dict):
                    continue
                pmid = str(rec.get("pmid") or "").replace("PMID:", "").strip()
                if not pmid:
                    continue
                raw_year = rec.get("year")
                year = int(raw_year) if isinstance(raw_year, int) else (int(raw_year) if isinstance(raw_year, str) and raw_year.isdigit() else 0)
                raw_authors = rec.get("authors")
                if not isinstance(raw_authors, list) or not raw_authors:
                    continue

                seen_aids: set[str] = set()
                paper_aids: list[str] = []
                paper_countries: set[str] = set()

                for entry in raw_authors:
                    if not isinstance(entry, dict):
                        continue
                    aid = str(entry.get("author_id") or "").strip()
                    if not aid or aid not in authors_by_id:
                        continue
                    if aid not in seen_aids:
                        seen_aids.add(aid)
                        paper_aids.append(aid)

                    pos = str(entry.get("position") or "").strip().lower()
                    author_papers[aid].add(pmid)
                    if year > 0:
                        author_years[aid].append(year)
                    if pos == "first":
                        author_first_papers[aid].add(pmid)
                        if year > 0:
                            author_first_years[aid].append(year)
                        if year >= 2020:
                            author_recent_first_papers[aid].add(pmid)
                    elif pos == "last":
                        author_last_papers[aid].add(pmid)
                        if year > 0:
                            author_last_years[aid].append(year)

                    raw_iids = entry.get("institution_ids") or []
                    if isinstance(raw_iids, list):
                        for iid in raw_iids:
                            iid_s = str(iid).strip()
                            if not iid_s or iid_s not in institutions_by_id:
                                continue
                            author_inst_counts[aid][iid_s] += 1
                            inst_papers[iid_s].add(pmid)
                            inst_authors[iid_s].add(aid)
                            cc = institutions_by_id[iid_s]["country"]
                            if cc:
                                paper_countries.add(cc)
                                country_papers[cc].add(pmid)
                                country_authors[cc].add(aid)
                                country_insts[cc].add(iid_s)

                if not paper_aids:
                    continue
                pmid_to_authors[pmid] = paper_aids
                if 1980 <= year <= 2026:
                    team_sizes_by_year[year].append(len(paper_aids))

                if paper_countries:
                    decade_key = ""
                    if 1990 <= year <= 1999:
                        decade_key = "1990s"
                    elif 2000 <= year <= 2009:
                        decade_key = "2000s"
                    elif 2010 <= year <= 2019:
                        decade_key = "2010s"
                    elif 2020 <= year <= 2029:
                        decade_key = "2020s"
                    if decade_key:
                        for cc in paper_countries:
                            country_decade_papers[cc][decade_key].add(pmid)
                    if len(paper_countries) >= 2:
                        sorted_cc = sorted(paper_countries)
                        for idx_a in range(len(sorted_cc)):
                            for idx_b in range(idx_a + 1, len(sorted_cc)):
                                country_pair_counts[(sorted_cc[idx_a], sorted_cc[idx_b])] += 1
    except Exception:
        return empty_payload

    if not pmid_to_authors:
        return empty_payload

    # 4. Load entity names + accepted claims joined by PMID
    entity_names: dict[str, str] = {}
    names_csv = source_root / "knowledge-graph" / "seeds" / "entity_names.csv"
    if names_csv.is_file():
        try:
            with names_csv.open(newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    cid = (row.get("id") or row.get("curie") or row.get("entity_id") or "").strip()
                    nm = (row.get("name") or row.get("label") or "").strip()
                    if cid and nm:
                        entity_names[cid] = nm
        except Exception:
            pass
    entity_names.update(CORE_ENTITY_LABELS)

    claim_to_pmid: dict[str, str] = {}
    pmid_claim_counts: Counter[str] = Counter()
    pmid_claim_types: dict[str, Counter[str]] = defaultdict(Counter)
    pmid_entities: dict[str, Counter[str]] = defaultdict(Counter)
    global_type_counts: Counter[str] = Counter()

    accepted_dir = source_root / "claims" / "accepted"
    if accepted_dir.is_dir():
        for fpath in sorted(accepted_dir.glob("C*.json")):
            try:
                data = json.loads(fpath.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            cid = str(data.get("claim_id") or data.get("id") or fpath.stem).strip()
            pmid = str(data.get("source_pmid") or "").replace("PMID:", "").strip()
            if pmid:
                claim_to_pmid[cid] = pmid
            claim_type = str(data.get("claim_type") or "").strip()
            if claim_type in _CITY_BOROUGH_BY_ID:
                global_type_counts[claim_type] += 1
            if not pmid or pmid not in pmid_to_authors:
                continue
            pmid_claim_counts[pmid] += 1
            if claim_type in _CITY_BOROUGH_BY_ID:
                pmid_claim_types[pmid][claim_type] += 1
            st = data.get("semantic_triple")
            if isinstance(st, dict):
                s_id = str(st.get("subject_id") or st.get("subject") or "").strip()
                o_id = str(st.get("object_id") or st.get("object") or "").strip()
                s_nm = entity_names.get(s_id) or str(st.get("subject") or "").strip()
                o_nm = entity_names.get(o_id) or str(st.get("object") or "").strip()
                if s_nm:
                    pmid_entities[pmid][s_nm] += 1
                if o_nm:
                    pmid_entities[pmid][o_nm] += 1

    # Roll up claims, claim_types, and entities onto each author
    author_claims: Counter[str] = Counter()
    author_ct_counts: dict[str, Counter[str]] = defaultdict(Counter)
    author_entities: dict[str, Counter[str]] = defaultdict(Counter)
    for pmid, c_cnt in pmid_claim_counts.items():
        aids = pmid_to_authors.get(pmid, ())
        cts = pmid_claim_types.get(pmid)
        ents = pmid_entities.get(pmid)
        for aid in aids:
            author_claims[aid] += c_cnt
            if cts:
                author_ct_counts[aid].update(cts)
            if ents:
                author_entities[aid].update(ents)

    # 5. Load curated Assertions and compute Lab Independence (connected components of papers sharing >=1 author)
    author_assertions: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
    assertion_independence: list[dict[str, object]] = []
    verdict_stats_acc: dict[str, list[tuple[int, int]]] = {v: [] for v in verdict_order}

    acc_root = source_root / "assertions" / "accepted"
    if acc_root.is_dir():
        for verdict in verdict_order:
            vdir = acc_root / verdict
            if not vdir.is_dir():
                continue
            for fpath in sorted(vdir.glob("A*.json")):
                try:
                    data = json.loads(fpath.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                a_id = str(data.get("assertion_id") or fpath.stem).strip()
                question = _clean_sentence(str(data.get("question") or ""), 240)
                statement = _clean_sentence(str(data.get("statement") or ""), 420)
                lay_statement = to_lay_speech(statement) if statement else ""
                studies = int(data.get("independent_study_count") or 0)
                url = f"{repo_url}/blob/main/assertions/accepted/{verdict}/{fpath.name}"
                arg = data.get("argument") or []

                matched_pmids_set: set[str] = set()
                for item in arg:
                    if not isinstance(item, dict):
                        continue
                    c_id = str(item.get("claim_id") or "").strip()
                    pm = claim_to_pmid.get(c_id)
                    if pm and pm in pmid_to_authors:
                        matched_pmids_set.add(pm)

                if not matched_pmids_set:
                    continue

                matched_pmids = sorted(matched_pmids_set)
                # Build author -> list of paper indices for connected components
                auth_to_pidx: dict[str, list[int]] = defaultdict(list)
                auth_paper_counts: Counter[str] = Counter()
                for idx_p, pm in enumerate(matched_pmids):
                    for aid in pmid_to_authors.get(pm, ()):
                        auth_to_pidx[aid].append(idx_p)
                        auth_paper_counts[aid] += 1
                        author_assertions[aid][a_id] = {
                            "id": a_id,
                            "verdict": verdict,
                            "url": url,
                            "question": question,
                            "statement": statement,
                            "lay_statement": lay_statement,
                        }

                # Union-Find over matched_pmids
                parent = list(range(len(matched_pmids)))

                def _find(x: int) -> int:
                    while parent[x] != x:
                        parent[x] = parent[parent[x]]
                        x = parent[x]
                    return x

                def _union(x: int, y: int) -> None:
                    rx, ry = _find(x), _find(y)
                    if rx != ry:
                        parent[ry] = rx

                for pidxs in auth_to_pidx.values():
                    if len(pidxs) >= 2:
                        first_idx = pidxs[0]
                        for other_idx in pidxs[1:]:
                            _union(first_idx, other_idx)

                comp_sizes_counter: Counter[int] = Counter(_find(i) for i in range(len(matched_pmids)))
                cluster_sizes = sorted(comp_sizes_counter.values(), reverse=True)
                independent_lab_clusters = len(cluster_sizes)

                top_a_list = []
                for aid, pcnt in sorted(
                    auth_paper_counts.items(),
                    key=lambda kv: (-kv[1], str(authors_by_id[kv[0]]["name"]), kv[0]),
                )[:5]:
                    ainfo = authors_by_id[aid]
                    top_a_list.append(
                        {
                            "name": str(ainfo["name"]),
                            "orcid_url": str(ainfo["orcid_url"]),
                            "papers": int(pcnt),
                        }
                    )

                verdict_stats_acc[verdict].append((len(matched_pmids), independent_lab_clusters))
                assertion_independence.append(
                    {
                        "id": a_id,
                        "verdict": verdict,
                        "question": question,
                        "statement": statement,
                        "lay_statement": lay_statement,
                        "url": url,
                        "studies": studies,
                        "paper_count": len(matched_pmids),
                        "independent_lab_clusters": independent_lab_clusters,
                        "top_authors": top_a_list,
                        "cluster_sizes": cluster_sizes,
                    }
                )

    assertion_independence.sort(key=lambda r: (-int(r["studies"]), -int(r["paper_count"]), str(r["id"])))

    # Helper to resolve primary institution for an author
    def _primary_institution(aid: str) -> dict[str, str]:
        icounts = author_inst_counts.get(aid)
        if icounts:
            best_iid = sorted(icounts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            inst = institutions_by_id.get(best_iid)
            if inst:
                return {"name": inst["name"], "country": inst["country"], "ror": inst["id"]}
        for iid in authors_by_id[aid]["affiliation_ids"]:
            inst = institutions_by_id.get(str(iid))
            if inst:
                return {"name": inst["name"], "country": inst["country"], "ror": inst["id"]}
        return {"name": "", "country": "", "ror": ""}

    global_type_total = max(sum(global_type_counts.values()), 1)

    def _author_borough(aid: str) -> str:
        return _enriched_borough(
            author_ct_counts.get(aid, Counter()),
            global_type_counts,
            global_type_total,
            fallback="clinical_outcome",
        )

    # 6. Rank top max_authors scientists
    active_author_ids = list(author_papers.keys())
    ranked_author_ids = sorted(
        active_author_ids,
        key=lambda aid: (
            -len(author_papers[aid]),
            -len(author_assertions.get(aid, ())),
            -int(author_claims.get(aid, 0)),
            str(authors_by_id[aid]["name"]),
            aid,
        ),
    )
    exported_ids = ranked_author_ids[:max_authors]
    exported_set = set(exported_ids)

    verdict_priority = {v: idx for idx, v in enumerate(verdict_order)}
    authors_out: list[dict[str, object]] = []
    for aid in exported_ids:
        ainfo = authors_by_id[aid]
        yrs = author_years.get(aid, [])
        f_yrs = author_first_years.get(aid, [])
        l_yrs = author_last_years.get(aid, [])
        cts = author_ct_counts.get(aid, Counter())
        b_span = sum(1 for ct, cnt in cts.items() if ct in _CITY_BOROUGH_BY_ID and cnt >= 2)
        top_ents = [
            nm
            for nm, _ in sorted(author_entities.get(aid, Counter()).items(), key=lambda kv: (-kv[1], kv[0]))[:5]
        ]
        linked_a = sorted(
            author_assertions.get(aid, {}).values(),
            key=lambda a: (verdict_priority.get(a["verdict"], 9), a["id"]),
        )[:5]
        authors_out.append(
            {
                "id": aid,
                "name": str(ainfo["name"]),
                "orcid_url": str(ainfo["orcid_url"]),
                "papers": len(author_papers[aid]),
                "first_papers": len(author_first_papers.get(aid, ())),
                "last_papers": len(author_last_papers.get(aid, ())),
                "claims": int(author_claims.get(aid, 0)),
                "assertions_count": len(author_assertions.get(aid, ())),
                "borough": _author_borough(aid),
                "borough_span": b_span,
                "first_year": min(yrs) if yrs else None,
                "last_year": max(yrs) if yrs else None,
                "first_author_first_year": min(f_yrs) if f_yrs else None,
                "last_author_first_year": min(l_yrs) if l_yrs else None,
                "institution": _primary_institution(aid),
                "top_entities": top_ents,
                "top_assertions": linked_a,
            }
        )

    # 7. Co-authorship edges among exported authors
    coauthor_counts: Counter[tuple[str, str]] = Counter()
    for aids in pmid_to_authors.values():
        sub = sorted(aid for aid in aids if aid in exported_set)
        if len(sub) < 2:
            continue
        for i in range(len(sub)):
            u = sub[i]
            for j in range(i + 1, len(sub)):
                coauthor_counts[(u, sub[j])] += 1

    coauthor_edges = [
        {"source": u, "target": v, "weight": int(w)}
        for (u, v), w in sorted(coauthor_counts.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))[:max_edges]
    ]

    # 8. Global Research Map (countries, country_links, top_institutions)
    countries_out = []
    for cc in sorted(country_papers.keys(), key=lambda c: (-len(country_papers[c]), -len(country_authors[c]), c))[:60]:
        dec_map = country_decade_papers[cc]
        countries_out.append(
            {
                "code": cc,
                "papers": len(country_papers[cc]),
                "authors": len(country_authors[cc]),
                "institutions": len(country_insts[cc]),
                "by_decade": {
                    "1990s": len(dec_map["1990s"]),
                    "2000s": len(dec_map["2000s"]),
                    "2010s": len(dec_map["2010s"]),
                    "2020s": len(dec_map["2020s"]),
                },
            }
        )

    country_links_out = [
        {"source": u, "target": v, "weight": int(w)}
        for (u, v), w in sorted(country_pair_counts.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))[:120]
    ]

    top_institutions_out = []
    for iid in sorted(inst_papers.keys(), key=lambda k: (-len(inst_papers[k]), -len(inst_authors[k]), k))[:40]:
        inst = institutions_by_id[iid]
        top_institutions_out.append(
            {
                "id": iid,
                "name": inst["name"],
                "country": inst["country"],
                "papers": len(inst_papers[iid]),
                "authors": len(inst_authors[iid]),
            }
        )

    # 9. Generations: Mentorship Arcs (Trainees -> Senior PIs) & Rising First Authors
    mentorship_candidates: list[dict[str, object]] = []
    for aid in active_author_ids:
        fp = len(author_first_papers.get(aid, ()))
        lp = len(author_last_papers.get(aid, ()))
        if fp < 2 or lp < 2:
            continue
        f_yrs = author_first_years.get(aid, [])
        l_yrs = author_last_years.get(aid, [])
        if not (f_yrs and l_yrs):
            continue
        fafy = min(f_yrs)
        lafy = min(l_yrs)
        if lafy <= fafy:
            continue
        yrs = author_years.get(aid, [])
        ainfo = authors_by_id[aid]
        mentorship_candidates.append(
            {
                "id": aid,
                "name": str(ainfo["name"]),
                "orcid_url": str(ainfo["orcid_url"]),
                "borough": _author_borough(aid),
                "first_year": min(yrs) if yrs else fafy,
                "first_author_first_year": fafy,
                "last_author_first_year": lafy,
                "last_year": max(yrs) if yrs else lafy,
                "first_papers": fp,
                "last_papers": lp,
                "papers": len(author_papers[aid]),
                "institution": _primary_institution(aid),
            }
        )
    mentorship_candidates.sort(
        key=lambda r: (-int(r["papers"]), -int(r["last_papers"]), str(r["name"]), str(r["id"]))
    )
    mentorship_arcs = mentorship_candidates[:40]

    rising_candidates: list[dict[str, object]] = []
    for aid in active_author_ids:
        rfp = len(author_recent_first_papers.get(aid, ()))
        fp = len(author_first_papers.get(aid, ()))
        if fp < 1:
            continue
        yrs = author_years.get(aid, [])
        ainfo = authors_by_id[aid]
        rising_candidates.append(
            {
                "id": aid,
                "name": str(ainfo["name"]),
                "orcid_url": str(ainfo["orcid_url"]),
                "borough": _author_borough(aid),
                "recent_first_papers": rfp,
                "first_papers": fp,
                "papers": len(author_papers[aid]),
                "last_year": max(yrs) if yrs else None,
                "institution": _primary_institution(aid),
            }
        )
    rising_candidates.sort(
        key=lambda r: (
            -int(r["recent_first_papers"]),
            -int(r["first_papers"]),
            -int(r["papers"]),
            str(r["name"]),
            str(r["id"]),
        )
    )
    rising_first_authors = rising_candidates[:40]

    # 10. Trends: Team Size by Year (1980..2026) & Independence by Verdict
    team_size_by_year: list[dict[str, object]] = []
    for yr in sorted(team_sizes_by_year.keys()):
        sizes = sorted(team_sizes_by_year[yr])
        n_sz = len(sizes)
        if n_sz == 0:
            continue
        mean_a = round(sum(sizes) / n_sz, 2)
        if n_sz % 2 == 1:
            med_a = float(sizes[n_sz // 2])
        else:
            med_a = round((sizes[n_sz // 2 - 1] + sizes[n_sz // 2]) / 2.0, 2)
        team_size_by_year.append(
            {
                "year": yr,
                "papers": n_sz,
                "mean_authors": mean_a,
                "median_authors": med_a,
            }
        )

    independence_by_verdict: list[dict[str, object]] = []
    for v in verdict_order:
        pairs = verdict_stats_acc[v]
        cnt = len(pairs)
        if cnt == 0:
            independence_by_verdict.append(
                {"verdict": v, "count": 0, "mean_papers": 0.0, "mean_lab_clusters": 0.0}
            )
        else:
            independence_by_verdict.append(
                {
                    "verdict": v,
                    "count": cnt,
                    "mean_papers": round(sum(p for p, _ in pairs) / cnt, 2),
                    "mean_lab_clusters": round(sum(c for _, c in pairs) / cnt, 2),
                }
            )

    orcid_matched = sum(1 for aid in active_author_ids if authors_by_id[aid]["orcid_url"])
    total_active_authors = len(active_author_ids)
    orcid_pct = round(100.0 * orcid_matched / total_active_authors, 1) if total_active_authors else 0.0

    return {
        "meta": {
            "total_authors": total_active_authors,
            "total_papers_matched": len(pmid_to_authors),
            "total_institutions": len(inst_papers),
            "total_countries": len(country_papers),
            "orcid_pct": orcid_pct,
            "top_authors_exported": len(authors_out),
        },
        "boroughs": boroughs_out,
        "authors": authors_out,
        "coauthor_edges": coauthor_edges,
        "assertion_independence": assertion_independence,
        "geo": {
            "countries": countries_out,
            "country_links": country_links_out,
            "top_institutions": top_institutions_out,
        },
        "generations": {
            "mentorship_arcs": mentorship_arcs,
            "rising_first_authors": rising_first_authors,
        },
        "trends": {
            "team_size_by_year": team_size_by_year,
            "independence_by_verdict": independence_by_verdict,
        },
    }


def build_site(
    *,
    readme_path: Path = DEFAULT_README,
    template_path: Path = DEFAULT_TEMPLATE,
    landing_template_path: Path | None = DEFAULT_LANDING_TEMPLATE,
    game_template_path: Path | None = DEFAULT_GAME_TEMPLATE,
    graph_template_path: Path | None = DEFAULT_GRAPH_TEMPLATE,
    chat_template_path: Path | None = DEFAULT_CHAT_TEMPLATE,
    city_template_path: Path | None = DEFAULT_CITY_TEMPLATE,
    authors_template_path: Path | None = DEFAULT_AUTHORS_TEMPLATE,
    assets_dir: Path = DEFAULT_ASSETS,
    output_dir: Path = DEFAULT_OUTPUT,
    repo: str = DEFAULT_REPO,
    hairball_gif: Path | None = None,
) -> Path:
    """Build the complete static site into output_dir and return index.html path."""
    markdown_text = readme_path.read_text(encoding="utf-8")
    template_text = template_path.read_text(encoding="utf-8")

    doc = render_markdown_document(markdown_text, repo=repo)
    title_plain = strip_inline_markdown(doc.title)
    hero_title_html = render_inline(doc.title, repo=repo, local_images=doc.local_images)
    hero_lead_html = (
        f'<p class="hero-lead">{render_inline(doc.lead_markdown, repo=repo, local_images=doc.local_images)}</p>'
        if doc.lead_markdown
        else ""
    )
    hero_stats_html = render_hero_stats_html(doc.stats)
    desktop_toc, mobile_toc = render_toc_html(doc.toc)

    repo_url = f"https://github.com/{repo}"
    site_url = derive_site_url(repo)
    og_image_rel = (
        "docs/architecture.png"
        if "docs/architecture.png" in doc.local_images
        else (doc.local_images[0] if doc.local_images else "docs/architecture.png")
    )
    og_image_url = urllib.parse.urljoin(site_url, og_image_rel)
    page_title = f"{title_plain} — Open NF1 Knowledge Graph"
    meta_desc = doc.lead_plain or (
        "An agentic AI swarm compiling NF1 biology and clinical outcomes into a knowledge graph."
    )

    replacements = {
        "{{PAGE_TITLE}}": html.escape(page_title, quote=True),
        "{{TITLE_PLAIN}}": html.escape(title_plain, quote=True),
        "{{META_DESCRIPTION}}": html.escape(meta_desc, quote=True),
        "{{SITE_URL}}": html.escape(site_url, quote=True),
        "{{OG_IMAGE_URL}}": html.escape(og_image_url, quote=True),
        "{{FAVICON_DATA_URI}}": make_favicon_data_uri(),
        "{{REPO_URL}}": html.escape(repo_url, quote=True),
        "{{HERO_TITLE_HTML}}": hero_title_html,
        "{{HERO_LEAD_HTML}}": hero_lead_html,
        "{{HERO_STATS}}": hero_stats_html,
        "{{MOBILE_TOC}}": mobile_toc,
        "{{DESKTOP_TOC}}": desktop_toc,
        "{{CONTENT}}": doc.body_html,
    }

    rendered_html = template_text
    for placeholder, value in replacements.items():
        rendered_html = rendered_html.replace(placeholder, value)

    # Optional Pages-only 3D rotating hairball GIF: swap in place of static 2D PNG when present
    source_root = readme_path.resolve().parent
    gif_source: Path | None = None
    if hairball_gif is not None and Path(hairball_gif).is_file():
        gif_source = Path(hairball_gif)
    elif hairball_gif is None and (source_root / "docs" / "graph_hairball_3d.gif").is_file():
        gif_source = source_root / "docs" / "graph_hairball_3d.gif"

    if gif_source is not None:
        rendered_html = rendered_html.replace(
            'src="docs/graph_hairball.png"',
            'src="docs/graph_hairball_3d.gif"',
        )

    # Prepare clean output directory
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Export live curated Assertions JSON + compact Accepted Claims fallback index (game.html & chat.html)
    assertions_data = collect_assertions_data(source_root, repo_url)
    (output_dir / "assertions_data.json").write_text(
        json.dumps(assertions_data, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    claims_index = collect_claims_index(source_root, repo_url)
    (output_dir / "claims_index.json").write_text(
        json.dumps(claims_index, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    assertion_count_str = f"{assertions_data['meta']['total']:,}"

    # Write index.html (lofi 8-bit landing) + nerd.html (full README mirror) + .nojekyll
    index_path = output_dir / "index.html"
    nerd_path = output_dir / "nerd.html"
    if landing_template_path is not None and Path(landing_template_path).is_file():
        landing_stats = extract_landing_stats(markdown_text, doc.stats)
        overworld_claims = collect_overworld_claims(source_root, repo_url)
        overworld_claims_json = json.dumps(overworld_claims, ensure_ascii=False).replace("</", "<\\/")
        assertion_board = collect_assertion_board_data(source_root, repo_url)
        assertion_board_json = json.dumps(assertion_board, ensure_ascii=False).replace("</", "<\\/")
        landing_replacements = {
            "{{SITE_URL}}": html.escape(site_url, quote=True),
            "{{OG_IMAGE_URL}}": html.escape(og_image_url, quote=True),
            "{{FAVICON_DATA_URI}}": make_favicon_data_uri(),
            "{{REPO_URL}}": html.escape(repo_url, quote=True),
            "{{REPO}}": html.escape(repo, quote=True),
            "{{ACCEPTED_CLAIMS}}": html.escape(landing_stats["accepted_claims"], quote=False),
            "{{CLAIM_COUNT}}": html.escape(landing_stats["accepted_claims"], quote=False),
            "{{ASSERTION_COUNT}}": html.escape(assertion_count_str, quote=False),
            "{{PAPERS_PROCESSED}}": html.escape(landing_stats["papers_processed"], quote=False),
            "{{PAPERS_PCT}}": html.escape(landing_stats["papers_pct"], quote=True),
            "{{PAPERS_LEVEL}}": html.escape(landing_stats["papers_level"], quote=False),
            "{{TOTAL_NODES}}": html.escape(landing_stats["total_nodes"], quote=False),
            "{{TOTAL_EDGES}}": html.escape(landing_stats["total_edges"], quote=False),
            "{{UPDATED_DATE}}": html.escape(landing_stats["updated_date"], quote=False),
            "{{OVERWORLD_CLAIMS_JSON}}": overworld_claims_json,
            "{{ASSERTION_BOARD_JSON}}": assertion_board_json,
        }
        landing_html = Path(landing_template_path).read_text(encoding="utf-8")
        for placeholder, value in landing_replacements.items():
            landing_html = landing_html.replace(placeholder, value)
        index_path.write_text(landing_html, encoding="utf-8")
        nerd_path.write_text(rendered_html, encoding="utf-8")
        if game_template_path is not None and Path(game_template_path).is_file():
            game_html = Path(game_template_path).read_text(encoding="utf-8")
            for placeholder, value in landing_replacements.items():
                game_html = game_html.replace(placeholder, value)
            (output_dir / "game.html").write_text(game_html, encoding="utf-8")
        if graph_template_path is not None and Path(graph_template_path).is_file():
            graph_data = collect_graph_explorer_data(source_root, repo_url)
            (output_dir / "graph_data.json").write_text(
                json.dumps(graph_data, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            graph_html = Path(graph_template_path).read_text(encoding="utf-8")
            for placeholder, value in landing_replacements.items():
                graph_html = graph_html.replace(placeholder, value)
            (output_dir / "graph.html").write_text(graph_html, encoding="utf-8")
        if chat_template_path is not None and Path(chat_template_path).is_file():
            chat_html = Path(chat_template_path).read_text(encoding="utf-8")
            for placeholder, value in landing_replacements.items():
                chat_html = chat_html.replace(placeholder, value)
            (output_dir / "chat.html").write_text(chat_html, encoding="utf-8")
        if city_template_path is not None and Path(city_template_path).is_file():
            city_data, building_shards = collect_city_graph_and_shards(source_root, repo_url)
            (output_dir / "city_graph.json").write_text(
                json.dumps(city_data, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            write_city_building_shards(output_dir, building_shards)
            city_html = Path(city_template_path).read_text(encoding="utf-8")
            for placeholder, value in landing_replacements.items():
                city_html = city_html.replace(placeholder, value)
            (output_dir / "city.html").write_text(city_html, encoding="utf-8")
        if authors_template_path is not None and Path(authors_template_path).is_file():
            authors_data = collect_authors_explorer_data(source_root, repo_url)
            (output_dir / "authors_explorer.json").write_text(
                json.dumps(authors_data, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            authors_html = Path(authors_template_path).read_text(encoding="utf-8")
            for placeholder, value in landing_replacements.items():
                authors_html = authors_html.replace(placeholder, value)
            (output_dir / "authors.html").write_text(authors_html, encoding="utf-8")
    else:
        index_path.write_text(rendered_html, encoding="utf-8")
    (output_dir / ".nojekyll").write_text("", encoding="utf-8")

    # Copy static site assets (CSS/JS)
    if assets_dir.exists():
        shutil.copytree(assets_dir, output_dir / "assets")

    # Copy docs images (docs/*.png, etc.) and any local images referenced in README.md
    docs_dir = source_root / "docs"
    if docs_dir.is_dir():
        for img_file in sorted(docs_dir.iterdir()):
            if img_file.is_file() and img_file.suffix.lower() in IMAGE_EXTENSIONS:
                dest = output_dir / "docs" / img_file.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(img_file, dest)

    if gif_source is not None:
        gif_dest = output_dir / "docs" / "graph_hairball_3d.gif"
        gif_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(gif_source, gif_dest)

    for rel_img in doc.local_images:
        candidate = (source_root / rel_img).resolve()
        try:
            candidate.relative_to(source_root)
        except ValueError:
            continue
        if candidate.is_file():
            dest = output_dir / rel_img
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate, dest)

    return index_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build the static GitHub Pages site from README.md."
    )
    parser.add_argument(
        "--readme",
        type=Path,
        default=DEFAULT_README,
        help="Path to source README.md (default: README.md).",
    )
    parser.add_argument(
        "--template",
        type=Path,
        default=DEFAULT_TEMPLATE,
        help="Path to HTML template (default: site/template.html).",
    )
    parser.add_argument(
        "--assets",
        type=Path,
        default=DEFAULT_ASSETS,
        help="Path to static assets directory (default: site/assets).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Output build directory (default: _site).",
    )
    parser.add_argument(
        "--repo",
        default=DEFAULT_REPO,
        help="GitHub owner/repo slug for links (default: gwaybio/nf1-swarm).",
    )
    parser.add_argument(
        "--hairball-gif",
        type=Path,
        default=None,
        help="Optional path to a generated 3D rotating hairball GIF to embed on Pages instead of graph_hairball.png.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    index_path = build_site(
        readme_path=args.readme,
        template_path=args.template,
        assets_dir=args.assets,
        output_dir=args.output,
        repo=args.repo,
        hairball_gif=args.hairball_gif,
    )
    print(f"Built GitHub Pages site -> {index_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
