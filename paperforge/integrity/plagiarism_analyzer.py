"""Local TF-IDF, MinHash, and embedding similarity & research integrity analysis."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Optional

from paperforge.intelligence.semantic_analyzer import SemanticAnalyzer
from paperforge.models import ResearchPaperIR


@dataclass
class SimilarityMatch:
    """Matched passage between target document and comparison source."""

    target_block_id: str
    source_label: str
    source_excerpt: str
    target_excerpt: str
    tfidf_similarity: float
    minhash_jaccard: float
    combined_score: float
    match_type: str  # "exact" | "paraphrase_candidate" | "self_plagiarism_candidate" | "internal_repetition"


@dataclass
class IntegrityReport:
    """Document integrity and textual similarity report (distinct from plagiarism determination)."""

    disclaimer: str = (
        "Similarity scores measure lexical/semantic overlap only and do NOT constitute an editorial "
        "or legal determination of plagiarism. Human review is required."
    )
    overall_similarity_percent: float = 0.0
    self_plagiarism_overlap_percent: float = 0.0
    matches: list[SimilarityMatch] = field(default_factory=list)
    unsupported_claims: list[str] = field(default_factory=list)
    inconsistent_values: list[str] = field(default_factory=list)
    potential_citation_fabrication_flags: list[str] = field(default_factory=list)


def _shingles(text: str, k: int = 4) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    if len(words) < k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def _minhash_signature(shingles: set[str], num_hashes: int = 64) -> list[int]:
    if not shingles:
        return [0] * num_hashes
    sig: list[int] = []
    for seed in range(num_hashes):
        min_h = None
        for sh in shingles:
            h = int(hashlib.md5(f"{seed}:{sh}".encode("utf-8")).hexdigest()[:12], 16)
            if min_h is None or h < min_h:
                min_h = h
        sig.append(min_h or 0)
    return sig


def minhash_jaccard(text_a: str, text_b: str, num_hashes: int = 64) -> float:
    """Estimate Jaccard similarity of 4-word shingles using MinHash signatures."""
    sa, sb = _shingles(text_a), _shingles(text_b)
    if not sa or not sb:
        return 0.0
    sig_a = _minhash_signature(sa, num_hashes=num_hashes)
    sig_b = _minhash_signature(sb, num_hashes=num_hashes)
    matches = sum(1 for a, b in zip(sig_a, sig_b) if a == b)
    return round(matches / num_hashes, 4)


class PlagiarismIntegrityAnalyzer:
    """Analyzes textual overlap, self-plagiarism, unsupported claims, and citation/number anomalies."""

    def __init__(self, semantic_analyzer: Optional[SemanticAnalyzer] = None) -> None:
        self.semantic_analyzer = semantic_analyzer or SemanticAnalyzer()

    def analyze(
        self,
        target_ir: ResearchPaperIR,
        reference_corpus: Optional[list[ResearchPaperIR]] = None,
        previous_versions: Optional[list[ResearchPaperIR]] = None,
        threshold: float = 0.55,
    ) -> IntegrityReport:
        report = IntegrityReport()
        target_blocks = [b for b in target_ir.all_blocks() if b.block_type == "paragraph" and len(b.text.split()) >= 8]

        # 1. Internal suspicious repetition
        dups = self.semantic_analyzer.detect_duplicates(target_blocks, dup_threshold=0.85, redundant_threshold=0.70)
        by_id = {b.block_id: b for b in target_blocks}
        for dp in dups:
            tb = by_id.get(dp.duplicate_block_id)
            ob = by_id.get(dp.original_block_id)
            if tb and ob:
                mh = minhash_jaccard(ob.text, tb.text)
                report.matches.append(
                    SimilarityMatch(
                        target_block_id=tb.block_id,
                        source_label=f"Internal ({ob.block_id})",
                        source_excerpt=ob.text[:200],
                        target_excerpt=tb.text[:200],
                        tfidf_similarity=dp.similarity,
                        minhash_jaccard=mh,
                        combined_score=round(0.6 * dp.similarity + 0.4 * mh, 4),
                        match_type="internal_repetition",
                    )
                )

        # 2. Cross-document similarity (reference corpus) & self-plagiarism (previous versions)
        def _compare_against(docs: list[ResearchPaperIR], is_self: bool) -> float:
            matched_blocks: set[str] = set()
            for doc in docs:
                src_label = doc.source_path or doc.title
                src_blocks = [b for b in doc.all_blocks() if b.block_type == "paragraph" and len(b.text.split()) >= 8]
                if not src_blocks or not target_blocks:
                    continue
                all_texts = [b.text for b in target_blocks] + [b.text for b in src_blocks]
                mat = self.semantic_analyzer.similarity_matrix(all_texts)
                n_t = len(target_blocks)
                for ti, tb in enumerate(target_blocks):
                    for si, sb in enumerate(src_blocks):
                        cos = float(mat[ti, n_t + si])
                        mh = minhash_jaccard(tb.text, sb.text)
                        comb = round(0.6 * cos + 0.4 * mh, 4)
                        if comb >= threshold:
                            matched_blocks.add(tb.block_id)
                            mtype = (
                                "self_plagiarism_candidate"
                                if is_self
                                else ("exact" if comb >= 0.90 else "paraphrase_candidate")
                            )
                            report.matches.append(
                                SimilarityMatch(
                                    target_block_id=tb.block_id,
                                    source_label=src_label,
                                    source_excerpt=sb.text[:200],
                                    target_excerpt=tb.text[:200],
                                    tfidf_similarity=round(cos, 4),
                                    minhash_jaccard=mh,
                                    combined_score=comb,
                                    match_type=mtype,
                                )
                            )
            return round(100.0 * len(matched_blocks) / max(1, len(target_blocks)), 2)

        if reference_corpus:
            report.overall_similarity_percent = _compare_against(reference_corpus, is_self=False)
        if previous_versions:
            report.self_plagiarism_overlap_percent = _compare_against(previous_versions, is_self=True)

        # 3. Unsupported claims & potential citation fabrication flags
        for blk in target_blocks:
            for sent in re.split(r"(?<=[.!?])\s+", blk.text):
                if re.search(r"\b(?:outperforms|state-of-the-art|previous work|prior studies)\b", sent, re.I) and not re.search(r"\[\d+\]|\\cite", sent):
                    report.unsupported_claims.append(f"{blk.block_id}: {sent.strip()[:160]}")

        for ref in target_ir.bibliography:
            if not ref.authors and not ref.doi and len(ref.title.split()) < 3:
                report.potential_citation_fabrication_flags.append(
                    f"Reference '{ref.key}' lacks verifiable authors, DOI, and complete title."
                )
            if ref.year.isdigit() and int(ref.year) > 2027:
                report.potential_citation_fabrication_flags.append(
                    f"Reference '{ref.key}' has future publication year '{ref.year}'."
                )

        # 4. Numerical consistency check (percentages reported in abstract vs results)
        if target_ir.abstract:
            abs_pcts = set(re.findall(r"\b\d+(?:\.\d+)?%", target_ir.abstract))
            body_pcts = set(re.findall(r"\b\d+(?:\.\d+)?%", " ".join(b.text for b in target_blocks)))
            for pct in sorted(abs_pcts - body_pcts):
                report.inconsistent_values.append(
                    f"Metric '{pct}' appears in Abstract but not in body Results/Methodology paragraphs."
                )

        return report
