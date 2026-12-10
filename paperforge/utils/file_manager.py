"""Safe file management utilities that protect original inputs."""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path
from typing import Iterable, Optional

from paperforge.utils.exceptions import DocumentAccessError, UnsupportedFormatError


def ensure_dir(path: Path) -> Path:
    """Create directory (and parents) if missing and return the resolved Path."""
    resolved = Path(path)
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def validate_input_file(path: str | Path, allowed_extensions: Iterable[str]) -> Path:
    """Verify input file exists, is a regular file, and has an allowed extension."""
    file_path = Path(path)
    if not file_path.exists():
        raise DocumentAccessError(f"Input file does not exist: {file_path}")
    if not file_path.is_file():
        raise DocumentAccessError(f"Input path is not a file: {file_path}")
    ext = file_path.suffix.lower()
    allowed = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in allowed_extensions}
    if ext not in allowed:
        raise UnsupportedFormatError(
            f"Unsupported file extension '{ext}' for {file_path}. Expected one of: {sorted(allowed)}"
        )
    return file_path


def safe_output_path(output_path: str | Path, input_path: Optional[str | Path] = None) -> Path:
    """Ensure output path never overwrites the original input file."""
    out = Path(output_path).resolve()
    if input_path is not None:
        inp = Path(input_path).resolve()
        if out == inp:
            stem = out.stem + "_paperforge"
            out = out.with_name(f"{stem}{out.suffix}")
    ensure_dir(out.parent)
    return out


def compute_sha256(data: bytes) -> str:
    """Return hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def create_zip_archive(source_dir: str | Path, zip_path: str | Path) -> Path:
    """Package all files inside ``source_dir`` into a ZIP archive at ``zip_path``."""
    src = Path(source_dir)
    dst = Path(zip_path)
    ensure_dir(dst.parent)
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(src.rglob("*")):
            if item.is_file() and item.resolve() != dst.resolve():
                zf.write(item, arcname=item.relative_to(src))
    return dst


def copy_assets(asset_paths: Iterable[Path], target_assets_dir: Path) -> list[Path]:
    """Copy asset files into ``target_assets_dir`` preserving filenames."""
    ensure_dir(target_assets_dir)
    copied: list[Path] = []
    for src in asset_paths:
        if src.exists() and src.is_file():
            dst = target_assets_dir / src.name
            if src.resolve() != dst.resolve():
                shutil.copy2(src, dst)
            copied.append(dst)
    return copied
