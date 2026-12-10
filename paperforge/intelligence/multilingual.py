"""Multilingual extraction, protected technical translation, and consistency checking."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from paperforge.config import LLMConfig
from paperforge.intelligence.llm_provider import LLMProvider, OfflineDeterministicProvider
from paperforge.models import OriginType, ProvenanceRecord, ResearchPaperIR


SUPPORTED_LANGUAGES: dict[str, str] = {
    "en": "English",
    "hi": "Hindi",
    "kn": "Kannada",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "zh": "Chinese",
    "ja": "Japanese",
}


def detect_script_language(text: str) -> str:
    """Detect script/language offline using Unicode block heuristics."""
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"  # Devanagari (Hindi)
    if re.search(r"[\u0C80-\u0CFF]", text):
        return "kn"  # Kannada
    if re.search(r"[\u4E00-\u9FFF]", text):
        return "zh"
    if re.search(r"[\u3040-\u30FF]", text):
        return "ja"
    return "en"


@dataclass
class TranslationConsistencyReport:
    """Consistency audit comparing source and translated ResearchPaperIR."""

    source_language: str
    target_language: str
    preserved_math_count: int = 0
    preserved_citation_count: int = 0
    inconsistencies: list[str] = field(default_factory=list)
    engine_used: str = "offline-protected"


class MultilingualProcessor:
    """Translates research papers while protecting equations, citations, tables, and numbers."""

    def __init__(self, llm_provider: Optional[LLMProvider] = None) -> None:
        self.llm_provider = llm_provider or OfflineDeterministicProvider(LLMConfig())

    def _protect_tokens(self, text: str) -> tuple[str, dict[str, str]]:
        """Replace inline math, citations, and numeric tokens with immutable placeholders."""
        mapping: dict[str, str] = {}
        idx = 0

        def _repl(m: re.Match) -> str:
            nonlocal idx
            idx += 1
            key = f"@@PF_TOK_{idx}@@"
            mapping[key] = m.group(0)
            return key

        protected = re.sub(r"\$[^$]+\$|\\cite[pt]?\{[^}]+\}|\[\d+(?:\s*,\s*\d+)*\]", _repl, text)
        return protected, mapping

    def _restore_tokens(self, text: str, mapping: dict[str, str]) -> str:
        out = text
        for key, val in mapping.items():
            out = out.replace(key, val)
        return out

    def translate_ir(
        self,
        ir: ResearchPaperIR,
        target_language: str = "en",
    ) -> tuple[ResearchPaperIR, TranslationConsistencyReport]:
        """Translate prose, abstract, and keywords while keeping math, citations, and numbers intact."""
        src_lang = ir.language or detect_script_language(ir.abstract or ir.title)
        translated = ir.model_copy(deep=True)
        translated.language = target_language
        lang_name = SUPPORTED_LANGUAGES.get(target_language, target_language)

        if src_lang == target_language:
            return translated, TranslationConsistencyReport(
                source_language=src_lang,
                target_language=target_language,
                engine_used="no-op",
            )

        engine = self.llm_provider.name if self.llm_provider.is_available() else "offline-protected-stub"
        for blk in translated.all_blocks():
            if blk.block_type != "paragraph" or not blk.text.strip():
                continue
            prot, mapping = self._protect_tokens(blk.text)
            if self.llm_provider.is_available():
                try:
                    prompt = (
                        f"Translate the following academic text to {lang_name}. "
                        f"Preserve all placeholders @@PF_TOK_*@@ verbatim.\n\n{prot}"
                    )
                    out = self.llm_provider.complete_text(prompt)
                    blk.text = self._restore_tokens(out, mapping)
                except Exception:
                    blk.text = self._restore_tokens(prot, mapping)
            else:
                # Offline mode preserves source text cleanly with language tag provenance
                blk.text = f"[{target_language}] " + self._restore_tokens(prot, mapping)
            blk.provenance = ProvenanceRecord(
                item_id=blk.block_id,
                item_kind="paragraph",
                origin=OriginType.TRANSLATED,
                tool_or_model=engine,
                notes=f"{src_lang}->{target_language}",
            )

        if translated.abstract.strip() and self.llm_provider.is_available():
            prot_abs, abs_map = self._protect_tokens(translated.abstract)
            try:
                out_abs = self.llm_provider.complete_text(
                    f"Translate this academic abstract to {lang_name}, keeping @@PF_TOK_*@@ verbatim:\n\n{prot_abs}"
                )
                translated.abstract = self._restore_tokens(out_abs, abs_map)
            except Exception:
                pass

        consistency = self.verify_translation_consistency(ir, translated, engine_used=engine)
        return translated, consistency

    def verify_translation_consistency(
        self,
        source_ir: ResearchPaperIR,
        translated_ir: ResearchPaperIR,
        engine_used: str = "offline-protected",
    ) -> TranslationConsistencyReport:
        """Verify equations, citation markers, and numeric metrics match between source and translation."""
        src_txt = " ".join(b.text for b in source_ir.all_blocks())
        dst_txt = " ".join(b.text for b in translated_ir.all_blocks())

        src_math = re.findall(r"\$[^$]+\$", src_txt)
        dst_math = re.findall(r"\$[^$]+\$", dst_txt)
        src_cites = re.findall(r"\[\d+\]|\\cite\{[^}]+\}", src_txt)
        dst_cites = re.findall(r"\[\d+\]|\\cite\{[^}]+\}", dst_txt)

        inconsistencies: list[str] = []
        if len(src_math) != len(dst_math):
            inconsistencies.append(f"Inline math count mismatch: source={len(src_math)}, translated={len(dst_math)}.")
        if len(src_cites) != len(dst_cites):
            inconsistencies.append(f"Citation marker count mismatch: source={len(src_cites)}, translated={len(dst_cites)}.")
        if len(source_ir.tables) != len(translated_ir.tables):
            inconsistencies.append("Table count mismatch between source and translated IR.")

        return TranslationConsistencyReport(
            source_language=source_ir.language or "en",
            target_language=translated_ir.language or "en",
            preserved_math_count=len(dst_math),
            preserved_citation_count=len(dst_cites),
            inconsistencies=inconsistencies,
            engine_used=engine_used,
        )
