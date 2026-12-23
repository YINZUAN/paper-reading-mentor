"""Unit tests for scripts/validate_guide.py and skill metadata sanity checks."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

import validate_guide

SKILL_ROOT = Path(__file__).resolve().parent.parent

VALID_ZH_GUIDE = """# 论文精读笔记：Transformer 详解

## 1. 三分钟全局地图（4-Question Map）
- 核心点子（Section 1）：抛弃循环结构，用自注意力直接建模全局依赖。
- 效果与代价（Table 1）：BLEU 达到 28.4，训练速度明显加快。

## 2. 术语与前置知识拆墙表
- Self-Attention（自注意力）：让每个词直接看向句子里的其他词。

## 3. 核心方法拆解
整个工作流程分为输入嵌入、多头注意力和前馈网络（Section 3.2）。
关键公式为：
$$\\mathrm{Attention}(Q, K, V) = \\mathrm{softmax}\\left(\\frac{QK^T}{\\sqrt{d_k}}\\right)V$$
符号含义：
- `Q`：查询向量
- `K`：键向量
- `V`：值向量

## 4. 实验证据与批判性视角
表 1 显示消融实验中移除位置编码后指标下降，局限在于长序列计算复杂度较高。

## 5. 小白自测三问
1. 为什么要除以 $\\sqrt{d_k}$？
"""

VALID_EN_GUIDE = """# Paper Study Guide

## Bird's-Eye Map
Core idea (Section 1): replace recurrence with self-attention so tokens interact in parallel.

## Key Terms and Prerequisites
Self-attention lets each token attend to all other tokens directly.

## Method Walkthrough
The pipeline computes scaled dot-product attention (Eq. (1), Section 3.2):
$$\\mathrm{Attn}(Q,K,V) = \\mathrm{softmax}(QK^T / \\sqrt{d_k})V$$
Here the symbol Q denotes queries, K denotes keys, and V represents values.

## Evidence and Limitations
Table 1 reports 28.4 BLEU while ablation shows positional encoding is essential (Fig. 2).

## Comprehension Check
1. What happens if you remove positional encoding?
"""


def _check_map(report: dict) -> dict[str, dict]:
    return {c["check"]: c for c in report["checks"]}


def test_validate_valid_chinese_guide(tmp_path: Path) -> None:
    p = tmp_path / "zh_guide.md"
    p.write_text(VALID_ZH_GUIDE, encoding="utf-8")

    report = validate_guide.validate_guide(p)
    assert report["passed"] is True
    checks = _check_map(report)
    assert checks["formula_symbol_unpacked"]["passed"] is True
    assert checks["source_grounding_anchors"]["passed"] is True


def test_validate_valid_english_guide(tmp_path: Path) -> None:
    p = tmp_path / "en_guide.md"
    p.write_text(VALID_EN_GUIDE, encoding="utf-8")

    report = validate_guide.validate_guide(p)
    assert report["passed"] is True
    assert _check_map(report)["formula_symbol_unpacked"]["passed"] is True


def test_raw_template_fails_placeholder_check() -> None:
    template_path = SKILL_ROOT / "assets" / "study_note_template.md"
    report = validate_guide.validate_guide(template_path)

    assert report["passed"] is False
    checks = _check_map(report)
    assert checks["no_unfinished_placeholders"]["passed"] is False


@pytest.mark.parametrize(
    ("missing_check", "heading_text"),
    [
        ("section_bird_eye_map", "全局地图"),
        ("section_jargon_decoder", "术语"),
        ("section_method_walkthrough", "核心方法"),
        ("section_evidence_and_limits", "实验"),
        ("section_comprehension_quiz", "自测"),
    ],
)
def test_validate_fails_when_required_block_missing(
    tmp_path: Path, missing_check: str, heading_text: str
) -> None:
    blocks = {
        "全局地图": "全局地图说明 (Section 1)",
        "术语": "术语解释 (Section 2)",
        "核心方法": "核心方法流程 (Section 3)",
        "实验": "实验结果对比 (Table 1)",
        "自测": "自测三问",
    }
    del blocks[heading_text]
    p = tmp_path / "partial.md"
    p.write_text("\n\n".join(blocks.values()), encoding="utf-8")

    report = validate_guide.validate_guide(p)
    assert report["passed"] is False
    assert _check_map(report)[missing_check]["passed"] is False


def test_grounding_anchors_boundaries_and_diversity(tmp_path: Path) -> None:
    # False positives must NOT count toward grounding anchors
    false_pos = tmp_path / "fp.md"
    false_pos.write_text(
        "全局地图\n术语\n核心方法\n实验\n自测\n"
        "config1 config2 config3 setup. 1 setup. 2 setup. 3 stab1",
        encoding="utf-8",
    )
    report_fp = validate_guide.validate_guide(false_pos)
    assert report_fp["passed"] is False
    assert _check_map(report_fp)["source_grounding_anchors"]["passed"] is False

    # Valid diverse anchors must pass
    good = tmp_path / "good_anchors.md"
    good.write_text(
        "全局地图 (Section 3.2)\n术语 (Fig. 1)\n核心方法 (Eq. (2))\n"
        "实验 (pp. 4-5, 表 1)\n自测 (第 2 节)",
        encoding="utf-8",
    )
    report_good = validate_guide.validate_guide(good)
    assert report_good["passed"] is True
    assert _check_map(report_good)["source_grounding_anchors"]["passed"] is True


@pytest.mark.parametrize(
    "bad_placeholder",
    ["[TBD]", "[TODO]", "[待补充]", "【待填】", "<论文标题>", "<TODO>", "Figure Y", "Eq. (Y)"],
)
def test_placeholders_detected(tmp_path: Path, bad_placeholder: str) -> None:
    p = tmp_path / "ph.md"
    p.write_text(
        f"全局地图 (Section 1)\n术语 (Section 2)\n核心方法 (Table 1)\n实验\n自测\n{bad_placeholder}",
        encoding="utf-8",
    )
    report = validate_guide.validate_guide(p)
    assert report["passed"] is False
    assert _check_map(report)["no_unfinished_placeholders"]["passed"] is False


def test_benign_angle_brackets_allowed(tmp_path: Path) -> None:
    p = tmp_path / "benign.md"
    p.write_text(
        "全局地图 (Section 1)\n术语 (Section 2)\n核心方法 (Table 1)\n实验\n自测\n"
        "换行<br>链接<https://example.com>且数值对比 x < y。",
        encoding="utf-8",
    )
    report = validate_guide.validate_guide(p)
    assert report["passed"] is True
    assert _check_map(report)["no_unfinished_placeholders"]["passed"] is True


@pytest.mark.parametrize(
    "math_snippet",
    [
        "计算 $x$ 的取值",
        "设$x$为输入张量",
        "$$E = mc^2$$",
        "\\[y = Wx + b\\]",
        "\\(a + b\\)",
    ],
)
def test_math_without_symbol_explanation_fails(tmp_path: Path, math_snippet: str) -> None:
    p = tmp_path / "math_fail.md"
    p.write_text(
        f"全局地图 (Section 1)\n术语 (Section 2)\n核心方法 (Table 1)\n实验\n自测\n{math_snippet}",
        encoding="utf-8",
    )
    report = validate_guide.validate_guide(p)
    assert report["passed"] is False
    assert _check_map(report)["formula_symbol_unpacked"]["passed"] is False


def test_currency_and_code_spans_do_not_trigger_math_check(tmp_path: Path) -> None:
    p = tmp_path / "no_math.md"
    p.write_text(
        "全局地图 (Section 1)\n术语 (Section 2)\n核心方法 (Table 1)\n实验\n自测\n"
        "Cost dropped from $10 to $5, revenue grew from $100M to $500M.\n"
        "价格$100到$200，区间$10/$20，转义金额 \\$10 and \\$20。\n"
        "运行命令 `echo $HOME $PATH` 即可。\n",
        encoding="utf-8",
    )
    report = validate_guide.validate_guide(p)
    assert report["passed"] is True
    assert "formula_symbol_unpacked" not in _check_map(report)


def test_validate_cli_exit_codes(tmp_path: Path, monkeypatch, capsys) -> None:
    good = tmp_path / "good.md"
    good.write_text(VALID_ZH_GUIDE, encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["validate_guide.py", str(good)])
    assert validate_guide.main() == 0
    assert json.loads(capsys.readouterr().out)["passed"] is True

    bad = tmp_path / "bad.md"
    bad.write_text("incomplete guide", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["validate_guide.py", str(bad)])
    assert validate_guide.main() == 1
    assert json.loads(capsys.readouterr().out)["passed"] is False

    # Missing file
    monkeypatch.setattr(sys, "argv", ["validate_guide.py", str(tmp_path / "missing.md")])
    assert validate_guide.main() == 1
    assert json.loads(capsys.readouterr().out)["passed"] is False

    # Directory path
    monkeypatch.setattr(sys, "argv", ["validate_guide.py", str(tmp_path)])
    assert validate_guide.main() == 1
    assert json.loads(capsys.readouterr().out)["passed"] is False


def test_skill_metadata_and_eval_cases_sanity() -> None:
    # Verify all 6 translation files were completely removed in v2.0.0
    removed_files = [
        "scripts/prepare_translation.py",
        "scripts/validate_translation.py",
        "references/translation_guide.md",
        "assets/translation_template.md",
        "tests/test_prepare_translation.py",
        "tests/test_validate_translation.py",
    ]
    for rel in removed_files:
        assert not (SKILL_ROOT / rel).exists(), f"Translation file should be removed: {rel}"

    skill_md = SKILL_ROOT / "SKILL.md"
    assert skill_md.is_file()
    skill_text = skill_md.read_text(encoding="utf-8-sig")
    assert skill_text.startswith("---\n")
    assert "name: paper-reading-mentor" in skill_text

    eval_path = SKILL_ROOT / "evals" / "test_cases.json"
    eval_data = json.loads(eval_path.read_text(encoding="utf-8-sig"))
    assert eval_data["skill_name"] == "paper-reading-mentor"
    assert eval_data["version"] == "2.0.0"
    cases = eval_data["test_cases"]
    ids = [c["id"] for c in cases]
    assert ids == [f"TC-{i:02d}" for i in range(1, 11)]
    assert any(c["type"] == "edge_case_scanned_pdf" for c in cases)
    assert any(c["id"] == "TC-07" and c["type"] == "negative_trigger" for c in cases)
    assert not any("positive_trigger_translation" in c["type"] for c in cases)
    assert any(c["type"] == "positive_trigger_industry_lineage" for c in cases)
    assert any(c["type"] == "positive_trigger_algorithm_and_diagram" for c in cases)
    assert any(c["type"] == "positive_trigger_multi_table_reading" for c in cases)


# ---------------------------------------------------------------------------
# P0+P1 readability warning tests and Markdown formatting constraints
# ---------------------------------------------------------------------------


def test_pass1_number_density_warning_non_blocking(tmp_path: Path, monkeypatch, capsys) -> None:
    dense_guide = """# 论文精读笔记：FastCache

## 1. 三分钟全局地图（4-Question Map）
- 痛点（Section 1 / 2）：冷启动 40 s，传输开销 5.20 GB/s 与 18.50 ms，空闲显存 22.4%，重算 250K tokens，违约率 62.50% 降至 1.20%，延迟 840.50 ms，节省 14.2%。
- 核心点子（Section 3）：双阶段缓存架构。

## 2. 术语与前置知识拆墙表
- 暂无复杂缩写。

## 3. 核心方法拆解
输入 -> 优先级打分 -> 淘汰低分项 -> 输出（Section 3.2）。

## 4. 实验证据与批判性视角
表 1 显示消融实验证实关键模块有效，局限在于尚未验证跨节点迁移。

## 5. 小白自测三问
1. 如果去掉优先级淘汰策略会发生什么？
"""
    p = tmp_path / "dense_pass1.md"
    p.write_text(dense_guide, encoding="utf-8")

    report = validate_guide.validate_guide(p)
    assert report["passed"] is True  # warning only, never hard-blocks
    warn_map = {w["check"]: w for w in report["warnings"]}
    assert "pass1_number_density" in warn_map
    assert warn_map["pass1_number_density"]["severity"] == "warning"
    assert warn_map["pass1_number_density"]["count"] > validate_guide.MAX_PASS1_NUMBERS

    monkeypatch.setattr(sys, "argv", ["validate_guide.py", str(p)])
    assert validate_guide.main() == 0
    assert json.loads(capsys.readouterr().out)["passed"] is True

    # Trim Pass 1 to <= 3 anchor numbers and move exact metrics to Pass 2
    clean_guide = """# 论文精读笔记：FastCache

## 1. 三分钟全局地图（4-Question Map）
- 痛点（Section 1 / 2）：初始化需约 30 秒，而热缓存命中只要毫秒级。
- 效果与代价（Table 1）：最终将超时率从约 20%-60% 降至约 1%。

## 2. 术语与前置知识拆墙表
- 暂无复杂缩写。

## 3. 核心方法拆解
输入 -> 优先级打分 -> 淘汰低分项 -> 输出（Section 3.2）。

## 4. 实验证据与批判性视角
表 1 与第 6 节显示具体指标为 5.20 GB/s、18.50 ms、22.4%、840.50 ms、62.50% -> 1.20%、节省 14.2%。

## 5. 小白自测三问
1. 如果去掉优先级淘汰策略会发生什么？
"""
    p_clean = tmp_path / "clean_pass1.md"
    p_clean.write_text(clean_guide, encoding="utf-8")
    rep_clean = validate_guide.validate_guide(p_clean)
    assert rep_clean["passed"] is True
    assert not any(w["check"] == "pass1_number_density" for w in rep_clean["warnings"])

    # Template quota-reminder blockquote should not consume Pass 1 number quota
    quoted_guide = clean_guide.replace(
        "## 1. 三分钟全局地图（4-Question Map）\n",
        "## 1. 三分钟全局地图（4-Question Map）\n\n"
        "> 数字配额提醒：本节最多保留 2-3 个量级锚点数字，精确指标与基线对比统一放在第 4 节（Pass 2）。\n\n",
    ).replace(
        "- 效果与代价（Table 1）：最终将超时率从约 20%-60% 降至约 1%。",
        "- 效果与代价（Table 1）：最终将超时率从约 20%-60% 降至约 1%，仅需 2 阶段流水。",
    )
    p_quoted = tmp_path / "quoted_pass1.md"
    p_quoted.write_text(quoted_guide, encoding="utf-8")
    rep_quoted = validate_guide.validate_guide(p_quoted)
    assert rep_quoted["passed"] is True
    assert not any(w["check"] == "pass1_number_density" for w in rep_quoted["warnings"])


def test_undefined_frequent_acronyms_warning_and_whitelist(tmp_path: Path, monkeypatch, capsys) -> None:
    # 1. Whitelisted universal acronyms / units repeated many times -> no warning
    wl_guide = """# 论文精读笔记

## 1. 三分钟全局地图
用 CPU、GPU、API、PDF 和 GB、ms 这些常见词描述系统（Section 1）。
再次提到 CPU、GPU、API、PDF、GB、ms（Table 1）。

## 2. 术语与前置知识拆墙表
基础说明。

## 3. 核心方法拆解
流程说明（Section 3）。

## 4. 实验证据与批判性视角
实验结果良好。

## 5. 小白自测三问
1. 为什么这样设计？
"""
    p_wl = tmp_path / "wl.md"
    p_wl.write_text(wl_guide, encoding="utf-8")
    rep_wl = validate_guide.validate_guide(p_wl)
    assert rep_wl["passed"] is True
    assert rep_wl["warnings"] == []

    # 2. Undefined frequent domain acronyms -> warning (non-blocking)
    undef_guide = """# 论文精读笔记

## 1. 三分钟全局地图
本文解决 HNSW 索引构建慢与 MRR 下降问题（Section 1）。

## 2. 术语与前置知识拆墙表
仅解释普通概念。

## 3. 核心方法拆解
检索阶段结合 HNSW 与 BMQA 过滤，显著提升 MRR 与 NDCG 得分（Section 3）。

## 4. 实验证据与批判性视角
表 1 显示 BMQA 在多组实验中提升了 NDCG 指标。

## 5. 小白自测三问
1. 为什么这样设计？
"""
    p_undef = tmp_path / "undef.md"
    p_undef.write_text(undef_guide, encoding="utf-8")
    rep_undef = validate_guide.validate_guide(p_undef)
    assert rep_undef["passed"] is True
    warn_map = {w["check"]: w for w in rep_undef["warnings"]}
    assert "undefined_frequent_acronyms" in warn_map
    assert set(warn_map["undefined_frequent_acronyms"]["acronyms"]) >= {"HNSW", "MRR", "BMQA", "NDCG"}

    monkeypatch.setattr(sys, "argv", ["validate_guide.py", str(p_undef)])
    assert validate_guide.main() == 0
    _ = capsys.readouterr()

    # 3. Defining those acronyms via table or inline parentheses clears the warning
    def_guide = undef_guide.replace(
        "仅解释普通概念。",
        "| 术语 | 译名 | 解释 |\n| --- | --- | --- |\n"
        "| HNSW | 分层近邻图 | 加速向量检索的图索引 |\n"
        "| BMQA | 块量化近似 | 压缩候选向量的过滤方法 |\n\n"
        "此外，平均倒数排名（MRR）和归一化折损累计增益（NDCG）用于衡量排序质量。",
    )
    p_def = tmp_path / "def.md"
    p_def.write_text(def_guide, encoding="utf-8")
    rep_def = validate_guide.validate_guide(p_def)
    assert rep_def["passed"] is True
    assert not any(w["check"] == "undefined_frequent_acronyms" for w in rep_def["warnings"])


def _check_blank_line_before_lists(md_text: str) -> list[int]:
    """Return 1-based line numbers where a list block starts without a preceding blank line."""
    list_item_re = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")
    in_fence = False
    bad_lines: list[int] = []
    lines = md_text.splitlines()
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if list_item_re.match(line) and idx > 0:
            prev = lines[idx - 1]
            if prev.strip() != "" and not list_item_re.match(prev):
                bad_lines.append(idx + 1)
    return bad_lines


def test_skill_and_pedagogy_markdown_constraints() -> None:
    skill_path = SKILL_ROOT / "SKILL.md"
    pedagogy_path = SKILL_ROOT / "references" / "pedagogy_guide.md"

    skill_text = skill_path.read_text(encoding="utf-8-sig")
    pedagogy_text = pedagogy_path.read_text(encoding="utf-8-sig")

    # v2.0.0 size and line-count budgets for SKILL.md
    assert len(skill_text.splitlines()) <= 160, f"SKILL.md has {len(skill_text.splitlines())} lines (> 160)"
    assert skill_path.stat().st_size <= 12 * 1024, f"SKILL.md size {skill_path.stat().st_size} bytes (> 12 KB)"

    # Zero em-dash (\u2014) or en-dash (\u2013), blank line before every list
    for label, txt in (("SKILL.md", skill_text), ("pedagogy_guide.md", pedagogy_text)):
        assert "\u2014" not in txt, f"Found em-dash in {label}"
        assert "\u2013" not in txt, f"Found en-dash in {label}"
        bad = _check_blank_line_before_lists(txt)
        assert bad == [], f"List without preceding blank line in {label} at lines {bad}"

    # Zero leftover translation-mode references in active docs
    for rel in ("SKILL.md", "README.md", "references/pedagogy_guide.md", "references/quality_rubric.md"):
        doc_txt = (SKILL_ROOT / rel).read_text(encoding="utf-8-sig")
        for forbidden in ("Mode B", "prepare_translation", "validate_translation", "translation_guide", "translation_template"):
            assert forbidden not in doc_txt, f"Leftover '{forbidden}' found in {rel}"

    # Verify required v2.0.0 Pure Mode A protocols and visual degradation rules exist
    for keyword in (
        "Layer 0",
        "Layer 1",
        "rendered_figures",
        "Visual Available",
        "Text-Only Honest Degradation",
        "4-Step Flowchart",
        "5-Step Unfamiliar Algorithm",
        "4-Step Table Reading",
        "Industry Map & Reading Lineage",
        "translation requests",
    ):
        assert keyword in skill_text, f"Missing '{keyword}' in SKILL.md"


def test_algorithm_dry_run_and_table_direction_warnings_non_blocking(tmp_path: Path) -> None:
    # 1. Mentions Algorithm 1 with no dry-run/example + numeric table with no direction cues
    raw_guide = """# 论文精读笔记

## 1. 三分钟全局地图
核心点子：用分层索引架构加速查询（Section 1）。

## 2. 术语与前置知识拆墙表
| 术语 | 解释 |
| --- | --- |
| 缓存 | 暂存中间结果 |
| 队列 | 等待处理的任务列表 |

## 3. 核心方法拆解
本文在 Section 3 提出了 Algorithm 1 来做调度决策。

## 4. 实验证据与批判性视角
表 1 对比结果如下：

| 方案 | 延迟 | 违约率 |
| --- | --- | --- |
| 基线 | 320.4 ms | 28.40% |
| 本文 | 85.2 ms | 1.20% |

## 5. 小白自测三问
1. 为什么需要剪枝条件？
"""
    p_warn = tmp_path / "missing_cues.md"
    p_warn.write_text(raw_guide, encoding="utf-8")
    rep = validate_guide.validate_guide(p_warn)
    assert rep["passed"] is True
    warn_checks = {w["check"] for w in rep["warnings"]}
    assert "algorithm_missing_dry_run" in warn_checks
    assert "table_direction_unmarked" in warn_checks

    # 2. Adding a 3-item dry-run cue and ↑/↓ direction markers clears both warnings
    fixed_guide = raw_guide.replace(
        "本文在 Section 3 提出了 Algorithm 1 来做调度决策。",
        "本文在 Section 3 提出了 Algorithm 1，下面用 3 个样本做逐帧推演示例。",
    ).replace(
        "| 方案 | 延迟 | 违约率 |",
        "| 方案 | 延迟（↓ 越低越好） | 违约率（↓ 越低越好） |",
    )
    p_ok = tmp_path / "with_cues.md"
    p_ok.write_text(fixed_guide, encoding="utf-8")
    rep_ok = validate_guide.validate_guide(p_ok)
    assert rep_ok["passed"] is True
    warn_ok = {w["check"] for w in rep_ok["warnings"]}
    assert "algorithm_missing_dry_run" not in warn_ok
    assert "table_direction_unmarked" not in warn_ok

    # 3. Text-only glossary tables do NOT trigger table_direction_unmarked
    glossary_only = """# 论文精读笔记

## 1. 三分钟全局地图
核心点子（Section 1）。

## 2. 术语与前置知识拆墙表
| 术语 | 解释 |
| --- | --- |
| 预填充 | 首次读入提示词 |
| 解码 | 逐个生成新词 |

## 3. 核心方法拆解
工作流程说明（Section 3）。

## 4. 实验证据与批判性视角
表 1 显示结果优于基线。

## 5. 小白自测三问
1. 为什么？
"""
    p_gloss = tmp_path / "gloss_only.md"
    p_gloss.write_text(glossary_only, encoding="utf-8")
    rep_gloss = validate_guide.validate_guide(p_gloss)
    assert rep_gloss["passed"] is True
    assert not any(w["check"] == "table_direction_unmarked" for w in rep_gloss["warnings"])

