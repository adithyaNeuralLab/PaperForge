"""Word/sentence/paragraph diffing, version history, comments, section locks, and author tracking."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from difflib import SequenceMatcher, unified_diff
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from paperforge.models import ResearchPaperIR
from paperforge.utils.file_manager import ensure_dir


class ReviewComment(BaseModel):
    """Inline comment, reviewer annotation, or tracked change suggestion."""

    comment_id: str
    author: str
    section_id: str
    block_id: Optional[str] = None
    kind: Literal["comment", "tracked_change", "reviewer_annotation"] = "comment"
    message: str
    suggested_text: Optional[str] = None
    status: Literal["open", "accepted", "rejected", "resolved"] = "open"
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class SectionLock(BaseModel):
    """Collaborative lock preventing concurrent edits on a section."""

    section_id: str
    locked_by: str
    locked_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class GranularDiffResult(BaseModel):
    """Word, sentence, paragraph, and structural differences between two manuscript versions."""

    structural_changes: list[str] = Field(default_factory=list)
    paragraph_changes: list[dict[str, str]] = Field(default_factory=list)
    sentence_diff_lines: list[str] = Field(default_factory=list)
    word_similarity: float = 1.0


class VersionCheckpoint(BaseModel):
    """Saved immutable snapshot of ResearchPaperIR."""

    version_id: str
    author: str
    message: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    ir_snapshot_path: str


class CollaborationState(BaseModel):
    """Collaborative editing state for multi-author manuscripts."""

    project_name: str
    approval_status: Literal["draft", "in_review", "approved_for_submission"] = "draft"
    approved_by: list[str] = Field(default_factory=list)
    locks: dict[str, SectionLock] = Field(default_factory=dict)
    comments: list[ReviewComment] = Field(default_factory=list)
    author_contributions: dict[str, list[str]] = Field(default_factory=dict)
    versions: list[VersionCheckpoint] = Field(default_factory=list)


def compute_granular_diff(ir_old: ResearchPaperIR, ir_new: ResearchPaperIR) -> GranularDiffResult:
    """Compute structural, paragraph-level, sentence-level, and word-level similarity diffs."""
    old_secs = [s.title for s in ir_old.sections]
    new_secs = [s.title for s in ir_new.sections]
    structural: list[str] = []
    if old_secs != new_secs:
        structural.append(f"Section outline changed: {old_secs} -> {new_secs}")

    old_paras = [b.text for b in ir_old.all_blocks() if b.block_type == "paragraph"]
    new_paras = [b.text for b in ir_new.all_blocks() if b.block_type == "paragraph"]

    para_changes: list[dict[str, str]] = []
    sm_p = SequenceMatcher(None, old_paras, new_paras)
    for tag, i1, i2, j1, j2 in sm_p.get_opcodes():
        if tag != "equal":
            para_changes.append(
                {
                    "op": tag,
                    "old": " | ".join(old_paras[i1:i2])[:200],
                    "new": " | ".join(new_paras[j1:j2])[:200],
                }
            )

    old_sents = [s.strip() for p in old_paras for s in p.split(". ") if s.strip()]
    new_sents = [s.strip() for p in new_paras for s in p.split(". ") if s.strip()]
    sent_diff = list(unified_diff(old_sents, new_sents, fromfile="previous", tofile="current", lineterm=""))

    old_words = " ".join(old_paras).split()
    new_words = " ".join(new_paras).split()
    word_sim = round(SequenceMatcher(None, old_words, new_words).ratio(), 4) if (old_words or new_words) else 1.0

    return GranularDiffResult(
        structural_changes=structural,
        paragraph_changes=para_changes,
        sentence_diff_lines=sent_diff,
        word_similarity=word_sim,
    )


class CollaborationManager:
    """Manages checkpoints, section locks, reviewer comments, contributions, and approvals."""

    def __init__(self, state_dir: str | Path, project_name: str = "paper") -> None:
        self.state_dir = ensure_dir(Path(state_dir))
        self.state_file = self.state_dir / "collaboration.json"
        if self.state_file.exists():
            self.state = CollaborationState.model_validate_json(self.state_file.read_text(encoding="utf-8"))
        else:
            self.state = CollaborationState(project_name=project_name)
            self._save()

    def _save(self) -> None:
        self.state_file.write_text(self.state.model_dump_json(indent=2), encoding="utf-8")

    def save_checkpoint(self, ir: ResearchPaperIR, author: str, message: str) -> VersionCheckpoint:
        ver_num = len(self.state.versions) + 1
        ver_id = f"v{ver_num:03d}"
        snap_path = ensure_dir(self.state_dir / "versions") / f"{ver_id}.json"
        snap_path.write_text(ir.model_dump_json(indent=2), encoding="utf-8")
        cp = VersionCheckpoint(version_id=ver_id, author=author, message=message, ir_snapshot_path=str(snap_path))
        self.state.versions.append(cp)
        self.record_contribution(author, f"checkpoint:{ver_id} ({message})")
        self._save()
        return cp

    def lock_section(self, section_id: str, author: str) -> SectionLock:
        existing = self.state.locks.get(section_id)
        if existing and existing.locked_by != author:
            raise PermissionError(f"Section '{section_id}' is already locked by '{existing.locked_by}'.")
        lock = SectionLock(section_id=section_id, locked_by=author)
        self.state.locks[section_id] = lock
        self._save()
        return lock

    def unlock_section(self, section_id: str, author: str) -> None:
        existing = self.state.locks.get(section_id)
        if existing and existing.locked_by != author:
            raise PermissionError(f"Cannot unlock section '{section_id}' locked by '{existing.locked_by}'.")
        self.state.locks.pop(section_id, None)
        self._save()

    def add_comment(
        self,
        author: str,
        section_id: str,
        message: str,
        block_id: Optional[str] = None,
        suggested_text: Optional[str] = None,
        kind: Literal["comment", "tracked_change", "reviewer_annotation"] = "comment",
    ) -> ReviewComment:
        cid = f"cmt_{len(self.state.comments) + 1:04d}"
        cmt = ReviewComment(
            comment_id=cid,
            author=author,
            section_id=section_id,
            block_id=block_id,
            kind=kind,
            message=message,
            suggested_text=suggested_text,
        )
        self.state.comments.append(cmt)
        self.record_contribution(author, f"{kind}:{section_id}")
        self._save()
        return cmt

    def record_contribution(self, author: str, action: str) -> None:
        self.state.author_contributions.setdefault(author, []).append(action)
        self._save()

    def approve_manuscript(self, approver: str) -> CollaborationState:
        if approver not in self.state.approved_by:
            self.state.approved_by.append(approver)
        self.state.approval_status = "approved_for_submission"
        self._save()
        return self.state
