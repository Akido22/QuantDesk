"""Bar aggregation (SPEC FR-2): higher frames are built from lower ones.

`5m/15m/30m` come from `1m`, `4h` from `1h`; nothing is re-requested from a
provider. Calendar weeks/months are provider-native and not built here.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.models.market import Bar, Timeframe


class AggregationError(ValueError):
    """The source/target timeframe pair cannot be aggregated."""


def aggregate_bars(
    bars: Iterable[Bar],
    *,
    source: Timeframe,
    target: Timeframe,
    instrument_id: int | None = None,
) -> list[Bar]:
    if target.seconds % source.seconds != 0:
        msg = f"cannot aggregate {source.value} into {target.value}"
        raise AggregationError(msg)

    buckets: dict[int, list[Bar]] = {}
    identifier = instrument_id
    for bar in bars:
        if identifier is None:
            identifier = bar.instrument_id
        bucket = int(bar.ts.timestamp()) // target.seconds * target.seconds
        buckets.setdefault(bucket, []).append(bar)

    if identifier is None:
        return []

    aggregated: list[Bar] = []
    for bucket in sorted(buckets):
        group = sorted(buckets[bucket], key=lambda item: item.ts)
        volumes = [bar.volume for bar in group]
        aggregated.append(
            Bar(
                instrument_id=identifier,
                ts=group[0].ts,
                open=group[0].open,
                high=max(bar.high for bar in group),
                low=min(bar.low for bar in group),
                close=group[-1].close,
                volume=None
                if any(volume is None for volume in volumes)
                else sum(volume for volume in volumes if volume is not None),
                is_closed=group[-1].is_closed,
            )
        )
    return aggregated
