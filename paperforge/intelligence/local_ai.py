"""Offline hardware profiling, local inference backend selection, caching, and privacy mode."""

from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import psutil


@dataclass
class HardwareProfile:
    """Detected system RAM, CPU cores, and GPU VRAM for local model selection."""

    cpu_cores: int
    ram_total_gb: float
    ram_available_gb: float
    has_cuda: bool
    gpu_name: str = ""
    gpu_vram_gb: float = 0.0
    recommended_device: str = "cpu"
    recommended_quantization: str = "Q4_K_M"
    recommended_local_model: str = "qwen2.5:3b"
    recommended_context_window: int = 4096


def profile_hardware() -> HardwareProfile:
    """Inspect host RAM, CPU, and PyTorch CUDA VRAM to recommend safe local AI models."""
    vm = psutil.virtual_memory()
    ram_total = round(vm.total / (1024 ** 3), 2)
    ram_avail = round(vm.available / (1024 ** 3), 2)
    cores = psutil.cpu_count(logical=True) or 2

    has_cuda = False
    gpu_name = ""
    vram_gb = 0.0
    try:
        import torch

        if torch.cuda.is_available():
            has_cuda = True
            props = torch.cuda.get_device_properties(0)
            gpu_name = props.name
            vram_gb = round(props.total_memory / (1024 ** 3), 2)
    except Exception:
        pass

    if has_cuda and vram_gb >= 12.0:
        rec_model, quant, ctx, dev = "llama3.1:8b-instruct-q4_K_M", "Q4_K_M", 8192, "cuda"
    elif has_cuda and vram_gb >= 6.0:
        rec_model, quant, ctx, dev = "qwen2.5:7b-instruct-q4_0", "Q4_0", 4096, "cuda"
    elif ram_avail >= 16.0:
        rec_model, quant, ctx, dev = "llama3.2:3b-instruct-q4_K_M", "Q4_K_M", 4096, "cpu"
    else:
        rec_model, quant, ctx, dev = "qwen2.5:1.5b-instruct-q4_0", "Q4_0", 2048, "cpu"

    return HardwareProfile(
        cpu_cores=cores,
        ram_total_gb=ram_total,
        ram_available_gb=ram_avail,
        has_cuda=has_cuda,
        gpu_name=gpu_name,
        gpu_vram_gb=vram_gb,
        recommended_device=dev,
        recommended_quantization=quant,
        recommended_local_model=rec_model,
        recommended_context_window=ctx,
    )


class LocalInferenceCache:
    """Deterministic disk cache for offline/local chunk processing."""

    def __init__(self, cache_dir: Optional[str | Path] = None) -> None:
        preferred = Path(cache_dir or (Path.home() / ".paperforge" / "cache"))
        try:
            preferred.mkdir(parents=True, exist_ok=True)
            self.cache_dir = preferred
        except PermissionError:
            fallback = Path(tempfile.gettempdir()) / "paperforge_cache"
            fallback.mkdir(parents=True, exist_ok=True)
            self.cache_dir = fallback

    def _key_path(self, namespace: str, payload: str) -> Path:
        digest = hashlib.sha256(f"{namespace}:{payload}".encode("utf-8")).hexdigest()
        return self.cache_dir / f"{digest}.json"

    def get(self, namespace: str, payload: str) -> Optional[str]:
        p = self._key_path(namespace, payload)
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8")).get("value")
            except Exception:
                return None
        return None

    def set(self, namespace: str, payload: str, value: str) -> None:
        p = self._key_path(namespace, payload)
        p.write_text(json.dumps({"value": value}), encoding="utf-8")
