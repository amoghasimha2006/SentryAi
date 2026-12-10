from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import numpy as np
import pandas as pd


def generate_backblaze_sample_csv(
    output_path: str,
    num_drives: int = 120,
    num_days: int = 30,
    failure_drive_count: int = 18,
    seed: int = 42,
    unconfirmed_degradation_drives: int = 0,
) -> str:
    """
    Generate a realistic Backblaze-schema SMART CSV file for local testing and beginner onboarding
    when real Backblaze CSV files have not yet been uploaded.
    Always labeled as a Backblaze-schema sample dataset, never as live physical hardware.
    """
    rng = np.random.default_rng(seed)
    models = [
        ("ST12000NM0008", 12000138625024),
        ("ST8000NM0055", 8001563222016),
        ("HGST HMS5C4040ALE640", 4000787030016),
        ("TOSHIBA MG07ACA14TA", 14000519643136),
    ]
    datacenters = ["sac0", "sac2", "phx1"]
    start_date = date(2024, 1, 1)

    failing_indices = set(rng.choice(num_drives, size=min(failure_drive_count, num_drives), replace=False))
    unconfirmed_indices = set(index for index in range(num_drives) if index not in failing_indices)
    unconfirmed_indices = set(sorted(unconfirmed_indices)[:unconfirmed_degradation_drives])
    rows = []

    for d_idx in range(num_drives):
        serial = f"SAMPZ{100000 + d_idx:06d}"
        model_name, cap_bytes = models[d_idx % len(models)]
        dc = datacenters[d_idx % len(datacenters)]
        cluster_id = str(d_idx % 4)
        pod_id = str(d_idx % 8)
        slot_num = int(d_idx % 45)
        is_failing = d_idx in failing_indices
        low_fail = min(num_days - 1, max(1, num_days // 2))
        fail_day = int(rng.integers(low_fail, num_days)) if is_failing else None

        base_poh = int(rng.integers(5000, 38000))
        base_temp = float(rng.normal(31.0, 3.0))
        reallocated = 0.0
        uncorrectable = 0.0
        cmd_timeout = 0.0
        pending = 0.0
        offline_unc = 0.0

        for day in range(num_days):
            if fail_day is not None and day > fail_day:
                break

            cur_date = start_date + timedelta(days=day)
            days_left = (fail_day - day) if fail_day is not None else 999
            if d_idx in unconfirmed_indices:
                days_left = num_days - day

            # Simulate realistic SMART degradation trajectory in the days prior to failure
            if (is_failing or d_idx in unconfirmed_indices) and days_left <= 12:
                severity = (13 - days_left) / 12.0
                reallocated += float(rng.poisson(2.5 * severity + 0.3))
                uncorrectable += float(rng.poisson(1.4 * severity))
                cmd_timeout += float(rng.poisson(1.1 * severity))
                pending += float(rng.poisson(1.8 * severity))
                offline_unc += float(rng.poisson(1.2 * severity))
                temp = base_temp + 4.5 * severity + float(rng.normal(0, 0.8))
            else:
                if rng.random() < 0.02:
                    reallocated += 1.0
                temp = base_temp + float(rng.normal(0, 0.7))

            failure_flag = 1 if (fail_day is not None and day == fail_day) else 0

            rows.append(
                {
                    "date": cur_date.isoformat(),
                    "serial_number": serial,
                    "model": model_name,
                    "capacity_bytes": cap_bytes,
                    "failure": failure_flag,
                    "datacenter": dc,
                    "cluster_id": cluster_id,
                    "pod_id": pod_id,
                    "pod_slot_num": slot_num,
                    "smart_1_normalized": max(50, int(100 - min(40, reallocated * 0.5))),
                    "smart_1_raw": int(rng.integers(0, 5000000) + reallocated * 100000),
                    "smart_5_normalized": max(1, int(100 - min(95, reallocated * 2))),
                    "smart_5_raw": int(reallocated),
                    "smart_9_normalized": max(10, int(100 - (base_poh + day * 24) / 1000)),
                    "smart_9_raw": int(base_poh + day * 24),
                    "smart_187_normalized": max(1, int(100 - min(95, uncorrectable * 3))),
                    "smart_187_raw": int(uncorrectable),
                    "smart_188_normalized": max(1, int(100 - min(90, cmd_timeout * 2))),
                    "smart_188_raw": int(cmd_timeout),
                    "smart_194_normalized": int(np.clip(100 - temp, 20, 90)),
                    "smart_194_raw": round(float(np.clip(temp, 18.0, 62.0)), 1),
                    "smart_197_normalized": max(1, int(100 - min(95, pending * 3))),
                    "smart_197_raw": int(pending),
                    "smart_198_normalized": max(1, int(100 - min(95, offline_unc * 3))),
                    "smart_198_raw": int(offline_unc),
                    "smart_199_raw": int(rng.integers(0, 3)),
                }
            )

    df = pd.DataFrame(rows)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    return str(out)
