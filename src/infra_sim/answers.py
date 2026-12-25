"""How long a service takes to answer: not one number but a spread, as in real life.

Real answer times have two shapes on top of each other. The *body*: most answers sit around a usual
time, some twice that. And *stalls*: now and then a request waits for something that takes a fixed,
long time — a lost packet is sent again after 0.2 s, a starved container gets its next turn. One call
in twenty stalling is invisible in that service's own graph and very visible in a page that makes ten
such calls. Adding averages cannot show that; adding spreads does.

So an answer time here is, for each kind of request, a log-normal body plus a Poisson number of
stalls. Sums of calls add means, variances and stall rates, which is all the arithmetic there is.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from statistics import NormalDist

_MANY = 6.0  # more stalls than this in one request, and they are part of the body
_Z = {q: NormalDist().inv_cdf(q) for q in (0.5, 0.9, 0.95, 0.99)}


@dataclass(slots=True)
class Part:
    """One kind of request a service gets: its part of them, and how long it takes."""

    share: float
    mean: float  # of the body, seconds
    var: float
    stalls: float = 0.0  # per request


class Answers:
    __slots__ = ("body", "parts", "stall", "stalls", "var")

    def __init__(self, parts: Sequence[Part], stall: float = 0.0) -> None:
        self.parts, self.stall = list(parts), stall
        self.body = sum(p.share * p.mean for p in parts)
        self.stalls = sum(p.share * p.stalls for p in parts)
        self.var = sum(p.share * (p.var + (p.mean - self.body) ** 2) for p in parts)

    @property
    def mean(self) -> float:
        return self.body + self.stalls * self.stall

    def within(self, x: float, later: float = 0.0, more: float = 0.0, each: float = 0.0) -> float:
        """The part of the answers that came within ``x`` seconds — for somebody further away:
        ``later`` seconds more each, ``more`` extra stalls of ``each`` seconds."""
        out = 0.0
        for p in self.parts:
            stalls, stall = _both(p.stalls, self.stall, more, each)
            mean, var = p.mean + later, p.var
            if stalls > _MANY:
                mean, var, stalls = mean + stalls * stall, var + stalls * stall * stall, 0.0
            out += p.share * _within(x, mean, var, stalls, stall)
        return out

    def surely_within(self, x: float) -> bool:
        return self.stalls == 0 and self.body + 9 * math.sqrt(self.var) < x

    def quantile(self, q: float, edges: Sequence[float] = ()) -> float:
        if len(self.parts) == 1 and not edges and self.parts[0].stalls < 1e-6:
            mu, sigma = _log(self.parts[0].mean, self.parts[0].var)
            return math.exp(mu + _Z.get(q, 0.0) * sigma) if q in _Z else _solve(self.within, q)
        return bucketed(self.within, q, edges) if edges else _solve(self.within, q)


def _both(a: float, a_len: float, b: float, b_len: float) -> tuple[float, float]:
    """Two kinds of stall as one: as many, of the average length."""
    n = a + b
    return (n, (a * a_len + b * b_len) / n) if n > 1e-9 else (0.0, 0.0)


def _log(mean: float, var: float) -> tuple[float, float]:
    mean = max(mean, 1e-9)
    s2 = math.log(1 + var / (mean * mean))
    return math.log(mean) - s2 / 2, math.sqrt(s2)


def _within(x: float, mean: float, var: float, stalls: float, stall: float) -> float:
    mu, sigma = _log(mean, var)
    out, weight, k = 0.0, math.exp(-stalls), 0
    left = 1.0
    while left > 1e-4 and x - k * stall > 0:
        z = (math.log(x - k * stall) - mu) / max(sigma, 1e-6)
        out += weight * 0.5 * (1 + math.erf(z / math.sqrt(2)))
        left -= weight
        k += 1
        weight *= stalls / k
        if not stalls:
            break
    return out


def _solve(within: Callable[[float], float], q: float) -> float:
    low, high = 1e-6, 1.0
    while within(high) < q and high < 1e5:
        high *= 4
    for _ in range(26):
        mid = math.sqrt(low * high)
        low, high = (mid, high) if within(mid) < q else (low, mid)
    return high


def bucketed(within: Callable[[float], float], q: float, edges: Sequence[float]) -> float:
    """The quantile as a monitoring tool reports it: it only knows how many answers fell between two
    edges, and draws a straight line between them (Prometheus ``histogram_quantile``)."""
    below, low = 0.0, 0.0
    for edge in edges:
        upto = within(edge)
        if upto >= q:
            return low + (edge - low) * (q - below) / max(upto - below, 1e-12)
        below, low = upto, edge
    return edges[-1]
