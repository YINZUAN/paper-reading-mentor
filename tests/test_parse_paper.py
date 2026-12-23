"""Unit tests for scripts/parse_paper.py."""

from __future__ import annotations

import builtins
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import parse_paper


def _block_imports(monkeypatch: pytest.MonkeyPatch, blocked: set[str]) -> None:
    real_import = builtins.__import__

    def _fake_import(name: str, globals: Any = None, locals: Any = None, fromlist: Any = (), level: int = 0) -> Any:
        top = name.split(".")[0]
        if top in blocked:
            raise ImportError(f"Blocked import: {name}")
        return real_import(name, globals, locals, fromlist, level)

    for mod_name in list(sys.modules):
        if mod_name.split(".")[0] in blocked:
            monkeypatch.setitem(sys.modules, mod_name, None)  # type: ignore[arg-type]
    monkeypatch.setattr(builtins, "__import__", _fake_import)


# ---------------------------------------------------------------------------
# Multi-column & single-column PDF tests
# ---------------------------------------------------------------------------


def test_parse_two_column_pdf_reading_order(make_two_column_pdf) -> None:
    pdf_path = make_two_column_pdf()
    result = parse_paper.parse_pdf(pdf_path)

    assert result["status"] == "ok"
    assert result["extractor"] == "pymupdf"
    assert result["page_count"] == 1
    assert result["low_text_pages"] == []
    assert result["tables"] == []

    text = result["full_text"]
    # Title and abstract appear before both columns
    pos_title = text.index("Attention Mechanism Study")
    pos_abs = text.index("Abstract:")
    pos_left_first = text.index("LEFT_COL_LINE_01")
    pos_left_last = text.index("LEFT_COL_LINE_05")
    pos_right_first = text.index("RIGHT_COL_LINE_01")
    pos_right_last = text.index("RIGHT_COL_LINE_07")

    assert pos_title < pos_abs < pos_left_first < pos_left_last < pos_right_first < pos_right_last

    # Verify captions extracted
    cap_types = {c["type"] for c in result["captions"]}
    assert "figure" in cap_types
    assert "table" in cap_types

    # Verify real section headings detected and false numeric sentences excluded
    sec_titles = [s["title"] for s in result["sections"]]
    assert "1. Introduction" in sec_titles
    assert "2. Method" in sec_titles
    assert "3. Experiments" in sec_titles
    assert "4. Conclusion" in sec_titles
    assert not any("2024 was" in t for t in sec_titles)
    assert not any("10 samples" in t for t in sec_titles)


def test_parse_single_column_pdf_no_false_column_split(make_single_column_pdf) -> None:
    pdf_path = make_single_column_pdf()
    result = parse_paper.parse_pdf(pdf_path)

    assert result["status"] == "ok"
    assert result["extractor"] == "pymupdf"
    assert "subword vocabulary size" in result["abstract"]

    sec_titles = [s["title"] for s in result["sections"]]
    assert "I. INTRODUCTION" in sec_titles
    assert "II. EXPERIMENTAL SETUP" in sec_titles
    assert "Results" in sec_titles

    text = result["full_text"]
    assert text.index("Tokenization is the first") < text.index("Across all tested languages")


def test_extract_captions_algorithm_and_em_dash() -> None:
    sample = (
        "Figure 1—Overview of the pipeline.\n"
        "Table 2: Ablation study results.\n"
        "Algorithm 1: Iterative refinement loop.\n"
        "图 3：系统结构示意图\n"
        "表 4：对比实验结果\n"
    )
    caps = parse_paper.extract_captions_from_text(sample)
    kinds = [c["type"] for c in caps]
    assert kinds == ["figure", "table", "algorithm", "figure", "table"]


# ---------------------------------------------------------------------------
# Scanned PDF needs_ocr tests
# ---------------------------------------------------------------------------


def test_parse_scanned_pdf_image_only_needs_ocr(make_scanned_pdf) -> None:
    pdf_path = make_scanned_pdf(mode="image_only")
    result = parse_paper.parse_pdf(pdf_path)

    assert result["status"] == "needs_ocr"
    assert result["page_count"] == 2
    assert result["chars_per_page"] == 0.0
    assert result["low_text_pages"] == [1, 2]


def test_parse_scanned_pdf_low_text_needs_ocr(make_scanned_pdf) -> None:
    pdf_path = make_scanned_pdf(mode="low_text")
    result = parse_paper.parse_pdf(pdf_path)

    assert result["status"] == "needs_ocr"
    assert result["page_count"] == 3
    assert result["chars_per_page"] < 120


def test_parse_scanned_pdf_hybrid_needs_ocr(make_scanned_pdf) -> None:
    pdf_path = make_scanned_pdf(mode="hybrid")
    result = parse_paper.parse_pdf(pdf_path)

    assert result["status"] == "needs_ocr"
    assert result["page_count"] == 5
    assert result["low_text_pages"] == [2, 3, 4, 5]


# ---------------------------------------------------------------------------
# PDF fallback extractors & error handling tests
# ---------------------------------------------------------------------------


def test_parse_pdf_pypdf_fallback(make_single_column_pdf, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf_path = make_single_column_pdf()
    _block_imports(monkeypatch, {"pymupdf", "fitz"})

    result = parse_paper.parse_pdf(pdf_path)
    assert result["status"] == "ok"
    assert result["extractor"] == "pypdf"
    assert "Single Column" in result["full_text"]


def test_parse_pdf_pdftotext_fallback(make_single_column_pdf, make_scanned_pdf, monkeypatch: pytest.MonkeyPatch) -> None:
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext CLI not installed")

    _block_imports(monkeypatch, {"pymupdf", "fitz", "pypdf", "PyPDF2"})

    res_ok = parse_paper.parse_pdf(make_single_column_pdf())
    assert res_ok["status"] == "ok"
    assert res_ok["extractor"] == "pdftotext"

    res_scan = parse_paper.parse_pdf(make_scanned_pdf(mode="image_only"))
    assert res_scan["status"] == "needs_ocr"
    assert res_scan["extractor"] == "pdftotext"


def test_parse_pdf_corrupt_reports_parse_error(tmp_path: Path) -> None:
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"not a real pdf document")

    result = parse_paper.parse_pdf(bad_pdf)
    assert result["status"] == "error"
    assert "Failed to parse PDF" in result["error"]
    assert "No PDF parser available" not in result["error"]


def test_parse_pdf_no_parser_available(make_single_column_pdf, monkeypatch: pytest.MonkeyPatch) -> None:
    _block_imports(monkeypatch, {"pymupdf", "fitz", "pypdf", "PyPDF2"})
    monkeypatch.setattr(shutil, "which", lambda _: None)

    result = parse_paper.parse_pdf(make_single_column_pdf())
    assert result["status"] == "error"
    assert "No PDF parser available" in result["error"]


# ---------------------------------------------------------------------------
# Word (.docx) parsing & table extraction tests
# ---------------------------------------------------------------------------


def test_parse_docx_python_docx_tables_and_metadata(make_sample_docx) -> None:
    docx_path = make_sample_docx()
    result = parse_paper.parse_docx(docx_path)

    assert result["status"] == "ok"
    assert result["extractor"] == "python-docx"
    assert result["title"] == "Causal Effects of Rate Cuts"
    assert "difference-in-differences" in result["abstract"]
    assert len(result["tables"]) == 2

    # All 12 data rows + header row preserved (no 8-row truncation)
    t1_rows = result["tables"][0]["rows"]
    assert len(t1_rows) == 13
    assert t1_rows[12][0] == "Spec-12"

    # Identical values in distinct columns preserved
    assert t1_rows[2] == ["Spec-02", "0.85", "0.85"]

    # Multi-paragraph cell flattened into a single line
    assert t1_rows[3][2] == "Line One Line Two"
    assert "Spec-03 | 0.42 | Line One Line Two" in result["full_text"]

    # Horizontally merged header cells deduplicated
    t2_rows = result["tables"][1]["rows"]
    assert t2_rows[0] == ["Model", "Metrics"]
    assert t2_rows[1] == ["Ours", "0.91", "0.88"]

    # Table preview blocks and caption present
    assert "[Table 1]" in result["full_text"]
    assert "[Table 2]" in result["full_text"]
    assert any(c["type"] == "table" for c in result["captions"])


def test_parse_docx_stdlib_xml_fallback_extracts_tables(make_sample_docx, monkeypatch: pytest.MonkeyPatch) -> None:
    docx_path = make_sample_docx()
    _block_imports(monkeypatch, {"docx"})

    result = parse_paper.parse_docx(docx_path)
    assert result["status"] == "ok"
    assert result["extractor"] == "stdlib-xml"
    assert result["title"] == "Causal Effects of Rate Cuts"
    assert len(result["tables"]) == 2

    t1_rows = result["tables"][0]["rows"]
    assert len(t1_rows) == 13
    assert t1_rows[12][0] == "Spec-12"
    assert t1_rows[2] == ["Spec-02", "0.85", "0.85"]
    assert t1_rows[3][2] == "Line One Line Two"
    assert "[Table 1]" in result["full_text"]
    assert "[Table 2]" in result["full_text"]


def test_parse_docx_table_only_both_extractors(make_sample_docx, monkeypatch: pytest.MonkeyPatch) -> None:
    table_only_path = make_sample_docx(filename="tables_only.docx", table_only=True)

    res_docx = parse_paper.parse_docx(table_only_path)
    assert res_docx["status"] == "ok"
    assert res_docx["full_text"].startswith("[Table 1]")

    _block_imports(monkeypatch, {"docx"})
    res_xml = parse_paper.parse_docx(table_only_path)
    assert res_xml["status"] == "ok"
    assert res_xml["extractor"] == "stdlib-xml"
    assert res_xml["full_text"].startswith("[Table 1]")


def test_parse_docx_corrupt_returns_error(tmp_path: Path) -> None:
    bad_docx = tmp_path / "corrupt.docx"
    bad_docx.write_bytes(b"corrupt zip bytes")

    result = parse_paper.parse_docx(bad_docx)
    assert result["status"] == "error"
    assert "Failed to parse .docx" in result["error"]


def test_empty_docx_and_tex_include_error_reason(tmp_path: Path) -> None:
    import docx

    empty_docx = tmp_path / "empty.docx"
    docx.Document().save(str(empty_docx))
    res_docx = parse_paper.parse_docx(empty_docx)
    assert res_docx["status"] == "error"
    assert "No readable text" in res_docx["error"]

    empty_tex = tmp_path / "empty.tex"
    empty_tex.write_text("", encoding="utf-8")
    res_tex = parse_paper.parse_tex(empty_tex)
    assert res_tex["status"] == "error"
    assert "No readable text" in res_tex["error"]


# ---------------------------------------------------------------------------
# Multi-file LaTeX \input / \include resolution tests
# ---------------------------------------------------------------------------


def test_strip_tex_comments_preserves_escaped_percent_and_linebreak() -> None:
    src = (
        "50\\% accuracy % trailing comment\n"
        "a & b \\\\% comment after linebreak\n"
        "% \\input{should_be_removed}\n"
    )
    cleaned = parse_paper.strip_tex_comments(src)
    assert "50\\% accuracy" in cleaned
    assert "trailing comment" not in cleaned
    assert "a & b \\\\" in cleaned
    assert "comment after linebreak" not in cleaned
    assert "should_be_removed" not in cleaned


def test_parse_tex_multifile_resolution_and_nested_braces(make_multifile_tex) -> None:
    main_tex = make_multifile_tex()
    result = parse_paper.parse_tex(main_tex)

    assert result["status"] == "ok"
    assert result["format"] == "tex"
    assert result["title"] == "Attention Is All You Need"
    assert "solely on attention mechanisms" in result["abstract"]

    full_text = result["full_text"]
    # All real includes resolved (root-relative, subfile-relative, dotted filename, \include, \subfile)
    assert "INTRO_MARKER" in full_text
    assert "METHOD_MARKER" in full_text
    assert "TABLE_RESULTS_MARKER" in full_text
    assert "SUB_DETAIL_MARKER" in full_text
    assert "DOTTED_ABLATION_MARKER" in full_text
    assert "CONCLUSION_MARKER" in full_text

    # Commented-out includes never resolved
    assert "ghost_commented" not in full_text
    assert "ghost_after_linebreak" not in full_text
    assert "50\\%" in full_text
    assert "\\\\" in full_text

    # Missing include recorded once without duplicates
    assert result["missing_includes"] == ["sections/missing_appendix"]

    # Nested braces preserved in sections and captions
    sec_titles = [s["title"] for s in result["sections"]]
    assert any("Introduction with \\emph{Nested} Braces" == t for t in sec_titles)
    assert any("Results of \\textbf{Our Model} (\\cite{vaswani2017}) on WMT." == c["caption"] for c in result["captions"])

    # All 4 equation styles extracted
    assert len(result["equations"]) == 4


def test_resolve_tex_circular_includes_terminates(tmp_path: Path) -> None:
    a = tmp_path / "a.tex"
    b = tmp_path / "b.tex"
    a.write_text("ALPHA \\input{b}\n", encoding="utf-8")
    b.write_text("BETA \\input{a}\n", encoding="utf-8")

    res = parse_paper.parse_tex(a)
    assert res["status"] == "ok"
    assert "ALPHA" in res["full_text"]
    assert "BETA" in res["full_text"]


def test_resolve_tex_diamond_includes_expand_both_branches(tmp_path: Path) -> None:
    main = tmp_path / "main.tex"
    sec1 = tmp_path / "sec1.tex"
    sec2 = tmp_path / "sec2.tex"
    shared = tmp_path / "shared.tex"

    shared.write_text("SHARED_MACRO_TOKEN\n", encoding="utf-8")
    sec1.write_text("SEC1 \\input{shared}\n", encoding="utf-8")
    sec2.write_text("SEC2 \\input{shared}\n", encoding="utf-8")
    main.write_text("\\input{sec1}\n\\input{sec2}\n", encoding="utf-8")

    res = parse_paper.parse_tex(main)
    assert res["status"] == "ok"
    assert res["full_text"].count("SHARED_MACRO_TOKEN") == 2


def test_resolve_tex_directory_name_collision(tmp_path: Path) -> None:
    (tmp_path / "sections").mkdir()
    main = tmp_path / "main.tex"
    main.write_text("BODY \\input{sections}\n", encoding="utf-8")

    res = parse_paper.parse_tex(main)
    assert res["status"] == "ok"
    assert res["missing_includes"] == ["sections"]


def test_resolve_tex_deep_nesting_no_recursion_error(tmp_path: Path) -> None:
    for i in range(12):
        f = tmp_path / f"lvl_{i}.tex"
        nxt = f"\\input{{lvl_{i + 1}}}" if i < 11 else "LEAF"
        f.write_text(f"L{i} {nxt}\n", encoding="utf-8")

    res = parse_paper.parse_tex(tmp_path / "lvl_0.tex")
    assert res["status"] == "ok"
    assert "L0" in res["full_text"]


# ---------------------------------------------------------------------------
# CLI main() tests
# ---------------------------------------------------------------------------


def test_cli_outputs_json_and_md_for_ok_and_needs_ocr(
    make_multifile_tex, make_scanned_pdf, tmp_path: Path
) -> None:
    script = Path(parse_paper.__file__).resolve()

    # .tex ok case
    tex_out = tmp_path / "out_tex"
    proc = subprocess.run(
        [sys.executable, str(script), str(make_multifile_tex()), "--out-dir", str(tex_out)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0
    summary = json.loads(proc.stdout)
    assert summary["status"] == "ok"
    assert "full_text" not in summary
    assert (tex_out / "parsed_paper.json").is_file()
    assert (tex_out / "parsed_paper.md").is_file()

    # scanned PDF needs_ocr case still exits 0 per contract
    scan_out = tmp_path / "out_scan"
    proc_scan = subprocess.run(
        [sys.executable, str(script), str(make_scanned_pdf("image_only")), "--out-dir", str(scan_out)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc_scan.returncode == 0
    assert json.loads(proc_scan.stdout)["status"] == "needs_ocr"


def test_cli_errors_for_missing_directory_and_unsupported(tmp_path: Path, monkeypatch, capsys) -> None:
    # Missing file
    monkeypatch.setattr(sys, "argv", ["parse_paper.py", str(tmp_path / "missing.pdf")])
    assert parse_paper.main() == 1
    assert json.loads(capsys.readouterr().out)["status"] == "error"

    # Directory path
    monkeypatch.setattr(sys, "argv", ["parse_paper.py", str(tmp_path)])
    assert parse_paper.main() == 1
    assert json.loads(capsys.readouterr().out)["status"] == "error"

    # Unsupported extension
    txt = tmp_path / "notes.txt"
    txt.write_text("hello", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["parse_paper.py", str(txt)])
    assert parse_paper.main() == 1
    err = json.loads(capsys.readouterr().out)
    assert err["status"] == "error"
    assert "Unsupported file format" in err["error"]


# ---------------------------------------------------------------------------
# P0+P1: IEEE dehyphenation, strict sections/subsections, notation table
# ---------------------------------------------------------------------------


def test_dehyphenate_pdf_text_stitches_broken_words_and_keeps_compounds(tmp_path: Path) -> None:
    import pymupdf as fitz

    sample = (
        "ProtoType handles active requests and Table 1 summarizes results.\n"
        "This optimiza-\ntion fixes ac-\ntive blocks, invali-\ndation spikes, and Ta-\nble links.\n"
        "Also Proto-\nType supports multi-\nstage, two-\nstage, context-\naware,\n"
        "cross-\nmodal, fine-\ntuned, real-\ntime, Model-\n7B, and 30-\nms lookups.\n"
    )
    stitched = parse_paper.dehyphenate_pdf_text(sample)

    # Broken words stitched
    assert "optimization" in stitched
    assert "active blocks" in stitched
    assert "invalidation spikes" in stitched
    assert "Table links" in stitched
    assert "ProtoType supports" in stitched

    # Legitimate compounds preserved
    assert "multi-stage" in stitched
    assert "two-stage" in stitched
    assert "context-aware" in stitched
    assert "cross-modal" in stitched
    assert "fine-tuned" in stitched
    assert "real-time" in stitched
    assert "Model-7B" in stitched
    assert "30-ms" in stitched

    # End-to-end inside a real PyMuPDF PDF
    pdf_path = tmp_path / "hyphen_ieee.pdf"
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    y = 60.0
    for line in [
        "Abstract: Interactive multi-stage pipelines require optimiza-",
        "tion across context-aware routers and two-",
        "stage control loops with 30-ms lookups.",
        "I. INTRODUCTION",
        "Longer text ensures status is ok and dehyphenation runs cleanly over two-",
        "stage scheduling with active prefix caches and dis-",
        "aggregated storage backends for serving.",
    ]:
        page.insert_text((50, y), line, fontsize=10, fontname="helv")
        y += 16.0
    doc.save(str(pdf_path))
    doc.close()

    res = parse_paper.parse_pdf(pdf_path)
    assert res["status"] == "ok"
    assert "optimization" in res["abstract"]
    assert "two-stage" in res["abstract"]
    assert "disaggregated" in res["full_text"]


def test_extract_sections_rejects_lowercase_and_metrics_and_supports_ieee_subheadings() -> None:
    sample = (
        "I. INTRODUCTION\n"
        "experiments\n"
        "results\n"
        "5.20 GB/s plus 18.50 ms per-reload fixed overhead (slope\n"
        "10.5 ms median latency across runs\n"
        "II. BACKGROUND AND EMPIRICAL MOTIVATION\n"
        "A. Memory Bandwidth Bottlenecks in Batch Processing\n"
        "Body text here.\n"
        "B. Adaptive Caching Reduces Tail Latency Spikes\n"
        "IV. HIERARCHICAL SCHEDULING FRAMEWORK AND\n"
        "THEORETICAL ANALYSIS\n"
        "C. Theoretical Analysis\n"
        "REFERENCES\n"
        "J. K. Smith, Queueing Systems Theory.\n"
        "L. Chen et al., \"FastBatch,\" EuroSys 2024.\n"
    )
    secs = parse_paper.extract_sections_from_plain_text(sample)
    titles = [s["title"] for s in secs]
    levels = {s["title"]: s["level"] for s in secs}

    # False positives eliminated
    assert "experiments" not in titles
    assert "results" not in titles
    assert not any("5.20 GB/s" in t for t in titles)
    assert not any("10.5 ms" in t for t in titles)
    assert not any("J. K. Smith" in t for t in titles)
    assert not any("Chen" in t for t in titles)

    # Real IEEE top-level and level-2 subsections extracted
    assert "I. INTRODUCTION" in titles
    assert "II. BACKGROUND AND EMPIRICAL MOTIVATION" in titles
    assert "A. Memory Bandwidth Bottlenecks in Batch Processing" in titles
    assert levels["A. Memory Bandwidth Bottlenecks in Batch Processing"] == "subsection"
    assert "B. Adaptive Caching Reduces Tail Latency Spikes" in titles
    assert "IV. HIERARCHICAL SCHEDULING FRAMEWORK AND THEORETICAL ANALYSIS" in titles
    assert "C. Theoretical Analysis" in titles
    assert "REFERENCES" in titles


def test_extract_notation_table_pdf_docx_tex(tmp_path: Path) -> None:
    import docx
    import pymupdf as fitz

    # 1. PyMuPDF geometric notation table (and PDF equations remain empty)
    pdf_path = tmp_path / "notation.pdf"
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((130, 58), "TABLE II", fontsize=9, fontname="helv")
    page.insert_text((95, 70), "SUMMARY OF SYSTEM NOTATION", fontsize=9, fontname="helv")
    page.insert_text((50, 88), "Symbol", fontsize=8.5, fontname="helv")
    page.insert_text((125, 88), "Definition", fontsize=8.5, fontname="helv")
    rows = [
        ("W", "Sliding window length in steps"),
        ("T", "Retry timeout in seconds"),
        ("a", "Accuracy-latency trade-off weight"),
    ]
    y = 104.0
    for sym, defn in rows:
        page.insert_text((50, y), sym, fontsize=8.0, fontname="helv")
        page.insert_text((125, y), defn, fontsize=8.0, fontname="helv")
        y += 12.0
    page.insert_text((50, 165), "Normal prose resumes across the full column width describing bandwidth.", fontsize=9, fontname="helv")
    doc.save(str(pdf_path))
    doc.close()

    res_pdf = parse_paper.parse_pdf(pdf_path)
    assert res_pdf["equations"] == []
    assert len(res_pdf["notation_table"]) == 3
    assert res_pdf["notation_table"][0]["symbol"] == "W"
    assert "Sliding window length" in res_pdf["notation_table"][0]["definition"]
    assert res_pdf["notation_table"][2]["symbol"] == "a"

    # 2. Word .docx notation table
    docx_path = tmp_path / "notation.docx"
    wdoc = docx.Document()
    wdoc.add_paragraph("System Overview")
    tbl = wdoc.add_table(rows=3, cols=2)
    tbl.rows[0].cells[0].text = "Symbol"
    tbl.rows[0].cells[1].text = "Definition"
    tbl.rows[1].cells[0].text = "B"
    tbl.rows[1].cells[1].text = "Mini-batch size in samples"
    tbl.rows[2].cells[0].text = "T"
    tbl.rows[2].cells[1].text = "Retry timeout in seconds"
    wdoc.save(str(docx_path))

    res_docx = parse_paper.parse_docx(docx_path)
    assert res_docx["status"] == "ok"
    assert res_docx["notation_table"] == [
        {"symbol": "B", "definition": "Mini-batch size in samples"},
        {"symbol": "T", "definition": "Retry timeout in seconds"},
    ]

    # 3. LaTeX .tex notation table (equations still extracted as before)
    tex_path = tmp_path / "notation.tex"
    tex_path.write_text(
        "\\begin{document}\n"
        "\\begin{table}\n"
        "\\caption{Summary of System Notation}\n"
        "\\begin{tabular}{ll}\n"
        "\\toprule\n"
        "Symbol & Definition \\\\\n"
        "\\midrule\n"
        "$W$ & Sliding window length \\\\\n"
        "$\\alpha$ & Accuracy-latency trade-off weight \\\\\n"
        "\\bottomrule\n"
        "\\end{tabular}\n"
        "\\end{table}\n"
        "\\begin{equation}L = L_{task} + \\lambda L_{reg}\\end{equation}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    res_tex = parse_paper.parse_tex(tex_path)
    assert res_tex["status"] == "ok"
    assert len(res_tex["equations"]) == 1
    assert res_tex["notation_table"] == [
        {"symbol": "$W$", "definition": "Sliding window length"},
        {"symbol": "$\\alpha$", "definition": "Accuracy-latency trade-off weight"},
    ]


def test_extract_booktabs_pdf_tables_algorithms_and_ignore_charts(tmp_path: Path) -> None:
    import pymupdf as fitz

    pdf_path = tmp_path / "booktabs_and_alg.pdf"
    doc = fitz.open()

    # Page 1: IEEE two-line TABLE I with 3 booktabs horizontal rules + footnote + fake chart grid
    p1 = doc.new_page(width=612, height=792)
    p1.insert_text((285, 58), "TABLE I", fontsize=9, fontname="helv")
    p1.insert_text((195, 70), "MAIN BENCHMARK COMPARISON", fontsize=9, fontname="helv")
    # 3 booktabs rules spanning x=60..540
    for ry in (80.0, 96.0, 146.0):
        p1.draw_line((60, ry), (540, ry), width=0.8)
    headers = [("Method", 70), ("Latency (ms)", 210), ("Error (%)", 340), ("Cost ($)", 450)]
    for txt, x in headers:
        p1.insert_text((x, 91), txt, fontsize=8.5, fontname="helv")
    data_rows = [
        ("baseline_a", "5,420.10", "62.50%", "2.30"),
        ("baseline_b", "3,910.40", "28.40%", "1.95"),
        ("proposed", "840.50", "1.20%", "2.10"),
    ]
    y = 110.0
    for r in data_rows:
        for txt, (_, x) in zip(r, headers):
            p1.insert_text((x, y), txt, fontsize=8.5, fontname="helv")
        y += 14.0
    p1.insert_text((62, 158), "*Measured over 500 synthetic benchmark runs.", fontsize=7.5, fontname="helv")

    # Fake chart grid with NO TABLE caption (must NOT be extracted as a table!)
    for ry in (260.0, 300.0, 340.0):
        p1.draw_line((60, ry), (300, ry), width=0.5)
    p1.insert_text((80, 290), "4120", fontsize=8, fontname="helv")
    p1.insert_text((180, 290), "720", fontsize=8, fontname="helv")
    p1.insert_text((80, 330), "54.2%", fontsize=8, fontname="helv")

    # Page 2: Algorithm 1 with 3 horizontal rules
    p2 = doc.new_page(width=612, height=792)
    p2.draw_line((50, 52), (300, 52), width=1.0)
    p2.insert_text((52, 65), "Algorithm 1 Priority Batch Scheduler", fontsize=9, fontname="helv")
    p2.draw_line((50, 74), (300, 74), width=0.6)
    p2.insert_text((52, 88), "Require: Tasks Q, slot budget C", fontsize=8.0, fontname="helv")
    p2.insert_text((52, 102), "1: Sort pending tasks by utility density", fontsize=8.0, fontname="helv")
    p2.insert_text((52, 116), "2: Admit highest-density tasks up to budget C", fontsize=8.0, fontname="helv")
    p2.insert_text((52, 130), "3: Defer remaining tasks to next epoch", fontsize=8.0, fontname="helv")
    p2.draw_line((50, 140), (300, 140), width=1.0)

    doc.save(str(pdf_path))
    doc.close()

    res = parse_paper.parse_pdf(pdf_path)
    assert res["status"] == "ok"
    assert res["equations"] == []

    # Only the real TABLE I is extracted; fake chart grid ignored
    assert len(res["tables"]) == 1
    tbl = res["tables"][0]
    assert tbl["label"] == "TABLE I"
    assert "MAIN BENCHMARK COMPARISON" in tbl["caption"]
    assert len(tbl["rows"]) == 4
    assert tbl["rows"][0] == ["Method", "Latency (ms)", "Error (%)", "Cost ($)"]
    assert tbl["rows"][3][0] == "proposed"
    assert any("Measured over 500 synthetic" in fn for fn in tbl["footnotes"])

    # Captions include both TABLE I and Algorithm 1
    cap_kinds = {c["type"] for c in res["captions"]}
    assert "table" in cap_kinds
    assert "algorithm" in cap_kinds

    # Algorithm 1 extracted cleanly
    assert len(res["algorithms"]) == 1
    alg = res["algorithms"][0]
    assert alg["label"] == "Algorithm 1"
    assert "Priority Batch Scheduler" in alg["title"]
    assert any("Admit highest-density" in ln for ln in alg["lines"])


def test_extract_tex_tables_and_algorithms(tmp_path: Path) -> None:
    tex_path = tmp_path / "full_paper.tex"
    tex_path.write_text(
        "\\begin{document}\n"
        "\\begin{table}\n"
        "\\caption{Main Ablation Results}\n"
        "\\begin{tabular}{lcc}\n"
        "\\toprule\n"
        "Variant & BLEU & Latency \\\\\n"
        "\\midrule\n"
        "Full & 28.4 & 12 ms \\\\\n"
        "w/o Cache & 25.1 & 48 ms \\\\\n"
        "\\bottomrule\n"
        "\\end{tabular}\n"
        "\\end{table}\n"
        "\\begin{algorithm}\n"
        "\\caption{Greedy KV Packing}\n"
        "\\begin{algorithmic}\n"
        "\\Require Sessions $S$, budget $C$\n"
        "\\State Sort $S$ descending by density\n"
        "\\State Pack until capacity $C$\n"
        "\\end{algorithmic}\n"
        "\\end{algorithm}\n"
        "\\begin{equation}y = Wx + b\\end{equation}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    res = parse_paper.parse_tex(tex_path)
    assert res["status"] == "ok"
    assert len(res["equations"]) == 1
    assert len(res["tables"]) == 1
    assert res["tables"][0]["caption"] == "Main Ablation Results"
    assert len(res["tables"][0]["rows"]) == 3
    assert len(res["algorithms"]) == 1
    assert res["algorithms"][0]["title"] == "Greedy KV Packing"
    assert any("Sort $S$" in ln for ln in res["algorithms"][0]["lines"])


def test_extract_docx_algorithms(tmp_path: Path) -> None:
    import docx

    docx_path = tmp_path / "alg.docx"
    wdoc = docx.Document()
    wdoc.add_paragraph("Method Section")
    wdoc.add_paragraph("Algorithm 1: Greedy Packing")
    wdoc.add_paragraph("Require: Items I and capacity C")
    wdoc.add_paragraph("1: Compute value density for each item")
    wdoc.add_paragraph("2: Pick items in descending density order")
    wdoc.add_paragraph("Normal concluding paragraph.")
    wdoc.save(str(docx_path))

    res = parse_paper.parse_docx(docx_path)
    assert res["status"] == "ok"
    assert len(res["algorithms"]) == 1
    assert res["algorithms"][0]["label"] == "Algorithm 1"
    assert len(res["algorithms"][0]["lines"]) == 4


# ---------------------------------------------------------------------------
# v2.0.0: --render-figures, single-column anti-scrambling, grid table fallback
# ---------------------------------------------------------------------------


def test_render_figures_flag_dedup_and_default_disabled(tmp_path: Path) -> None:
    import pymupdf as fitz

    pdf_path = tmp_path / "figs_demo.pdf"
    doc = fitz.open()

    # Page 1: one Figure caption
    p1 = doc.new_page(width=612, height=792)
    p1.insert_text((60, 120), "Figure 1: System architecture overview diagram.", fontsize=10, fontname="helv")
    p1.insert_text((60, 160), "Body text explaining the architecture components in detail for baseline parsing.", fontsize=10, fontname="helv")

    # Page 2: no Figure caption (must NOT be rendered)
    p2 = doc.new_page(width=612, height=792)
    p2.insert_text((60, 100), "Section 2 presents pure prose with no diagrams or figures on this page.", fontsize=10, fontname="helv")

    # Page 3: two Fig. captions (must render page_3.png ONCE, with 2 metadata entries)
    p3 = doc.new_page(width=612, height=792)
    p3.insert_text((60, 100), "Fig. 2: Latency breakdown across load levels.", fontsize=10, fontname="helv")
    p3.insert_text((60, 320), "Fig. 3: Cost versus SLO Pareto frontier.", fontsize=10, fontname="helv")

    doc.save(str(pdf_path))
    doc.close()

    # Default: disabled
    res_off = parse_paper.parse_pdf(pdf_path)
    assert res_off["rendered_figures"] == []
    assert not (tmp_path / "out_off" / "figures").exists()

    # Enabled via Python API
    out_dir = tmp_path / "out_on"
    res_on = parse_paper.parse_pdf(pdf_path, render_figures=True, figure_out_dir=out_dir, figure_dpi=120)
    figs = res_on["rendered_figures"]
    assert len(figs) == 3
    assert [f["figure_label"] for f in figs] == ["Figure 1", "Fig. 2", "Fig. 3"]
    assert [f["page"] for f in figs] == [1, 3, 3]
    png_files = sorted(p.name for p in (out_dir / "figures").glob("*.png"))
    assert png_files == ["page_1.png", "page_3.png"]
    for f in figs:
        img = Path(f["image_path"])
        assert img.is_file() and img.stat().st_size > 100

    # Enabled via CLI
    cli_out = tmp_path / "cli_figs"
    script = Path(parse_paper.__file__).resolve()
    proc = subprocess.run(
        [sys.executable, str(script), str(pdf_path), "--out-dir", str(cli_out), "--render-figures", "--figure-dpi", "150"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0
    summary = json.loads(proc.stdout)
    assert len(summary["rendered_figures"]) == 3
    assert (cli_out / "figures" / "page_1.png").is_file()
    assert (cli_out / "figures" / "page_3.png").is_file()
    assert "## Rendered Figures" in (cli_out / "parsed_paper.md").read_text(encoding="utf-8")


def test_single_column_pdf_centered_title_and_right_aligned_equations_no_scrambling(tmp_path: Path) -> None:
    import pymupdf as fitz

    pdf_path = tmp_path / "single_col_eq.pdf"
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)

    # Centered title & author line (x centered around 306)
    page.insert_text((175, 70), "Centered Single Column Paper Title", fontsize=15, fontname="helv")
    page.insert_text((220, 96), "Alice Smith and Bob Jones", fontsize=10, fontname="helv")
    page.insert_text((72, 132), "Abstract: This paper analyzes convex objectives on a single column layout.", fontsize=10, fontname="helv")
    page.insert_text((72, 152), "Paragraph one introduces the linear mapping used throughout Section 2.", fontsize=10, fontname="helv")

    # Equation 1 centered with right-aligned "(1)" at x=515
    page.insert_text((255, 190), "y = Wx + b", fontsize=11, fontname="helv")
    page.insert_text((515, 190), "(1)", fontsize=10, fontname="helv")
    page.insert_text((72, 218), "where W denotes the learned weight matrix and b is bias.", fontsize=10, fontname="helv")

    # Equation 2 centered with right-aligned "(2)" at x=515
    page.insert_text((240, 256), "L = L_task + L_reg", fontsize=11, fontname="helv")
    page.insert_text((515, 256), "(2)", fontsize=10, fontname="helv")
    page.insert_text((72, 284), "Note that L remains strictly convex under positive regularization.", fontsize=10, fontname="helv")

    doc.save(str(pdf_path))
    doc.close()

    res = parse_paper.parse_pdf(pdf_path)
    assert res["status"] == "ok"
    text = res["full_text"]

    # Strict top-to-bottom order preserved; equation numbers stay paired with their equations
    positions = [
        text.index("Centered Single Column Paper Title"),
        text.index("Alice Smith and Bob Jones"),
        text.index("Paragraph one introduces"),
        text.index("y = Wx + b"),
        text.index("(1)"),
        text.index("where W denotes"),
        text.index("L = L_task + L_reg"),
        text.index("(2)"),
        text.index("Note that L remains"),
    ]
    assert positions == sorted(positions)
    assert "y = Wx + b (1)" in text
    assert "L = L_task + L_reg (2)" in text


def test_non_booktabs_full_grid_pdf_table_fallback_and_zero_chart_fp(tmp_path: Path) -> None:
    import pymupdf as fitz

    pdf_path = tmp_path / "grid_table.pdf"
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)

    page.insert_text((70, 62), "Table 1: Grid Bordered Benchmark Results", fontsize=10, fontname="helv")

    # Draw a full-grid bordered table using individual cell rectangles (no standalone booktabs rules)
    col_xs = [70.0, 190.0, 310.0, 430.0, 530.0]
    row_ys = [76.0, 98.0, 120.0, 142.0, 164.0]
    grid_data = [
        ["Model", "Accuracy", "Latency", "Memory"],
        ["Baseline", "78.2%", "42 ms", "12 GB"],
        ["Variant A", "81.5%", "31 ms", "10 GB"],
        ["Ours", "85.9%", "18 ms", "8 GB"],
    ]
    for r_idx, row in enumerate(grid_data):
        for c_idx, cell_txt in enumerate(row):
            rect = fitz.Rect(col_xs[c_idx], row_ys[r_idx], col_xs[c_idx + 1], row_ys[r_idx + 1])
            page.draw_rect(rect, width=0.8)
            page.insert_text((col_xs[c_idx] + 6, row_ys[r_idx] + 14), cell_txt, fontsize=8.5, fontname="helv")
    page.insert_text((70, 178), "*Evaluated on fixed validation split.", fontsize=7.5, fontname="helv")

    # Draw a chart-like grid below Figure 1 caption (must NOT be extracted as a table!)
    page.insert_text((70, 260), "Figure 1: Latency comparison chart across loads.", fontsize=9, fontname="helv")
    for r_idx in range(3):
        for c_idx in range(3):
            rect = fitz.Rect(70 + c_idx * 80, 276 + r_idx * 24, 150 + c_idx * 80, 300 + r_idx * 24)
            page.draw_rect(rect, width=0.5)
            page.insert_text((82 + c_idx * 80, 292 + r_idx * 24), f"{(r_idx + 1) * (c_idx + 1) * 10}", fontsize=8, fontname="helv")

    doc.save(str(pdf_path))
    doc.close()

    res = parse_paper.parse_pdf(pdf_path)
    assert res["status"] == "ok"
    assert len(res["tables"]) == 1
    tbl = res["tables"][0]
    assert tbl["label"] == "Table 1"
    assert len(tbl["rows"]) == 4
    assert tbl["rows"][0] == ["Model", "Accuracy", "Latency", "Memory"]
    assert tbl["rows"][3] == ["Ours", "85.9%", "18 ms", "8 GB"]
    assert any("fixed validation split" in fn for fn in tbl["footnotes"])


def test_parse_tex_blocks_path_traversal_outside_root(tmp_path: Path) -> None:
    secret = tmp_path / "outside_secret.txt"
    secret.write_text("TOP_SECRET_CANARY_DO_NOT_LEAK", encoding="utf-8")

    paper_dir = tmp_path / "paper"
    paper_dir.mkdir()
    (paper_dir / "sec_ok.tex").write_text("\\section{Valid}\nSafe section content.\n", encoding="utf-8")

    main_tex = paper_dir / "main.tex"
    abs_secret = secret.resolve().as_posix()
    main_tex.write_text(
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        "\\input{sec_ok}\n"
        "\\input{../outside_secret.txt}\n"
        f"\\input{{{abs_secret}}}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )

    res = parse_paper.parse_tex(main_tex)
    assert res["status"] == "ok"
    assert "Safe section content." in res["full_text"]
    assert "TOP_SECRET_CANARY_DO_NOT_LEAK" not in res["full_text"]
    assert "../outside_secret.txt" in res["missing_includes"]
    assert abs_secret in res["missing_includes"]
