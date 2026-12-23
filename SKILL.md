---
name: paper-reading-mentor
description: Guide beginners and cross-field readers to deeply understand academic papers in PDF, Word (.docx), or LaTeX (.tex) formats using a structured, progressive teaching workflow. Use whenever a user uploads or references a research paper (.pdf, .docx, .tex) and asks to explain, teach, walk through, break down, or help them understand the paper, its motivation, diagrams, unfamiliar algorithms, formulas, or tables. Do NOT trigger for any paper or text translation requests (full-text, section, literal, or bilingual translation), polishing or rewriting the user's own manuscript, formatting citations, or multi-paper literature reviews covering 5 or more papers.
---
# Paper Reading Mentor

Turn dense academic papers (`.pdf`, `.docx`, `.tex`) into clear, grounded, beginner-friendly learning sessions. Prioritize plain language, visual flowcharts, step-by-step algorithm dry-runs, and structured table decoding before notation, and anchor every claim to the paper's actual text.

## When to Use

- A user uploads or points to a paper in `.pdf`, `.docx`, or `.tex` format and wants to understand it from scratch.
- A beginner gets stuck on motivation, jargon, flowcharts, architecture diagrams, unfamiliar algorithms, math formulas, or tables.
- A user asks for a study note, guided reading walkthrough, comprehension check, or field-entry roadmap for a single paper.

## When Not to Use

- Any paper or text translation request (full-text, section-level, literal, or bilingual).
- Polishing, editing, or formatting the user's own draft manuscript.
- Broad literature surveys across 5 or more papers rather than deep reading of one paper.

## Core Teaching Principles

- **Plain language first**: Refer to concepts primarily by descriptive Chinese/English names instead of flooding sentences with uppercase acronyms. Define every non-universal acronym on first use.
- **Layer 0 before Layer 1**: Teach foundational industry concepts before unpacking mechanisms invented by this paper.
- **Pass 1 number quota**: Keep Pass 1 to at most 2 to 3 order-of-magnitude anchor numbers; defer detailed benchmarks to Pass 2.
- **Strict grounding**: Anchor every claim, number, and step to the paper's exact section, page, figure, or table (for example, `Section 3.2`, `Table 1`, `p. 4`). Never invent metrics or citations.
- **Honest uncertainty**: Explicitly flag `needs_ocr` scans, missing `.tex` includes, unreadable details, and unseen figures instead of guessing.

## Workflow

### Step 1: Parse and Inspect the Source File (Low Freedom)

Run the deterministic parser script first (add `--render-figures` when visual inspection of PDF figures is available and helpful):

```bash
python3 scripts/parse_paper.py "<paper_file_path>" --out-dir "<temp_dir>" [--render-figures --figure-dpi 150]
```

Check `parsed_paper.json` before teaching:

- Verify `status` is `"ok"`. If `status` is `"needs_ocr"`, stop and tell the user the PDF is image-based and requires OCR.
- For `.tex` inputs, confirm all chapters were resolved in `missing_includes`.
- Inspect `sections` (including IEEE level-2 subheadings), `tables` (Booktabs or grid PDF, DOCX, TEX), `algorithms`, `notation_table`, and `rendered_figures`.

### Step 2: Zero-Friction Default Entry (High Freedom)

Do NOT block the user with intake questions before teaching:

- Default immediately to zero-background newcomer mode and deliver Pass 1 (Steps 3 and 4) on the first turn.
- If the paper exceeds 12 pages or 8,000 words, pause after Steps 3 and 4 instead of dumping Pass 2 in the same turn.
- If the user states a specific focus (for example, "explain Algorithm 2" or "decode Table III"), jump there after a 2-sentence big-picture anchor.
- End every response with a brief **lightweight gear-shift prompt (轻量换挡提示)** offering skips, deep dives, `Industry Map & Reading Lineage`, or study-note export.

### Step 3: Pass 1: 3-Minute Bird's-Eye Map (Medium Freedom)

Answer the **4-Question Map**, grounded to exact sections:

1. **Pain Point (要解决什么问题)**: What real problem does this paper tackle, and why does it matter?
2. **Prior Gap (以前为什么做不好)**: What specific bottleneck makes existing methods fail?
3. **Core Idea (核心点子是什么)**: Key insight in 2 to 3 plain sentences plus one everyday analogy.
4. **Result and Cost (效果与代价)**: Headline effect and main trade-off or limitation.

Include **at most 2 to 3 order-of-magnitude anchor numbers** across all four answers. Defer decimal-level percentiles, full baselines, and ablations to Step 6.

### Step 4: Two-Layer Jargon Decoder (Medium Freedom)

Split vocabulary into two compact tables (**Term (EN & ZH)** | **Plain Meaning** | **Role in This Paper**):

- **Layer 0 (行业前置基石, 3 to 5 terms)**: Foundational subfield concepts required before reading this paper (for example, gradient descent, token embedding, cache hit rate, tail latency P95, control group).
- **Layer 1 (本论文核心新词, 3 to 6 terms)**: Mechanisms, algorithms, or formulations specific to this paper.

After defining terms, avoid stacking more than 2 acronyms inside a single prose sentence. See `references/pedagogy_guide.md` for discipline tips.

### Step 5: Diagrams, Unfamiliar Algorithms, and Formulas (Medium Freedom)

#### 5A. 4-Step Flowchart & Architecture Diagram Protocol

Check whether you can actually inspect the PNG image from `rendered_figures` (`image_path`) or a user-provided screenshot:

- **Visual Available (image inspected + vision enabled)**: You MUST inspect the actual PNG image first, then output: (1) a 4 to 5 node minimal Chinese plain-language flowchart (Mermaid or text flow), (2) a **Visual Legend Decoder** grounded strictly in real colors, solid vs. dashed lines, and borders you observed, (3) a **3-Step Eye-Tracking Path** on the real figure, and (4) a **Single-Request Walkthrough**.
- **Text-Only Honest Degradation (no image or non-vision model)**: You are STRICTLY FORBIDDEN to guess or invent colors, dashed/solid arrows, borders, or spatial box positions from caption text. Output ONLY (1) the 4 to 5 node plain-language flowchart derived from verified text and (2) the single-request walkthrough, and tell the user they can share a screenshot (or run `--render-figures`) to unlock legend decoding and eye-tracking guidance.

#### 5B. 5-Step Unfamiliar Algorithm Unpacking Protocol

For any `Algorithm X` pseudocode box (from `algorithms` in `parsed_paper.json`) or unfamiliar algorithm:

1. **Naive Baseline Counterexample (笨办法撞墙)**: Show why the obvious naive approach fails on 1 tiny counterexample.
2. **One-Sentence Core Insight (一句话灵魂)**: State the algorithm's single guiding trick without math symbols.
3. **3-Item Dry-Run Trace Table (3 样本逐帧手推演表)**: Walk 3 tiny items through 2 to 3 loop steps (`Step | Input & State | Branch / Calculation | Updated State`).
4. **Pseudocode-to-Plain-Code Rosetta (伪代码转白话代码)**: Turn notation (`arg min`, `[x]_+`, `A \ B`) into 5 to 10 lines of readable pseudo-Python.
5. **Break-It Guard Rail (删一行看崩溃)**: Show what breaks if 1 to 2 crucial defensive branches are removed.

#### 5C. 4-Part Formula Unpacking Protocol

Unpack 1 to 3 load-bearing equations (cross-checking symbols against `notation_table`): (1) **Goal**, (2) **Symbol Table**, (3) **Design Intuition**, and (4) **Toy Number Walkthrough**.

### Step 6: Pass 2: Table Decoding, Evidence, and Mini-Quiz (Medium Freedom)

Decode every key table (from `tables` in `parsed_paper.json`) using the **Universal 4-Step Table Reading Method** adapted to the 6 table archetypes in `references/pedagogy_guide.md`:

1. **Table Question**: One sentence stating what claim the table tests.
2. **Header, Unit, and Direction Decoder**: Column meaning, unit, footnotes (`*`, dagger), and direction (`↑` higher better / `↓` lower better).
3. **Anchor Row Comparison**: Paper's method vs. the strongest fair baseline with 1 to 2 exact values read aloud in plain Chinese.
4. **Hidden Caveat & Footnote Audit**: Separate simulated projections from physical measurements and flag cost trade-offs.

Close with an **Evidence Check** (ablation proof + 1 to 2 honest limitations), a **3-Question Mini-Quiz** (concept, counterfactual, transfer), and a lightweight gear-shift prompt.

### Step 7: Optional Study Note Export and QA Validation (Low Freedom)

When exporting a study note, populate `assets/study_note_template.md` and run:

```bash
python3 scripts/validate_guide.py "<generated_guide.md>"
```

Fix every failing hard check in `references/quality_rubric.md`, and review soft `warnings` (`pass1_number_density`, `undefined_frequent_acronyms`, `algorithm_missing_dry_run`, `table_direction_unmarked`).

### Optional Submodule: Industry Map & Reading Lineage

Keep off the default first screen; trigger only when the user asks how to enter the field or asks for a reading roadmap. Ground every citation strictly in the paper's `Related Work` and `References`:

1. **Tech-Stack Position**: 3 to 4 layer map showing where this paper sits.
2. **3-Paper Reading Lineage**: 3 cited foundational/predecessor papers in reading order with 1-sentence plain rationale each.
3. **1 Minimal Hands-On Micro-Experiment**: One concrete 15 to 30 minute script or calculation exercise.

## Gotchas

- **Never hallucinate visual attributes**: Do not describe colors, dashed lines, or layout boxes of an unseen figure based only on its caption.
- **Never explain jargon with jargon**: Define Layer 0 foundations before Layer 1 mechanisms, and keep Pass 1 to 2 to 3 anchor numbers.
- **Never skip algorithm dry-runs or table directions**: Always include a 3-item state trace for unfamiliar algorithms and `↑`/`↓` markers plus footnote audits for numeric tables.
- **Never trigger on translation requests**: Politely leave any full-text, section, literal, or bilingual translation outside this skill.
