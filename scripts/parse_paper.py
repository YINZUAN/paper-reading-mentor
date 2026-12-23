#!/usr/bin/env python3
"""Deterministic academic paper parser for PDF, Word (.docx), and LaTeX (.tex).

Extracts metadata, section hierarchy, abstract, equations, figure/table captions,
tables, and normalized full text into JSON and Markdown artifacts for grounded teaching.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any


def clean_whitespace(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _clean_cell_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _configure_stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def extract_captions_from_text(text: str) -> list[dict[str, str]]:
    captions: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(kind: str, cap: str) -> None:
        norm = clean_whitespace(cap)[:300]
        if not norm or norm in seen:
            return
        seen.add(norm)
        captions.append({"type": kind, "caption": norm})

    lines = text.splitlines()
    # Match single-line captions (colon/dash separated) AND colon-less Algorithm headers
    single_pat = re.compile(
        r"(?i)^((?:Figure|Fig\.?|Table|Tab\.?|Algorithm|图|表)\s*(?:\d+[A-Za-z]?|[IVX]+)\s*[:.\-—–：].{5,300})$"
    )
    ieee_tbl_pat = re.compile(r"^TABLE\s+([IVX]+|\d+[A-Za-z]?)\s*$")
    alg_plain_pat = re.compile(r"^(Algorithm\s+\d+)\s+([A-Z][^\n]{4,200})$")

    i = 0
    total = len(lines)
    while i < total:
        line = lines[i].strip()
        if not line:
            i += 1
            continue

        # IEEE two-line TABLE header (e.g. "TABLE I" followed by "COMPARISON OF ...")
        m_ieee = ieee_tbl_pat.match(line)
        if m_ieee:
            title_parts: list[str] = []
            j = i + 1
            while j < total and j <= i + 3:
                nxt = lines[j].strip()
                if not nxt:
                    break
                if re.match(r"^[A-Z0-9][A-Z0-9\s\-:,./()&+*×—–]{3,}$", nxt) and not re.match(
                    r"^(?:TABLE|FIG|Algorithm|Symbol|Policy)\b", nxt
                ):
                    title_parts.append(nxt)
                    j += 1
                else:
                    break
            if title_parts:
                _add("table", f"TABLE {m_ieee.group(1)}: {' '.join(title_parts)}")
            else:
                _add("table", line)
            i = max(i + 1, j)
            continue

        m_single = single_pat.match(line)
        if m_single:
            cap_line = m_single.group(1)
            if re.match(r"(?i)^(table|tab\.?|表)", cap_line):
                kind = "table"
            elif re.match(r"(?i)^algorithm", cap_line):
                kind = "algorithm"
            else:
                kind = "figure"
            _add(kind, cap_line)
            i += 1
            continue

        m_alg = alg_plain_pat.match(line)
        if m_alg:
            _add("algorithm", f"{m_alg.group(1)}: {m_alg.group(2)}")
            i += 1
            continue

        i += 1

    return captions[:60]


def _import_pymupdf() -> Any:
    try:
        import pymupdf  # type: ignore

        return pymupdf
    except Exception:
        try:
            import fitz  # type: ignore

            return fitz
        except Exception:
            return None


def _extract_pymupdf_tables(doc: Any) -> list[dict[str, Any]]:
    """Extract caption-anchored PDF tables via Booktabs rules, falling back to clipped find_tables()."""
    tables: list[dict[str, Any]] = []
    cap_re = re.compile(r"^(TABLE|Table)\s+([IVX]+|\d+[A-Za-z]?)(?:\s*[:.\-—–]\s*(.*))?$")
    any_anchor_re = re.compile(r"^(?:TABLE\s+[IVX\d]+|Table\s+\d+\s*[:.\-—–]|Algorithm\s+\d+\s|Fig\.?\s*\d+\s*[:.]|Figure\s+\d+\s*[:.])")
    stop_anchor_re = re.compile(
        r"^(?:TABLE\s+[IVX\d]+|Table\s+\d+\s*[:.\-—–]|Algorithm\s+\d+\s|Fig\.?\s*\d+\s*[:.\-—–]|Figure\s+\d+\s*[:.\-—–]|[IVX]+\.\s+[A-Z]{2,})"
    )
    footnote_start_re = re.compile(r"^(?:\*|†|‡|Note\s*[:.])", re.IGNORECASE)

    fitz = _import_pymupdf()

    for pno, page in enumerate(doc, start=1):
        width = float(page.rect.width)
        mid = width / 2.0
        gutter_tol = min(28.0, width * 0.045)

        page_dict = page.get_text("dict")
        is_two_col = _is_two_column_page(page_dict, width, mid, gutter_tol)

        # Collect horizontal table rules (may be empty for shaded/grid tables)
        h_rules: list[tuple[float, float, float]] = []
        for dr in page.get_drawings():
            r = dr.get("rect")
            if r is None:
                continue
            if r.height <= 3.0 and r.width >= 100.0:
                h_rules.append((float(r.x0), float(r.y0), float(r.x1)))
        h_rules.sort(key=lambda r: (round(r[1], 1), round(r[0], 1)))
        dedup_rules: list[tuple[float, float, float]] = []
        for rx0, ry, rx1 in h_rules:
            if dedup_rules and abs(ry - dedup_rules[-1][1]) <= 1.2 and abs(rx0 - dedup_rules[-1][0]) <= 3.0 and abs(rx1 - dedup_rules[-1][2]) <= 3.0:
                continue
            dedup_rules.append((rx0, ry, rx1))
        h_rules = dedup_rules

        # Collect text lines and raw spans
        lines: list[tuple[float, float, float, float, str]] = []
        raw_spans: list[tuple[float, float, float, float, str]] = []
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for ln in block.get("lines", []):
                bb = ln["bbox"]
                txt = clean_whitespace("".join(sp.get("text", "") for sp in ln.get("spans", [])))
                if txt:
                    lines.append((float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3]), txt))
                for sp in ln.get("spans", []):
                    st = sp.get("text", "").strip()
                    if not st:
                        continue
                    sb = sp["bbox"]
                    raw_spans.append((float(sb[0]), float(sb[1]), float(sb[2]), float(sb[3]), st))

        lines.sort(key=lambda ln: (round(ln[1], 1), round(ln[0], 1)))

        # Find explicit TABLE caption anchors first (prevents chart false positives)
        anchors: list[dict[str, Any]] = []
        for idx, (lx0, ly0, lx1, ly1, ltxt) in enumerate(lines):
            m = cap_re.match(ltxt.strip())
            if not m:
                continue
            prefix, num_tok, rest = m.group(1), m.group(2), (m.group(3) or "").strip()
            if prefix == "Table" and ":" not in ltxt and "." not in ltxt:
                continue
            if rest and rest[0].islower():
                continue
            label = f"{prefix} {num_tok}"
            cap_parts = [rest] if rest else []
            cap_y1 = ly1
            if not rest:
                for j in range(idx + 1, min(len(lines), idx + 4)):
                    nx0, ny0, nx1, ny1, ntxt = lines[j]
                    if ny0 - cap_y1 > 12.0:
                        break
                    if any_anchor_re.match(ntxt) or ntxt in ("Symbol", "Policy", "Architectural Capability"):
                        break
                    if re.match(r"^[A-Z0-9][A-Z0-9\s\-:,./()&+*×—–]+$", ntxt):
                        cap_parts.append(ntxt)
                        cap_y1 = max(cap_y1, ny1)
                    else:
                        break
            full_cap = f"{label}: {' '.join(cap_parts)}" if cap_parts else label
            anchors.append(
                {
                    "label": label,
                    "caption": clean_whitespace(full_cap),
                    "x0": lx0,
                    "x1": lx1,
                    "xc": (lx0 + lx1) / 2.0,
                    "y0": ly0,
                    "y1": cap_y1,
                }
            )

        if not anchors:
            continue

        # Collect non-table stop positions (figures, algorithms, section headings)
        stop_ys = [
            ly0 for _, ly0, _, _, ltxt in lines
            if stop_anchor_re.match(ltxt.strip())
        ]

        for a_idx, anc in enumerate(anchors):
            next_anc_y = anchors[a_idx + 1]["y0"] if a_idx + 1 < len(anchors) else float(page.rect.height)
            next_stop_y = next_anc_y
            for sy in stop_ys:
                if sy > anc["y1"] + 6.0 and sy < next_stop_y:
                    next_stop_y = sy

            rows: list[list[str]] = []
            tx0 = top_y = tx1 = bot_y = 0.0

            # Primary path: Booktabs horizontal-rule anchoring
            top_rule: tuple[float, float, float] | None = None
            for r in h_rules:
                rx0, ry, rx1 = r
                if ry < anc["y1"] - 1.0 or ry > min(anc["y1"] + 30.0, next_anc_y):
                    continue
                if rx0 - 25.0 <= anc["xc"] <= rx1 + 25.0:
                    top_rule = r
                    break

            if top_rule is not None:
                tx0, top_y, tx1 = top_rule
                bot_y = top_y
                for r in h_rules:
                    rx0, ry, rx1 = r
                    if ry <= top_y + 1.0 or ry >= next_anc_y - 1.0:
                        continue
                    if abs(rx0 - tx0) <= 6.0 and abs(rx1 - tx1) <= 6.0:
                        if ry - bot_y > 160.0:
                            break
                        bot_y = ry

                if bot_y - top_y >= 18.0:
                    box_spans = [
                        sp for sp in raw_spans
                        if sp[1] >= top_y - 2.0
                        and sp[3] <= bot_y + 2.0
                        and sp[0] >= tx0 - 6.0
                        and sp[2] <= tx1 + 6.0
                    ]
                    if box_spans:
                        box_spans.sort(key=lambda s: ((s[1] + s[3]) / 2.0, s[0]))
                        row_groups: list[list[Any]] = []
                        for sp in box_spans:
                            yc = (sp[1] + sp[3]) / 2.0
                            if row_groups and abs(yc - row_groups[-1][0]) <= 3.8:
                                row_groups[-1][1].append(sp)
                            else:
                                row_groups.append([yc, [sp]])

                        for _, r_spans in row_groups:
                            r_spans.sort(key=lambda s: s[0])
                            cells: list[tuple[str, float]] = []
                            for sp in r_spans:
                                if cells and sp[0] - cells[-1][1] <= 5.0:
                                    prev_t, prev_x1 = cells[-1]
                                    sep = "" if (sp[4].startswith((",", ".", ")", ";", ":")) or prev_t.endswith("(")) else " "
                                    cells[-1] = (prev_t + sep + sp[4], max(prev_x1, sp[2]))
                                else:
                                    cells.append((sp[4], sp[2]))
                            row_vals = [_clean_cell_text(c[0]) for c in cells if c[0].strip()]
                            if row_vals:
                                rows.append(row_vals)

            # Fallback path: caption-clipped PyMuPDF find_tables() for full-grid / non-Booktabs tables
            if not rows and fitz is not None:
                clip_y0 = max(0.0, anc["y1"] - 2.0)
                clip_y1 = min(float(page.rect.height), next_stop_y - 2.0, anc["y1"] + 360.0)
                if is_two_col and anc["x1"] <= mid + gutter_tol:
                    clip_x0, clip_x1 = 0.0, mid + gutter_tol
                elif is_two_col and anc["x0"] >= mid - gutter_tol:
                    clip_x0, clip_x1 = mid - gutter_tol, width
                else:
                    clip_x0, clip_x1 = 0.0, width

                if clip_y1 - clip_y0 >= 24.0:
                    try:
                        finder = page.find_tables(clip=fitz.Rect(clip_x0, clip_y0, clip_x1, clip_y1))
                        for ft in getattr(finder, "tables", []):
                            ft_x0, ft_y0, ft_x1, ft_y1 = ft.bbox
                            if ft_y0 > anc["y1"] + 60.0:
                                continue
                            raw_rows = ft.extract() or []
                            cleaned_rows: list[list[str]] = []
                            for rr in raw_rows:
                                vals = [_clean_cell_text(c or "") for c in rr]
                                if any(vals):
                                    cleaned_rows.append(vals)
                            max_cols = max((len(r) for r in cleaned_rows), default=0)
                            if len(cleaned_rows) >= 2 and max_cols >= 2:
                                rows = cleaned_rows
                                tx0, top_y, tx1, bot_y = float(ft_x0), float(ft_y0), float(ft_x1), float(ft_y1)
                                break
                    except Exception:
                        pass

            if not rows:
                continue

            # Capture footnotes right below the bottom edge
            footnotes: list[str] = []
            for lx0, ly0, lx1, ly1, ltxt in lines:
                if ly0 < bot_y - 0.5 or ly0 > min(bot_y + 28.0, next_anc_y - 1.0):
                    continue
                if lx0 < tx0 - 10.0 or lx0 > tx1:
                    continue
                st = ltxt.strip()
                if footnote_start_re.match(st):
                    footnotes.append(st)
                elif footnotes and ly0 - bot_y <= 22.0 and not any_anchor_re.match(st):
                    footnotes[-1] = _clean_cell_text(footnotes[-1] + " " + st)

            tables.append(
                {
                    "table_index": len(tables) + 1,
                    "label": anc["label"],
                    "caption": anc["caption"],
                    "page": pno,
                    "rows": rows[:200],
                    "footnotes": footnotes[:6],
                }
            )

    return tables


def _extract_pymupdf_algorithms(doc: Any) -> list[dict[str, Any]]:
    """Extract Algorithm N pseudocode blocks from PyMuPDF pages using rule boxes or step fallback."""
    algorithms: list[dict[str, Any]] = []
    alg_cap_re = re.compile(r"^(Algorithm\s+(\d+))(?:\s*[:.\-—–]?\s*(.*))?$")
    step_line_re = re.compile(r"^(?:Require|Ensure|Input|Output)\s*:|\d+\s*:")

    for pno, page in enumerate(doc, start=1):
        h_rules: list[tuple[float, float, float]] = []
        for dr in page.get_drawings():
            r = dr.get("rect")
            if r is not None and r.height <= 3.0 and r.width >= 100.0:
                h_rules.append((float(r.x0), float(r.y0), float(r.x1)))
        h_rules.sort(key=lambda r: (round(r[1], 1), round(r[0], 1)))

        raw_spans: list[tuple[float, float, float, float, str]] = []
        lines: list[tuple[float, float, float, float, str]] = []
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            for ln in block.get("lines", []):
                bb = ln["bbox"]
                txt = clean_whitespace("".join(sp.get("text", "") for sp in ln.get("spans", [])))
                if txt:
                    lines.append((float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3]), txt))
                for sp in ln.get("spans", []):
                    st = sp.get("text", "").strip()
                    if st:
                        sb = sp["bbox"]
                        raw_spans.append((float(sb[0]), float(sb[1]), float(sb[2]), float(sb[3]), st))
        lines.sort(key=lambda ln: (round(ln[1], 1), round(ln[0], 1)))

        for idx, (lx0, ly0, lx1, ly1, ltxt) in enumerate(lines):
            m = alg_cap_re.match(ltxt.strip())
            if not m:
                continue
            label = m.group(1)
            title = (m.group(3) or "").strip()

            # Check if a horizontal rule sits just above the Algorithm caption
            top_rule = None
            for rx0, ry, rx1 in h_rules:
                if abs(ry - ly0) <= 10.0 and rx0 - 10.0 <= lx0 <= rx1:
                    top_rule = (rx0, ry, rx1)
                    break

            # Verify this is an actual Algorithm float, not a prose sentence starting with "Algorithm 1 provides..."
            has_nearby_step = any(
                lines[j][0] >= lx0 - 10.0
                and lines[j][0] <= lx1 + 40.0
                and lines[j][1] > ly1 - 1.0
                and lines[j][1] <= ly1 + 36.0
                and step_line_re.match(lines[j][4].strip())
                for j in range(idx + 1, min(len(lines), idx + 6))
            )
            if top_rule is None and not has_nearby_step:
                continue

            alg_lines: list[str] = []
            if top_rule is not None:
                tx0, top_y, tx1 = top_rule
                # Find bottom rule closing this algorithm box (skip the middle header rule)
                matching_below = [
                    ry for rx0, ry, rx1 in h_rules
                    if ry > ly1 + 1.0 and abs(rx0 - tx0) <= 6.0 and abs(rx1 - tx1) <= 6.0
                ]
                # Take the first rule that is > 40 pt below top_y, or the last one if closer
                bot_y = None
                for ry in matching_below:
                    if ry - top_y >= 40.0:
                        bot_y = ry
                        break
                if bot_y is not None:
                    box_spans = [
                        sp for sp in raw_spans
                        if sp[1] >= top_y - 2.0
                        and sp[3] <= bot_y + 2.0
                        and sp[0] >= tx0 - 6.0
                        and sp[2] <= tx1 + 6.0
                    ]
                    box_spans.sort(key=lambda s: ((s[1] + s[3]) / 2.0, s[0]))
                    row_groups: list[list[Any]] = []
                    for sp in box_spans:
                        yc = (sp[1] + sp[3]) / 2.0
                        if row_groups and abs(yc - row_groups[-1][0]) <= 3.5:
                            row_groups[-1][1].append(sp)
                        else:
                            row_groups.append([yc, [sp]])
                    for _, r_spans in row_groups:
                        r_spans.sort(key=lambda s: s[0])
                        merged_ln = clean_whitespace(" ".join(s[4] for s in r_spans))
                        if merged_ln:
                            alg_lines.append(merged_ln)
            else:
                # Fallback when PDF has no vector rules
                last_y1 = ly1
                alg_lines.append(ltxt.strip())
                for j in range(idx + 1, len(lines)):
                    nx0, ny0, nx1, ny1, ntxt = lines[j]
                    if ny0 - last_y1 > 18.0:
                        break
                    if step_line_re.match(ntxt.strip()) or (len(alg_lines) >= 2 and ntxt.startswith(" ")):
                        alg_lines.append(ntxt.strip())
                        last_y1 = ny1
                    elif alg_lines and len(alg_lines) == 1 and len(ntxt) <= 45:
                        alg_lines.append(ntxt.strip())
                        title = clean_whitespace(f"{title} {ntxt.strip()}")
                        last_y1 = ny1
                    else:
                        break

            if alg_lines:
                algorithms.append(
                    {
                        "label": label,
                        "title": title,
                        "page": pno,
                        "lines": alg_lines[:100],
                    }
                )

    return algorithms


def _extract_tex_tables(merged_tex: str) -> list[dict[str, Any]]:
    tables: list[dict[str, Any]] = []
    tbl_env_re = re.compile(r"\\begin\{table\*?\}(.*?)\\end\{table\*?\}", re.DOTALL)
    tab_re = re.compile(
        r"\\begin\{tabular\*?\}(?:\[[^\]]*\])?(?:\{[^}]*\})?(?:\{[^}]*\})?(.*?)\\end\{tabular\*?\}",
        re.DOTALL,
    )
    cap_pat = re.compile(r"\\caption(?:\[[^\]]*\])?\s*(?=\{)")

    def _parse_tabular(body: str) -> list[list[str]]:
        body = re.sub(r"\\(?:toprule|midrule|bottomrule|hline|cline\{[^}]*\})", "", body)
        rows: list[list[str]] = []
        for rr in re.split(r"\\\\(?:\[[^\]]*\])?", body):
            cleaned = clean_whitespace(rr)
            if not cleaned:
                continue
            cells = [_clean_cell_text(_strip_tex_inline_commands(c)) for c in re.split(r"(?<!\\)&", cleaned)]
            if cells and any(c for c in cells):
                rows.append(cells)
        return rows

    env_matches = list(tbl_env_re.finditer(merged_tex))
    if env_matches:
        for em in env_matches:
            block = em.group(1)
            cap_args = _extract_tex_command_args(block, cap_pat)
            cap = clean_whitespace(_strip_tex_inline_commands(cap_args[0][1])) if cap_args else ""
            tm = tab_re.search(block)
            if not tm:
                continue
            rows = _parse_tabular(tm.group(1))
            if rows:
                idx = len(tables) + 1
                tables.append(
                    {
                        "table_index": idx,
                        "label": f"Table {idx}",
                        "caption": cap,
                        "page": None,
                        "rows": rows[:200],
                        "footnotes": [],
                    }
                )
    else:
        for tm in tab_re.finditer(merged_tex):
            rows = _parse_tabular(tm.group(1))
            if rows:
                idx = len(tables) + 1
                tables.append(
                    {
                        "table_index": idx,
                        "label": f"Table {idx}",
                        "caption": "",
                        "page": None,
                        "rows": rows[:200],
                        "footnotes": [],
                    }
                )
    return tables


def _extract_tex_algorithms(merged_tex: str) -> list[dict[str, Any]]:
    algorithms: list[dict[str, Any]] = []
    alg_env_re = re.compile(r"\\begin\{algorithm\*?\}(.*?)\\end\{algorithm\*?\}", re.DOTALL)
    cap_pat = re.compile(r"\\caption(?:\[[^\]]*\])?\s*(?=\{)")
    for idx, m in enumerate(alg_env_re.finditer(merged_tex), start=1):
        block = m.group(1)
        cap_args = _extract_tex_command_args(block, cap_pat)
        title = clean_whitespace(_strip_tex_inline_commands(cap_args[0][1])) if cap_args else ""
        inner_m = re.search(r"\\begin\{algorithmic\}(.*?)\\end\{algorithmic\}", block, re.DOTALL)
        body = inner_m.group(1) if inner_m else block
        alg_lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().startswith(("\\label", "\\caption"))]
        algorithms.append(
            {
                "label": f"Algorithm {idx}",
                "title": title,
                "page": None,
                "lines": alg_lines[:100],
            }
        )
    return algorithms


def _extract_docx_algorithms(paragraphs: list[str]) -> list[dict[str, Any]]:
    algorithms: list[dict[str, Any]] = []
    alg_hdr_re = re.compile(r"^(Algorithm\s+\d+)(?:\s*[:.\-—–]?\s*(.*))?$")
    step_re = re.compile(r"^(?:Require|Ensure|Input|Output)\s*:|\d+\s*:")
    i = 0
    while i < len(paragraphs):
        m = alg_hdr_re.match(paragraphs[i].strip())
        if not m:
            i += 1
            continue
        label, title = m.group(1), (m.group(2) or "").strip()
        alg_lines: list[str] = [paragraphs[i].strip()]
        j = i + 1
        while j < len(paragraphs) and step_re.match(paragraphs[j].strip()):
            alg_lines.append(paragraphs[j].strip())
            j += 1
        if len(alg_lines) >= 2:
            algorithms.append({"label": label, "title": title, "page": None, "lines": alg_lines[:100]})
            i = j
        else:
            i += 1
    return algorithms


_COMPOUND_PREFIXES = {
    "multi", "two", "three", "four", "single", "double", "cross", "self", "non",
    "co", "sub", "inter", "intra", "pre", "post", "anti", "semi", "quasi", "pseudo",
    "meta", "micro", "macro", "mini", "all", "full", "half", "high", "low", "long",
    "short", "fast", "slow", "real", "cold", "warm", "hot", "hard", "soft", "open",
    "closed", "fine", "coarse", "end", "per", "in", "on", "off", "over", "under",
    "up", "down", "state", "cache", "session", "tool", "cluster", "cloud", "node",
    "pod", "memory", "compute", "latency", "cost", "time", "data", "user", "task",
    "model", "system", "hardware", "right", "left", "first", "second", "third",
    "zero", "one", "black", "white", "well", "ill", "shadow", "prefix", "service",
    "multiple", "mixed", "tail", "read", "write", "load", "back", "out",
}

_COMPOUND_SUFFIXES = {
    "aware", "based", "free", "driven", "centric", "oriented", "specific", "agnostic",
    "independent", "dependent", "sensitive", "critical", "intensive", "bound",
    "limited", "constrained", "calibrated", "weighted", "guided", "level", "scale",
    "wide", "wise", "like", "style", "only", "in", "out", "up", "off", "on",
    "timescale", "turn", "node", "pod", "cache", "hardware", "tenant", "choice",
}

_UNIT_AFTER_NUMBER_RE = re.compile(
    r"^(?:[KMGT]i?B(?:/s)?|bps|[kMG]?Hz|ms|us|ns|s|min|hr?|tok(?:ens?)?|blks?|reqs?|"
    r"pods?|nodes?|samples?|trials?|GPU-[hs])\b"
)

_NOTATION_LEFT_HDR_RE = re.compile(
    r"(?i)^(?:symbols?|notation|variables?|parameters?|符号|记号|变量)$"
)
_NOTATION_RIGHT_HDR_RE = re.compile(
    r"(?i)^(?:definitions?|descriptions?|meanings?|explanations?|含义|定义|说明|解释)$"
)
_NOTATION_TITLE_RE = re.compile(
    r"(?i)(?:notation|list\s+of\s+symbols|符号(?:说明|汇总|定义)?表)"
)


def _build_pdf_word_lexicon(page_texts: list[str]) -> tuple[set[str], set[str]]:
    """Collect intact unhyphenated words and intact hyphenated compounds from PDF pages."""
    unhyphenated: set[str] = set()
    compounds: set[str] = set()
    word_re = re.compile(r"(?<![A-Za-z0-9\-])[A-Za-z]{3,}(?![A-Za-z0-9\-])")
    comp_re = re.compile(r"\b[A-Za-z0-9]+-[A-Za-z0-9]+\b")
    for text in page_texts:
        for m in word_re.finditer(text):
            unhyphenated.add(m.group(0).lower())
        for m in comp_re.finditer(text):
            compounds.add(m.group(0).lower())
    return unhyphenated, compounds


def dehyphenate_pdf_text(
    text: str,
    unhyphenated_words: set[str] | None = None,
    hyphenated_compounds: set[str] | None = None,
) -> str:
    """Stitch line-wrap hyphenations while preserving legitimate compound modifiers."""
    if unhyphenated_words is None or hyphenated_compounds is None:
        auto_words, auto_comps = _build_pdf_word_lexicon([text])
        if unhyphenated_words is None:
            unhyphenated_words = auto_words
        if hyphenated_compounds is None:
            hyphenated_compounds = auto_comps

    wrap_re = re.compile(r"([A-Za-z]{2,}|\d+)([-\u00ad])[ \t]*\n[ \t]*([A-Za-z0-9]+)")
    heading_guard_re = re.compile(
        r"^(?:[IVX]+\.\s+[A-Z]|[A-Z]\.\s+[A-Z]|TABLE\s+[IVX\d]+|FIG\.?\s*\d+)",
    )

    def _replace(match: re.Match[str]) -> str:
        left, sep, right = match.group(1), match.group(2), match.group(3)
        end_pos = match.end()
        next_nl = text.find("\n", end_pos)
        next_line_rest = text[end_pos : (next_nl if next_nl != -1 else len(text))]
        next_full_line = (right + next_line_rest).strip()

        # Protect isolated single-letter math subscripts or new section headings on next line
        if len(right) == 1 and not left.isdigit() and not next_line_rest.strip():
            return match.group(0)
        if heading_guard_re.match(next_full_line):
            return match.group(0)

        joined = f"{left}{right}"
        kept = f"{left}-{right}"
        joined_low = joined.lower()
        comp_low = kept.lower()

        if sep == "\u00ad":
            if joined_low in unhyphenated_words:
                return joined
            if comp_low in hyphenated_compounds:
                return kept
            if (
                any(c.isdigit() for c in left)
                or right[0].isdigit()
                or (len(left) >= 2 and left.isupper())
                or (len(right) >= 2 and right.isupper())
            ):
                return kept
            return joined

        if comp_low in hyphenated_compounds and joined_low not in unhyphenated_words:
            return kept
        if joined_low in unhyphenated_words and comp_low not in hyphenated_compounds:
            return joined

        if (
            any(c.isdigit() for c in left)
            or right[0].isdigit()
            or (len(left) >= 2 and left.isupper())
            or (len(right) >= 2 and right.isupper())
            or left.lower() in _COMPOUND_PREFIXES
            or (len(left) >= 3 and right.lower() in _COMPOUND_SUFFIXES)
            or (right[0].isupper() and joined_low not in unhyphenated_words)
        ):
            return kept
        return joined

    prev = None
    cur = text
    while cur != prev:
        prev = cur
        cur = wrap_re.sub(_replace, cur)
    return cur


def _is_valid_unnumbered_heading(line: str) -> bool:
    if not line or not (line[0].isupper() or "\u4e00" <= line[0] <= "\u9fff"):
        return False
    unnumbered_re = re.compile(
        r"^(?:Abstract|Introduction|Related Work|Background|Method|Methodology|"
        r"Proposed Method|Approach|Experiments?|Experimental Setup|Experimental Evaluation|"
        r"Results?|Evaluation|Discussion|Limitations?|Conclusions?|Conclusion and Future Work|"
        r"Acknowledgments?|Acknowledgements?|References|Appendix|"
        r"摘要|引言|相关工作|方法|实验|结果|讨论|局限性|结论|参考文献|附录)$",
        re.IGNORECASE,
    )
    if not unnumbered_re.match(line):
        return False
    # Reject mixed-lowercase anomalies (like "eXperiments")
    if line[0].isascii() and not (line.isupper() or line == line.title() or line in ("Related Work",)):
        # Allow Title Case with short connector words like "and" / "of"
        words = line.split()
        for w in words:
            if w.lower() in ("and", "of", "the", "for", "in", "to"):
                continue
            if not (w[0].isupper() and (w[1:].islower() or w.isupper())):
                return False
    return True


def extract_sections_from_plain_text(text: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    lines = text.splitlines()
    numbered_re = re.compile(r"^(?:[1-9]|1\d)(?:\.(?:[1-9]|1\d)){0,2}\.?\s+([A-Z\u4e00-\u9fff][^\n]{2,90})$")
    roman_re = re.compile(r"^[IVX]+\.\s+([A-Z][^\n]{2,90})$")
    letter_sub_re = re.compile(r"^[A-Z]\.\s+([A-Z\u4e00-\u9fff][^\n]{3,90})$")
    all_caps_cont_re = re.compile(r"^[A-Z0-9][A-Z0-9\s\-/()&]{2,44}$")
    ref_heading_re = re.compile(r"^(?:REFERENCES|References|参考文献)$")

    in_references = False
    i = 0
    total = len(lines)
    while i < total:
        line = lines[i].strip()
        if not line or len(line) > 100:
            i += 1
            continue

        if _is_valid_unnumbered_heading(line):
            sections.append({"line": i + 1, "level": "section", "title": line})
            if ref_heading_re.match(line):
                in_references = True
            i += 1
            continue

        roman_m = roman_re.match(line)
        numbered_m = numbered_re.match(line) if not roman_m else None
        letter_m = letter_sub_re.match(line) if (not roman_m and not numbered_m and not in_references) else None

        matched_level: str | None = None
        rest = ""
        if roman_m:
            matched_level = "section"
            rest = roman_m.group(1)
        elif numbered_m:
            rest = numbered_m.group(1)
            if not _UNIT_AFTER_NUMBER_RE.match(rest):
                matched_level = "section"
        elif letter_m:
            rest = letter_m.group(1)
            # Exclude author initials (e.g. "J. K. Smith"), citations, and quoted titles
            if (
                not re.match(r"^[A-Z]\.\s+", rest)
                and not re.search(r"\bet\s+al\.", line)
                and '"' not in line
                and "“" not in line
                and "”" not in line
            ):
                matched_level = "subsection"

        if matched_level is not None and line[-1] not in ".,;:":
            title = line
            # Merge wrapped 2-line headings cleanly (unclosed paren or ALL-CAPS Roman continuation)
            if i + 1 < total:
                nxt = lines[i + 1].strip()
                if nxt and len(nxt) <= 50 and not re.match(r"^(?:TABLE|FIG|Figure|Table)\b", nxt):
                    unclosed_paren = title.count("(") > title.count(")")
                    if unclosed_paren and ")" in nxt:
                        title = f"{title} {nxt}"
                        i += 1
                    elif (
                        roman_m
                        and title.isupper()
                        and all_caps_cont_re.match(nxt)
                        and nxt.isupper()
                        and not roman_re.match(nxt)
                        and not letter_sub_re.match(nxt)
                        and not _is_valid_unnumbered_heading(nxt)
                    ):
                        title = f"{title} {nxt}"
                        i += 1

            # Drop trailing orphan punctuation after merge check
            if title[-1] not in ".,;:":
                sections.append({"line": i + 1, "level": matched_level, "title": title})
        i += 1

    return sections[:80]


def _extract_pymupdf_notation_table(doc: Any) -> list[dict[str, str]]:
    """Geometrically extract a Symbol/Definition notation table from PyMuPDF pages."""
    for page in doc:
        page_text = page.get_text("text") or ""
        if not _NOTATION_TITLE_RE.search(page_text):
            continue

        width = float(page.rect.width)
        mid = width / 2.0
        gutter_tol = min(28.0, width * 0.045)

        lines: list[tuple[float, float, float, float, str]] = []
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            for ln in block.get("lines", []):
                txt = clean_whitespace("".join(sp.get("text", "") for sp in ln.get("spans", [])))
                if not txt:
                    continue
                bb = ln["bbox"]
                lines.append((float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3]), txt))

        header_pair: tuple[tuple[float, float, float, float, str], tuple[float, float, float, float, str]] | None = None
        for idx, a in enumerate(lines):
            if not _NOTATION_LEFT_HDR_RE.match(a[4].strip()):
                continue
            for b in lines:
                if b is a or not _NOTATION_RIGHT_HDR_RE.match(b[4].strip()):
                    continue
                if abs(a[1] - b[1]) <= 4.0 and b[0] > a[2] + 4.0:
                    header_pair = (a, b)
                    break
            if header_pair is not None:
                break

        if header_pair is None:
            continue

        hdr_l, hdr_r = header_pair
        sym_x0, def_x0 = hdr_l[0], hdr_r[0]
        header_y1 = max(hdr_l[3], hdr_r[3])
        if def_x0 < mid:
            col_max_x = mid + gutter_tol
        elif sym_x0 >= mid - gutter_tol:
            col_max_x = width + 10.0
        else:
            col_max_x = width + 10.0

        below = [
            ln for ln in lines
            if ln[1] > header_y1 - 1.0
            and ln[0] >= sym_x0 - 12.0
            and ln[2] <= col_max_x
        ]
        below.sort(key=lambda ln: (round(ln[1], 1), round(ln[0], 1)))

        table_lines: list[tuple[float, float, float, float, str]] = []
        last_y1 = header_y1
        for ln in below:
            x0, y0, x1, y1, txt = ln
            # Stop if prose resumes across both symbol and definition columns
            if x0 < def_x0 - 12.0 and x1 > def_x0 + 25.0:
                break
            if y0 - last_y1 > 16.0:
                break
            if re.match(r"^(?:TABLE\s+[IVX\d]+|Fig\.?\s*\d+|[IVX]+\.\s+[A-Z])", txt):
                break
            table_lines.append(ln)
            last_y1 = max(last_y1, y1)

        def_lines = [ln for ln in table_lines if ln[0] >= def_x0 - 6.0]
        sym_frags = [ln for ln in table_lines if ln[2] <= def_x0 - 1.0]
        def_lines.sort(key=lambda ln: (round(ln[1], 1), round(ln[0], 1)))

        def _join_sym_frags(frags: list[tuple[float, float, float, float, str]]) -> str:
            frags_sorted = sorted(frags, key=lambda f: (round(f[0], 1), round(f[1], 1)))
            out: list[str] = []
            for f in frags_sorted:
                tok = f[4].strip()
                if not tok:
                    continue
                if out and (tok.startswith(",") or tok.startswith(")") or out[-1].endswith("(")):
                    out[-1] = out[-1] + tok
                elif out and len(tok) == 1 and tok.islower() and out[-1][-1].isalnum():
                    out[-1] = f"{out[-1]}_{tok}"
                else:
                    out.append(tok)
            return " ".join(out).strip()

        assigned: list[list[tuple[float, float, float, float, str]]] = [[] for _ in def_lines]
        for sf in sym_frags:
            yc_s = (sf[1] + sf[3]) / 2.0
            best_idx = -1
            best_dist = 999.0
            for d_idx, dl in enumerate(def_lines):
                yc_d = (dl[1] + dl[3]) / 2.0
                dist = abs(yc_s - yc_d)
                if dist < best_dist and dist <= 6.5:
                    best_dist = dist
                    best_idx = d_idx
            if best_idx >= 0:
                assigned[best_idx].append(sf)

        rows: list[dict[str, str]] = []
        prev_def_y1: float | None = None
        for d_idx, dl in enumerate(def_lines):
            sym_text = _join_sym_frags(assigned[d_idx])
            def_text = _clean_cell_text(dl[4])
            if not sym_text and rows and prev_def_y1 is not None and dl[1] - prev_def_y1 <= 5.0:
                rows[-1]["definition"] = _clean_cell_text(rows[-1]["definition"] + " " + def_text)
            elif sym_text and def_text:
                rows.append({"symbol": sym_text, "definition": def_text})
            prev_def_y1 = dl[3]

        if rows:
            return rows[:60]

    return []


def extract_notation_table_from_text(text: str) -> list[dict[str, str]]:
    """Fallback plain-text extractor for Symbol/Definition notation blocks."""
    m = _NOTATION_TITLE_RE.search(text)
    if not m:
        return []
    tail = text[m.start() : m.start() + 3000]
    lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
    rows: list[dict[str, str]] = []

    hdr_idx = -1
    for idx, ln in enumerate(lines[:10]):
        if _NOTATION_LEFT_HDR_RE.match(ln) or re.match(r"(?i)^(?:symbols?|notation)\s*[:|\t]\s*(?:definitions?|meanings?|descriptions?)", ln):
            hdr_idx = idx
            break
    if hdr_idx < 0:
        return []

    start = hdr_idx + 1
    if start < len(lines) and _NOTATION_RIGHT_HDR_RE.match(lines[start]):
        start += 1

    for ln in lines[start : start + 40]:
        if re.match(r"^(?:[IVX]+\.\s+[A-Z]|TABLE\s+[IVX\d]+|Fig\.?\s*\d+)", ln):
            break
        sep_m = re.match(r"^([^:|]{1,40})\s*[:|]\s*(.{5,180})$", ln)
        if sep_m:
            sym = _clean_cell_text(sep_m.group(1))
            defn = _clean_cell_text(sep_m.group(2))
            if sym and defn:
                rows.append({"symbol": sym, "definition": defn})
    return rows[:60]


def _extract_docx_notation_table(tables: list[dict[str, Any]]) -> list[dict[str, str]]:
    for tbl in tables:
        rows = tbl.get("rows", [])
        if len(rows) < 2 or len(rows[0]) < 2:
            continue
        if _NOTATION_LEFT_HDR_RE.match(rows[0][0].strip()) and _NOTATION_RIGHT_HDR_RE.match(rows[0][1].strip()):
            extracted: list[dict[str, str]] = []
            for r in rows[1:]:
                if len(r) >= 2 and r[0].strip() and r[1].strip():
                    extracted.append({"symbol": _clean_cell_text(r[0]), "definition": _clean_cell_text(r[1])})
            if extracted:
                return extracted[:60]
    return []


def _extract_tex_notation_table(merged_tex: str) -> list[dict[str, str]]:
    tabular_re = re.compile(r"\\begin\{tabular\*?\}(?:\[[^\]]*\])?(?:\{[^}]*\})?(?:\{[^}]*\})?(.*?)\\end\{tabular\*?\}", re.DOTALL)
    for m in tabular_re.finditer(merged_tex):
        body = m.group(1)
        body = re.sub(r"\\(?:toprule|midrule|bottomrule|hline|cline\{[^}]*\})", "", body)
        raw_rows = re.split(r"\\\\(?:\[[^\]]*\])?", body)
        parsed_rows: list[list[str]] = []
        for rr in raw_rows:
            cleaned = clean_whitespace(rr)
            if not cleaned:
                continue
            cells = [_clean_cell_text(_strip_tex_inline_commands(c)) for c in re.split(r"(?<!\\)&", cleaned)]
            if len(cells) >= 2:
                parsed_rows.append(cells)
        if len(parsed_rows) >= 2:
            h0 = parsed_rows[0][0].strip().strip("$")
            h1 = parsed_rows[0][1].strip().strip("$")
            if _NOTATION_LEFT_HDR_RE.match(h0) and _NOTATION_RIGHT_HDR_RE.match(h1):
                extracted = [
                    {"symbol": r[0], "definition": r[1]}
                    for r in parsed_rows[1:]
                    if r[0].strip() and r[1].strip()
                ]
                if extracted:
                    return extracted[:60]
    return []


def _split_line_across_gutter(
    line: dict[str, Any], mid: float, gutter_tol: float
) -> list[tuple[tuple[float, float, float, float], str, str]]:
    """Split a PyMuPDF line dict across the center gutter if spans show a clear gap."""
    raw_spans = [sp for sp in line.get("spans", []) if sp.get("text", "").strip()]
    if not raw_spans:
        return []
    spans = sorted(raw_spans, key=lambda sp: sp["bbox"][0])

    def _seg_info(seg_spans: list[dict[str, Any]]) -> tuple[tuple[float, float, float, float], str, str]:
        x0 = min(sp["bbox"][0] for sp in seg_spans)
        y0 = min(sp["bbox"][1] for sp in seg_spans)
        x1 = max(sp["bbox"][2] for sp in seg_spans)
        y1 = max(sp["bbox"][3] for sp in seg_spans)
        parts: list[str] = []
        prev_x1: float | None = None
        for sp in seg_spans:
            t = sp.get("text", "")
            if prev_x1 is not None and sp["bbox"][0] - prev_x1 > 1.5 and parts and not parts[-1].endswith(" ") and not t.startswith(" "):
                parts.append(" ")
            parts.append(t)
            prev_x1 = sp["bbox"][2]
        txt = re.sub(r"[ \t]+", " ", "".join(parts)).strip()
        if x0 >= mid:
            col = "right"
        elif x1 <= mid:
            col = "left"
        elif x1 <= mid + gutter_tol:
            col = "left"
        elif x0 >= mid - gutter_tol:
            col = "right"
        else:
            col = "full"
        return ((x0, y0, x1, y1), col, txt)

    lx0 = min(sp["bbox"][0] for sp in spans)
    lx1 = max(sp["bbox"][2] for sp in spans)
    if lx0 < mid - gutter_tol and lx1 > mid + gutter_tol and len(spans) >= 2:
        for i in range(len(spans) - 1):
            left_end = spans[i]["bbox"][2]
            right_start = spans[i + 1]["bbox"][0]
            gap = right_start - left_end
            if gap >= 12.0 and left_end <= mid + gutter_tol and right_start >= mid - gutter_tol:
                left_seg = _seg_info(spans[: i + 1])
                right_seg = _seg_info(spans[i + 1 :])
                # Ensure clean split into left/right segments
                return [
                    (left_seg[0], "left", left_seg[2]),
                    (right_seg[0], "right", right_seg[2]),
                ]

    return [_seg_info(spans)]


_MARGIN_TAG_RE = re.compile(r"^(?:\(\d+(?:\.\d+)*[a-z]?\)|\d{1,4})$")


def _is_margin_tag(text: str, bbox_width: float, page_width: float) -> bool:
    s = text.strip()
    if not s:
        return True
    if _MARGIN_TAG_RE.match(s):
        return True
    return len(s) <= 4 and bbox_width < 0.08 * page_width


def _is_two_column_page(
    page_dict: dict[str, Any], width: float, mid: float, gutter_tol: float
) -> bool:
    """Return True only when substantive left and right text columns overlap vertically."""
    left_segs: list[tuple[float, float, float, float, str]] = []
    right_segs: list[tuple[float, float, float, float, str]] = []

    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for bbox, col, txt in _split_line_across_gutter(line, mid, gutter_tol):
                if not txt:
                    continue
                bw = bbox[2] - bbox[0]
                if _is_margin_tag(txt, bw, width) or len(txt) < 6:
                    continue
                if col == "left" and bbox[0] < mid - 0.12 * width:
                    left_segs.append((bbox[0], bbox[1], bbox[2], bbox[3], txt))
                elif col == "right" and bbox[2] > mid + 0.12 * width:
                    right_segs.append((bbox[0], bbox[1], bbox[2], bbox[3], txt))

    if len(left_segs) < 2 or len(right_segs) < 2:
        return False
    if sum(len(s[4]) for s in left_segs) < 25 or sum(len(s[4]) for s in right_segs) < 25:
        return False

    min_y0_l = min(s[1] for s in left_segs)
    max_y1_l = max(s[3] for s in left_segs)
    min_y0_r = min(s[1] for s in right_segs)
    max_y1_r = max(s[3] for s in right_segs)
    if max(min_y0_l, min_y0_r) >= min(max_y1_l, max_y1_r):
        return False

    overlap_rows = sum(
        1 for ls in left_segs
        if any(max(ls[1], rs[1]) < min(ls[3], rs[3]) for rs in right_segs)
    )
    return overlap_rows >= 2


def _extract_single_column_page_text(page_dict: dict[str, Any]) -> str:
    """Extract single-column text in strict vertical reading order, keeping baseline pairs together."""
    items: list[tuple[float, float, float, float, str]] = []
    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = [sp for sp in line.get("spans", []) if sp.get("text", "").strip()]
            if not spans:
                continue
            spans.sort(key=lambda sp: sp["bbox"][0])
            x0 = min(sp["bbox"][0] for sp in spans)
            y0 = min(sp["bbox"][1] for sp in spans)
            x1 = max(sp["bbox"][2] for sp in spans)
            y1 = max(sp["bbox"][3] for sp in spans)
            parts: list[str] = []
            prev_x1: float | None = None
            for sp in spans:
                t = sp.get("text", "")
                if prev_x1 is not None and sp["bbox"][0] - prev_x1 > 1.5 and parts and not parts[-1].endswith(" ") and not t.startswith(" "):
                    parts.append(" ")
                parts.append(t)
                prev_x1 = sp["bbox"][2]
            txt = re.sub(r"[ \t]+", " ", "".join(parts)).strip()
            if txt:
                items.append((x0, y0, x1, y1, txt))

    if not items:
        return ""

    items.sort(key=lambda it: ((it[1] + it[3]) / 2.0, it[0]))
    row_groups: list[list[Any]] = []
    for it in items:
        yc = (it[1] + it[3]) / 2.0
        if row_groups and abs(yc - row_groups[-1][0]) <= 4.0:
            row_groups[-1][1].append(it)
        else:
            row_groups.append([yc, [it]])

    out_lines: list[str] = []
    for _, grp in row_groups:
        grp.sort(key=lambda it: it[0])
        out_lines.append(" ".join(it[4] for it in grp))
    return clean_whitespace("\n".join(out_lines))


def _render_pymupdf_figures(
    doc: Any, pages: list[dict[str, Any]], out_dir: Path, dpi: int = 150
) -> list[dict[str, Any]]:
    """Render each PDF page containing Figure/Fig. captions to PNG once (deduplicated per page)."""
    fig_cap_re = re.compile(
        r"(?im)^((Figure|Fig\.?|图)\s*(\d+[A-Za-z]?)\s*[:.\-—–：]\s*.{3,300})$"
    )
    rendered_figures: list[dict[str, Any]] = []
    rendered_pages: dict[int, Path] = {}
    figures_dir = out_dir / "figures"

    for p in pages:
        pno = int(p["page"])
        seen_labels: set[str] = set()
        for m in fig_cap_re.finditer(p["text"]):
            prefix = m.group(2).strip()
            num_tok = m.group(3).strip()
            label = f"{prefix} {num_tok}"
            label_key = re.sub(r"\s+", " ", label.lower())
            if label_key in seen_labels:
                continue
            seen_labels.add(label_key)

            if pno not in rendered_pages:
                figures_dir.mkdir(parents=True, exist_ok=True)
                img_path = figures_dir / f"page_{pno}.png"
                pix = doc[pno - 1].get_pixmap(dpi=dpi)
                pix.save(str(img_path))
                rendered_pages[pno] = img_path

            rendered_figures.append(
                {
                    "figure_label": label,
                    "page": pno,
                    "caption": clean_whitespace(m.group(1))[:300],
                    "image_path": str(rendered_pages[pno]),
                }
            )

    return rendered_figures


def _extract_pymupdf_page_text(page: Any) -> str:
    """Extract text from a PyMuPDF page, enabling column splitting only on true two-column pages."""
    rect = page.rect
    width = float(rect.width)
    mid = width / 2.0
    gutter_tol = min(28.0, width * 0.045)

    page_dict = page.get_text("dict")
    if not _is_two_column_page(page_dict, width, mid, gutter_tol):
        return _extract_single_column_page_text(page_dict)

    full_units: list[tuple[tuple[float, float, float, float], str]] = []
    side_units: list[tuple[tuple[float, float, float, float], str, str]] = []  # (bbox, side, text)

    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        lines = block.get("lines", [])
        if not lines:
            continue

        line_segments: list[list[tuple[tuple[float, float, float, float], str, str]]] = []
        for line in lines:
            segs = _split_line_across_gutter(line, mid, gutter_tol)
            if not segs:
                continue
            line_segments.append(segs)

        if not line_segments:
            continue

        # If a block groups side-by-side lines at the same vertical band (common in PyMuPDF
        # when left and right columns sit close together), assign them by x0 relative to mid
        # instead of letting a slightly overhanging left line force the whole block to "full".
        if len(line_segments) >= 2:
            flat = [s for segs in line_segments for s in segs]
            has_left_start = any(s[0][0] < mid - gutter_tol for s in flat)
            has_right_start = any(s[0][0] >= mid - gutter_tol for s in flat)
            if has_left_start and has_right_start:
                reclassified: list[list[tuple[tuple[float, float, float, float], str, str]]] = []
                for segs in line_segments:
                    new_segs = []
                    for bbox, col, txt in segs:
                        if col == "full":
                            lx0, ly0, lx1, ly1 = bbox
                            # Check if another segment in the same block starts on the opposite side
                            same_row_other = any(
                                o[0] != bbox
                                and max(ly0, o[0][1]) < min(ly1, o[0][3])
                                and (o[0][0] >= mid - gutter_tol or o[0][2] <= mid + gutter_tol)
                                for o in flat
                            )
                            if same_row_other and lx0 < mid - gutter_tol:
                                col = "left"
                            elif same_row_other and lx0 >= mid - gutter_tol:
                                col = "right"
                        new_segs.append((bbox, col, txt))
                    reclassified.append(new_segs)
                line_segments = reclassified

        has_full_line = any(col == "full" for segs in line_segments for _, col, _ in segs)

        if has_full_line:
            joined_lines: list[str] = []
            for segs in line_segments:
                txt = " ".join(s[2] for s in segs if s[2]).strip()
                if txt:
                    joined_lines.append(txt)
            if joined_lines:
                bb = block.get("bbox", (0.0, 0.0, 0.0, 0.0))
                full_units.append(((float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])), "\n".join(joined_lines)))
        else:
            left_segs = [s for segs in line_segments for s in segs if s[1] == "left" and s[2]]
            right_segs = [s for segs in line_segments for s in segs if s[1] == "right" and s[2]]
            for side_name, seg_list in (("left", left_segs), ("right", right_segs)):
                if not seg_list:
                    continue
                seg_list.sort(key=lambda s: (round(s[0][1], 1), round(s[0][0], 1)))
                x0 = min(s[0][0] for s in seg_list)
                y0 = min(s[0][1] for s in seg_list)
                x1 = max(s[0][2] for s in seg_list)
                y1 = max(s[0][3] for s in seg_list)
                txt = "\n".join(s[2] for s in seg_list)
                side_units.append(((x0, y0, x1, y1), side_name, txt))

    full_units.sort(key=lambda u: (round(u[0][1], 1), round(u[0][0], 1)))

    # Partition side units into vertical bands separated by full-width units.
    num_bands = len(full_units) + 1
    bands: list[list[tuple[tuple[float, float, float, float], str, str]]] = [[] for _ in range(num_bands)]
    for unit in side_units:
        yc = (unit[0][1] + unit[0][3]) / 2.0
        band_idx = len(full_units)
        for k, f_unit in enumerate(full_units):
            if yc < f_unit[0][1]:
                band_idx = k
                break
        bands[band_idx].append(unit)

    output_parts: list[str] = []
    for k in range(num_bands):
        band = bands[k]
        if band:
            left_u = [u for u in band if u[1] == "left"]
            right_u = [u for u in band if u[1] == "right"]
            is_two_col = False
            if left_u and right_u:
                has_sub_l = any(not _is_margin_tag(u[2], u[0][2] - u[0][0], width) for u in left_u)
                has_sub_r = any(not _is_margin_tag(u[2], u[0][2] - u[0][0], width) for u in right_u)
                if has_sub_l and has_sub_r:
                    min_y0_l = min(u[0][1] for u in left_u)
                    max_y1_l = max(u[0][3] for u in left_u)
                    min_y0_r = min(u[0][1] for u in right_u)
                    max_y1_r = max(u[0][3] for u in right_u)
                    if max(min_y0_l, min_y0_r) < min(max_y1_l, max_y1_r):
                        is_two_col = True

            if is_two_col:
                left_u.sort(key=lambda u: (round(u[0][1], 1), round(u[0][0], 1)))
                right_u.sort(key=lambda u: (round(u[0][1], 1), round(u[0][0], 1)))
                output_parts.extend(u[2] for u in left_u)
                output_parts.extend(u[2] for u in right_u)
            else:
                band_sorted = sorted(left_u + right_u, key=lambda u: (round(u[0][1], 1), round(u[0][0], 1)))
                output_parts.extend(u[2] for u in band_sorted)

        if k < len(full_units):
            output_parts.append(full_units[k][1])

    return clean_whitespace("\n".join(output_parts))


def parse_pdf(
    file_path: Path,
    render_figures: bool = False,
    figure_out_dir: Path | None = None,
    figure_dpi: int = 150,
) -> dict[str, Any]:
    pages: list[dict[str, Any]] = []
    extractor = None
    title = ""
    parse_errors: list[str] = []
    rendered_figures: list[dict[str, Any]] = []

    # 1. Try PyMuPDF
    fitz = _import_pymupdf()

    if fitz is not None:
        try:
            extracted_pages: list[dict[str, Any]] = []
            with fitz.open(str(file_path)) as doc:
                for i, page in enumerate(doc, start=1):
                    extracted_pages.append({"page": i, "text": _extract_pymupdf_page_text(page)})
                meta = doc.metadata or {}
                title = (meta.get("title") or "").strip()
                notation_table = _extract_pymupdf_notation_table(doc)
                pdf_tables = _extract_pymupdf_tables(doc)
                pdf_algorithms = _extract_pymupdf_algorithms(doc)
                if render_figures and figure_out_dir is not None:
                    tmp_words, tmp_comps = _build_pdf_word_lexicon([p["text"] for p in extracted_pages])
                    dehyph_pages = [
                        {
                            "page": p["page"],
                            "text": dehyphenate_pdf_text(p["text"], tmp_words, tmp_comps),
                        }
                        for p in extracted_pages
                    ]
                    rendered_figures = _render_pymupdf_figures(doc, dehyph_pages, figure_out_dir, dpi=figure_dpi)
            pages = extracted_pages
            extractor = "pymupdf"
        except Exception as exc:
            notation_table = []
            pdf_tables = []
            pdf_algorithms = []
            rendered_figures = []
            parse_errors.append(f"pymupdf: {exc}")
    else:
        notation_table = []
        pdf_tables = []
        pdf_algorithms = []

    # 2. Fallback to pypdf / PyPDF2
    if extractor is None:
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
            except ImportError:
                continue
            try:
                extracted_pages = []
                reader = mod.PdfReader(str(file_path))
                for i, page in enumerate(reader.pages, start=1):
                    extracted_pages.append({"page": i, "text": clean_whitespace(page.extract_text() or "")})
                meta = reader.metadata or {}
                title = str(getattr(meta, "title", "") or meta.get("/Title", "") or "").strip()
                pages = extracted_pages
                extractor = mod_name
                break
            except Exception as exc:
                parse_errors.append(f"{mod_name}: {exc}")

    # 3. Fallback to pdftotext CLI
    if extractor is None and shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-enc", "UTF-8", str(file_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if proc.returncode == 0:
                extracted_pages = []
                raw_pages = proc.stdout.split("\x0c")
                for i, ptxt in enumerate(raw_pages, start=1):
                    if ptxt.strip() or i < len(raw_pages):
                        extracted_pages.append({"page": i, "text": clean_whitespace(ptxt)})
                if not extracted_pages:
                    extracted_pages = [{"page": 1, "text": ""}]
                pages = extracted_pages
                extractor = "pdftotext"
            else:
                stderr = (proc.stderr or "").strip()
                parse_errors.append(f"pdftotext: exit {proc.returncode} {stderr}".strip())
        except Exception as exc:
            parse_errors.append(f"pdftotext: {exc}")

    if extractor is None:
        if parse_errors:
            return {
                "status": "error",
                "format": "pdf",
                "error": f"Failed to parse PDF file: {'; '.join(parse_errors)}",
            }
        return {
            "status": "error",
            "format": "pdf",
            "error": "No PDF parser available (install pymupdf, pypdf, or poppler pdftotext).",
        }

    if len(pages) == 0:
        return {
            "status": "error",
            "format": "pdf",
            "error": "PDF contains no extractable pages.",
        }

    # Two-pass IEEE dehyphenation across extracted PDF pages
    unhyphenated_words, hyphenated_compounds = _build_pdf_word_lexicon([p["text"] for p in pages])
    pages = [
        {
            "page": p["page"],
            "text": dehyphenate_pdf_text(p["text"], unhyphenated_words, hyphenated_compounds),
        }
        for p in pages
    ]

    full_text = "\n\n".join(f"[Page {p['page']}]\n{p['text']}" for p in pages if p["text"])
    if not notation_table:
        notation_table = extract_notation_table_from_text(full_text)
    total_chars = sum(len(p["text"]) for p in pages)
    page_count = max(len(pages), 1)
    chars_per_page = total_chars / page_count

    low_text_pages = [
        p["page"] for p in pages if len(re.sub(r"[\s\ufffd\x00-\x1f]+", "", p["text"])) < 50
    ]
    non_ws_chars = sum(len(re.sub(r"\s+", "", p["text"])) for p in pages)
    replacement_chars = sum(p["text"].count("\ufffd") for p in pages)
    garbled_ratio = (replacement_chars / non_ws_chars) if non_ws_chars > 0 else 0.0

    needs_ocr = (
        chars_per_page < 120
        or (len(pages) >= 3 and (len(low_text_pages) / len(pages)) > 0.5)
        or (total_chars > 0 and garbled_ratio > 0.3)
    )
    status = "needs_ocr" if needs_ocr else "ok"

    if not title and pages:
        page0_lines = [ln.strip() for ln in pages[0]["text"].splitlines() if ln.strip()]
        long_lines = [ln for ln in page0_lines if len(ln) > 8]
        title = (long_lines[0] if long_lines else (page0_lines[0] if page0_lines else file_path.stem))[:180]

    abstract = ""
    abs_match = re.search(
        r"(?is)\babstract\b\s*[:.\-—–：]?\s*(.{30,2500}?)(?:\n\s*(?:(?:\d+|[IVX]+)\.?\s+introduction|introduction|keywords|key words|index terms)\b)",
        full_text,
    )
    if abs_match:
        abstract = clean_whitespace(abs_match.group(1))

    return {
        "status": status,
        "format": "pdf",
        "extractor": extractor,
        "file_name": file_path.name,
        "title": title or file_path.stem,
        "page_count": len(pages),
        "word_count": len(full_text.split()),
        "chars_per_page": round(chars_per_page, 1),
        "low_text_pages": low_text_pages,
        "abstract": abstract,
        "sections": extract_sections_from_plain_text(full_text),
        "captions": extract_captions_from_text(full_text),
        "tables": pdf_tables,
        "algorithms": pdf_algorithms,
        "notation_table": notation_table,
        "rendered_figures": rendered_figures,
        "equations": [],
        "missing_includes": [],
        "full_text": full_text,
    }


def _extract_docx_xml_para_text(p_elem: ET.Element, w_ns: str) -> str:
    parts: list[str] = []
    t_tag = f"{{{w_ns}}}t"
    tab_tag = f"{{{w_ns}}}tab"
    br_tag = f"{{{w_ns}}}br"
    for node in p_elem.iter():
        if node.tag == t_tag and node.text:
            parts.append(node.text)
        elif node.tag == tab_tag:
            parts.append(" ")
        elif node.tag == br_tag:
            parts.append("\n")
    return clean_whitespace("".join(parts))


def _walk_docx_body_children(
    container: ET.Element,
    ns: dict[str, str],
    paragraphs: list[str],
    sections: list[dict[str, Any]],
    tables: list[dict[str, Any]],
    tables_preview: list[str],
    title_ref: list[str],
) -> None:
    w_ns = ns["w"]
    p_tag = f"{{{w_ns}}}p"
    tbl_tag = f"{{{w_ns}}}tbl"
    sdt_tag = f"{{{w_ns}}}sdt"
    sdt_content_tag = f"{{{w_ns}}}sdtContent"
    tr_tag = f"{{{w_ns}}}tr"
    tc_tag = f"{{{w_ns}}}tc"

    for child in list(container):
        if child.tag == p_tag:
            txt = _extract_docx_xml_para_text(child, w_ns)
            if not txt:
                continue
            pstyle = child.find("./w:pPr/w:pStyle", ns)
            style_val = pstyle.attrib.get(f"{{{w_ns}}}val", "") if pstyle is not None else ""
            paragraphs.append(txt)
            if "heading" in style_val.lower() or style_val.lower() == "title":
                sections.append({"line": len(paragraphs), "style": style_val, "title": txt})
                if not title_ref[0] and style_val.lower() == "title":
                    title_ref[0] = txt
        elif child.tag == tbl_tag:
            table_rows: list[list[str]] = []
            for tr in child.findall(f"./{tr_tag}")[:500]:
                row_cells: list[str] = []
                for tc in tr.findall(f"./{tc_tag}"):
                    cell_paras = [
                        _extract_docx_xml_para_text(cp, w_ns)
                        for cp in tc.findall(f".//{p_tag}")
                    ]
                    cell_txt = _clean_cell_text(" ".join(cp for cp in cell_paras if cp))
                    row_cells.append(cell_txt)
                if any(c for c in row_cells) or row_cells:
                    table_rows.append(row_cells)
            if table_rows:
                t_idx = len(tables) + 1
                tables.append({"table_index": t_idx, "rows": table_rows})
                rows_txt = [" | ".join(r) for r in table_rows]
                tables_preview.append(f"[Table {t_idx}]\n" + "\n".join(rows_txt))
        elif child.tag == sdt_tag:
            content = child.find(f"./{sdt_content_tag}")
            if content is not None:
                _walk_docx_body_children(content, ns, paragraphs, sections, tables, tables_preview, title_ref)


def parse_docx(file_path: Path) -> dict[str, Any]:
    paragraphs: list[str] = []
    sections: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    tables_preview: list[str] = []
    title = ""
    extractor = None

    # 1. Try python-docx
    try:
        import docx  # type: ignore
    except ImportError:
        docx = None

    if docx is not None:
        try:
            local_paragraphs: list[str] = []
            local_sections: list[dict[str, Any]] = []
            local_tables: list[dict[str, Any]] = []
            local_tables_preview: list[str] = []
            doc = docx.Document(str(file_path))
            local_title = (doc.core_properties.title or "").strip()
            for idx, p in enumerate(doc.paragraphs, start=1):
                txt = clean_whitespace(p.text)
                if not txt:
                    continue
                style_name = (p.style.name if p.style else "") or ""
                if style_name.lower().startswith("heading") or style_name.lower() == "title":
                    local_sections.append({"line": idx, "style": style_name, "title": txt})
                    if not local_title and style_name.lower() == "title":
                        local_title = txt
                local_paragraphs.append(txt)

            for t_idx, table in enumerate(doc.tables, start=1):
                table_rows: list[list[str]] = []
                for row in table.rows[:500]:
                    cells: list[str] = []
                    prev_tc = None
                    for c in row.cells:
                        tc = getattr(c, "_tc", None)
                        if tc is not None and tc is prev_tc:
                            continue
                        prev_tc = tc
                        cells.append(_clean_cell_text(c.text))
                    table_rows.append(cells)
                if table_rows:
                    local_tables.append({"table_index": t_idx, "rows": table_rows})
                    rows_txt = [" | ".join(r) for r in table_rows]
                    local_tables_preview.append(f"[Table {t_idx}]\n" + "\n".join(rows_txt))

            paragraphs = local_paragraphs
            sections = local_sections
            tables = local_tables
            tables_preview = local_tables_preview
            title = local_title
            extractor = "python-docx"
        except Exception:
            pass

    # 2. Pure-stdlib XML fallback
    if extractor is None:
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                xml_bytes = zf.read("word/document.xml")
                local_title = ""
                if "docProps/core.xml" in zf.namelist():
                    try:
                        core_root = ET.fromstring(zf.read("docProps/core.xml"))
                        dc_title = core_root.find(".//{http://purl.org/dc/elements/1.1/}title")
                        if dc_title is not None and dc_title.text:
                            local_title = dc_title.text.strip()
                    except Exception:
                        pass

            root = ET.fromstring(xml_bytes)
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            body = root.find("./w:body", ns)
            if body is None:
                raise ValueError("Missing w:body in word/document.xml")

            local_paragraphs = []
            local_sections = []
            local_tables = []
            local_tables_preview = []
            title_ref = [local_title]
            _walk_docx_body_children(
                body, ns, local_paragraphs, local_sections, local_tables, local_tables_preview, title_ref
            )

            paragraphs = local_paragraphs
            sections = local_sections
            tables = local_tables
            tables_preview = local_tables_preview
            title = title_ref[0]
            extractor = "stdlib-xml"
        except Exception as exc:
            return {
                "status": "error",
                "format": "docx",
                "error": f"Failed to parse .docx file: {exc}",
            }

    parts: list[str] = []
    if paragraphs:
        parts.append("\n\n".join(paragraphs))
    if tables_preview:
        parts.append("\n\n".join(tables_preview))
    full_text = "\n\n".join(parts)

    if not title and paragraphs:
        title = paragraphs[0][:180]
    if not sections:
        sections = extract_sections_from_plain_text(full_text)

    abstract = ""
    abs_match = re.search(
        r"(?is)\babstract\b\s*[:.\-—–：]?\s*(?:\n+)?(.{20,2500}?)(?:\n\n|\n\s*(?:\d+|[IVX]+)\.?\s+[A-Z]|\b1[\.\s]+introduction\b)",
        full_text,
    )
    if abs_match:
        abstract = clean_whitespace(abs_match.group(1))

    docx_has_text = bool(full_text.strip())
    docx_res = {
        "status": "ok" if docx_has_text else "error",
        "format": "docx",
        "extractor": extractor,
        "file_name": file_path.name,
        "title": title or file_path.stem,
        "page_count": None,
        "word_count": len(full_text.split()),
        "chars_per_page": None,
        "abstract": abstract,
        "sections": sections[:50],
        "captions": extract_captions_from_text(full_text),
        "tables": tables,
        "algorithms": _extract_docx_algorithms(paragraphs),
        "notation_table": _extract_docx_notation_table(tables),
        "rendered_figures": [],
        "equations": [],
        "missing_includes": [],
        "full_text": full_text,
    }
    if not docx_has_text:
        docx_res["error"] = "No readable text found in DOCX file."
    return docx_res


def strip_tex_comments(tex: str) -> str:
    cleaned_lines = []
    for line in tex.splitlines():
        # Strip unescaped % comments while preserving escaped backslashes (e.g. \\% -> \\)
        cleaned = re.sub(r"(?<!\\)((?:\\\\)*)%.*$", r"\1", line)
        cleaned_lines.append(cleaned)
    return "\n".join(cleaned_lines)


def _extract_braced(text: str, open_brace_idx: int) -> tuple[str, int] | None:
    """Return (inner_content, close_brace_idx) for a balanced {...} block starting at open_brace_idx."""
    if open_brace_idx >= len(text) or text[open_brace_idx] != "{":
        return None
    depth = 0
    i = open_brace_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace_idx + 1 : i], i
        i += 1
    return None


def _strip_tex_inline_commands(text: str) -> str:
    pat = re.compile(r"\\(?:textbf|emph|textit|texttt|textrm|underline|textsc|text)\{([^{}]*)\}")
    prev = None
    cur = text
    while cur != prev:
        prev = cur
        cur = pat.sub(r"\1", cur)
    return cur


def _extract_tex_command_args(text: str, pattern: re.Pattern[str]) -> list[tuple[re.Match[str], str]]:
    """Find matches of pattern ending immediately before an opening '{' and return (match, balanced_arg)."""
    results: list[tuple[re.Match[str], str]] = []
    pos = 0
    while True:
        m = pattern.search(text, pos)
        if not m:
            break
        brace_idx = m.end()
        extracted = _extract_braced(text, brace_idx)
        if extracted is None:
            pos = brace_idx + 1
            continue
        inner, close_idx = extracted
        results.append((m, inner))
        pos = close_idx + 1
    return results


def resolve_tex_includes(
    tex: str,
    base_dir: Path,
    visited: set[Path],
    missing: list[str],
    depth: int = 0,
    root_dir: Path | None = None,
    expansion_budget: list[int] | None = None,
) -> str:
    if depth > 8:
        return tex

    effective_root = root_dir if root_dir is not None else base_dir
    root_resolved = effective_root.resolve()
    budget = expansion_budget if expansion_budget is not None else [200]

    search_dirs: list[Path] = []
    for d in (effective_root, base_dir):
        if d not in search_dirs:
            search_dirs.append(d)

    def _replace(match: re.Match[str]) -> str:
        if budget[0] <= 0:
            return ""
        rel = match.group(2).strip()
        if not rel:
            return ""

        resolved: Path | None = None
        blocked_outside_root = False
        rel_path = Path(rel)
        if rel_path.is_absolute():
            for cand in (rel_path, rel_path.with_name(rel_path.name + ".tex")):
                try:
                    cand_resolved = cand.resolve()
                except OSError:
                    continue
                if not cand_resolved.is_relative_to(root_resolved):
                    blocked_outside_root = True
                    break
                if cand_resolved.is_file():
                    resolved = cand_resolved
                    break
        else:
            for d in search_dirs:
                for cand in (d / rel, (d / rel).with_name((d / rel).name + ".tex")):
                    try:
                        cand_resolved = cand.resolve()
                    except OSError:
                        continue
                    if not cand_resolved.is_relative_to(root_resolved):
                        blocked_outside_root = True
                        break
                    if cand_resolved.is_file():
                        resolved = cand_resolved
                        break
                if resolved is not None or blocked_outside_root:
                    break

        if resolved is None:
            if rel not in missing:
                missing.append(rel)
            if blocked_outside_root:
                return f"\n% [BLOCKED INCLUDE OUTSIDE ROOT: {rel}]\n"
            return f"\n% [MISSING INCLUDE: {rel}]\n"

        if resolved in visited:
            return ""

        budget[0] -= 1
        sub_text = strip_tex_comments(resolved.read_text(encoding="utf-8-sig", errors="replace"))
        return (
            "\n"
            + resolve_tex_includes(
                sub_text,
                resolved.parent,
                visited | {resolved},
                missing,
                depth + 1,
                root_dir=effective_root,
                expansion_budget=budget,
            )
            + "\n"
        )

    return re.sub(r"\\(input|include|subfile)\s*\{([^}]+)\}", _replace, tex)


def parse_tex(file_path: Path) -> dict[str, Any]:
    raw = file_path.read_text(encoding="utf-8-sig", errors="replace")
    no_comments = strip_tex_comments(raw)
    missing: list[str] = []
    merged = resolve_tex_includes(
        no_comments,
        file_path.parent,
        {file_path.resolve()},
        missing,
        root_dir=file_path.parent,
    )

    title_matches = _extract_tex_command_args(merged, re.compile(r"\\title(?:\[[^\]]*\])?\s*(?=\{)"))
    if title_matches:
        title = clean_whitespace(_strip_tex_inline_commands(title_matches[0][1]))
    else:
        title = file_path.stem

    abs_match = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", merged, re.DOTALL)
    abstract = clean_whitespace(abs_match.group(1)) if abs_match else ""

    sections: list[dict[str, Any]] = []
    sec_pat = re.compile(r"\\(section|subsection|subsubsection)\*?(?:\[[^\]]*\])?\s*(?=\{)")
    for m, sec_title in _extract_tex_command_args(merged, sec_pat):
        sections.append({"level": m.group(1), "title": clean_whitespace(sec_title)})

    captions: list[dict[str, str]] = []
    cap_pat = re.compile(r"\\caption(?:\[[^\]]*\])?\s*(?=\{)")
    for _, cap_raw in _extract_tex_command_args(merged, cap_pat):
        cap = clean_whitespace(cap_raw)
        if cap:
            captions.append({"type": "latex_caption", "caption": cap[:300]})

    equations: list[str] = []
    eq_patterns = [
        r"\\begin\{((?:equation|align|gather|multline|eqnarray)\*?)\}(.*?)\\end\{\1\}",
        r"\$\$(.*?)\$\$",
        r"\\\[(.*?)\\\]",
    ]
    for idx, pat in enumerate(eq_patterns):
        for m in re.finditer(pat, merged, re.DOTALL):
            eq_raw = m.group(2) if idx == 0 else m.group(1)
            eq = clean_whitespace(eq_raw)
            if eq:
                equations.append(eq[:400])

    # Extract body if \begin{document} exists
    body_match = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", merged, re.DOTALL)
    body = body_match.group(1) if body_match else merged
    full_text = clean_whitespace(body)

    tex_has_text = bool(full_text.strip())
    tex_res = {
        "status": "ok" if tex_has_text else "error",
        "format": "tex",
        "extractor": "regex-latex-parser",
        "file_name": file_path.name,
        "title": title,
        "page_count": None,
        "word_count": len(full_text.split()),
        "chars_per_page": None,
        "abstract": abstract,
        "sections": sections[:60],
        "captions": captions[:40],
        "tables": _extract_tex_tables(merged),
        "algorithms": _extract_tex_algorithms(merged),
        "notation_table": _extract_tex_notation_table(merged),
        "rendered_figures": [],
        "equations": equations[:30],
        "missing_includes": missing,
        "full_text": full_text,
    }
    if not tex_has_text:
        tex_res["error"] = "No readable text found in LaTeX file."
    return tex_res


def main() -> int:
    _configure_stdout_utf8()
    parser = argparse.ArgumentParser(description="Parse PDF, DOCX, or TEX academic papers.")
    parser.add_argument("input_file", help="Path to .pdf, .docx, or .tex file")
    parser.add_argument("--out-dir", default=".", help="Directory to write parsed_paper.json and parsed_paper.md")
    parser.add_argument(
        "--render-figures",
        action="store_true",
        help="Render PDF pages containing Figure/Fig. captions to <out-dir>/figures/page_<N>.png",
    )
    parser.add_argument(
        "--figure-dpi",
        type=int,
        default=150,
        help="DPI resolution for rendered figure pages (default: 150)",
    )
    args = parser.parse_args()

    if args.figure_dpi <= 0:
        print(json.dumps({"status": "error", "error": "--figure-dpi must be a positive integer."}, ensure_ascii=False))
        return 1

    file_path = Path(args.input_file).expanduser().resolve()
    if not file_path.is_file():
        print(json.dumps({"status": "error", "error": f"File not found: {file_path}"}, ensure_ascii=False))
        return 1

    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    ext = file_path.suffix.lower()
    if ext == ".pdf":
        result = parse_pdf(
            file_path,
            render_figures=args.render_figures,
            figure_out_dir=out_dir if args.render_figures else None,
            figure_dpi=args.figure_dpi,
        )
    elif ext == ".docx":
        result = parse_docx(file_path)
    elif ext == ".tex":
        result = parse_tex(file_path)
    else:
        print(
            json.dumps(
                {"status": "error", "error": f"Unsupported file format '{ext}'. Supported: .pdf, .docx, .tex"},
                ensure_ascii=False,
            )
        )
        return 1

    json_path = out_dir / "parsed_paper.json"
    md_path = out_dir / "parsed_paper.md"

    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        f"# {result.get('title', file_path.stem)}",
        "",
        f"- Format: `{result.get('format')}`",
        f"- Status: `{result.get('status')}`",
        f"- Word Count: `{result.get('word_count')}`",
        f"- Page Count: `{result.get('page_count')}`",
        "",
        "## Abstract",
        "",
        result.get("abstract") or "(No abstract automatically detected)",
        "",
        "## Detected Sections",
        "",
    ]
    for sec in result.get("sections", []):
        md_lines.append(f"- {sec.get('title')}")
    if result.get("notation_table"):
        md_lines.extend(["", "## Notation Table", "", "| Symbol | Definition |", "| --- | --- |"])
        for row in result["notation_table"]:
            md_lines.append(f"| {row.get('symbol', '')} | {row.get('definition', '')} |")
    if result.get("tables"):
        md_lines.extend(["", "## Extracted Tables", ""])
        for tbl in result["tables"]:
            label = tbl.get("label") or f"Table {tbl.get('table_index', '')}"
            cap = tbl.get("caption") or ""
            rows = tbl.get("rows", [])
            md_lines.append(f"### {cap or label}")
            md_lines.append(f"- Rows: `{len(rows)}`")
            if tbl.get("page") is not None:
                md_lines.append(f"- Page: `{tbl['page']}`")
            for r in rows[:3]:
                md_lines.append(f"- {' | '.join(r)}")
            for fn in tbl.get("footnotes", []):
                md_lines.append(f"- Footnote: {fn}")
            md_lines.append("")
    if result.get("algorithms"):
        md_lines.extend(["", "## Extracted Algorithms", ""])
        for alg in result["algorithms"]:
            heading = f"{alg.get('label', 'Algorithm')}: {alg.get('title', '')}".strip(": ")
            md_lines.append(f"### {heading}")
            if alg.get("page") is not None:
                md_lines.append(f"- Page: `{alg['page']}`")
            md_lines.append("```text")
            md_lines.extend(alg.get("lines", []))
            md_lines.append("```")
            md_lines.append("")
    if result.get("rendered_figures"):
        md_lines.extend(["", "## Rendered Figures", ""])
        for fig in result["rendered_figures"]:
            md_lines.append(
                f"- `{fig.get('figure_label')}` (Page {fig.get('page')}): `{fig.get('image_path')}` - {fig.get('caption')}"
            )
    md_lines.extend(["", "## Full Extracted Text", "", result.get("full_text", "")])
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    summary = {k: v for k, v in result.items() if k != "full_text"}
    summary["output_json"] = str(json_path)
    summary["output_md"] = str(md_path)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if result.get("status") in ("ok", "needs_ocr") else 1


if __name__ == "__main__":
    sys.exit(main())
