from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List
import psutil


def get_system_memory_info() -> Dict[str, Any]:
    vm = psutil.virtual_memory()
    total_gb = round(vm.total / (1024 ** 3), 2)
    avail_gb = round(vm.available / (1024 ** 3), 2)
    used_pct = round(vm.percent, 1)

    # Recommend chunk size based on available RAM
    if avail_gb < 2.0:
        rec_chunk = 50_000
    elif avail_gb < 4.5:
        rec_chunk = 100_000
    else:
        rec_chunk = 150_000

    return {
        "total_ram_gb": total_gb,
        "available_ram_gb": avail_gb,
        "used_ram_pct": used_pct,
        "recommended_chunk_size": rec_chunk,
    }


def estimate_dataset_memory(
    file_paths: List[str],
    row_count: int = 0,
    column_count: int = 0,
) -> Dict[str, Any]:
    mem = get_system_memory_info()
    total_disk_bytes = sum(Path(p).stat().st_size for p in file_paths if Path(p).exists())
    disk_mb = round(total_disk_bytes / (1024 ** 2), 2)

    # Naive float64/float32 dense matrix estimate
    if row_count > 0 and column_count > 0:
        naive_float32_gb = round((row_count * column_count * 4) / (1024 ** 3), 2)
    else:
        naive_float32_gb = round((total_disk_bytes * 2.2) / (1024 ** 3), 2)

    chunk_size = mem["recommended_chunk_size"]
    streaming_chunk_mb = round((chunk_size * max(column_count, 50) * 4) / (1024 ** 2), 1)

    needs_sampling_for_training = naive_float32_gb > (mem["available_ram_gb"] * 0.65)
    warning = None
    if needs_sampling_for_training:
        warning = (
            f"Full naive in-memory matrix (~{naive_float32_gb} GiB) exceeds safe available RAM "
            f"({mem['available_ram_gb']} GiB). SentryAI will preprocess via out-of-core streaming chunks "
            f"({chunk_size:,} rows/chunk, ~{streaming_chunk_mb} MB/chunk) and recommends failure-preserving "
            "training sampling (100k–1M rows) for model training."
        )

    return {
        **mem,
        "disk_size_mb": disk_mb,
        "estimated_naive_ram_gb": naive_float32_gb,
        "estimated_streaming_chunk_mb": streaming_chunk_mb,
        "strategy": "streaming_pyarrow_chunked",
        "needs_training_sampling": needs_sampling_for_training,
        "memory_warning": warning,
    }
