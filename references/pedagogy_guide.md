# Beginner Paper-Reading Pedagogy Guide

This reference defines the teaching methods used by `paper-reading-mentor` to turn dense academic writing, diagrams, algorithms, formulas, and tables into intuitive, verifiable understanding for true beginners.

## 1. Adapted Three-Pass Framework with Pass 1 Number Quota

Classic academic reading (Keshav's Three-Pass Method) assumes prior domain familiarity. For beginners, adapt it as follows:

- **Pass 1 (Bird's-Eye Map, 3 to 5 min)**: Read title, abstract, introduction's final paragraph, section headers, and conclusion. Answer the 4-Question Map without getting trapped in Section 3 math. **Number Quota**: include **at most 2 to 3 order-of-magnitude anchor numbers**. Defer decimal-level benchmarks, baselines, and ablations to Pass 2.
- **Pass 2 (Mechanism, Tables, and Evidence, 15 to 20 min)**: Present the simplified visual flow, diagram guidance, algorithm dry-run, and structured table reading guides. Skip proofs; focus on inputs, outputs, and why each component exists.
- **Pass 3 (Deep Dive on Demand)**: Unpack only the 1 to 3 load-bearing equations, edge cases, and ablation details that the reader actually needs.

### Zero-Friction Entry and Gear-Shift Prompt

Never block a beginner with a mandatory questionnaire before teaching. Default straight into **zero-background newcomer mode** and deliver Pass 1 immediately. End with a brief **lightweight gear-shift prompt (轻量换挡提示)** offering fast switches such as:

- Skip Layer 0 foundations and jump straight to diagrams, algorithms, math, or Pass 2 tables.
- Request the optional `Industry Map & Reading Lineage` submodule.
- Export a study note verified by `scripts/validate_guide.py`.

## 2. Two-Layer Jargon Scaffolding (Layer 0 vs. Layer 1)

Beginners stall most often when explanations use industry jargon to explain paper jargon. Split terms into two explicit layers:

- **Layer 0 (Industry Foundations / 行业前置基石, 3 to 5 terms)**: Core concepts shared across the entire subfield that a newcomer must understand before reading any paper in this area (for example, attention weights, token embeddings, cache hit rate, P95 tail latency, control group).
- **Layer 1 (Paper Innovations / 本论文核心新词, 3 to 6 terms)**: Algorithms, control loops, or formal definitions specific to this paper (for example, priority-weighted cache eviction, adaptive learning-rate warmup, dual-branch feature fusion).

**Plain-Language First Rule**: After introducing a term in Layer 0 or Layer 1, refer to it mainly by a clear plain-language label in prose rather than repeating chains of uppercase acronyms. Introduce any new acronym inline in parentheses on first appearance.

## 3. 4-Step Flowchart & Architecture Diagram Protocol (With Honest Visual Degradation)

System and architecture papers fail newcomers when described purely as text, yet guessing what an unseen figure looks like destroys trust. Always check visual availability first:

### Case A: Visual Available (Rendered PNG Inspected or User Screenshot Provided)

Read the actual image file from `rendered_figures` (`image_path`, generated via `--render-figures`) BEFORE writing a single word about figure styling. Then deliver all four steps:

1. **Minimal Chinese Plain-Language Flow Diagram (4 to 5 nodes)**: Draw a tiny Mermaid flowchart (`flowchart LR` or `flowchart TD`) or compact arrow flow showing only the primary input -> decision/control -> output loop in everyday language.
2. **Visual Legend Decoder (图元图例翻译)**: Decode real visual cues observed in the image: solid vs. dashed arrows, colored zones, borders, and operators (`+`, `x`, feedback loops).
3. **3-Step Eye-Tracking Path (原图三步视线路径)**: Give numbered instructions telling the reader exactly where to look first (entry box), which spine to trace second, and where the key innovation or feedback loop sits.
4. **Single-Request Walkthrough (单请求顺图走查)**: Trace 1 concrete input or request node by node through the diagram from arrival to output.

### Case B: Text-Only Honest Degradation (No Image or Non-Vision Model)

When no rendered PNG or user screenshot is available, or the current model cannot view images:

- **STRICT PROHIBITION**: Do NOT infer, invent, or guess colors, dashed vs. solid arrows, border styles, or spatial left/right/top/bottom box placement from caption text alone.
- Output **only** (1) the 4 to 5 node plain-language flowchart grounded in verified body text and (2) the single-request walkthrough.
- Close with an honest prompt explaining that the user can upload a screenshot of `Figure X` (or run `parse_paper.py --render-figures`) to unlock real visual legend decoding and eye-tracking guidance.

## 4. 5-Step Unfamiliar Algorithm Unpacking Protocol

A static formula explains a single calculation; an algorithm is a **moving state machine** with loops, sorting, capacity checks, and cross-step updates. Whenever teaching an `Algorithm X` block or unfamiliar algorithm, complete all five steps:

1. **Naive Baseline Counterexample (笨办法撞墙)**: Show 1 tiny concrete case where the most intuitive naive method (such as plain LRU eviction or a simple mean) breaks down.
2. **One-Sentence Core Insight (一句话灵魂)**: Strip away symbols and name the algorithm's single guiding trick in plain Chinese.
3. **3-Item Dry-Run Trace Table (3 样本逐帧手推演表)**: Run 3 tiny concrete items through 2 to 3 loop iterations inside a Markdown table tracking state changes step by step.
4. **Pseudocode-to-Plain-Code Rosetta (伪代码符号转白话代码)**: Translate dense pseudocode notation directly into 5 to 10 lines of readable pseudo-Python or plain steps (`A \ B` -> "from A, exclude B"; `[x]_+` -> `max(0, x)`; `arg min` -> "pick the item with the lowest score").
5. **Break-It Guard Rail (删一行看崩溃)**: Highlight 1 to 2 defensive branches that beginners tend to skip and describe what breaks if that line is deleted.

### Worked Example (Value-Density Cache Eviction)

- **Naive Counterexample**: Plain FIFO/LRU kicks out Item A (tiny lookup table reused in 2 seconds) just to make room for Item B (one huge file rarely touched again), paying high reload cost just to free a small slice of space.
- **Core Insight**: Rank candidate entries by **latency saved per storage slot** (value density) and keep the highest-density entries in fast memory first.
- **3-Item Dry-Run Trace Table** (Fast cache budget = 5 slots):

| Step | Candidate Item | Density (`saved_ms / slots`) | Decision | Remaining Budget |
| --- | --- | --- | --- | --- |
| 1 | A (saves 100 ms, 2 slots) | 50 ms/slot | Keep in fast cache | 3 slots |
| 2 | C (saves 60 ms, 2 slots) | 30 ms/slot | Keep in fast cache | 1 slot |
| 3 | B (saves 90 ms, 5 slots) | 18 ms/slot | Overflow -> store on disk | 1 slot |

- **Pseudocode-to-Plain-Code Rosetta**:
  - `C = S_active \ S_pinned` -> `candidates = [x for x in active_items if x not in pinned_items]`
  - `[t_disk - t_mem]_+` -> `benefit = max(0, disk_ms - mem_ms)`
  - `x* = arg max_{x in C} score(x)` -> `best_item = max(candidates, key=score)`
- **Break-It Guard Rail**: If you remove the `S_pinned` exclusion filter (`\ S_pinned`), the evictor can drop entries currently locked by an active transaction, triggering repeated fallback stalls.

## 5. The 4-Part Formula Unpacking Protocol

Whenever explaining an equation, cross-check symbols against the paper's Notation Table (`notation_table` in `parsed_paper.json`) if available, and include all four parts:

1. **One-Sentence Goal**: What question does this formula answer?
2. **Symbol Table**: List every symbol, subscript, and superscript in plain language.
3. **Design Intuition**: Explain *why* the authors chose this shape (for example, why a softmax, penalty term, or log scale).
4. **Toy Number Walkthrough**: Plug in tiny numbers (like `0.8`, `0.2`, `N=2`) so the beginner sees the arithmetic work.

### Example

Suppose a paper introduces a weighted loss: `L = L_task + lambda * L_reg`.

- **Goal**: Balance doing the main job well against keeping the model simple.
- **Symbols**: `L_task` = error on the main task; `L_reg` = penalty for overly complex behavior; `lambda` = a dial controlling how much we care about the penalty.
- **Intuition**: Without `lambda * L_reg`, the model might memorize noise. If `lambda` is too large, the model becomes too conservative and stops solving the task.
- **Toy Example**: If `L_task = 2.0`, `L_reg = 10.0`, and `lambda = 0.1`, total loss is `2.0 + 0.1 * 10.0 = 3.0`.

## 6. Universal 4-Step Table Reading Method and 6 Academic Table Archetypes

Beginners often skim past tables or misread bold numbers. Decode every key table using four fixed steps:

1. **Table Question**: Summarize in one sentence what claim this table tests.
2. **Header, Unit, and Direction Decoder**: Decode every column header, acronym, unit (`ms`, `GPU-h`, `tok`, `%`), footnote mark (`*`, dagger), and explicit optimization direction (`↑` higher is better / `↓` lower is better).
3. **Anchor Row Comparison**: Point to the paper's method row versus the **strongest fair baseline** (not weak strawmen) and narrate 1 to 2 exact values in plain Chinese.
4. **Hidden Caveat & Footnote Audit**: Read footnotes explicitly to separate simulated projections from real hardware measurements, flag higher resource cost behind better latency, and spot bold entries that trade off against other columns.

### The 6 Academic Table Archetypes

1. **Qualitative Architecture / Feature Comparison Table**: Matrix comparing systems across capabilities. Check whether the comparison criteria favor only the authors' design or cover fair baseline strengths too.
2. **System Notation / Symbol Table**: Group symbols into 3 to 4 intuitive buckets (Time indices, Capacities/Resources, Decision variables, Penalties/Costs) instead of reading row by row blindly.
3. **Main Quantitative Benchmark Table**: Always pair performance columns (latency/accuracy/SLO) with cost columns (GPU-hours, memory, compute) to verify gains are not merely bought by throwing extra hardware at the problem.
4. **Ablation Study Table (`w/o Module X`)**: Read by **delta relative to the `Full` row**. Rank which removed module causes the largest collapse (load-bearing pillar) versus minimal change (optional polish).
5. **Sensitivity / Distribution-Shift / Stress-Test Table**: Compare normal columns against shifted or worst-case columns (`Standard` vs. `Out-of-Distribution`) to check robustness when assumptions drift.
6. **Cross-Hardware Projection / Empirical Regression Table**: Always inspect footnotes for **projected/simulated vs. measured hardware**. For regression tables, explicitly decode significance stars (`* p<0.1`, `** p<0.05`, `*** p<0.01`), sign direction (+/-), and standard errors in parentheses.

## 7. Discipline-Specific Scaffolding

- **AI / Computer Science**: Highlight problem formulation (Input -> Model -> Output), dataset/benchmark bias, compute cost, and ablation tables.
- **Biology / Medicine**: Highlight study design (RCT vs. observational), sample size `n`, control group, statistical vs. clinical significance, and confounders.
- **Economics / Finance**: Highlight causal identification strategy (DiD, IV, RDD), data period, endogeneity risks, and economic magnitude vs. p-values.
- **Physics / Engineering**: Highlight governing assumptions, boundary conditions, approximation error, and real-world hardware constraints.

## 8. Optional On-Demand Playbook: Industry Map & Reading Lineage

Keep this playbook off the default first screen to prevent cognitive overload. Use strictly verified references from the paper's own `Related Work` and `References` sections (never invent unverified citations):

1. **Tech-Stack Position**: Place the paper inside a 3 to 4 layer industry stack (for example, Application -> Serving Engine -> Cluster Orchestration -> Hardware).
2. **3-Paper Reading Lineage**: Pick 3 cited predecessor/foundational papers in logical reading order, explaining in 1 sentence what gap each one solved.
3. **1 Minimal Hands-On Micro-Experiment**: Suggest one concrete 15 to 30 minute exercise (a small Python script, memory estimation calculation, or trace replay check) that turns reading into practical intuition.
