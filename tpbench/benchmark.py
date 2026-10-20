"""Benchmarking with isolated workers."""
from __future__ import annotations

import json
import math
import shutil
import statistics
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Mapping

from .logic import Problem
from .prover import Status, ThmProver
from .results import BenchmarkResult, CaseResult, Run
from .limits import WorkerSession
from .warmup import deterministic_warmups

GpuSample = tuple[float | None, float | None]
GpuReader = Callable[[], GpuSample]


def _nvidia() -> GpuSample:
    output = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used,utilization.gpu",
         "--format=csv,noheader,nounits"],
        text=True, stderr=subprocess.DEVNULL, timeout=2,
    )
    rows = [list(map(float, line.split(","))) for line in output.splitlines()]
    if not rows:
        return None, None
    return sum(row[0] for row in rows), statistics.mean(row[1] for row in rows)


def _amd(card: Path) -> GpuSample:
    def read_number(name: str) -> float | None:
        try:
            return float((card / "device" / name).read_text().strip())
        except (OSError, ValueError):
            return None

    used = read_number("mem_info_vram_used")
    return (used / 1048576 if used is not None else None,
            read_number("gpu_busy_percent"))


def _intel(card: Path, interval: float) -> GpuSample:
    # Reading Intel GPU activity may require extra permissions (CAP_PERFMON).
    # There is no common way to measure Intel's shared GPU memory here.
    output = subprocess.check_output(
        ["intel_gpu_top", "-J", "-o", "-", "-d", f"drm:/dev/dri/{card.name}",
         "-s", str(max(50, int(interval * 1000))), "-n", "2"],
        text=True, stderr=subprocess.DEVNULL, timeout=max(3, 3 * interval + 1),
    )
    # Different tool versions return a JSON array or separate JSON objects.
    # Read the last complete measurement and skip any surrounding punctuation.
    decoder = json.JSONDecoder()
    measurements = []
    pos = 0
    while pos < len(output):
        if output[pos] != "{":
            pos += 1
            continue
        try:
            value, length = decoder.raw_decode(output[pos:])
        except json.JSONDecodeError:
            pos += 1
            continue
        if isinstance(value, dict):
            measurements.append(value)
        pos += length
    if not measurements:
        return None, None
    engines = measurements[-1].get("engines", {})
    if not isinstance(engines, dict):
        return None, None
    busy = [float(engine["busy"]) for engine in engines.values()
            if isinstance(engine, dict) and isinstance(engine.get("busy"), (int, float))]
    # Engines run independently; their busy percentages cannot be summed.
    return None, max(busy) if busy else None


def _readers(interval: float) -> list[tuple[str, GpuReader]]:
    """Find GPU monitoring tools for the graphics devices installed on Linux."""
    readers: list[tuple[str, GpuReader]] = []
    cards = sorted(card for card in Path("/sys/class/drm").glob("card[0-9]*")
                   if card.name[4:].isdigit())
    vendors = set()
    for card in cards:
        try:
            vendor = (card / "device" / "vendor").read_text().strip().lower()
        except OSError:
            continue
        vendors.add(vendor)
        if vendor == "0x1002":
            readers.append((f"amd:{card.name}", lambda card=card: _amd(card)))
        elif vendor == "0x8086" and shutil.which("intel_gpu_top"):
            readers.append((f"intel:{card.name}", lambda card=card: _intel(card, interval)))
    if ("0x10de" in vendors or not vendors) and shutil.which("nvidia-smi"):
        readers.append(("nvidia-smi", _nvidia))
    return readers


class _GpuSampler:
    def __init__(self, interval: float, readers: list[tuple[str, GpuReader]]):
        self.interval = interval
        self.readers = readers
        self.memory: list[float] = []
        self.utilization: list[float] = []
        self.sources: set[str] = set()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._sample, daemon=True)

    def _sample(self) -> None:
        while not self.stop.is_set():
            memory = []
            utilization = []
            for name, reader in self.readers:
                try:
                    used, busy = reader()
                    if used is not None or busy is not None:
                        self.sources.add(name)
                    if used is not None:
                        memory.append(used)
                    if busy is not None:
                        utilization.append(busy)
                except (OSError, subprocess.SubprocessError, ValueError, TypeError):
                    pass  # Continue solving if GPU monitoring is unavailable.
            if self.stop.is_set():
                break  # Ignore readings that arrive after solving has finished.
            if memory:
                self.memory.append(sum(memory))
            if utilization:
                self.utilization.append(statistics.mean(utilization))
            self.stop.wait(self.interval)

    def __enter__(self):
        self.thread.start()
        return self

    def stop_sampling(self):
        self.stop.set()

    def __exit__(self, *_):
        self.stop_sampling()
        self.thread.join()


def _progress_bar(completed: int, total: int, width: int = 30) -> str:
    filled = width * completed // total
    return f"[{'#' * filled}{'-' * (width - filled)}] {completed}/{total}"


class _ProgressDisplay:
    """Update the same three lines of progress instead of printing new ones."""

    def __init__(self, enabled: bool):
        self.stream = sys.stdout
        self.enabled = enabled and getattr(self.stream, "isatty", lambda: False)()
        self.drawn = False

    def update(self, prover: str, prover_index: int, prover_total: int,
               problem: str, problem_index: int, problem_total: int,
               completed: int, successful: int) -> None:
        if not self.enabled:
            return
        lines = (f"{prover} ({prover_index}/{prover_total})",
                 f"{problem} ({problem_index}/{problem_total})",
                 f"{_progress_bar(completed, problem_total)} ({successful}/{completed} solved)")
        # Keep each line within the terminal width so the next update can
        # move the cursor back exactly three lines.
        width = max(1, shutil.get_terminal_size((80, 24)).columns - 1)
        if self.drawn:
            self.stream.write("\x1b[3F")  # Move back to the first progress line.
        else:
            self.stream.write("\r")
        for line in lines:
            self.stream.write("\x1b[2K" + line[:width] + "\n")
        self.stream.flush()
        self.drawn = True


def benchmark(provers: Mapping[str, Callable[[], ThmProver]] | Callable[[], ThmProver],
              problems: Mapping[str, Problem], *, repeats: int = 1,
              gpu: bool = False, gpu_interval: float = 0.1,
              gpu_reader: GpuReader | None = None,
              time_limit_s: float | None = None,
              memory_limit_mib: int | None = None,
              show_progress: bool = False,
              warmup_problems: int = 2,
              warmup_time_limit_s: float = 60.0,
              limit_grace_s: float = 1.0,
              result_path: str | Path | None = None) -> BenchmarkResult:
    """Run each prover on every problem, repeating each test as requested.

    Saving and resuming:
        Set result_path to save results after all repetitions of a problem
        finish for the current prover. If the file already exists, load it and
        skip results already saved, including UNKNOWN, timeout and out-of-memory
        results. If interrupted before saving, repeat that test from the start.
        Keep the same names, problem definitions, solver settings, repetitions
        and limits when resuming. Use a new name or file for a new experiment.
        Results outside the current request are kept. Solver settings are checked
        when a worker starts, but fully cached tests do not start a worker.
        Saved results do not verify that source code or problem contents are
        unchanged. Without result_path, no result files are read or written.

    Timing and limits:
        Provers run in separate Python processes so a crash does not stop the
        whole benchmark. Reuse healthy processes to keep their cached code.
        Only solve() and the wait for its GPU work are timed. Loading, collecting
        metrics, cleanup and saving are not timed. CUDA starts in the worker,
        not in the main process. Passing one factory instead of a mapping names
        that prover 'prover'. Setting time_limit_s or memory_limit_mib to None
        disables that limit. Worker startup, loading and post-solve metric
        collection have separate 60-second response waits. A solve timeout sends
        SIGUSR1 and allows limit_grace_s for cleanup before forcibly stopping the worker.
        Exceeding the RAM limit stops it immediately. RAM usage includes child processes
        and is checked about every 100 ms when a limit is set. No RAM metric or
        GPU memory monitoring is collected automatically.
        Running out of memory or losing a worker records UNKNOWN and starts a
        replacement worker. Programming errors still raise exceptions.

    Results and progress:
        If any repetition returns UNKNOWN, record every repetition for that
        prover on that problem as UNKNOWN with solved=0. Keep the measurements;
        mark otherwise successful repetitions with termination='repeat_failure'.
        All repetitions still run; results for other problems are unaffected.
        The saved solved metric is 1 for SAT or UNSAT and 0 for UNKNOWN.
        show_progress updates three lines in an interactive terminal. Its
        'solved' counter actually counts normal completions, including ordinary
        UNKNOWN answers. It is not the saved solved metric or a SAT/UNSAT success
        rate. This counter starts over for each prover.

    Warm-up:
        There are exactly two fixed test problems, defined in tpbench.warmup:
        one exercises inference and the other equality. Neither comes from the
        benchmark dataset. warmup_problems=0 skips both, 1 uses
        only the inference test, and 2 or more uses both (the default).

        Only provers with supports_warmup=True run these tests. They are warmed
        once when their worker starts, then reused across benchmark tests.
        Warm-up measurements are discarded. A replacement worker warms again;
        a worker that recovers from a solve timeout can retain its compiled code.

        warmup_time_limit_s is the total time budget for the selected warm-ups
        in a worker, not a separate budget for each problem. The RAM limit also
        applies. A failed warm-up produces a warning and is skipped for the rest
        of that session; a replacement worker tries the remaining warm-ups.
        Solver construction has the separate startup wait described above.
    """
    if callable(provers):
        provers = {"prover": provers}
    if type(show_progress) is not bool:
        raise ValueError("show_progress must be a boolean")
    if (not provers or not problems or type(repeats) is not int or repeats < 1 or
            gpu_interval <= 0):
        raise ValueError("nonempty provers/problems and positive repeats/interval required")
    if any(not isinstance(k, str) or not k for k in (*provers, *problems)):
        raise ValueError("prover and problem keys must be nonempty strings")
    if (time_limit_s is not None and
            (type(time_limit_s) not in (int, float) or not math.isfinite(time_limit_s)
             or time_limit_s <= 0)):
        raise ValueError("time_limit_s must be a positive number or None")
    if (memory_limit_mib is not None and
            (type(memory_limit_mib) is not int or memory_limit_mib <= 0)):
        raise ValueError("memory_limit_mib must be a positive integer or None")
    if type(warmup_problems) is not int or warmup_problems < 0:
        raise ValueError("warmup_problems must be a nonnegative integer")
    if (type(warmup_time_limit_s) not in (int, float) or
            not math.isfinite(warmup_time_limit_s) or warmup_time_limit_s <= 0):
        raise ValueError("warmup_time_limit_s must be a positive number")
    if (type(limit_grace_s) not in (int, float) or
            not math.isfinite(limit_grace_s) or limit_grace_s < 0):
        raise ValueError("limit_grace_s must be a nonnegative number")
    result = BenchmarkResult((), repeats, time_limit_s, memory_limit_mib, limit_grace_s)
    path = Path(result_path) if result_path is not None else None
    if path is not None:
        if path.exists():
            saved = BenchmarkResult.load(path)
            for setting in ("repeats", "time_limit_s", "memory_limit_mib", "limit_grace_s"):
                if getattr(saved, setting) != getattr(result, setting):
                    raise ValueError(f"{path}: saved {setting}={getattr(saved, setting)!r} "
                                     f"differs from requested {getattr(result, setting)!r}; "
                                     "use matching settings or a new result file")
            result = saved
        else:
            result.save(path)  # Leave a readable file even if the first test is interrupted.
    cases = list(result.cases)
    recorded = {(case.prover, case.problem): case for case in cases}
    configurations = {}
    for case in cases:
        # If startup failed before the solver reported its configuration,
        # only its name was saved. Do not use that name to check its settings.
        startup_failure = (case.configuration == case.prover and
                           all(run.seconds == 0 and run.termination is not None for run in case.runs))
        if not case.configuration or startup_failure:
            continue
        previous = configurations.setdefault(case.prover, case.configuration)
        if previous != case.configuration:
            raise ValueError(f"{path}: different saved configurations for {case.prover!r}; "
                             "use distinct prover keys or result files")
    if all((prover, problem) in recorded for prover in provers for problem in problems):
        return result  # Everything is already saved; do not start workers or rewrite the file.
    warmups = deterministic_warmups(warmup_problems)
    gpu_enabled = gpu or gpu_reader is not None
    readers = ([("custom", gpu_reader)] if gpu_reader is not None else
               _readers(gpu_interval) if gpu else [])
    progress = _ProgressDisplay(show_progress)
    for solver_index, (prover_key, factory) in enumerate(provers.items(), 1):
        cached = [recorded[(prover_key, problem)] for problem in problems
                  if (prover_key, problem) in recorded]
        completed = len(cached)
        # A successful repetition can be marked repeat_failure when another
        # repetition returns UNKNOWN. Count the test as a normal completion
        # if none of its repetitions timed out, ran out of memory or crashed.
        successful = sum(all(run.termination in (None, 'repeat_failure') for run in case.runs)
                         for case in cached)
        if completed == len(problems):
            progress.update(prover_key, solver_index, len(provers), tuple(problems)[-1],
                            len(problems), len(problems), completed, successful)
            continue
        session = WorkerSession(factory, warmups, time_limit_s=time_limit_s,
                                memory_limit_mib=memory_limit_mib,
                                warmup_time_limit_s=warmup_time_limit_s,
                                limit_grace_s=limit_grace_s,
                                expected_label=configurations.get(prover_key))
        with session:
            for problem_index, (problem_key, problem) in enumerate(problems.items(), 1):
                if (prover_key, problem_key) in recorded:
                    continue
                progress.update(prover_key, solver_index, len(provers),
                                problem_key, problem_index, len(problems), completed, successful)
                runs = []
                for _ in range(repeats):
                    sampler = _GpuSampler(gpu_interval, readers) if readers else None
                    status, duration, custom, termination = session.solve(problem, sampler)
                    metrics: dict[str, float | int | None] = {
                        "wall_seconds": duration,
                        "solved": int(status in (Status.SAT, Status.UNSAT)),
                    }
                    for name, value in custom.items():
                        if (not isinstance(name, str) or not name or name in metrics or
                                name.startswith("gpu_")):
                            raise ValueError(f"invalid or reserved prover metric: {name!r}")
                        if value is not None and (type(value) not in (int, float) or
                                                  not math.isfinite(value)):
                            raise ValueError(f"prover metric {name!r} must be numeric or None")
                        metrics[name] = value
                    if gpu_enabled:
                        metrics["gpu_peak_memory_mib"] = (max(sampler.memory)
                                                          if sampler and sampler.memory else None)
                        metrics["gpu_mean_utilization_pct"] = (
                            statistics.mean(sampler.utilization)
                            if sampler and sampler.utilization else None)
                    runs.append(Run(status, metrics,
                                    tuple(sorted(sampler.sources)) if sampler else (), termination))
                # Count normal completions before changing successful answers
                # to UNKNOWN because another repetition did not solve the problem.
                successful += int(all(run.termination is None for run in runs))
                if any(run.status not in (Status.SAT, Status.UNSAT) for run in runs):
                    runs = [Run(Status.UNKNOWN, {**run.metrics, 'solved': 0}, run.gpu_sources,
                                'repeat_failure' if run.status in (Status.SAT, Status.UNSAT)
                                else run.termination) for run in runs]
                case = CaseResult(prover_key, session.label or configurations.get(prover_key) or prover_key,
                                  problem_key, tuple(runs))
                cases.append(case)
                recorded[(prover_key, problem_key)] = case
                result = BenchmarkResult(tuple(cases), repeats, time_limit_s, memory_limit_mib, limit_grace_s)
                if path is not None:
                    result.save(path)  # Save before starting the next test; this is not part of solve time.
                completed += 1
                progress.update(prover_key, solver_index, len(provers),
                                problem_key, problem_index, len(problems), completed, successful)
    return result
