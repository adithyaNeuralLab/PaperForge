"""Semantic embedding, cosine similarity, and duplicate/redundancy detection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from paperforge.config import EmbeddingConfig
from paperforge.models import ContentBlock
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class DuplicatePair:
    """Pair of blocks identified as duplicate or redundant."""

    original_block_id: str
    duplicate_block_id: str
    similarity: float
    kind: str  # "exact" | "near_duplicate" | "redundant"


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", text.lower())).strip()


class SemanticAnalyzer:
    """Computes semantic similarity using SentenceTransformers (if available) or offline TF-IDF."""

    def __init__(self, config: Optional[EmbeddingConfig] = None) -> None:
        self.config = config or EmbeddingConfig()
        self._st_model = None
        if self.config.backend in ("sentence-transformers", "auto"):
            self._try_load_sentence_transformer()

    def _try_load_sentence_transformer(self) -> None:
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore

            self._st_model = SentenceTransformer(self.config.model_name, local_files_only=True)
            logger.info("Loaded local SentenceTransformer model '%s'.", self.config.model_name)
        except Exception:
            if self.config.backend == "sentence-transformers":
                logger.warning(
                    "SentenceTransformer '%s' unavailable offline; falling back to TF-IDF.",
                    self.config.model_name,
                )
            self._st_model = None

    @property
    def active_backend(self) -> str:
        return "sentence-transformers" if self._st_model is not None else "tfidf-cosine"

    def encode(self, texts: list[str]) -> np.ndarray:
        """Encode a list of texts into normalized L2 feature vectors."""
        if not texts:
            return np.zeros((0, 1), dtype=float)
        if self._st_model is not None:
            embs = self._st_model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
            return np.asarray(embs, dtype=float)

        vec = TfidfVectorizer(
            stop_words="english",
            ngram_range=(1, 2),
            max_features=4096,
            sublinear_tf=True,
        )
        try:
            mat = vec.fit_transform(texts)
            return mat.toarray()
        except ValueError:
            # All stop words or empty vocabulary fallback
            vec_fb = TfidfVectorizer(ngram_range=(1, 1))
            try:
                return vec_fb.fit_transform(texts).toarray()
            except ValueError:
                return np.eye(len(texts), dtype=float)

    def similarity_matrix(self, texts: list[str]) -> np.ndarray:
        """Compute pairwise cosine similarity matrix for ``texts``."""
        if len(texts) <= 1:
            return np.ones((len(texts), len(texts)), dtype=float)
        embs = self.encode(texts)
        return cosine_similarity(embs)

    def score_against_prototypes(
        self,
        texts: list[str],
        prototypes: dict[str, str],
    ) -> list[dict[str, float]]:
        """Score each text against prototype descriptions using shared TF-IDF or embedding space."""
        if not texts or not prototypes:
            return [{} for _ in texts]

        keys = list(prototypes.keys())
        proto_texts = [prototypes[k] for k in keys]
        combined = proto_texts + texts
        embs = self.encode(combined)
        proto_embs = embs[: len(keys)]
        text_embs = embs[len(keys) :]
        sims = cosine_similarity(text_embs, proto_embs)
        results: list[dict[str, float]] = []
        for row in sims:
            results.append({k: float(row[idx]) for idx, k in enumerate(keys)})
        return results

    def detect_duplicates(
        self,
        blocks: list[ContentBlock],
        dup_threshold: Optional[float] = None,
        redundant_threshold: Optional[float] = None,
    ) -> list[DuplicatePair]:
        """Identify exact, near-duplicate, and redundant prose blocks."""
        dup_th = dup_threshold or self.config.similarity_duplicate_threshold
        red_th = redundant_threshold or self.config.similarity_redundant_threshold

        prose_indices = [
            idx
            for idx, b in enumerate(blocks)
            if b.block_type in ("paragraph", "list_item", "quote") and len(b.text.split()) >= 6
        ]
        if len(prose_indices) < 2:
            return []

        texts = [blocks[i].text for i in prose_indices]
        norms = [_normalize_text(t) for t in texts]
        sim_mat = self.similarity_matrix(texts)

        findings: list[DuplicatePair] = []
        marked_dup: set[int] = set()

        for i in range(len(prose_indices)):
            if i in marked_dup:
                continue
            orig_blk = blocks[prose_indices[i]]
            for j in range(i + 1, len(prose_indices)):
                if j in marked_dup:
                    continue
                cand_blk = blocks[prose_indices[j]]
                if norms[i] and norms[i] == norms[j]:
                    marked_dup.add(j)
                    cand_blk.is_duplicate = True
                    cand_blk.duplicate_of_id = orig_blk.block_id
                    findings.append(
                        DuplicatePair(
                            original_block_id=orig_blk.block_id,
                            duplicate_block_id=cand_blk.block_id,
                            similarity=1.0,
                            kind="exact",
                        )
                    )
                    continue

                score = float(sim_mat[i, j])
                if score >= dup_th:
                    marked_dup.add(j)
                    cand_blk.is_duplicate = True
                    cand_blk.duplicate_of_id = orig_blk.block_id
                    findings.append(
                        DuplicatePair(
                            original_block_id=orig_blk.block_id,
                            duplicate_block_id=cand_blk.block_id,
                            similarity=round(score, 4),
                            kind="near_duplicate",
                        )
                    )
                elif score >= red_th:
                    findings.append(
                        DuplicatePair(
                            original_block_id=orig_blk.block_id,
                            duplicate_block_id=cand_blk.block_id,
                            similarity=round(score, 4),
                            kind="redundant",
                        )
                    )
        return findings

    def extract_keyphrases(self, texts: list[str], top_k: int = 6) -> list[str]:
        """Extract top grounded technical keyphrases from source texts using TF-IDF."""
        joined = [t for t in texts if t.strip()]
        if not joined:
            return []
        vec = TfidfVectorizer(
            stop_words="english",
            ngram_range=(1, 3),
            max_features=200,
        )
        try:
            mat = vec.fit_transform(joined)
        except ValueError:
            return []
        scores = np.asarray(mat.sum(axis=0)).ravel()
        terms = vec.get_feature_names_out()
        order = np.argsort(scores)[::-1]
        selected: list[str] = []
        for idx in order:
            term = str(terms[idx]).strip()
            if len(term) < 3 or term.isdigit():
                continue
            # Avoid substring duplicates
            if any(term in prev or prev in term for prev in selected):
                continue
            selected.append(term.title() if len(term.split()) > 1 else term)
            if len(selected) >= top_k:
                break
        return selected
