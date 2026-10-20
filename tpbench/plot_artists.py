"""Reusable dots, intervals and count labels for interactive benchmark charts."""
from __future__ import annotations

import math


class PointLayer:
    """Update one collection rather than recreating artists on every mouse move."""

    def __init__(self, ax, color, *, base, scale, marker='o', unfinished=False,
                 pair_status=None, half_axis=None, intervals=False):
        self.base, self.scale = base, scale
        self.dots = ax.scatter([], [], marker=marker, c=color, alpha=.72,
                               edgecolors='white', linewidths=.6, zorder=3)
        self.dots.set_in_layout(False)
        self.dots._benchmark_labels = []
        self.dots._benchmark_unfinished = unfinished
        if pair_status is not None:
            self.dots._benchmark_pair_status = pair_status
            self.dots._benchmark_half_axis = half_axis
        self.intervals = None
        if intervals:
            from matplotlib.collections import LineCollection
            self.intervals = LineCollection([], colors=color, linewidths=1, alpha=.25)
            self.intervals.set_in_layout(False)
            ax.add_collection(self.intervals)

    def update(self, coords, labels, segments=()):
        # Matplotlib requires an (N, 2) array even when N is zero.
        self.dots.set_offsets(coords if coords else self.dots.get_offsets()[:0])
        self.dots.set_sizes([self.base + self.scale * math.sqrt(len(names)) for names in labels])
        self.dots._benchmark_labels = labels
        self.dots.set_visible(bool(coords))
        if self.intervals is not None:
            self.intervals.set_segments(segments)


class CountLabels:
    """Reuse visible group counts without letting off-screen text change layout."""

    def __init__(self, ax):
        self.ax = ax
        self.texts = []

    def update(self, counts, xlim, ylim):
        xlow, xhigh = sorted(xlim)
        ylow, yhigh = sorted(ylim)
        visible = [(x, y, count) for x, y, count in counts
                   if count >= 5 and xlow <= x <= xhigh and ylow <= y <= yhigh]
        while len(self.texts) < len(visible):
            text = self.ax.text(0, 0, '', ha='center', va='center', fontsize=8,
                                fontweight='bold', color='white', zorder=4, clip_on=True)
            text.set_in_layout(False)
            self.texts.append(text)
        for index, text in enumerate(self.texts):
            if index < len(visible):
                x, y, count = visible[index]
                text.set_position((x, y))
                text.set_text(str(count))
                text.set_visible(True)
            else:
                text.set_visible(False)
