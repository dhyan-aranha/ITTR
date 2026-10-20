"""Prepare measurements for charts comparing provers, without opening a window."""
from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

from .results import BenchmarkResult


@dataclass(frozen=True)
class MetricPoint:
    problem: str
    mean: float
    low: float | None
    high: float | None
    runs: int
    unfinished: bool = False


RESOURCE_FAILURES = frozenset({"time_limit", "memory_limit", "memory_oom", "gpu_oom"})


def resource_failed(case) -> bool:
    """Check whether any repetition timed out or ran out of memory.

    Mark the whole test if any repetition has a resource failure. This is
    independent of the solved metric: an ordinary UNKNOWN answer, such as
    reaching a step limit, does not count as a timeout or memory failure.
    """
    return any(run.termination in RESOURCE_FAILURES or
               (run.termination or "").removeprefix("warmup_") in RESOURCE_FAILURES
               for run in case.runs)


def comparison_provers(result: BenchmarkResult, metric: str) -> tuple[str, ...]:
    """Return the provers with at least one value for this measurement."""
    return tuple(p for p in result.provers if metric in result.metric_names(p))


def _interval(values: list[float], binary: bool):
    mean, n = statistics.mean(values), len(values)
    if binary:
        z = 1.96
        center = (mean + z*z/(2*n)) / (1 + z*z/n)
        half = z * math.sqrt(mean*(1-mean)/n + z*z/(4*n*n)) / (1 + z*z/n)
        return mean, max(0, center-half), min(1, center+half)
    if n == 1:
        return mean, None, None
    half = 1.96 * statistics.stdev(values) / math.sqrt(n)
    return mean, mean-half, mean+half


def metric_points(result: BenchmarkResult, prover: str, metric: str, *,
                  show_unfinished: bool = True) -> tuple[MetricPoint, ...]:
    """Average each problem's measurements and estimate 95% confidence intervals.

    Use a normal approximation for numeric measurements and Wilson intervals
    for the solved proportion. A single numeric value has no interval.
    Ignore missing measurements rather than treating them as zero.
    """
    if prover not in comparison_provers(result, metric):
        raise ValueError(f"{prover} has no measurements of {metric}")
    points = []
    for case in result.cases:
        if case.prover != prover:
            continue
        unfinished = resource_failed(case)
        if unfinished and not show_unfinished:
            continue
        values = [float(run.metrics[metric]) for run in case.runs
                  if run.metrics.get(metric) is not None]
        if values:
            mean, low, high = _interval(values, result.metric_kind(metric) == "binary")
            points.append(MetricPoint(case.problem, mean, low, high, len(values), unfinished))
    return tuple(points)


def comparison_points(result: BenchmarkResult, metric: str) -> list[tuple[str, str, float]]:
    """Return (prover, problem, average) for every prover with this measurement."""
    provers = comparison_provers(result, metric)
    if not provers:
        raise ValueError("no prover provides the selected metric")
    return [(prover, point.problem, point.mean) for prover in provers
            for point in metric_points(result, prover, metric)]


def scatter_points(result: BenchmarkResult, metric: str, x_prover: str,
                   y_prover: str, *, show_unfinished: bool = True) -> list[tuple[str, float, float]]:
    """Match two provers' averages by problem name, not by their position in a list."""
    if x_prover == y_prover:
        raise ValueError("select two distinct provers")
    x = {p.problem: p.mean for p in metric_points(result, x_prover, metric, show_unfinished=show_unfinished)}
    y = {p.problem: p.mean for p in metric_points(result, y_prover, metric, show_unfinished=show_unfinished)}
    return [(name, x[name], y[name]) for name in result.problems if name in x and name in y]


def grouped_points(points: tuple[MetricPoint, ...], bounds: tuple[float, float],
                   *, bins: int = 24, group: bool = True) -> tuple[tuple[MetricPoint, ...], ...]:
    """Group equal values, or nearby values when a chart row has many points.

    bounds is the current viewport range, shared by all rows. Nearby values
    occupy bins with a fixed fraction of the viewport width. Points outside
    the viewport keep separate bins rather than being pushed into edge bins.
    Each problem belongs to one group,
    shown at the average of its members. A group's error bar spans its members'
    individual intervals; it is not a confidence interval for the group average.
    Set group=False to return one point per problem, even at equal values.
    """
    if not group:
        return tuple((point,) for point in points)
    groups = defaultdict(list)
    distinct = len({p.mean for p in points})
    low, high = bounds
    binned = len(points) > 80 and distinct > 30 and high > low
    for point in points:
        key = ((bins - 1 if point.mean == high else
                math.floor(bins * (point.mean-low) / (high-low)))
               if binned else point.mean)
        groups[point.unfinished, key].append(point)
    return tuple(tuple(groups[key]) for key in sorted(groups))


def grouped_pairs(points: list[tuple[str, float, float]], bounds: tuple[float, float],
                  *, bins: int = 24, unfinished: frozenset[str] = frozenset(),
                  pair_status: Mapping[str, tuple[bool, bool]] | None = None,
                  group: bool = True, y_bounds: tuple[float, float] | None = None
                  ) -> tuple[tuple[tuple[str, float, float], ...], ...]:
    """Group coincident dots, or nearby dots when the chart is crowded.

    Divide the current viewport into a fixed-size grid and display each group's
    average X and Y values. bounds sets the X range; y_bounds sets the Y range
    (or defaults to bounds). Zooming narrows the grouping distance in data units.
    Each problem belongs to exactly one group, so counts and hover text
    still include every problem. Decide whether to group nearby dots using the
    whole chart; do not combine groups with different X or Y timeout/OOM
    statuses. Such groups may share the same coordinates; this function does
    not offset them to prevent overlap. Set group=False to keep one dot per
    problem, without averaging coordinates or combining hover labels.
    """
    if not group:
        return tuple((point,) for point in points)
    groups = defaultdict(list)
    ranges = (bounds, y_bounds if y_bounds is not None else bounds)
    binned = (len(points) > 80 and len({(x, y) for _, x, y in points}) > 30
              and all(high > low for low, high in ranges))
    for point in points:
        _, x, y = point
        if binned:
            key = tuple(bins - 1 if v == high else math.floor(bins * (v-low) / (high-low))
                        for v, (low, high) in zip((x, y), ranges))
        else:
            key = (x, y)
        status = pair_status[point[0]] if pair_status is not None else (point[0] in unfinished,)
        groups[status, key].append(point)
    return tuple(tuple(groups[key]) for key in sorted(groups))
