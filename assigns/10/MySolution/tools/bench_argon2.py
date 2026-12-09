"""Measure Argon2id hash/verify time for the configured and nearby work factors.

Usage (from assigns/10/MySolution):  .venv\\Scripts\\python tools\\bench_argon2.py
"""

from __future__ import annotations

import platform
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from argon2 import PasswordHasher  # noqa: E402

from studio_db.config import (  # noqa: E402
    ARGON2_MEMORY_COST_KIB,
    ARGON2_PARALLELISM,
    ARGON2_TIME_COST,
)

RUNS = 15
PASSWORD = "correct horse battery staple"


def measure(memory_kib: int, time_cost: int, parallelism: int) -> tuple[float, float]:
    hasher = PasswordHasher(memory_cost=memory_kib, time_cost=time_cost, parallelism=parallelism)
    hasher.hash(PASSWORD)  # warm-up
    hashes, verifies = [], []
    for _ in range(RUNS):
        start = time.perf_counter()
        verifier = hasher.hash(PASSWORD)
        hashes.append(time.perf_counter() - start)
        start = time.perf_counter()
        hasher.verify(verifier, PASSWORD)
        verifies.append(time.perf_counter() - start)
    return statistics.median(hashes) * 1000, statistics.median(verifies) * 1000


def main() -> None:
    print(f"{platform.processor() or platform.machine()} | Python {platform.python_version()} "
          f"| {platform.system()} {platform.release()} | median of {RUNS}")
    print(f"{'memory':>8} {'t':>2} {'p':>2} {'hash ms':>8} {'verify ms':>10}")
    configured = (ARGON2_MEMORY_COST_KIB, ARGON2_TIME_COST, ARGON2_PARALLELISM)
    for params in sorted({configured, (19 * 1024, 2, 1), (46 * 1024, 1, 1), (64 * 1024, 3, 1)}):
        h, v = measure(*params)
        mark = "  <- configured" if params == configured else ""
        print(f"{params[0] // 1024:>5}MiB {params[1]:>2} {params[2]:>2} {h:>8.1f} {v:>10.1f}{mark}")


if __name__ == "__main__":
    main()
