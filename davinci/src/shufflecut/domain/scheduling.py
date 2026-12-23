"""Deterministic constrained shuffle with hard parent separation."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from typing import DefaultDict, Dict, Iterable, List, Sequence, Tuple

from .models import ClipChunk


class SchedulingError(ValueError):
    pass


def feasibility_margin(chunks: Iterable[ClipChunk]) -> int:
    counts = Counter(chunk.parent_id for chunk in chunks)
    if not counts:
        return 0
    maximum = max(counts.values())
    return sum(counts.values()) - maximum + 1 - maximum


def _parent_order(counts: Dict[str, int], rng: random.Random) -> List[str]:
    """Draw parents uniformly from all remaining chunks, never repeating one.

    Every remaining chunk has the same chance to come next, so split sources are
    spread over the whole output instead of being consumed first. A parent that
    holds more than half of what is left must alternate with the others until the
    end; that is the only case where the draw is constrained.
    """
    remaining = dict(counts)
    pool = [parent for parent, count in counts.items() for _ in range(count)]
    per_count = Counter(counts.values())
    largest = max(per_count, default=0)
    order: List[str] = []
    while pool:
        while largest and not per_count[largest]:
            largest -= 1
        if 2 * largest > len(pool):
            dominant = next(parent for parent, count in remaining.items() if count == largest)
            others = [parent for parent in pool if parent != dominant]
            if (order and order[-1] == dominant) or largest != len(others) + 1:
                raise SchedulingError("ADJACENCY_IMPOSSIBLE")
            rng.shuffle(others)
            for other in others:
                order.extend((dominant, other))
            order.append(dominant)
            return order
        # At most half of the pool can be the previous parent, so this ends quickly.
        while True:
            index = rng.randrange(len(pool))
            parent = pool[index]
            if not order or parent != order[-1]:
                break
        pool[index] = pool[-1]
        pool.pop()
        count = remaining[parent]
        per_count[count] -= 1
        per_count[count - 1] += 1
        remaining[parent] = count - 1
        order.append(parent)
    return order


def _clustering(order: Sequence[str]) -> float:
    """Lower is better: near repeats of one parent cost more than distant ones."""
    last_position: Dict[str, int] = {}
    cost = 0.0
    for index, parent in enumerate(order):
        previous = last_position.get(parent)
        if previous is not None:
            cost += 1.0 / (index - previous)
        last_position[parent] = index
    return cost


def constrained_shuffle(
    chunks: Sequence[ClipChunk], seed: int, candidates: int = 16
) -> Tuple[ClipChunk, ...]:
    if candidates <= 0:
        raise ValueError("Candidate count must be positive")
    if not chunks:
        return ()
    if feasibility_margin(chunks) < 0:
        raise SchedulingError("ADJACENCY_IMPOSSIBLE")
    rng = random.Random(seed)
    buckets: DefaultDict[str, List[ClipChunk]] = defaultdict(list)
    for chunk in chunks:
        buckets[chunk.parent_id].append(chunk)
    counts = {parent: len(bucket) for parent, bucket in buckets.items()}
    best = min((_parent_order(counts, rng) for _ in range(candidates)), key=_clustering)
    for bucket in buckets.values():
        rng.shuffle(bucket)
    return tuple(buckets[parent].pop() for parent in best)
