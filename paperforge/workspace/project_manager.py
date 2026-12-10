"""Structured research project workspace with automatic backups and recovery."""

from __future__ import annotations

import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from paperforge.models import ResearchPaperIR
from paperforge.utils.file_manager import create_zip_archive, ensure_dir


WORKSPACE_SUBDIRS = (
    "inputs",
    "extracted",
    "references",
    "figures",
    "datasets",
    "outputs",
    "reports",
    "versions",
    "backups",
)


class ProjectMetadata(BaseModel):
    """Metadata stored in project.json for a PaperForge workspace."""

    project_id: str
    name: str
    template: str = "ieee-conference"
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    input_files: list[str] = Field(default_factory=list)
    dataset_files: list[str] = Field(default_factory=list)
    latest_ir_path: Optional[str] = None


class ResearchWorkspace:
    """Manages an isolated, recoverable project workspace for a single research paper."""

    def __init__(self, root_dir: str | Path) -> None:
        self.root = Path(root_dir)
        self.meta_file = self.root / "project.json"
        self.metadata: Optional[ProjectMetadata] = None

    def init_project(self, name: str, template: str = "ieee-conference") -> ProjectMetadata:
        ensure_dir(self.root)
        for sub in WORKSPACE_SUBDIRS:
            ensure_dir(self.root / sub)
        pid = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.lower()).strip("_") or "paper"
        if self.meta_file.exists():
            self.metadata = ProjectMetadata.model_validate_json(self.meta_file.read_text(encoding="utf-8"))
        else:
            self.metadata = ProjectMetadata(project_id=pid, name=name, template=template)
            self._save_meta()
        return self.metadata

    def _save_meta(self) -> None:
        if self.metadata:
            self.metadata.updated_at = datetime.now(timezone.utc).isoformat()
            self.meta_file.write_text(self.metadata.model_dump_json(indent=2), encoding="utf-8")

    def add_input_file(self, src_path: str | Path) -> Path:
        src = Path(src_path)
        dst = ensure_dir(self.root / "inputs") / src.name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        if self.metadata and str(dst) not in self.metadata.input_files:
            self.metadata.input_files.append(str(dst))
            self._save_meta()
        return dst

    def add_dataset_file(self, src_path: str | Path) -> Path:
        src = Path(src_path)
        dst = ensure_dir(self.root / "datasets") / src.name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        if self.metadata and str(dst) not in self.metadata.dataset_files:
            self.metadata.dataset_files.append(str(dst))
            self._save_meta()
        return dst

    def save_ir(self, ir: ResearchPaperIR, filename: str = "paper_ir.json") -> Path:
        out = ensure_dir(self.root / "extracted") / filename
        out.write_text(ir.model_dump_json(indent=2), encoding="utf-8")
        if self.metadata:
            self.metadata.latest_ir_path = str(out)
            self._save_meta()
        return out

    def create_backup(self, label: Optional[str] = None) -> Path:
        """Create a timestamped ZIP backup of inputs, extracted IR, outputs, and metadata."""
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        tag = f"_{label}" if label else ""
        backups_dir = ensure_dir(self.root / "backups")
        zip_path = backups_dir / f"backup_{ts}{tag}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(self.root.rglob("*")):
                if item.is_file() and backups_dir not in item.parents:
                    zf.write(item, arcname=item.relative_to(self.root))
        return zip_path

    def restore_backup(self, backup_zip: str | Path) -> Path:
        """Restore workspace files from a backup archive."""
        bp = Path(backup_zip)
        with zipfile.ZipFile(bp, "r") as zf:
            zf.extractall(self.root)
        if self.meta_file.exists():
            self.metadata = ProjectMetadata.model_validate_json(self.meta_file.read_text(encoding="utf-8"))
        return self.root
