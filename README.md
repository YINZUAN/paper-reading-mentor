# Paper Reading Mentor (`v2.0.0`)

[![CI](https://github.com/YINZUAN/paper-reading-mentor/actions/workflows/ci.yml/badge.svg)](https://github.com/YINZUAN/paper-reading-mentor/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)
[![Agent Skill](https://img.shields.io/badge/Agent%20Skill-SKILL.md-brightgreen.svg)](SKILL.md)

An enterprise-grade, multi-file **Agent Skill** that guides beginners and cross-field readers to deeply understand academic papers in **PDF**, **Word (`.docx`)**, and **LaTeX (`.tex`)** formats.

> **中文简介**：专为零基础和跨领域读者打造的论文精读导师 Skill。通过确定性脚本预处理（双栏断词缝合、表格/算法/符号表抽取、按需原图切图）+ 结构化认知教学协议 + 自动化质量门禁，把“读不懂的学术论文”拆解成可验证、零黑话轰炸的渐进式学习体验。

## Why This Skill?

Asking an LLM to "summarize this paper" usually produces dense, jargon-heavy notes with broken two-column text, missed tables, and ungrounded numbers. **Paper Reading Mentor** solves this with a deterministic **Parse -> Teach -> Validate** pipeline:

- **Zero-Friction Pass 1 Onboarding**: Defaults immediately to beginner mode with a **2-3 anchor number quota** (no first-screen decimal overload) and a **two-layer jargon decoder** (`Layer 0` industry foundations + `Layer 1` paper-specific innovations).
- **Visual Flowchart & Diagram Protocol (5A)**: Generates a 4-5 node plain-language flowchart plus an eye-tracking guide backed by optional `--render-figures` PNG exports (and honest degradation when vision is unavailable).
- **Unfamiliar Algorithm Unpacking (5B)**: Teaches algorithms through a naive counterexample, 1-sentence core insight, 3-item dry-run state trace table, plain-code translation, and "delete-one-line" guard-rail analysis.
- **4-Part Formula Unpacking (5C)**: Translates key equations using Goal -> Symbol Table (cross-checked against auto-extracted `notation_table`) -> Design Intuition -> Toy Number Walkthrough.
- **Universal 4-Step Table Reading**: Covers 6 academic table archetypes (Feature Comparison, Notation, Main Benchmark, Ablation, Sensitivity/Stress-Test, Cross-Hardware/Regression) with explicit `↑`/`↓` directions and footnote audits.
- **On-Demand Field-Entry Roadmap**: Optional `Industry Map & Reading Lineage` strictly grounded in the paper's own `Related Work` and `References`.

## Installation & Usage

### Option 1: Skills CLI (`npx skills`)

```bash
npx skills add YINZUAN/paper-reading-mentor
```

### Option 2: Antigravity / Claude Code / Local Agent Workspace

Clone directly into your workspace or global skills folder:

```bash
# Workspace-scoped (Antigravity)
git clone https://github.com/YINZUAN/paper-reading-mentor.git .agents/skills/paper-reading-mentor

# Global (Antigravity)
git clone https://github.com/YINZUAN/paper-reading-mentor.git ~/.gemini/config/skills/paper-reading-mentor

# Global (Claude Code)
git clone https://github.com/YINZUAN/paper-reading-mentor.git ~/.claude/skills/paper-reading-mentor
```

### Option 3: Upload to Gemini Skills UI

Download `paper-reading-mentor-v2.0.0.zip` from [GitHub Releases](https://github.com/YINZUAN/paper-reading-mentor/releases) (or download the repository archive) and upload it via the Skills Manager UI.

### Example Prompts

- `"我是小白，请一步步带我读懂这篇 paper.pdf"`
- `"Explain Algorithm 1 and Table III in this paper from scratch"`
- `"Walk me through the core idea and equations in main.tex, then export a study note"`

## Repository Structure

```text
paper-reading-mentor/
├── SKILL.md                      # Compact workflow & trigger metadata (131 lines, ~9.9 KB)
├── README.md                     # Project overview & installation guide
├── LICENSE                       # MIT License
├── pyproject.toml                # Optional dependencies & pytest config
├── .github/workflows/ci.yml      # Automated pytest CI workflow
├── scripts/
│   ├── parse_paper.py            # Deterministic .pdf / .docx / .tex parser (+ --render-figures)
│   └── validate_guide.py         # QA gate & beginner readability warnings
├── references/
│   ├── pedagogy_guide.md         # 3-Pass, diagrams, algorithms, formulas, 6 table archetypes
│   └── quality_rubric.md         # 5-dimension QA rubric
├── assets/
│   └── study_note_template.md    # Reusable Markdown study note template
├── evals/
│   └── test_cases.json           # v2.0.0 positive, edge-case, and negative trigger suite (TC-01..TC-10)
└── tests/
    ├── conftest.py               # Synthetic PDF/DOCX/TEX fixture builders
    ├── test_parse_paper.py       # Unit tests for scripts/parse_paper.py
    └── test_validate_guide.py    # Unit tests for scripts/validate_guide.py
```

## CLI & Testing

Install optional parsing and test dependencies:

```bash
pip install -e ".[dev]"
```

Run the parser, validator, and unit tests locally (on Windows PowerShell, replace `python3` with `python`):

```bash
# Parse a paper (add --render-figures to export pages containing Figure/Fig. captions as PNG)
python3 scripts/parse_paper.py <sample.pdf|sample.docx|sample.tex> --out-dir /tmp/paper_test --render-figures --figure-dpi 150

# Validate a generated beginner study note
python3 scripts/validate_guide.py <generated_note.md>

# Run full unit test suite
pytest -v
```

## License

Released under the [MIT License](LICENSE).
