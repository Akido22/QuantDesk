"""Minimal Prometheus exposition without an extra dependency (SPEC §12, M7).

We expose request counters and a latency histogram with fixed buckets. Labels are
bounded: method + route template + status (never a raw path with ids), so cardinality
cannot explode. The renderer is a pure function and is unit-tested.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field

BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
_EXCLUDED_PATHS = {"/metrics", "/healthz", "/readyz"}


@dataclass
class _Series:
    count: int = 0
    total_seconds: float = 0.0
    buckets: list[int] = field(default_factory=lambda: [0] * len(BUCKETS))


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self._latency: dict[tuple[str, str], _Series] = defaultdict(_Series)

    def observe(self, *, method: str, path: str, status: int, seconds: float) -> None:
        if path in _EXCLUDED_PATHS:
            return
        with self._lock:
            self._requests[(method, path, status)] += 1
            series = self._latency[(method, path)]
            series.count += 1
            series.total_seconds += seconds
            for index, upper in enumerate(BUCKETS):
                if seconds <= upper:
                    series.buckets[index] += 1

    def render(self) -> str:
        lines = [
            "# HELP quantdesk_http_requests_total HTTP requests by method, route and status.",
            "# TYPE quantdesk_http_requests_total counter",
        ]
        with self._lock:
            for (method, path, status), count in sorted(self._requests.items()):
                lines.append(
                    "quantdesk_http_requests_total"
                    f'{{method="{method}",route="{path}",status="{status}"}} {count}'
                )
            lines += [
                "# HELP quantdesk_http_request_duration_seconds Request latency.",
                "# TYPE quantdesk_http_request_duration_seconds histogram",
            ]
            for (method, path), series in sorted(self._latency.items()):
                for index, upper in enumerate(BUCKETS):
                    lines.append(
                        "quantdesk_http_request_duration_seconds_bucket"
                        f'{{method="{method}",route="{path}",le="{upper}"}} {series.buckets[index]}'
                    )
                lines.append(
                    "quantdesk_http_request_duration_seconds_bucket"
                    f'{{method="{method}",route="{path}",le="+Inf"}} {series.count}'
                )
                lines.append(
                    "quantdesk_http_request_duration_seconds_count"
                    f'{{method="{method}",route="{path}"}} {series.count}'
                )
                lines.append(
                    "quantdesk_http_request_duration_seconds_sum"
                    f'{{method="{method}",route="{path}"}} {series.total_seconds:.6f}'
                )
        return "\n".join(lines) + "\n"

    def reset(self) -> None:
        with self._lock:
            self._requests.clear()
            self._latency.clear()


registry = MetricsRegistry()


def timer() -> float:
    return time.perf_counter()


__all__ = ["BUCKETS", "MetricsRegistry", "registry", "timer"]
