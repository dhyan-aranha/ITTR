"""Mouse-wheel zoom and bounded drag panning for benchmark charts."""
from __future__ import annotations

import math


def _bounded(limits, full):
    """Keep a view inside its original range, preserving axis direction."""
    low, high = sorted(full)
    span = abs(limits[1] - limits[0])
    if span >= (high - low) * (1 - 1e-12):
        return full
    start = max(low, min(min(limits), high - span))
    result = (start, start + span)
    return result if full[0] < full[1] else result[::-1]


class Navigation:
    """Keep the axes fixed and update data at most once per short redraw interval.

    Capture the full-view limits once. A snapshot lets checkbox changes keep
    the same viewport and axes position when the viewer replaces a figure.
    """

    def __init__(self, fig, ax, refresh, *, horizontal_only=False):
        self.fig, self.ax, self.refresh = fig, ax, refresh
        self.horizontal_only = horizontal_only
        self.full_x, self.full_y = ax.get_xlim(), ax.get_ylim()
        self.drag = None
        self.timer = None
        self.layout_fixed = False
        self.fig._benchmark_dragging = False
        self.fig._benchmark_updating = False
        self.connections = [fig.canvas.mpl_connect(name, callback) for name, callback in (
            ('scroll_event', self.scrolled), ('button_press_event', self.pressed),
            ('motion_notify_event', self.moved), ('button_release_event', self.released),
            ('figure_leave_event', self.released), ('draw_event', self.drawn))]

    def drawn(self, _event):
        # Let the initial layout place labels, then keep that axes rectangle.
        # Re-running constrained layout during pan would move the graph itself.
        if not self.layout_fixed:
            self.fig.set_layout_engine('none')
            self.layout_fixed = True

    def snapshot(self):
        return {'full': (self.full_x, self.full_y),
                'view': (self.ax.get_xlim(), self.ax.get_ylim()),
                'position': self.ax.get_position().bounds}

    def restore(self, state):
        """Restore a checkbox-only change without changing the chart geometry."""
        self.full_x, self.full_y = state['full']
        self.fig.set_layout_engine('none')
        self.layout_fixed = True
        self.ax.set_position(state['position'])
        xlim, ylim = state['view']
        self.ax.set_xlim(_bounded(xlim, self.full_x))
        self.ax.set_ylim(_bounded(ylim, self.full_y))
        self.refresh(self.ax.get_xlim(), self.ax.get_ylim())

    def close(self):
        """Cancel pending work before the viewer destroys this canvas."""
        if self.timer is not None:
            self.timer.stop()
            self.timer = None
        for connection in self.connections:
            self.fig.canvas.mpl_disconnect(connection)
        self.drag = None
        self.fig._benchmark_dragging = False
        self.fig._benchmark_updating = False

    def flush(self):
        self.timer = None
        self.refresh(self.ax.get_xlim(), self.ax.get_ylim())
        self.fig._benchmark_updating = False
        self.fig.canvas.draw_idle()
        return False

    def change(self, xlim, ylim):
        xlim, ylim = _bounded(xlim, self.full_x), _bounded(ylim, self.full_y)
        if xlim == self.ax.get_xlim() and ylim == self.ax.get_ylim():
            return
        self.ax.set_xlim(xlim)
        self.ax.set_ylim(ylim)
        self.fig._benchmark_updating = True
        for text in self.ax.texts:
            if getattr(text, '_benchmark_tooltip', False):
                text.set_visible(False)
        # Multiple mouse events share one update; intermediate views need not
        # rebuild groups or render a frame that the next event will replace.
        if self.timer is None:
            self.timer = self.fig.canvas.new_timer(interval=25)
            self.timer.single_shot = True
            self.timer.add_callback(self.flush)
            self.timer.start()

    def zoom_range(self, limits, full, cursor, scale):
        low, high = sorted(limits)
        full_span = abs(full[1] - full[0])
        span = max(full_span * 1e-6, min(full_span, (high - low) * scale))
        cursor = (low + high) / 2 if cursor is None else cursor
        fraction = max(0, min(1, (cursor - low) / (high - low)))
        start = cursor - fraction * span
        result = (start, start + span)
        return _bounded(result if full[0] < full[1] else result[::-1], full)

    def scrolled(self, event):
        if event.inaxes is not self.ax:
            return
        step = getattr(event, 'step', 0) or (1 if event.button == 'up' else -1)
        if not math.isfinite(step):
            return
        scale = 1.2 ** (-max(-10, min(10, step)))
        self.released(event)
        xlim = self.zoom_range(self.ax.get_xlim(), self.full_x, event.xdata, scale)
        ylim = self.full_y if self.horizontal_only else self.zoom_range(
            self.ax.get_ylim(), self.full_y, event.ydata, scale)
        self.change(xlim, ylim)

    def pressed(self, event):
        if event.inaxes is not self.ax or event.button != 1:
            return
        xlim, ylim = self.ax.get_xlim(), self.ax.get_ylim()
        if xlim == self.full_x and ylim == self.full_y:
            return
        self.drag = (event.x, event.y, xlim, ylim)
        self.fig._benchmark_dragging = True
        for text in self.ax.texts:
            if getattr(text, '_benchmark_tooltip', False):
                text.set_visible(False)
        self.fig.canvas.draw_idle()

    def moved(self, event):
        if self.drag is None or event.x is None or event.y is None:
            return
        x, y, xlim, ylim = self.drag
        if self.ax.bbox.width <= 0 or self.ax.bbox.height <= 0:
            return
        dx = (event.x - x) * (xlim[1] - xlim[0]) / self.ax.bbox.width
        dy = (event.y - y) * (ylim[1] - ylim[0]) / self.ax.bbox.height
        self.change(tuple(v - dx for v in xlim),
                    self.full_y if self.horizontal_only else tuple(v - dy for v in ylim))

    def released(self, _event):
        self.drag = None
        self.fig._benchmark_dragging = False


def enable_navigation(fig, ax, refresh, *, horizontal_only=False):
    """Attach navigation without adding buttons or a toolbar."""
    fig._benchmark_navigation = Navigation(fig, ax, refresh, horizontal_only=horizontal_only)
