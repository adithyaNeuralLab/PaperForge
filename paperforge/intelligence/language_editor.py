"""AI & deterministic language editing: voice, tense, acronyms, claims, and discipline profiles."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from paperforge.models import OriginType, ProvenanceRecord, ResearchPaperIR


DISCIPLINE_PROFILES: dict[str, dict[str, str]] = {
    "computer_science": {
        "style": "Direct active/passive hybrid, concise algorithmic terminology, standardized metrics (F1, latency, throughput).",
        "preferred_terms": "hyperparameters, dataset, preprocessing, end-to-end, runtime",
    },
    "electronics": {
        "style": "Precision hardware/signal phrasing with explicit SI units (dB, MHz, mW, ns).",
        "preferred_terms": "signal-to-noise ratio, bandwidth, power dissipation, CMOS, FPGA",
    },
    "mechanical": {
        "style": "Formal physical/experimental mechanics phrasing with explicit boundary conditions and tolerances.",
        "preferred_terms": "finite element, stress-strain, thermal conductivity, Reynolds number",
    },
    "biotechnology": {
        "style": "Standardized assay/protocol description with organism, concentration, and statistical p-values.",
        "preferred_terms": "in vitro, in vivo, p-value, fold-change, sequencing",
    },
    "medical": {
        "style": "Clinical evidence phrasing distinguishing cohort statistics, sensitivity/specificity, and ethics compliance.",
        "preferred_terms": "cohort, sensitivity, specificity, confidence interval, p-value",
    },
}

WEAK_OR_OVERGENERALIZED_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:proves beyond doubt|always works|100% accurate|never fails|completely solves)\b", re.I), "Overgeneralized claim; qualify scope and experimental conditions."),
    (re.compile(r"\b(?:obviously|clearly|everyone knows|undoubtedly|naturally)\b", re.I), "Informal/unsupported assertion; replace with evidence-backed phrasing."),
    (re.compile(r"\b(?:somehow|things|stuff|a lot|very good|huge improvement)\b", re.I), "Vague/ambiguous phrasing; quantify or use precise academic terminology."),
]


@dataclass
class EditSuggestion:
    """Single before-and-after language editing suggestion with explanation."""

    block_id: str
    category: str
    before: str
    after: str
    explanation: str


@dataclass
class LanguageEditReport:
    """Summary of grammar, voice, tense, acronym, and claim audits."""

    discipline: str
    suggestions: list[EditSuggestion] = field(default_factory=list)
    acronyms_expanded: dict[str, str] = field(default_factory=dict)
    tense_warnings: list[str] = field(default_factory=list)
    claim_warnings: list[str] = field(default_factory=list)


class LanguageEditor:
    """Performs academic editing, acronym expansion, voice conversion, and discipline profiling."""

    def analyze_and_edit(
        self,
        ir: ResearchPaperIR,
        discipline: str = "computer_science",
        voice_mode: Literal["preserve", "active", "passive"] = "preserve",
        apply_edits: bool = True,
    ) -> LanguageEditReport:
        report = LanguageEditReport(discipline=discipline)
        seen_acronyms: set[str] = set()

        common_acronyms = {
            "CNN": "Convolutional Neural Network",
            "RNN": "Recurrent Neural Network",
            "LSTM": "Long Short-Term Memory",
            "GAN": "Generative Adversarial Network",
            "NLP": "Natural Language Processing",
            "IoT": "Internet of Things",
            "FPGA": "Field-Programmable Gate Array",
            "ROC": "Receiver Operating Characteristic",
            "AUC": "Area Under the Curve",
            "RMSE": "Root Mean Square Error",
            "MAE": "Mean Absolute Error",
        }

        for blk in ir.all_blocks():
            if blk.block_type != "paragraph" or not blk.text.strip():
                continue
            original = blk.text
            updated = original

            # 1. Expand known acronyms on first occurrence if not already defined nearby
            for acro, full in common_acronyms.items():
                if re.search(rf"\b{acro}\b", updated) and acro not in seen_acronyms:
                    seen_acronyms.add(acro)
                    if full.lower() not in updated.lower():
                        updated = re.sub(rf"\b{acro}\b", f"{full} ({acro})", updated, count=1)
                        report.acronyms_expanded[acro] = full

            # 2. Voice conversion heuristics
            if voice_mode == "active":
                updated = re.sub(r"\bIt was observed that\b", "We observed that", updated)
                updated = re.sub(r"\bwas proposed by us\b", "we proposed", updated, flags=re.I)
            elif voice_mode == "passive":
                updated = re.sub(r"\bWe propose\b", "It is proposed", updated)
                updated = re.sub(r"\bWe evaluated\b", "Experiments evaluated", updated)

            # 3. Weak / overgeneralized claims detection
            for pat, msg in WEAK_OR_OVERGENERALIZED_PATTERNS:
                if pat.search(updated):
                    report.claim_warnings.append(f"{blk.block_id}: {msg}")

            # 4. Mixed past/present tense check inside Experimental/Results paragraphs
            past_hits = len(re.findall(r"\b(?:achieved|trained|evaluated|measured|observed|tested)\b", updated, re.I))
            pres_hits = len(re.findall(r"\b(?:achieves|trains|evaluates|measures|observes|tests)\b", updated, re.I))
            if past_hits >= 2 and pres_hits >= 2:
                report.tense_warnings.append(
                    f"{blk.block_id}: Mixed past ({past_hits}) and present ({pres_hits}) tense verbs in the same paragraph."
                )

            if updated != original:
                report.suggestions.append(
                    EditSuggestion(
                        block_id=blk.block_id,
                        category="acronym_or_voice",
                        before=original,
                        after=updated,
                        explanation="Standardized first-use acronym expansion and/or academic voice.",
                    )
                )
                if apply_edits:
                    if blk.original_text is None:
                        blk.original_text = original
                    blk.text = updated
                    blk.was_rewritten = True
                    blk.provenance = ProvenanceRecord(
                        item_id=blk.block_id,
                        item_kind="paragraph",
                        origin=OriginType.AI_REWRITTEN,
                        tool_or_model=f"language-editor:{discipline}",
                    )

        return report
