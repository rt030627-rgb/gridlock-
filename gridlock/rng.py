"""SplitMix64 deterministic RNG (spec §3.2 fixed rule).

Only integer arithmetic so results are identical across platforms and Python versions.
"""

from __future__ import annotations

MASK64 = (1 << 64) - 1


class SplitMix64:
    """Reference implementation: state += 0x9E3779B97F4A7C15, then the mix."""

    __slots__ = ("_state",)

    def __init__(self, seed: int = 42) -> None:
        self._state = seed & MASK64

    def next_u64(self) -> int:
        self._state = (self._state + 0x9E3779B97F4A7C15) & MASK64
        z = self._state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return (z ^ (z >> 31)) & MASK64

    def random(self) -> float:
        """Uniform float in [0, 1) from the top 53 bits."""
        return (self.next_u64() >> 11) * (1.0 / (1 << 53))

    def randrange(self, start: int, stop: int | None = None) -> int:
        if stop is None:
            stop = start
            start = 0
        n = stop - start
        if n <= 0:
            raise ValueError("randrange requires stop > start")
        # Rejection sampling for an unbiased result.
        limit = (MASK64 // n) * n
        while True:
            x = self.next_u64()
            if x < limit:
                return start + x % n

    def choice_index(self, weights: list[float]) -> int:
        """Weighted index; ties resolve to the smallest index (spec §3.2)."""
        total = 0.0
        for w in weights:
            total += w if w > 0 else 0.0
        if total <= 0.0:
            return 0
        target = self.random() * total
        acc = 0.0
        for i, w in enumerate(weights):
            acc += w if w > 0 else 0.0
            if target < acc:
                return i
        return len(weights) - 1
