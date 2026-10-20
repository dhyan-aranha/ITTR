"""An optional Tkinter window for exploring benchmark results and charts."""
from __future__ import annotations

from .plot_data import comparison_provers
from .results import BenchmarkResult


def show_benchmark(result: BenchmarkResult, *additional: BenchmarkResult) -> None:
    """Open the viewer for one benchmark result or combine several for comparison."""
    if additional:
        result = BenchmarkResult.merge(result, *additional)
    if not any(result.metric_names(p) for p in result.provers):
        raise ValueError("nothing to visualize")
    _BenchmarkViewer(result).run()


class _BenchmarkViewer:
    """Manage the window and selections; other modules prepare data and draw charts."""

    def __init__(self, result):
        try:
            import tkinter as tk
            from tkinter import ttk
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        except ImportError as exc:
            raise RuntimeError("Install the viz extra: pip install 'theorem-prover-bench[viz]'") from exc
        self.result = result
        self.tk, self.ttk = tk, ttk
        self.Canvas = FigureCanvasTkAgg
        self.canvas = None
        self._chart_key = None
        self._view_key = None
        self._view_state = None
        self.root = tk.Tk()
        self.root.title("")
        self.root.geometry("1500x790")
        self.root.minsize(800, 570)
        self._theme()
        self._build()
        self._changed()

    def _theme(self):
        style = self.ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("App.TFrame", background="#f6f8fb")
        style.configure("App.TLabel", background="#f6f8fb", foreground="#304258")
        style.configure("Control.TLabel", background="#f6f8fb", foreground="#304258",
                        font=("TkDefaultFont", 9, "bold"))
        style.configure("App.TCheckbutton", background="#f6f8fb", foreground="#304258")
        self.root.configure(background="#f6f8fb")

    def _build(self):
        tk, ttk = self.tk, self.ttk
        body = ttk.Frame(self.root, style="App.TFrame", padding=(20, 13))
        body.pack(fill="both", expand=True)
        # Keep the selection controls in one row. Narrow windows can scroll
        # the row horizontally instead of hiding controls or wrapping them.
        strip = ttk.Frame(body, style="App.TFrame")
        strip.pack(fill="x", pady=(0, 8))
        self.control_canvas = tk.Canvas(strip, background="#f6f8fb", highlightthickness=0)
        self.control_canvas.pack(fill="x")
        self.control_scroll = ttk.Scrollbar(strip, orient="horizontal",
                                            command=self.control_canvas.xview)
        self.control_canvas.configure(xscrollcommand=self.control_scroll.set)
        self.control_canvas.bind("<Configure>", self._resize_controls)
        self.controls = ttk.Frame(self.control_canvas, style="App.TFrame")
        self.control_canvas.create_window((0, 0), window=self.controls, anchor="nw")
        self.controls.bind("<Configure>", self._resize_controls)
        metrics = tuple(sorted({m for p in self.result.provers for m in self.result.metric_names(p)}))
        self.variables = {
            "mode": tk.StringVar(value="Compare all provers"),
            "metric": tk.StringVar(value="wall_seconds" if "wall_seconds" in metrics else metrics[0]),
            "view": tk.StringVar(value="Distribution"),
            "x": tk.StringVar(), "y": tk.StringVar(),
            "group": tk.BooleanVar(value=True),
            "connect": tk.BooleanVar(value=False),
            "unfinished": tk.BooleanVar(value=True),
        }
        self.fields, self.combos = {}, {}
        self._field("mode", "COMPARISON", ("Compare all provers", "Compare two provers"), 0, width=20)
        self._field("metric", "METRIC", metrics, 1, width=18)
        self._field("view", "CHART", ("Distribution", "ECDF"), 2)
        self._field("x", "X PROVER", (), 2)
        self._field("y", "Y PROVER", (), 3)
        for key, text, column in (("connect", "Connect same problems", 4),
                                  ("unfinished", "Show unfinished (timeout/OOM)", 5),
                                  ("group", "Group datapoints", 6)):
            box = ttk.Checkbutton(self.controls, text=text, variable=self.variables[key],
                                  command=self._redraw, style="App.TCheckbutton")
            box.grid(row=0, column=column, sticky="s", padx=(0, 8), pady=(0, 4))
            self.fields[key] = box
        self.save_button = ttk.Button(self.controls, text="Save image…",
                                      command=self._save_image, state="disabled")
        self.save_button.grid(row=0, column=7, sticky="s", padx=(0, 8), pady=(0, 4))
        self.chart_frame = ttk.Frame(body, style="App.TFrame")
        self.chart_frame.pack(fill="both", expand=True)
        self.status = tk.StringVar()
        ttk.Label(body, textvariable=self.status, style="App.TLabel").pack(anchor="w", pady=(5, 0))

    def _resize_controls(self, _event=None):
        """Show the horizontal scrollbar only when the controls exceed the window width."""
        self.control_canvas.configure(scrollregion=self.control_canvas.bbox("all"),
                                      height=self.controls.winfo_reqheight())
        if self.controls.winfo_reqwidth() > self.control_canvas.winfo_width():
            self.control_scroll.pack(fill="x")
        else:
            self.control_scroll.pack_forget()
            self.control_canvas.xview_moveto(0)

    def _field(self, key, label, values, column, width=15):
        field = self.ttk.Frame(self.controls, style="App.TFrame")
        field.grid(row=0, column=column, sticky="s", padx=(0, 8), pady=(0, 4))
        self.ttk.Label(field, text=label, style="Control.TLabel").pack(anchor="w", pady=(0, 2))
        combo = self.ttk.Combobox(field, textvariable=self.variables[key], values=values,
                                  state="readonly", width=width)
        combo.pack()
        combo.bind("<<ComboboxSelected>>", self._changed)
        self.fields[key], self.combos[key] = field, combo

    def _selection(self):
        """Choose valid prover selections and show the controls needed for this view."""
        eligible = comparison_provers(self.result, self.variables["metric"].get())
        x, y = self.variables["x"], self.variables["y"]
        if x.get() not in eligible:
            x.set(eligible[0] if eligible else "")
        other = tuple(p for p in eligible if p != x.get())
        if y.get() not in other:
            y.set(other[0] if other else "")
        self.combos["x"]["values"] = eligible
        self.combos["y"]["values"] = other
        paired = self.variables["mode"].get() == "Compare two provers"
        for key in ("view", "x", "y"):
            visible = (key != "view") if paired else (key == "view")
            if visible:
                self.fields[key].grid()
            else:
                self.fields[key].grid_remove()
        distribution = not paired and self.variables["view"].get() == "Distribution"
        if distribution:
            self.fields["connect"].grid()
        else:
            self.fields["connect"].grid_remove()
        self.fields["group"].configure(state="normal" if paired or distribution else "disabled")
        return {
            "mode": "pair" if paired else "all",
            "connect_problems": distribution and self.variables["connect"].get(),
            "x_prover": x.get(), "y_prover": y.get(),
            "view": "distribution" if paired else self.variables["view"].get().lower(),
            "group_datapoints": self.variables["group"].get(),
            "show_unfinished": self.variables["unfinished"].get(),
        }

    def _changed(self, _event=None):
        self._redraw()

    def _redraw(self):
        from .plots import make_figure

        self.save_button.configure(state="disabled")
        selection = self._selection()
        paired = selection["mode"] == "pair"
        chart_key = (self.variables["metric"].get(), selection["mode"], selection["view"],
                     selection["x_prover"] if paired else None,
                     selection["y_prover"] if paired else None)
        if self.canvas is not None:
            navigation = self.canvas.figure._benchmark_navigation
            self._view_state = navigation.snapshot()
            self._view_key = self._chart_key
            navigation.close()
            self.canvas.figure.clear()
            self.canvas = None
        self._chart_key = chart_key
        for widget in self.chart_frame.winfo_children():
            widget.destroy()
        try:
            # Show every prover without paging controls.
            figure, _ = make_figure(self.result, self.variables["metric"].get(),
                                    page_size=len(self.result.provers), **selection)
        except ValueError as exc:
            message = str(exc)
            if paired and len(comparison_provers(self.result, self.variables["metric"].get())) < 2:
                message = "This metric needs measurements from at least two provers to compare a pair."
            self.status.set(message)
            self.ttk.Label(self.chart_frame, text=message, style="App.TLabel").pack(pady=30)
            return
        # Checkboxes change presentation, not the current zoom or pan. Metric,
        # chart and prover changes still start with their own full view.
        if self._view_key == chart_key and self._view_state is not None:
            figure._benchmark_navigation.restore(self._view_state)
        self.canvas = self.Canvas(figure, master=self.chart_frame)
        self.canvas.draw()
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.canvas.mpl_connect("motion_notify_event", self._hovered)
        self.save_button.configure(state="normal")
        halves = "Upper-left = Y · lower-right = X · " if paired else ""
        self.status.set(halves + "Red = timeout/OOM in a repetition · hover for names · wheel to zoom · drag to pan")

    def _save_image(self):
        """Save the current chart and viewport, without transient hover tooltips."""
        from tkinter import filedialog, messagebox

        if self.canvas is None:
            return
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="Save chart", initialfile="benchmark.png",
            defaultextension=".png",
            filetypes=(("PNG image", "*.png"), ("SVG image", "*.svg"),
                       ("PDF document", "*.pdf")))
        if not filename:
            return
        figure = self.canvas.figure
        navigation = figure._benchmark_navigation
        hidden = []
        try:
            # Complete any queued regrouping so the saved dots match the limits.
            if navigation.timer is not None:
                navigation.timer.stop()
                navigation.flush()
            for ax in figure.axes:
                for text in ax.texts:
                    if getattr(text, '_benchmark_tooltip', False) and text.get_visible():
                        hidden.append(text)
                        text.set_visible(False)
            figure.savefig(filename, dpi="figure", bbox_inches=None)
        except (OSError, ValueError, RuntimeError) as exc:
            messagebox.showerror("Could not save image", str(exc), parent=self.root)
        else:
            self.status.set(f"Saved image: {filename}")
        finally:
            for text in hidden:
                text.set_visible(True)
            self.canvas.draw_idle()

    def _hovered(self, event):
        if self.canvas is not None and (getattr(self.canvas.figure, '_benchmark_dragging', False)
                                        or getattr(self.canvas.figure, '_benchmark_updating', False)):
            return
        message = "Hover for problem names · wheel to zoom · drag to pan"
        if event.inaxes is not None:
            for artist in event.inaxes.collections:
                labels = getattr(artist, "_benchmark_labels", None)
                if labels is None:
                    continue
                inside, hit = artist.contains(event)
                if inside and len(hit["ind"]):
                    names = labels[hit["ind"][0]]
                    shown = ", ".join(n[:24] + ("…" if len(n) > 24 else "") for n in names[:3])
                    message = f"{len(names)} problem(s): {shown}" + (" …" if len(names) > 3 else "")
                    status = getattr(artist, '_benchmark_pair_status', None)
                    if status is not None:
                        message += ' · ' + ' · '.join(f'{axis}: {"red" if failed else "blue"}'
                                                      for axis, failed in zip(('X', 'Y'), status))
                    break
        if self.status.get() != message:
            self.status.set(message)

    def run(self):
        self.root.mainloop()
