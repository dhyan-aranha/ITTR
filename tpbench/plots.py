"""Draw charts for one measurement at a time, without requiring the viewer window."""
from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass

from .plot_data import comparison_provers, grouped_pairs, grouped_points, metric_points, scatter_points
from .results import BenchmarkResult

UNFINISHED_COLOR = "#d62728"

COLORS = ("#3776b6", "#de7048", "#29866a", "#855fb5", "#ad8a32",
          "#c05589", "#487b93", "#81775b")


@dataclass(frozen=True)
class PlotInfo:
    provers: tuple[str, ...]
    page: int
    pages: int
    observations: int


def make_figure(result: BenchmarkResult, metric: str, *, mode: str = "all",
                x_prover: str | None = None, y_prover: str | None = None,
                view: str = "distribution", group_datapoints: bool = True,
                page: int = 0, page_size: int = 6, connect_problems: bool = False,
                show_unfinished: bool = True):
    """Return a chart and information about its provers, page and problem count.

    With mode='all', show a boxplot and dots for each prover. Use view='ecdf'
    instead to show the fraction of problems at or below each measured value.
    Set connect_problems=True to link dots for the same problem across visible
    boxplot rows. Skip missing measurements when drawing these lines.

    With mode='pair', compare x_prover and y_prover on problems measured by both.
    Both axes show the same measurement on the same scale; a diagonal line
    marks equal values. Comparing two different measurements is not supported.

    group_datapoints=True combines equal points, or nearby points in crowded
    charts. Set it to False to draw each problem at its own measured coordinates.
    Points may still overlap. Grouping distances are a fixed fraction of the
    viewport and are recalculated after zooming or panning. This option does
    not change boxplots or ECDF curves.

    Use the mouse wheel to zoom around the cursor and left-drag to pan. The
    original full view bounds both operations. All-prover charts zoom only
    horizontally, keeping prover rows and ECDF proportions visible. Navigation
    updates the data artists in place; axes and labels keep their initial layout.

    Red marks a timeout or out-of-memory result. In a two-prover comparison,
    each dot has two independently colored halves: upper-left for Y and
    lower-right for X. Set show_unfinished=False to hide these results from
    charts and counts; omit a compared problem if either prover failed this
    way. These colors describe resource failures, not whether a proof was found:
    an ordinary UNKNOWN answer keeps the normal color. Use the solved metric
    to compare SAT/UNSAT success. Groups with different failure statuses remain
    separate and can overlap at identical coordinates, especially for solved.
    """
    if mode not in ("all", "pair") or view not in ("distribution", "ecdf"):
        raise ValueError("invalid comparison mode or view")
    if type(group_datapoints) is not bool:
        raise ValueError("group_datapoints must be a boolean")
    if type(page_size) is not int or page_size < 1 or type(page) is not int or page < 0:
        raise ValueError("invalid page or page_size")
    if type(connect_problems) is not bool:
        raise ValueError("connect_problems must be a boolean")
    if type(show_unfinished) is not bool:
        raise ValueError("show_unfinished must be a boolean")
    if connect_problems and (mode != "all" or view != "distribution"):
        raise ValueError("problem connections require the all-prover distribution view")
    from matplotlib.figure import Figure

    binary = result.metric_kind(metric) == "binary"
    if mode == "pair":
        if not x_prover or not y_prover:
            raise ValueError("select an X prover and a Y prover")
        if page != 0 or view != "distribution":
            raise ValueError("pair comparisons have one page and no distribution view selector")
        pairs = scatter_points(result, metric, x_prover, y_prover, show_unfinished=show_unfinished)
        unfinished = tuple(frozenset(p.problem for p in metric_points(result, prover, metric)
                                     if p.unfinished) for prover in (x_prover, y_prover))
        if not pairs:
            raise ValueError("no shared measurements for these provers")
        fig = Figure(figsize=(10.5, 6.5), dpi=100, facecolor="#f6f8fb",
                     constrained_layout=True)
        ax = fig.add_subplot(111)
        refresh = _pair(ax, pairs, metric, x_prover, y_prover,
                        group_datapoints, binary, unfinished)

        info = PlotInfo((x_prover, y_prover), 0, 1, len(pairs))
    else:
        provers = comparison_provers(result, metric)
        if not provers:
            raise ValueError("no prover provides the selected metric")
        rows = {p: metric_points(result, p, metric, show_unfinished=show_unfinished) for p in provers}
        pages = (len(provers) + page_size - 1) // page_size
        if page >= pages:
            raise ValueError("page out of range")
        shown = provers[page * page_size:(page + 1) * page_size]
        # Start every page with the same full-view axis limits.
        means = [point.mean for row in rows.values() for point in row]
        if not means:
            raise ValueError("no measurements remain after hiding unfinished cases")
        fig = Figure(figsize=(11.5, max(4.2, 1.5 + len(shown) * .85)), dpi=100,
                     facecolor="#f6f8fb", constrained_layout=True)
        ax = fig.add_subplot(111)
        colors = {p: COLORS[result.provers.index(p) % len(COLORS)] for p in shown}
        limits_values = (means if view == "ecdf" else
                         [v for row in rows.values() for p in row
                          for v in (p.mean, p.low, p.high) if v is not None])
        bounds = _limits(limits_values, binary)

        if view == "ecdf":
            _ecdf(ax, rows, shown, colors, metric)

            def refresh(xlim, ylim):
                pass  # ECDF curves need only new axis limits, not new data.
        else:
            refresh = _distribution(ax, rows, shown, colors, metric, bounds,
                                    connect_problems, group_datapoints)
        ax.set_xlim(bounds)
        if binary:
            ax.set_xticks((0, .5, 1))
        info = PlotInfo(shown, page, pages, sum(len(rows[p]) for p in shown))
    _theme(fig)

    from .navigation import enable_navigation
    enable_navigation(fig, ax, refresh, horizontal_only=mode != "pair")
    _problem_tooltips(fig)
    return fig, info


def _problem_tooltips(fig):
    """Show problem names when the mouse hovers over a labeled dot."""
    from matplotlib.collections import PathCollection

    annotations = {}
    for ax in fig.axes:
        if not any(isinstance(artist, PathCollection) and
                   hasattr(artist, '_benchmark_labels') for artist in ax.collections):
            continue
        annotations[ax] = None
    if not annotations:
        return
    selected = None

    def hovered(event):
        nonlocal selected
        target = None
        if getattr(fig, '_benchmark_dragging', False) or getattr(fig, '_benchmark_updating', False):
            return
        if event.name != 'figure_leave_event' and getattr(event, 'inaxes', None) in annotations:
            ax = event.inaxes
            for artist in reversed(ax.collections):
                labels = getattr(artist, '_benchmark_labels', None)
                if not isinstance(artist, PathCollection) or labels is None:
                    continue
                inside, hit = artist.contains(event)
                if inside and len(hit['ind']):
                    index = int(hit['ind'][0])
                    target = (ax, artist, index)
                    break
        if target == selected:
            if target is None:
                return
            annotation = annotations[target[0]]
            if annotation is not None and annotation in target[0].texts and annotation.get_visible():
                return
        selected = target
        for annotation in annotations.values():
            if annotation is not None:
                annotation.set_visible(False)
        if target is not None:
            ax, artist, index = target
            annotation = annotations[ax]
            if annotation is None or annotation not in ax.texts:
                annotation = ax.annotate('', xy=(0, 0), xytext=(12, 12),
                                         textcoords='offset points', fontsize=9,
                                         bbox=dict(boxstyle='round,pad=0.5', fc='#fffef2',
                                                   ec='#8392a3', alpha=.97),
                                         zorder=20, annotation_clip=False)
                annotation.set_in_layout(False)
                annotation._benchmark_tooltip = True
                annotations[ax] = annotation
            names = tuple(dict.fromkeys(artist._benchmark_labels[index]))
            pair_status = getattr(artist, '_benchmark_pair_status', None)
            if pair_status is not None:
                suffix = ''.join(f'\n{axis}: {"timeout/OOM" if failed else "no resource failure"}'
                                 for axis, failed in zip(('X', 'Y'), pair_status))
            else:
                suffix = '\nResource failure (timeout/OOM)' if getattr(artist, '_benchmark_unfinished', False) else ''
            annotation.set_text('\n'.join(names[:10]) + ('\n...' if len(names) > 10 else '') + suffix)
            annotation.xy = tuple(artist.get_offsets()[index])
            right = event.x > ax.bbox.x0 + ax.bbox.width / 2
            top = event.y > ax.bbox.y0 + ax.bbox.height / 2
            annotation.set_position((-12 if right else 12, -12 if top else 12))
            annotation.set_horizontalalignment('right' if right else 'left')
            annotation.set_verticalalignment('top' if top else 'bottom')
            annotation.set_visible(True)
        event.canvas.draw_idle()

    fig.canvas.mpl_connect('motion_notify_event', hovered)
    fig.canvas.mpl_connect('figure_leave_event', hovered)


def _limits(values, binary=False):
    if binary:
        return -.08, 1.08
    low, high = min(values), max(values)
    margin = (high-low) * .06 or max(abs(low) * .05, 1.0)
    return low-margin, high+margin


def _theme(fig):
    for ax in fig.axes:
        ax.set_facecolor("white")
        ax.grid(alpha=.18, linewidth=.7)
        ax.set_axisbelow(True)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        ax.tick_params(colors="#536479", labelsize=9)


def _distribution(ax, rows, provers, colors, metric, bounds, connect_problems, group_datapoints):
    """Draw boxplots once and return an updater for their dots and intervals."""
    from .plot_artists import CountLabels, PointLayer
    from matplotlib.collections import LineCollection

    boxes = ax.boxplot([[p.mean for p in rows[prover]] for prover in provers],
                       orientation="horizontal", patch_artist=True,
                       showfliers=False, widths=.36,
                       medianprops={"color": "#26384b", "linewidth": 2})
    ax.set_yticks(range(1, len(provers)+1),
                 [f"{p}  (n={len(rows[p])})" for p in provers])
    for patch, prover in zip(boxes["boxes"], provers):
        patch.set_facecolor(colors[prover])
        patch.set_alpha(.22)
    layers = {(prover, failed): PointLayer(
        ax, UNFINISHED_COLOR if failed else colors[prover], base=18, scale=20,
        unfinished=failed, intervals=True)
        for prover in provers for failed in (False, True)}
    counts = CountLabels(ax)
    connections = None
    if connect_problems:
        connections = LineCollection([], colors="black", linestyles="--",
                                     linewidths=.7, alpha=.4, zorder=1)
        connections.set_in_layout(False)
        ax.add_collection(connections)
    ax._benchmark_problems = tuple(p.problem for prover in provers for p in rows[prover])
    ax.set_ylim(len(provers) + .65, .45)
    ax.set_xlabel(metric, fontsize=10)

    def refresh(xlim, ylim):
        positions = defaultdict(list)
        labels = []
        for y, prover in enumerate(provers, 1):
            groups = grouped_points(rows[prover], xlim, group=group_datapoints)
            centers = [statistics.mean(p.mean for p in group) for group in groups]
            for x, group in zip(centers, groups):
                labels.append((x, y, len(group)))
                if connections is not None:
                    for point in group:
                        positions[point.problem].append((x, y))
            for failed in (False, True):
                selected = [(x, group) for x, group in zip(centers, groups)
                            if group[0].unfinished == failed]
                segments = []
                for x, group in selected:
                    lows = [p.low for p in group if p.low is not None]
                    highs = [p.high for p in group if p.high is not None]
                    if lows and highs:
                        segments.append(((min(lows), y), (max(highs), y)))
                visible = [(x, group) for x, group in selected if xlim[0] <= x <= xlim[1]]
                layers[prover, failed].update(
                    [(x, y) for x, _ in visible],
                    [tuple(p.problem for p in group) for _, group in visible], segments)
        counts.update(labels, xlim, ylim)
        if connections is not None:
            _connect_problems(connections, positions)

    refresh(bounds, ax.get_ylim())
    return refresh


def _connect_problems(lines, positions):
    """Update connection paths and their problem names without replacing the artist."""
    paths = [(name, path) for name, path in positions.items() if len(path) >= 2]
    lines.set_segments([path for _, path in paths])
    lines._benchmark_labels = [(name,) for name, _ in paths]


def _half_dot_marker(upper_left):
    """Draw half a dot, split diagonally from bottom-left to top-right on screen."""
    from matplotlib.path import Path
    start = 45 if upper_left else 225
    arc = Path.arc(start, start + 180)
    return Path([*arc.vertices, arc.vertices[0]], [*arc.codes, Path.CLOSEPOLY])


def _pair(ax, points, metric, x_prover, y_prover, group_datapoints, binary, unfinished):
    """Draw fixed axes and return an updater for the grouped half-dot collections."""
    from .plot_artists import CountLabels, PointLayer

    bounds = _limits([v for _, x, y in points for v in (x, y)], binary)
    x_failed, y_failed = unfinished
    # Keep timeout/OOM status combinations separate, even at equal coordinates.
    statuses = {p[0]: (p[0] in x_failed, p[0] in y_failed) for p in points}
    layers = {}
    for status in ((False, False), (False, True), (True, False), (True, True)):
        for axis, upper_left, failed in (('X', False, status[0]), ('Y', True, status[1])):
            layers[status, axis] = PointLayer(
                ax, UNFINISHED_COLOR if failed else COLORS[0], base=30, scale=35,
                marker=_half_dot_marker(upper_left), unfinished=failed,
                pair_status=status, half_axis=axis)
    counts = CountLabels(ax)
    ax.axline((0, 0), slope=1, linestyle="--", color="#8392a3", linewidth=1,
              label="Equal values", zorder=1)
    ax.set_xlim(bounds)
    ax.set_ylim(bounds)
    ax.set_xlabel(f"{x_prover} · {metric}", fontsize=10)
    ax.set_ylabel(f"{y_prover} · {metric}", fontsize=10)
    ax._benchmark_problems = tuple(p[0] for p in points)
    if binary:
        ax.set_xticks((0, .5, 1))
        ax.set_yticks((0, .5, 1))

    def refresh(xlim, ylim):
        all_groups = grouped_pairs(points, xlim, y_bounds=ylim,
                                   pair_status=statuses, group=group_datapoints)
        labels = []
        for status in ((False, False), (False, True), (True, False), (True, True)):
            groups = [group for group in all_groups if statuses[group[0][0]] == status]
            coords = [(statistics.mean(p[1] for p in group),
                       statistics.mean(p[2] for p in group)) for group in groups]
            visible = [(coord, group) for coord, group in zip(coords, groups)
                       if xlim[0] <= coord[0] <= xlim[1] and ylim[0] <= coord[1] <= ylim[1]]
            names = [tuple(p[0] for p in group) for _, group in visible]
            for axis in ('X', 'Y'):
                layers[status, axis].update([coord for coord, _ in visible], names)
            labels.extend((x, y, len(group)) for (x, y), group in zip(coords, groups))
        counts.update(labels, xlim, ylim)

    refresh(bounds, bounds)
    return refresh


def _ecdf(ax, rows, provers, colors, metric):
    for prover in provers:
        ordered = sorted(rows[prover], key=lambda p: p.mean)
        values = [p.mean for p in ordered]
        if not values:
            continue
        # Start the curve at zero, even when there is just one measured value.
        ax.step([values[0]] + values, [0] + [i/len(values) for i in range(1, len(values)+1)],
                where="post", linewidth=2, color=colors[prover],
                label=f"{prover} (n={len(values)})")
        failed = [(i, p) for i, p in enumerate(ordered, 1) if p.unfinished]
        if failed:
            dots = ax.scatter([p.mean for _, p in failed], [i/len(values) for i, _ in failed],
                              c=UNFINISHED_COLOR, s=25, zorder=3)
            dots._benchmark_labels = [(p.problem,) for _, p in failed]
            dots._benchmark_unfinished = True
    ax._benchmark_problems = tuple(p.problem for prover in provers for p in rows[prover])
    ax.set_title("Empirical distribution of per-problem means", loc="left",
                 fontsize=11, color="#253448")
    ax.set_xlabel(metric, fontsize=10)
    ax.set_ylabel("Fraction of problems at or below value", fontsize=10)
    ax.set_ylim(-.02, 1.02)
    ax.set_yticks((0, .25, .5, .75, 1))
    if ax.lines:
        ax.legend(loc="lower right", frameon=False, fontsize=9)

