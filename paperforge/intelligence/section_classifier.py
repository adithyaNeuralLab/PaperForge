"""Hybrid rule-based + semantic embedding + optional LLM research section classifier."""

from __future__ import annotations

import json
import re
from typing import Optional

from paperforge.config import LLMConfig
from paperforge.intelligence.llm_provider import LLMProvider, OfflineDeterministicProvider
from paperforge.intelligence.prompts import CLASSIFY_CHUNK_PROMPT
from paperforge.intelligence.semantic_analyzer import SemanticAnalyzer
from paperforge.models import ContentBlock, SemanticRole
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


ROLE_PROTOTYPES: dict[str, str] = {
    SemanticRole.PROBLEM_STATEMENT.value: (
        "problem statement challenge bottleneck issue difficulty limitation in practice "
        "critical problem real-world demand motivates this research"
    ),
    SemanticRole.RESEARCH_OBJECTIVES.value: (
        "objective aim goal contribution of this paper we aim to investigate design develop "
        "key contributions summarize our main objectives"
    ),
    SemanticRole.RESEARCH_GAPS.value: (
        "research gap however existing methods fail lack fail to address remain unexplored "
        "unaddressed challenge insufficient accuracy high latency"
    ),
    SemanticRole.INTRODUCTION.value: (
        "background overview introduction recent advances rapid growth widely used domain context "
        "this paper is organized as follows"
    ),
    SemanticRole.LITERATURE_REVIEW.value: (
        "literature review prior studies previous authors surveyed earlier research studies investigated "
        "recent literature state of the art"
    ),
    SemanticRole.EXISTING_APPROACHES.value: (
        "existing approaches baseline methods traditional techniques conventional models prior works "
        "previous methods rely on classical algorithms"
    ),
    SemanticRole.PROPOSED_SOLUTION.value: (
        "proposed method approach framework solution we propose introduce novel design "
        "our approach overcomes addresses the problem"
    ),
    SemanticRole.SYSTEM_ARCHITECTURE.value: (
        "system architecture pipeline workflow components modules block diagram end-to-end "
        "architecture consists of three stages encoder decoder module"
    ),
    SemanticRole.ALGORITHMS_PSEUDOCODE.value: (
        "algorithm pseudocode step procedure complexity initialization iterative update "
        "for each epoch while convergence time complexity"
    ),
    SemanticRole.MODEL_ARCHITECTURE.value: (
        "model architecture neural network transformer attention layers hidden units activation "
        "loss function objective function mathematical formulation"
    ),
    SemanticRole.DATASET_DESCRIPTION.value: (
        "dataset benchmark corpus samples training split validation test set images records "
        "collected annotated classes distribution"
    ),
    SemanticRole.DATA_PREPROCESSING.value: (
        "data preprocessing normalization tokenization augmentation cleaning filtering "
        "resizing missing values feature extraction standardization"
    ),
    SemanticRole.EXPERIMENTAL_CONFIG.value: (
        "experimental setup implementation details hardware gpu cpu batch size learning rate "
        "optimizer adam epochs hyperparameters pytorch tensorflow"
    ),
    SemanticRole.EVALUATION_METRICS.value: (
        "evaluation metrics accuracy precision recall f1-score auc rmse mae bleu rouge "
        "measured using metric formula"
    ),
    SemanticRole.EXPERIMENTAL_RESULTS.value: (
        "experimental results table figure achieved accuracy latency throughput observed "
        "ablation study quantitative findings show that"
    ),
    SemanticRole.PERFORMANCE_COMPARISON.value: (
        "performance comparison outperforms baseline state-of-the-art compared with "
        "improvement over margin higher accuracy lower error"
    ),
    SemanticRole.LIMITATIONS.value: (
        "limitations threats to validity drawback constraint fails when edge case "
        "computational overhead memory requirement"
    ),
    SemanticRole.FUTURE_SCOPE.value: (
        "future work future scope extend investigate deploy real-time multi-modal "
        "promising direction next step"
    ),
    SemanticRole.CONCLUSION.value: (
        "conclusion conclude in summary this paper presented demonstrated findings "
        "overall effectiveness concluding remarks"
    ),
    SemanticRole.ACKNOWLEDGMENT.value: (
        "acknowledgment grant funding supported by thank reviewers laboratory"
    ),
}


RULE_PATTERNS: list[tuple[SemanticRole, list[re.Pattern[str]], float]] = [
    (
        SemanticRole.ABSTRACT,
        [re.compile(r"^\s*abstract\s*[:\-–—]", re.I)],
        0.95,
    ),
    (
        SemanticRole.KEYWORDS,
        [re.compile(r"^\s*(?:keywords|index terms)\s*[:\-–—]", re.I)],
        0.95,
    ),
    (
        SemanticRole.REFERENCES,
        [re.compile(r"^\s*(?:\[\d+\]|\d+\.)\s+[A-Z].*(?:19|20)\d{2}")],
        0.90,
    ),
    (
        SemanticRole.ACKNOWLEDGMENT,
        [re.compile(r"\b(?:acknowledg(?:e|ment)|funded by|supported by grant|we thank)\b", re.I)],
        0.88,
    ),
    (
        SemanticRole.CONCLUSION,
        [re.compile(r"\b(?:in conclusion|to conclude|in summary|we presented|concluding remarks)\b", re.I)],
        0.72,
    ),
    (
        SemanticRole.FUTURE_SCOPE,
        [re.compile(r"\b(?:future work|future scope|in the future|we plan to extend|as future direction)\b", re.I)],
        0.80,
    ),
    (
        SemanticRole.LIMITATIONS,
        [re.compile(r"\b(?:limitation|drawback|threats to validity|shortcoming|constraint of our)\b", re.I)],
        0.78,
    ),
    (
        SemanticRole.PERFORMANCE_COMPARISON,
        [re.compile(r"\b(?:outperforms?|compared (?:to|with)|baseline|state-of-the-art|sota|surpasses)\b", re.I)],
        0.65,
    ),
    (
        SemanticRole.EXPERIMENTAL_RESULTS,
        [re.compile(r"\b(?:ablation|table\s+[ivx\d]+ shows|fig\.?\s*\d+ illustrates|achieved\s+\d+(?:\.\d+)?%?|results demonstrate|results indicate)\b", re.I)],
        0.68,
    ),
    (
        SemanticRole.EVALUATION_METRICS,
        [re.compile(r"\b(?:evaluation metrics?|f1[- ]score|precision|recall|roc[- ]auc|rmse|mae|bleu|perplexity)\b", re.I)],
        0.66,
    ),
    (
        SemanticRole.EXPERIMENTAL_CONFIG,
        [re.compile(r"\b(?:hyperparameter|learning rate|batch size|epochs?|optimizer|adam|gpu|nvidia|rtx|a100|implemented in pytorch|experimental setup)\b", re.I)],
        0.75,
    ),
    (
        SemanticRole.DATA_PREPROCESSING,
        [re.compile(r"\b(?:preprocess(?:ing|ed)|normaliz(?:ation|ed)|tokeniz(?:ation|ed)|data augmentation|denoising|feature extraction)\b", re.I)],
        0.74,
    ),
    (
        SemanticRole.DATASET_DESCRIPTION,
        [re.compile(r"\b(?:dataset|corpus|benchmark|samples|training set|test set|validation split|annotated)\b", re.I)],
        0.70,
    ),
    (
        SemanticRole.ALGORITHMS_PSEUDOCODE,
        [re.compile(r"\b(?:algorithm\s+\d+|pseudocode|step\s+1|time complexity|o\([^\)]+\))\b", re.I)],
        0.76,
    ),
    (
        SemanticRole.SYSTEM_ARCHITECTURE,
        [re.compile(r"\b(?:system architecture|overall architecture|pipeline consists|module|workflow|block diagram)\b", re.I)],
        0.72,
    ),
    (
        SemanticRole.MODEL_ARCHITECTURE,
        [re.compile(r"\b(?:loss function|objective function|neural network|transformer|attention mechanism|hidden layer|formulated as)\b", re.I)],
        0.65,
    ),
    (
        SemanticRole.PROPOSED_SOLUTION,
        [re.compile(r"\b(?:we propose|in this paper,? we introduce|our proposed|novel framework|proposed methodology)\b", re.I)],
        0.74,
    ),
    (
        SemanticRole.RESEARCH_GAPS,
        [re.compile(r"\b(?:research gap|however,?\s+existing|fail to|remain(?:s)? unaddressed|few studies have)\b", re.I)],
        0.74,
    ),
    (
        SemanticRole.RESEARCH_OBJECTIVES,
        [re.compile(r"\b(?:main objective|key contributions?|this study aims|our goal is to|contributions are summarized)\b", re.I)],
        0.76,
    ),
    (
        SemanticRole.PROBLEM_STATEMENT,
        [re.compile(r"\b(?:problem statement|core challenge|critical bottleneck|major issue)\b", re.I)],
        0.74,
    ),
    (
        SemanticRole.EXISTING_APPROACHES,
        [re.compile(r"\b(?:existing approaches|conventional methods|traditional techniques|prior methods)\b", re.I)],
        0.66,
    ),
    (
        SemanticRole.LITERATURE_REVIEW,
        [re.compile(r"\b(?:literature review|related work|prior studies|previous research|et al\.)\b", re.I)],
        0.68,
    ),
]


HEADING_HINT_MAP: list[tuple[re.Pattern[str], SemanticRole]] = [
    (re.compile(r"intro|background|motivation", re.I), SemanticRole.INTRODUCTION),
    (re.compile(r"related|literature|prior|survey", re.I), SemanticRole.LITERATURE_REVIEW),
    (re.compile(r"problem", re.I), SemanticRole.PROBLEM_STATEMENT),
    (re.compile(r"objective|contribution", re.I), SemanticRole.RESEARCH_OBJECTIVES),
    (re.compile(r"method|approach|proposed|framework", re.I), SemanticRole.PROPOSED_SOLUTION),
    (re.compile(r"architecture|system design|model", re.I), SemanticRole.SYSTEM_ARCHITECTURE),
    (re.compile(r"algorithm|pseudocode", re.I), SemanticRole.ALGORITHMS_PSEUDOCODE),
    (re.compile(r"dataset|data collection", re.I), SemanticRole.DATASET_DESCRIPTION),
    (re.compile(r"preprocess", re.I), SemanticRole.DATA_PREPROCESSING),
    (re.compile(r"experiment|setup|implementation|material", re.I), SemanticRole.EXPERIMENTAL_CONFIG),
    (re.compile(r"metric", re.I), SemanticRole.EVALUATION_METRICS),
    (re.compile(r"result|finding|evaluation|ablation", re.I), SemanticRole.EXPERIMENTAL_RESULTS),
    (re.compile(r"compar|discussion", re.I), SemanticRole.PERFORMANCE_COMPARISON),
    (re.compile(r"limitation|threat", re.I), SemanticRole.LIMITATIONS),
    (re.compile(r"future", re.I), SemanticRole.FUTURE_SCOPE),
    (re.compile(r"conclu", re.I), SemanticRole.CONCLUSION),
    (re.compile(r"acknowledg", re.I), SemanticRole.ACKNOWLEDGMENT),
    (re.compile(r"reference|bibliograph", re.I), SemanticRole.REFERENCES),
]


class SectionClassifier:
    """Classifies research content blocks into granular SemanticRoles."""

    def __init__(
        self,
        semantic_analyzer: Optional[SemanticAnalyzer] = None,
        llm_provider: Optional[LLMProvider] = None,
    ) -> None:
        self.semantic_analyzer = semantic_analyzer or SemanticAnalyzer()
        self.llm_provider = llm_provider or OfflineDeterministicProvider(LLMConfig())

    def classify_blocks(
        self,
        blocks: list[ContentBlock],
        chunk_char_limit: int = 6000,
    ) -> list[ContentBlock]:
        """Classify every block using rule cues + embedding similarity + optional LLM refinement."""
        prose_blocks = [
            b for b in blocks if b.block_type in ("paragraph", "list_item", "quote", "code") and b.text.strip()
        ]
        if not prose_blocks:
            return blocks

        # Step 1: Embedding/TF-IDF prototype scores
        proto_scores = self.semantic_analyzer.score_against_prototypes(
            [b.text for b in prose_blocks],
            ROLE_PROTOTYPES,
        )

        ambiguous: list[ContentBlock] = []
        for blk, sim_map in zip(prose_blocks, proto_scores):
            combined_scores: dict[SemanticRole, float] = {r: 0.0 for r in SemanticRole}

            # Prototype embedding contribution
            for role_str, sim in sim_map.items():
                try:
                    r_enum = SemanticRole(role_str)
                    combined_scores[r_enum] += sim * 1.4
                except ValueError:
                    pass

            # Heading hint contribution (soft signal — can be overridden by strong text cues!)
            if blk.source_heading:
                for pat, h_role in HEADING_HINT_MAP:
                    if pat.search(blk.source_heading):
                        combined_scores[h_role] += 0.28
                        break

            # Rule-based pattern contribution
            for r_enum, patterns, weight in RULE_PATTERNS:
                hits = sum(1 for p in patterns if p.search(blk.text))
                if hits:
                    combined_scores[r_enum] += weight * hits

            # Code block strong prior
            if blk.block_type == "code":
                combined_scores[SemanticRole.ALGORITHMS_PSEUDOCODE] += 0.9

            ranked = sorted(combined_scores.items(), key=lambda kv: kv[1], reverse=True)
            best_role, best_score = ranked[0]
            if best_score <= 0.05:
                best_role = SemanticRole.INTRODUCTION
                best_score = 0.25

            # Normalize heuristic confidence into [0.35, 0.98]
            conf = min(0.98, max(0.35, best_score / 1.25))
            blk.classified_role = best_role
            blk.role_confidence = round(conf, 3)

            # Capture secondary roles if runner-up is also significant
            sec_roles = [
                r
                for r, sc in ranked[1:4]
                if sc >= 0.45 and r != best_role
            ]
            blk.secondary_roles = sec_roles

            if conf < 0.68:
                ambiguous.append(blk)

        # Step 2: Optional LLM refinement for low-confidence blocks in chunked batches
        if (
            ambiguous
            and not isinstance(self.llm_provider, type)
            and self.llm_provider.is_available()
        ):
            self._refine_with_llm(ambiguous, chunk_char_limit)

        # Step 3: Attach non-prose blocks (equation, figure, table) to neighboring prose role
        last_role = SemanticRole.PROPOSED_SOLUTION
        for blk in blocks:
            if blk.block_type in ("paragraph", "list_item", "quote", "code"):
                last_role = blk.classified_role
            elif blk.block_type == "equation":
                blk.classified_role = (
                    last_role
                    if last_role in (
                        SemanticRole.MODEL_ARCHITECTURE,
                        SemanticRole.PROPOSED_SOLUTION,
                        SemanticRole.ALGORITHMS_PSEUDOCODE,
                        SemanticRole.EVALUATION_METRICS,
                    )
                    else SemanticRole.MODEL_ARCHITECTURE
                )
                blk.role_confidence = 0.85
            elif blk.block_type in ("figure", "table"):
                cap = (
                    blk.figure.caption if blk.figure else (blk.table.caption if blk.table else "")
                ).lower()
                if any(k in cap for k in ("architecture", "framework", "pipeline", "workflow", "overview")):
                    blk.classified_role = SemanticRole.SYSTEM_ARCHITECTURE
                elif any(k in cap for k in ("dataset", "statistics", "hyperparameter", "setup")):
                    blk.classified_role = SemanticRole.EXPERIMENTAL_CONFIG
                elif any(k in cap for k in ("result", "accuracy", "comparison", "ablation", "performance")):
                    blk.classified_role = SemanticRole.EXPERIMENTAL_RESULTS
                else:
                    blk.classified_role = last_role
                blk.role_confidence = 0.82

        return blocks

    def _refine_with_llm(self, blocks: list[ContentBlock], chunk_char_limit: int) -> None:
        batch: list[dict[str, str]] = []
        char_acc = 0

        def _flush(items: list[dict[str, str]]) -> None:
            if not items:
                return
            prompt = CLASSIFY_CHUNK_PROMPT.format(paragraphs_json=json.dumps(items, indent=2))
            try:
                resp = self.llm_provider.complete_json(prompt)
                by_id = {b.block_id: b for b in blocks}
                for entry in resp.get("classifications", []):
                    bid = entry.get("block_id")
                    role_val = entry.get("primary_role")
                    if bid in by_id and role_val:
                        try:
                            by_id[bid].classified_role = SemanticRole(role_val)
                            by_id[bid].role_confidence = float(entry.get("confidence", 0.85))
                            sec = []
                            for sr in entry.get("secondary_roles", []):
                                try:
                                    sec.append(SemanticRole(sr))
                                except ValueError:
                                    pass
                            by_id[bid].secondary_roles = sec
                        except ValueError:
                            pass
            except Exception as exc:
                logger.warning("LLM classification refinement skipped for batch: %s", exc)

        for blk in blocks:
            txt = blk.text[:1500]
            if char_acc + len(txt) > chunk_char_limit and batch:
                _flush(batch)
                batch = []
                char_acc = 0
            batch.append({"block_id": blk.block_id, "text": txt})
            char_acc += len(txt)
        _flush(batch)
