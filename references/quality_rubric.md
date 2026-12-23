# Enterprise Quality Rubric for Paper Reading Guides

Every reading walkthrough or exported study note should satisfy these five quality gates before delivery.

## 1. Grounding & Factual Fidelity (Zero Hallucination)

- Every quantitative claim, method step, and baseline comparison cites a specific location in the paper (`Section X`, `Table Y`, `Figure Z`, or `Page N`).
- Missing or unreadable content (such as scanned images or unresolved `.tex` includes) is explicitly flagged rather than guessed.
- Visual attributes of figures (colors, dashed vs. solid lines, borders, spatial box coordinates) are described **only** after inspecting a rendered PNG (`--render-figures`) or user screenshot; otherwise state the limitation honestly.

## 2. Cognitive Load Control

- Starts with a 4-Question Bird's-Eye Map before entering technical details, respecting the Pass 1 number quota (at most 2 to 3 anchor numbers).
- Avoids copying dense abstract phrasing verbatim; unpacks compressed sentences into clear cause-and-effect prose.
- Uses progressive disclosure for long papers instead of dumping all sections into one overwhelming block.

## 3. Jargon, Diagram, Algorithm & Math Accessibility

- Splits vocabulary into Layer 0 (industry foundations) and Layer 1 (paper innovations) and avoids stacking undefined uppercase acronyms.
- Unpacks flowcharts with a 4 to 5 node plain-language diagram and single-request walkthrough (adding legend decoding and eye-tracking only when an image was inspected).
- Explains unfamiliar algorithms with the 5-Step Algorithm Unpacking Protocol (counterexample, core insight, 3-item dry-run table, plain-code Rosetta, break-it guard rail).
- Explains featured equations with the 4-Part Formula Unpacking Protocol (Goal, Symbol Table, Design Intuition, Toy Number Walkthrough).

## 4. Critical & Balanced Perspective

- Decodes numeric tables with explicit units, optimization direction (`↑` / `↓`), fair baseline comparisons, and footnote audits (distinguishing real measurements from simulated projections).
- Explains assumptions, compute/data costs, and honest limitations, distinguishing what authors *claim* from what experiments *prove*.

## 5. Active Learning Closure

- Includes a 3-question comprehension check (concept, ablation/counterfactual, and limitation/application) to help the reader verify real understanding.
