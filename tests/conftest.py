"""Shared fixtures and synthetic document builders for paper-reading-mentor tests."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

import docx
import pymupdf as fitz
import pytest

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def _insert_lines(
    page: fitz.Page,
    x: float,
    y_start: float,
    lines: list[str],
    line_height: float = 14.0,
    fontsize: float = 10.0,
) -> float:
    y = y_start
    for ln in lines:
        page.insert_text((x, y), ln, fontsize=fontsize, fontname="helv")
        y += line_height
    return y


@pytest.fixture
def make_two_column_pdf(tmp_path: Path) -> Callable[..., Path]:
    """Create a realistic two-column PDF whose stream intentionally interleaves columns."""

    def _build(filename: str = "two_column.pdf") -> Path:
        out = tmp_path / filename
        doc = fitz.open()
        page = doc.new_page(width=612, height=792)  # US Letter

        # Full-width title and abstract at the top
        page.insert_text(
            (50, 62),
            "Attention Mechanism Study for Beginner Readers",
            fontsize=16,
            fontname="helv",
        )
        page.insert_text(
            (50, 90),
            "Abstract: This paper introduces a clear attention framework that improves translation quality across multiple benchmark datasets.",
            fontsize=10,
            fontname="helv",
        )
        page.insert_text(
            (50, 104),
            "We evaluate accuracy, latency, and robustness against strong recurrent baselines using extensive ablations.",
            fontsize=10,
            fontname="helv",
        )

        left_lines = [
            "1. Introduction",
            "LEFT_COL_LINE_01 Recurrent models read tokens sequentially.",
            "LEFT_COL_LINE_02 Long dependencies suffer vanishing gradients.",
            "LEFT_COL_LINE_03 Parallel training becomes difficult.",
            "2024 was a good year for scaling experiments.",
            "10 samples evaluated during quick sanity checks.",
            "LEFT_COL_LINE_04 Our method connects all tokens directly.",
            "Figure 1: Overall encoder and decoder architecture diagram.",
            "2. Method",
            "LEFT_COL_LINE_05 Queries match keys via scaled dot products.",
        ]
        right_lines = [
            "3. Experiments",
            "RIGHT_COL_LINE_01 We train on standard WMT translation data.",
            "RIGHT_COL_LINE_02 Baseline LSTM achieves 24.5 BLEU score.",
            "RIGHT_COL_LINE_03 Our model achieves 28.4 BLEU score.",
            "Table 1: Translation quality and training time comparison.",
            "RIGHT_COL_LINE_04 Ablation removes positional encoding.",
            "RIGHT_COL_LINE_05 Performance drops sharply without order.",
            "4. Conclusion",
            "RIGHT_COL_LINE_06 Self-attention enables fast parallel training.",
            "RIGHT_COL_LINE_07 Future work explores sparse attention.",
        ]

        # Intentionally interleave RIGHT before LEFT on the same y-coordinates
        # to guarantee naive stream extraction scrambles reading order.
        y = 148.0
        for l_txt, r_txt in zip(left_lines, right_lines):
            page.insert_text((322, y), r_txt, fontsize=9.0, fontname="helv")
            page.insert_text((50, y), l_txt, fontsize=9.0, fontname="helv")
            y += 18.0

        doc.save(str(out))
        doc.close()
        return out

    return _build


@pytest.fixture
def make_single_column_pdf(tmp_path: Path) -> Callable[..., Path]:
    """Create a single-column IEEE-style PDF with a short heading and bottom-right page number."""

    def _build(filename: str = "single_column.pdf") -> Path:
        out = tmp_path / filename
        doc = fitz.open()
        page = doc.new_page(width=612, height=792)

        page.insert_text((60, 65), "Single Column Empirical Analysis of Tokenizers", fontsize=15, fontname="helv")
        _insert_lines(
            page,
            60,
            100,
            [
                "Abstract—We study how subword vocabulary size impacts cross-lingual modeling efficiency.",
                "Our experiments compare byte-pair encoding and unigram language models on five benchmarks.",
                "I. INTRODUCTION",
                "Tokenization is the first transformation applied before any neural network receives text.",
                "Choosing too small a vocabulary lengthens sequences and slows inference substantially.",
                "Figure 1: Sequence length versus vocabulary size across five evaluation languages.",
                "II. EXPERIMENTAL SETUP",
                "We hold model depth and parameter budget fixed while sweeping vocabulary size from 8k to 64k.",
                "Table 1: Perplexity and tokens-per-word metrics across vocabulary configurations.",
            ],
            line_height=18.0,
            fontsize=10.0,
        )
        # Short heading on the left followed by a wide paragraph
        page.insert_text((60, 310), "Results", fontsize=11, fontname="helv")
        page.insert_text(
            (60, 330),
            "Across all tested languages, a balanced 32k vocabulary achieves strong compression without degrading rare word fidelity.",
            fontsize=10,
            fontname="helv",
        )
        # Bottom-right page number (should NOT trigger false two-column split)
        page.insert_text((555, 760), "1", fontsize=9, fontname="helv")

        doc.save(str(out))
        doc.close()
        return out

    return _build


@pytest.fixture
def make_scanned_pdf(tmp_path: Path) -> Callable[..., Path]:
    """Create image-only, low-text stamped, or hybrid scanned PDFs."""

    def _build(mode: str = "image_only", filename: str | None = None) -> Path:
        name = filename or f"scanned_{mode}.pdf"
        out = tmp_path / name
        doc = fitz.open()

        def _add_blank_raster_page() -> fitz.Page:
            page = doc.new_page(width=612, height=792)
            # Small solid raster image mimicking a scanned page bitmap with zero text layer
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 260), False)
            pix.clear_with(245)
            page.insert_image(fitz.Rect(20, 20, 592, 772), pixmap=pix)
            return page

        if mode == "image_only":
            _add_blank_raster_page()
            _add_blank_raster_page()
        elif mode == "low_text":
            for i in range(1, 4):
                page = _add_blank_raster_page()
                page.insert_text((50, 40), f"Page {i} - Scan Copy", fontsize=9, fontname="helv")
        elif mode == "hybrid":
            # Page 1: rich digital cover sheet
            cover = doc.new_page(width=612, height=792)
            cover_lines = [
                "Digital Cover Sheet for Archived 1998 Technical Report",
                "Abstract: This archived manuscript has a searchable cover page followed by scanned body pages.",
            ] + [
                f"Cover metadata line {i}: repository archive record with indexing keywords and summary notes."
                for i in range(1, 12)
            ]
            _insert_lines(cover, 50, 60, cover_lines, line_height=18.0, fontsize=10.0)
            # Pages 2-5: pure scanned raster pages with no text layer
            for _ in range(4):
                _add_blank_raster_page()
        else:
            raise ValueError(f"Unknown scanned PDF mode: {mode}")

        doc.save(str(out))
        doc.close()
        return out

    return _build


@pytest.fixture
def make_sample_docx(tmp_path: Path) -> Callable[..., Path]:
    """Create a rich Word .docx with headings, captions, merged header cells, 12-row table, and multi-para cell."""

    def _build(filename: str = "draft_paper.docx", table_only: bool = False) -> Path:
        out = tmp_path / filename
        doc = docx.Document()
        doc.core_properties.title = "Causal Effects of Rate Cuts"

        if not table_only:
            doc.add_paragraph("Causal Effects of Rate Cuts", style="Title")
            doc.add_heading("Abstract", level=1)
            doc.add_paragraph(
                "We estimate the causal impact of monetary policy surprises on firm investment "
                "using a difference-in-differences identification strategy from 2010 to 2022."
            )
            doc.add_heading("1. Introduction", level=1)
            doc.add_paragraph("Understanding transmission channels helps explain heterogeneous corporate responses.")
            doc.add_paragraph("Table 1: Main regression estimates across twelve robustness specifications.")

        # Table 1: 12 data rows + 1 header row (total 13 rows) to test no 8-row truncation
        t1 = doc.add_table(rows=13, cols=3)
        headers = ["Specification", "Estimate", "StdErr"]
        for c_idx, h in enumerate(headers):
            t1.rows[0].cells[c_idx].text = h
        for r_idx in range(1, 13):
            row = t1.rows[r_idx]
            row.cells[0].text = f"Spec-{r_idx:02d}"
            # Put identical values in two distinct columns on row 2 to confirm value dedup isn't used
            if r_idx == 2:
                row.cells[1].text = "0.85"
                row.cells[2].text = "0.85"
            elif r_idx == 3:
                row.cells[1].text = "0.42"
                p = row.cells[2].paragraphs[0]
                p.text = "Line One"
                row.cells[2].add_paragraph("Line Two")
            else:
                row.cells[1].text = f"{0.1 * r_idx:.2f}"
                row.cells[2].text = f"{0.01 * r_idx:.2f}"

        # Table 2: horizontally merged header cells across columns 1 and 2
        t2 = doc.add_table(rows=2, cols=3)
        t2.rows[0].cells[0].text = "Model"
        merged = t2.rows[0].cells[1].merge(t2.rows[0].cells[2])
        merged.text = "Metrics"
        t2.rows[1].cells[0].text = "Ours"
        t2.rows[1].cells[1].text = "0.91"
        t2.rows[1].cells[2].text = "0.88"

        doc.save(str(out))
        return out

    return _build


@pytest.fixture
def make_multifile_tex(tmp_path: Path) -> Callable[[], Path]:
    """Create a multi-file LaTeX project exercising comments, nested/relative/dotted includes, and braces."""

    def _build() -> Path:
        root = tmp_path / "latex_proj"
        (root / "sections").mkdir(parents=True, exist_ok=True)
        (root / "tables").mkdir(parents=True, exist_ok=True)

        # Include a UTF-8 BOM on main.tex to test utf-8-sig decoding
        main_tex = (
            "\\title[Short Title]{Attention Is \\textbf{All} You Need}\n"
            "\\begin{document}\n"
            "\\begin{abstract}\n"
            "We propose a simple network architecture based solely on attention mechanisms.\n"
            "\\end{abstract}\n"
            "% \\input{sections/ghost_commented}\n"
            "Row1 & Value1 \\\\% \\input{sections/ghost_after_linebreak}\n"
            "Accuracy improved by 50\\% on the benchmark.\n"
            "\\input{sections/intro}\n"
            "\\include{sections/method.tex}\n"
            "\\subfile {sections/conclusion}\n"
            "\\input{sections/missing_appendix}\n"
            "\\input{sections/missing_appendix}\n"
            "\\end{document}\n"
        )
        (root / "main.tex").write_text("\ufeff" + main_tex, encoding="utf-8")

        (root / "sections" / "intro.tex").write_text(
            "\\section{Introduction with \\emph{Nested} Braces}\n"
            "INTRO_MARKER: Sequence transduction models rely on recurrence.\n",
            encoding="utf-8",
        )
        # Exercises root-relative include, subfile-relative include, and dotted filename include
        (root / "sections" / "method.tex").write_text(
            "\\section{Method}\n"
            "METHOD_MARKER: Scaled dot-product attention.\n"
            "\\input{tables/results}\n"
            "\\input{sub_detail}\n"
            "\\input{sections/3.1_ablation}\n"
            "\\begin{equation}\n"
            "\\mathrm{Attention}(Q,K,V) = \\mathrm{softmax}\\left(\\frac{QK^T}{\\sqrt{d_k}}\\right)V\n"
            "\\end{equation}\n"
            "\\begin{align*}\n"
            "L &= L_{task} + \\lambda L_{reg}\n"
            "\\end{align*}\n"
            "$$E = mc^2$$\n"
            "\\[y = Wx + b\\]\n",
            encoding="utf-8",
        )
        (root / "tables" / "results.tex").write_text(
            "\\begin{table}\n"
            "\\caption{Results of \\textbf{Our Model} (\\cite{vaswani2017}) on WMT.}\n"
            "TABLE_RESULTS_MARKER: 28.4 BLEU.\n"
            "\\end{table}\n",
            encoding="utf-8",
        )
        (root / "sections" / "sub_detail.tex").write_text(
            "\\subsection{Multi-Head Detail}\n"
            "SUB_DETAIL_MARKER: Eight parallel heads.\n",
            encoding="utf-8",
        )
        (root / "sections" / "3.1_ablation.tex").write_text(
            "\\subsubsection{Ablation Study}\n"
            "DOTTED_ABLATION_MARKER: Removing positional encoding hurts.\n",
            encoding="utf-8",
        )
        (root / "sections" / "conclusion.tex").write_text(
            "\\section{Conclusion}\n"
            "CONCLUSION_MARKER: Parallelizable training achieved.\n",
            encoding="utf-8",
        )
        return root / "main.tex"

    return _build
