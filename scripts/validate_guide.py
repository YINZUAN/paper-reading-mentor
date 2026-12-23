#!/usr/bin/env python3
"""Validate a generated beginner paper-reading guide against enterprise quality gates."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path


REQUIRED_BLOCKS = {
    "bird_eye_map": r"(?i)(全局地图|鸟瞰|4-question|bird'?s[- ]eye|core idea|核心点子|要解决什么问题|痛点|pain point)",
    "jargon_decoder": r"(?i)(术语|前置知识|jargon|glossary|名词|prerequisites?|key terms?)",
    "method_walkthrough": r"(?i)(核心方法|方法拆解|method walkthrough|core method|formula|公式|equations?|pipeline|工作流程)",
    "evidence_and_limits": r"(?i)(实验|证据|evidence|experiments?|局限|limitations?|ablation|消融)",
    "comprehension_quiz": r"(?i)(自测|小测|思考题|quiz|check your understanding|comprehension check|self[- ]check)",
}

GROUNDING_PATTERN = re.compile(
    r"(?i)(?:\b(?:Section|Sec\.?|Table|Tab\.?|Figure|Fig\.?|Page|Algorithm)\s*\d+"
    r"|\bpp?\.\s*\d+"
    r"|\b(?:Equation|Eq\.?)\s*\(?\d+\)?"
    r"|§\s*\d+"
    r"|第\s*\d+\s*[节章页]"
    r"|(?:图|表|公式)\s*\(?\d+\)?)"
)

PLACEHOLDER_PATTERN = re.compile(
    r"(?:[\[【]\s*(?:TBD|TODO|INSERT|PLACEHOLDER|FILL\s*IN|待补充|待填|待完善|XX+)\s*[\]】]"
    r"|<[\u4e00-\u9fff][^<>\n]{0,80}>"
    r"|<\s*(?:TBD|TODO|INSERT|PLACEHOLDER|FILL\s*IN|YOUR[_ ][^<>\n]+|XX+)\s*>"
    r"|\b(?:Section|Table|Figure|Fig\.?|Tab\.?)\s+Y\b"
    r"|\bEq\.?\s*\([XY]\))",
    re.IGNORECASE,
)

SYMBOL_EXPLANATION_PATTERN = re.compile(
    r"(?i)(符号|含义|symbol|变量|代表|variables?|denotes|represents|stands for)"
)

# Soft warning thresholds for beginner readability
MAX_PASS1_NUMBERS = 4
MIN_ACRONYM_COUNT = 2

ACRONYM_WHITELIST = {
    # General computing & hardware terms
    "CPU", "GPU", "RAM", "ROM", "SSD", "HDD", "USB", "OS", "IO",
    "API", "SDK", "CLI", "GUI", "UI", "UX", "URL", "URI", "HTTP", "HTTPS",
    "HTML", "CSS", "JSON", "YAML", "XML", "SQL", "CSV", "SSH", "TCP", "UDP", "IP", "DNS",
    "AI", "ML", "DL", "IT", "ID", "QA", "OK", "VS",
    # Document formats & diagram tokens
    "PDF", "DOC", "DOCX", "TEX", "MD", "TXT", "PNG", "JPG", "JPEG", "SVG", "OCR",
    "LR", "TD", "TB", "BT", "RL",
    # Units & scales
    "KB", "MB", "GB", "PB", "KIB", "MIB", "GIB", "TIB",
    "BPS", "KBPS", "MBPS", "GBPS", "HZ", "KHZ", "MHZ", "GHZ",
    "MS", "US", "NS", "FPS", "QPS", "RPS", "TPS", "FLOPS", "GFLOPS", "TFLOPS",
    "USD", "RMB", "CNY", "EUR",
    # Academic venues & Roman numerals
    "IEEE", "ACM", "ARXIV", "DOI",
    "II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII",
    # Template / meta tokens
    "TBD", "TODO", "XX",
}

_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_DISPLAY_MATH_RE = re.compile(r"(?<!\\)\$\$[\s\S]+?(?<!\\)\$\$|\\\[[\s\S]+?\\\]")
_INLINE_PAREN_MATH_RE = re.compile(r"\\\([^\n]+?\\\)")
_INLINE_DOLLAR_MATH_RE = re.compile(
    r"(?<![\\$0-9])\$(?!\s)(?=[^$\n])(?:\\.|[^$\\\n])+?(?<!\s)\$(?![\d$])"
)
_PASS1_HEADING_RE = re.compile(
    r"(?im)^(#{1,4})\s+.*(?:全局地图|鸟瞰|4-question|bird'?s[- ]eye|pass\s*1).*$"
)
_ANY_HEADING_RE = re.compile(r"(?m)^(#{1,4})\s+.+$")
_ACRONYM_TOKEN_RE = re.compile(r"\b([A-Z][A-Z0-9]{1,9})s?\b")
_ALGORITHM_REF_RE = re.compile(r"(?i)(?:\bAlgorithm\s*\d+\b|算法\s*\d+)")
_DRY_RUN_CUE_RE = re.compile(
    r"(?i)(推演|手算|代入|示例|样例|例子|步进|dry[- ]run|trace|walkthrough|步骤\s*1|step\s*1)"
)
_TABLE_DIRECTION_CUE_RE = re.compile(
    r"(?i)(越高越好|越低越好|越大越好|越小越好|higher is better|lower is better|↑|↓|方向)"
)
_NUMERIC_CELL_RE = re.compile(r"(?:\d+\.\d+|\d+\s*%|\d+\s*(?:ms|s|GB|MB|tok|GPU-h|GPU-s)\b)")


def _has_numeric_benchmark_table(text: str) -> bool:
    """Return True if any Markdown table contains >= 2 data rows with numeric metric values."""
    lines = text.splitlines()
    i = 0
    total = len(lines)
    while i < total:
        if not lines[i].strip().startswith("|"):
            i += 1
            continue
        tbl_lines: list[str] = []
        while i < total and lines[i].strip().startswith("|"):
            tbl_lines.append(lines[i].strip())
            i += 1
        data_rows = [
            ln for idx, ln in enumerate(tbl_lines)
            if idx >= 1 and not all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in ln.strip("|").split("|") if c.strip())
        ]
        # Skip header row if separator was present at index 1
        if len(tbl_lines) >= 2 and all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in tbl_lines[1].strip("|").split("|") if c.strip()):
            data_rows = tbl_lines[2:]
        num_rows = sum(1 for ln in data_rows if _NUMERIC_CELL_RE.search(ln))
        if num_rows >= 2:
            return True
    return False


def _configure_stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _strip_code(text: str) -> str:
    no_fences = _CODE_FENCE_RE.sub("", text)
    return _INLINE_CODE_RE.sub("", no_fences)


def _strip_code_fences_and_math(text: str) -> str:
    cleaned = _CODE_FENCE_RE.sub(" ", text)
    cleaned = _DISPLAY_MATH_RE.sub(" ", cleaned)
    cleaned = _INLINE_PAREN_MATH_RE.sub(" ", cleaned)
    cleaned = _INLINE_DOLLAR_MATH_RE.sub(" ", cleaned)
    return cleaned


def _contains_math(text: str) -> bool:
    cleaned = _strip_code(text)
    if _DISPLAY_MATH_RE.search(cleaned) or _INLINE_PAREN_MATH_RE.search(cleaned):
        return True
    for m in _INLINE_DOLLAR_MATH_RE.finditer(cleaned):
        inner = m.group(0)[1:-1].strip()
        # Exclude currency ranges like "$10 to $5", "$100M to $500M", "价格$100到$200", "$10/$20".
        if re.match(r"^\d[\d,.]*(?:[kKmMbB])?(?:\s*(?:to|and|or|/|[-–—]|到|至|和)\s*)?$", inner):
            continue
        if re.match(r"^\d[\d,.]*(?:[kKmMbB])?\s+(?:to|and|or|到|至)\s+.*$", inner, re.IGNORECASE):
            continue
        return True
    return False


def _extract_pass1_section(text: str) -> str:
    m = _PASS1_HEADING_RE.search(text)
    if m:
        level = len(m.group(1))
        start = m.end()
        end = len(text)
        for hm in _ANY_HEADING_RE.finditer(text, start):
            if len(hm.group(1)) <= level:
                end = hm.start()
                break
        return text[start:end]

    # Fallback for heading-less guides
    bm = re.search(REQUIRED_BLOCKS["bird_eye_map"], text)
    if not bm:
        return ""
    jm = re.search(REQUIRED_BLOCKS["jargon_decoder"], text[bm.end() :])
    if jm:
        return text[bm.start() : bm.end() + jm.start()]
    return text[bm.start() : bm.start() + 800]


def _extract_pass1_numbers(pass1_text: str) -> list[str]:
    cleaned = _CODE_FENCE_RE.sub(" ", pass1_text)
    cleaned = re.sub(r"(?im)^\s*>\s*(?:数字配额|number\s+quota).*$", " ", cleaned)
    # Remove list numbering prefixes (e.g. "1. ", "2) ")
    cleaned = re.sub(r"(?m)^\s*(?:\d+[\.)]|\(\d+\))\s+", "", cleaned)
    # Remove grounding anchors (including slash continuations like "Section 1 / 2")
    cleaned = re.sub(
        r"(?i)\b(?:Section|Sec\.?|Table|Tab\.?|Figure|Fig\.?|Page|Algorithm|Equation|Eq\.?|pp?\.)\s*\(?\d+(?:\.\d+)*\)?(?:\s*/\s*\d+(?:\.\d+)*)*",
        " ",
        cleaned,
    )
    cleaned = re.sub(r"第\s*\d+\s*[节章页]|(?:图|表|公式)\s*\(?\d+\)?", " ", cleaned)
    cleaned = re.sub(r"§\s*\d+", " ", cleaned)
    # Remove numeric citations like [1], [2, 3], [1-4]
    cleaned = re.sub(r"\[\d+(?:\s*[-–,]\s*\d+)*\]", " ", cleaned)
    # Remove pedagogical boilerplate phrases
    cleaned = re.sub(r"(?i)\b(?:4-question|3-minute|3\s*min|pass\s*1|pass\s*2)\b|三分钟|四问|四步", " ", cleaned)
    # Remove alphanumeric identifiers/versions/percentiles like P95, L1, V1, RTX4080
    cleaned = re.sub(r"\b[A-Za-z]{1,12}\d+(?:\.\d+)*[A-Za-z]?\b", " ", cleaned)

    # Count numeric ranges (e.g. "12.5%–64.0%" or "0.8-120") as a single anchor token
    range_or_num_re = re.compile(
        r"[+\-±]?\d+(?:,\d{3})*(?:\.\d+)?%?(?:\s*[-–—~至到]\s*[+\-±]?\d+(?:,\d{3})*(?:\.\d+)?%?)?"
    )
    return [m.group(0).strip() for m in range_or_num_re.finditer(cleaned)]


def _is_acronym_defined(acr: str, full_text: str) -> bool:
    esc = re.escape(acr)

    # 1. Defined in cell 0 or cell 1 of any Markdown table (e.g. Layer 0 / Layer 1 jargon table)
    for line in full_text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) >= 2:
            if re.search(rf"\b{esc}s?\b", cells[0]) or re.search(rf"\b{esc}s?\b", cells[1]):
                return True

    # 2. Acronym followed by parenthetical explanation: e.g. HBM（高带宽显存） or SLO (Service-Level Objective)
    if re.search(rf"\b{esc}s?\s*[（(][^）)\n]{{2,80}}[）)]", full_text):
        return True

    # 3. Acronym inside parentheses after a Chinese or multi-word English explanation
    if re.search(rf"[\u4e00-\u9fff]{{2,20}}\s*[（(][^）)\n]*\b{esc}\b[^）)\n]*[）)]", full_text):
        return True
    if re.search(rf"[A-Za-z][A-Za-z\-]+(?:\s+[A-Za-z\-]+){{1,6}}\s*[（(][^）)\n]*\b{esc}\b[^）)\n]*[）)]", full_text):
        return True

    # 4. Explicit inline/bullet gloss (e.g. "- **SLO**：...", "TTFT: Time to First Token")
    if re.search(
        rf"(?im)(?:^|[\n\-*•])\s*[`*]{{0,2}}\b{esc}\b[`*]{{0,2}}\s*(?:[:：]|——|--|-\s+|，?即|，?指|\s+stands\s+for\b|\s+refers\s+to\b|\s+denotes\b)",
        full_text,
    ):
        return True

    return False


def _find_undefined_frequent_acronyms(text: str) -> list[str]:
    prose = _strip_code_fences_and_math(text)
    # Unwrap inline code ticks so `TTFT` in prose still counts
    prose = prose.replace("`", " ")
    counts: Counter[str] = Counter()
    for m in _ACRONYM_TOKEN_RE.finditer(prose):
        tok = m.group(1)
        if sum(1 for ch in tok if ch.isupper()) < 2:
            continue
        if tok in ACRONYM_WHITELIST:
            continue
        counts[tok] += 1

    undefined: list[str] = []
    for tok, cnt in counts.most_common():
        if cnt < MIN_ACRONYM_COUNT:
            continue
        if not _is_acronym_defined(tok, text):
            undefined.append(tok)
    return undefined


def validate_guide(md_path: Path) -> dict:
    text = md_path.read_text(encoding="utf-8-sig")
    checks = []
    warnings = []

    for block_name, pattern in REQUIRED_BLOCKS.items():
        found = bool(re.search(pattern, text))
        checks.append(
            {
                "check": f"section_{block_name}",
                "passed": found,
                "detail": "Present" if found else f"Missing expected section matching {block_name}",
            }
        )

    grounding_hits = GROUNDING_PATTERN.findall(text)
    checks.append(
        {
            "check": "source_grounding_anchors",
            "passed": len(grounding_hits) >= 3,
            "detail": f"Found {len(grounding_hits)} section/page/figure/table anchors (minimum 3)",
        }
    )

    placeholders = PLACEHOLDER_PATTERN.findall(text)
    checks.append(
        {
            "check": "no_unfinished_placeholders",
            "passed": len(placeholders) == 0,
            "detail": "No placeholders found" if not placeholders else f"Found placeholders: {placeholders}",
        }
    )

    if _contains_math(text):
        has_symbol_expl = bool(SYMBOL_EXPLANATION_PATTERN.search(text))
        checks.append(
            {
                "check": "formula_symbol_unpacked",
                "passed": has_symbol_expl,
                "detail": "Math expressions accompanied by symbol explanations"
                if has_symbol_expl
                else "Math detected without explicit symbol explanations",
            }
        )

    # Soft readability warnings (do NOT fail `passed` or CLI exit code)
    pass1_text = _extract_pass1_section(text)
    if pass1_text:
        pass1_nums = _extract_pass1_numbers(pass1_text)
        if len(pass1_nums) > MAX_PASS1_NUMBERS:
            warnings.append(
                {
                    "check": "pass1_number_density",
                    "severity": "warning",
                    "count": len(pass1_nums),
                    "numbers": pass1_nums[:10],
                    "detail": (
                        f"Pass 1 Bird's-Eye Map contains {len(pass1_nums)} quantitative numbers "
                        f"(recommended <= {MAX_PASS1_NUMBERS}); defer detailed metrics to Pass 2"
                    ),
                }
            )

    undefined_acrs = _find_undefined_frequent_acronyms(text)
    if undefined_acrs:
        warnings.append(
            {
                "check": "undefined_frequent_acronyms",
                "severity": "warning",
                "acronyms": undefined_acrs,
                "detail": f"Frequent acronyms used without plain-language definition: {undefined_acrs}",
            }
        )

    if _ALGORITHM_REF_RE.search(text) and not _DRY_RUN_CUE_RE.search(text):
        warnings.append(
            {
                "check": "algorithm_missing_dry_run",
                "severity": "warning",
                "detail": "Algorithm referenced without a step-by-step dry-run or concrete toy example",
            }
        )

    if _has_numeric_benchmark_table(text) and not _TABLE_DIRECTION_CUE_RE.search(text):
        warnings.append(
            {
                "check": "table_direction_unmarked",
                "severity": "warning",
                "detail": "Numeric benchmark table detected without explicit metric direction cues (higher/lower is better or ↑/↓)",
            }
        )

    passed_all = all(c["passed"] for c in checks)
    return {
        "file": str(md_path),
        "passed": passed_all,
        "score": f"{sum(1 for c in checks if c['passed'])}/{len(checks)}",
        "checks": checks,
        "warnings": warnings,
    }


def main() -> int:
    _configure_stdout_utf8()
    parser = argparse.ArgumentParser(description="Validate a beginner paper-reading guide.")
    parser.add_argument("guide_file", help="Path to generated Markdown reading guide")
    args = parser.parse_args()

    path = Path(args.guide_file).expanduser().resolve()
    if not path.is_file():
        print(json.dumps({"passed": False, "error": f"File not found: {path}"}, ensure_ascii=False))
        return 1

    report = validate_guide(path)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
