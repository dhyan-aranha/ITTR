"""Save and load benchmark results, and combine files for comparison."""
from __future__ import annotations

import json
import math
import os
import statistics
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from .prover import Status


@dataclass(frozen=True)
class Run:
    status: Status
    metrics: dict[str, float | int | None]
    gpu_sources: tuple[str, ...] = ()
    termination: str | None = None  # Failure reason; None allows an ordinary UNKNOWN answer.

    @property
    def seconds(self) -> float:
        return float(self.metrics["wall_seconds"])

    @property
    def peak_memory_mib(self) -> float | None:
        """Read a legacy or custom RAM metric; the framework does not collect it automatically."""
        return self.metrics.get("peak_memory_mib")

    @property
    def gpu_peak_memory_mib(self) -> float | None:
        return self.metrics.get("gpu_peak_memory_mib")

    @property
    def gpu_mean_utilization_pct(self) -> float | None:
        return self.metrics.get("gpu_mean_utilization_pct")


@dataclass(frozen=True)
class CaseResult:
    prover: str                 # Name chosen by the user to identify the prover.
    configuration: str          # Description of the prover and its settings.
    problem: str
    runs: tuple[Run, ...]

    @property
    def median_seconds(self) -> float:
        return statistics.median(run.seconds for run in self.runs)

    def mean(self, metric: str) -> float | None:
        values = [run.metrics[metric] for run in self.runs
                  if run.metrics.get(metric) is not None]
        return statistics.mean(values) if values else None


@dataclass(frozen=True)
class BenchmarkResult:
    cases: tuple[CaseResult, ...]
    repeats: int
    time_limit_s: float | None = None
    memory_limit_mib: int | None = None
    limit_grace_s: float = 0.0  # Older benchmarks stopped workers immediately at the time limit.

    @property
    def provers(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(case.prover for case in self.cases))

    @property
    def problems(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(case.problem for case in self.cases))

    def case(self, prover: str, problem: str) -> CaseResult:
        for case in self.cases:
            if case.prover == prover and case.problem == problem:
                return case
        raise KeyError((prover, problem))

    def metric_names(self, prover: str) -> tuple[str, ...]:
        """Return measurement names with at least one recorded value for this prover."""
        if prover not in self.provers:
            raise KeyError(prover)
        return tuple(sorted({key for case in self.cases if case.prover == prover
                             for run in case.runs for key, value in run.metrics.items()
                             if value is not None}))

    @staticmethod
    def metric_kind(metric: str) -> str:
        """Treat solved as binary (SAT/UNSAT=1, UNKNOWN=0); other metrics are numeric."""
        return "binary" if metric == "solved" else "continuous"

    def to_dict(self) -> dict:
        """Return a dictionary that can be saved as JSON, with copies of the measurements."""
        return {"version": 2, "repeats": self.repeats,
                "time_limit_s": self.time_limit_s, "memory_limit_mib": self.memory_limit_mib,
                "limit_grace_s": self.limit_grace_s,
                "cases": [{"prover": case.prover, "configuration": case.configuration,
                           "problem": case.problem,
                           "runs": [{"status": run.status.value, "metrics": dict(run.metrics),
                                     "gpu_sources": list(run.gpu_sources),
                                     "termination": run.termination} for run in case.runs]}
                          for case in self.cases]}

    @classmethod
    def from_dict(cls, data: dict) -> BenchmarkResult:
        if not isinstance(data, dict) or data.get("version") not in (1, 2):
            raise ValueError("unsupported benchmark result version")
        time_limit = data.get("time_limit_s")
        memory_limit = data.get("memory_limit_mib")
        grace = data.get("limit_grace_s", 0.0)
        if type(grace) not in (int, float) or not math.isfinite(grace) or grace < 0:
            raise ValueError("invalid limit grace period")
        if (time_limit is not None and (type(time_limit) not in (int, float) or
                                        not math.isfinite(time_limit) or time_limit <= 0) or
            memory_limit is not None and (type(memory_limit) is not int or memory_limit <= 0)):
            raise ValueError("invalid benchmark limits")
        repeats = data.get("repeats")
        if type(repeats) is not int or repeats < 1:
            raise ValueError("invalid repetition count")
        cases = []
        seen = set()
        for item in data["cases"]:
            key = (item["prover"], item["problem"])
            if key in seen or not all(isinstance(part, str) and part for part in key):
                raise ValueError("duplicate or invalid prover/problem key")
            seen.add(key)
            if not isinstance(item["configuration"], str) or len(item["runs"]) != repeats:
                raise ValueError("invalid case configuration or run count")
            runs = []
            for record in item["runs"]:
                metrics = record["metrics"]
                if (not isinstance(metrics, dict) or "wall_seconds" not in metrics or
                    any(not isinstance(k, str) or not k or
                        (v is not None and (type(v) not in (int, float) or
                                            not math.isfinite(v)))
                        for k, v in metrics.items()) or
                    metrics["wall_seconds"] is None or metrics["wall_seconds"] < 0):
                    raise ValueError("invalid run metrics")
                sources = record.get("gpu_sources", [])
                if not isinstance(sources, list) or not all(isinstance(s, str) for s in sources):
                    raise ValueError("invalid GPU sources")
                termination = record.get("termination")
                if termination is not None and termination not in (
                        "time_limit", "memory_limit", "memory_oom", "gpu_oom", "worker_crash",
                        "repeat_failure"):
                    raise ValueError("invalid termination reason")
                status = Status(record["status"])
                if termination is not None and status is not Status.UNKNOWN:
                    raise ValueError("a limited run must have UNKNOWN status")
                metrics = dict(metrics)
                solved = int(status in (Status.SAT, Status.UNSAT))
                if "solved" in metrics and metrics["solved"] != solved:
                    raise ValueError("solved metric disagrees with status")
                metrics["solved"] = solved  # Add this measurement when reading older version 1 files.
                runs.append(Run(status, metrics, tuple(sources), termination))
            cases.append(CaseResult(key[0], item["configuration"], key[1], tuple(runs)))
        return cls(tuple(cases), repeats, time_limit, memory_limit, grace)

    def renamed_provers(self, names: Mapping[str, str]) -> BenchmarkResult:
        """Copy the results with new prover names, keeping their settings unchanged.

        Names not listed in the mapping are kept. Each prover must have a
        different resulting name so their measurements remain separate.
        """
        unknown = set(names) - set(self.provers)
        if unknown:
            raise ValueError(f"unknown prover keys: {sorted(unknown)!r}")
        renamed = tuple(names.get(prover, prover) for prover in self.provers)
        if any(not isinstance(name, str) or not name.strip() for name in renamed):
            raise ValueError("prover labels must be nonempty strings")
        if len(set(renamed)) != len(renamed):
            raise ValueError("prover renaming must be one-to-one")
        # Copy the measurement dictionaries too, so changing the new results
        # cannot change the originals.
        cases = tuple(replace(case, prover=names.get(case.prover, case.prover),
                              runs=tuple(replace(run, metrics=dict(run.metrics)) for run in case.runs))
                      for case in self.cases)
        return replace(self, cases=cases)

    @classmethod
    def merge(cls, *results: BenchmarkResult) -> BenchmarkResult:
        """Combine results while keeping every recorded run and measurement.

        Repetition counts and limits must match: a result file stores just one
        set of those settings. The same prover may appear in several results
        only with the same configuration and different problems. Use different
        prover names to compare separate runs or different configurations.
        Reject duplicate results for the same prover on the same problem.
        """
        if not results:
            raise ValueError("at least one benchmark result is required")
        if any(not isinstance(result, BenchmarkResult) for result in results):
            raise TypeError("merge expects BenchmarkResult objects")
        first = results[0]
        settings = ("repeats", "time_limit_s", "memory_limit_mib", "limit_grace_s")
        cases, seen, configurations = [], set(), {}
        for index, result in enumerate(results, 1):
            for setting in settings:
                value, expected = getattr(result, setting), getattr(first, setting)
                if value != expected:
                    raise ValueError(f"result {index}: {setting}={value!r} differs from "
                                     f"result 1 ({expected!r}); cannot merge incompatible benchmarks")
            for case in result.cases:
                key = (case.prover, case.problem)
                if key in seen:
                    raise ValueError(f"result {index}: duplicate prover/problem {key!r}; "
                                     "use distinct prover labels for separate runs")
                if case.prover in configurations and configurations[case.prover] != case.configuration:
                    raise ValueError(f"result {index}: different configurations for prover {case.prover!r}; "
                                     "use distinct prover labels")
                if len(case.runs) != first.repeats:
                    raise ValueError(f"result {index}: invalid run count for {key!r}")
                seen.add(key)
                configurations[case.prover] = case.configuration
                cases.append(replace(case, runs=tuple(replace(run, metrics=dict(run.metrics))
                                                     for run in case.runs)))
        return cls(tuple(cases), **{setting: getattr(first, setting) for setting in settings})

    @classmethod
    def load_many(cls, paths: Iterable[str | Path], *,
                  labels: Iterable[str] | None = None) -> BenchmarkResult:
        """Load several files and combine their results without changing the files.

        Keep the order of the files. Charts match measurements by exact problem
        names, regardless of the order in which they were recorded.
        Optionally provide one label per file. If a file contains one prover,
        use the label as its name. Otherwise, name each prover 'label/prover'.
        """
        if isinstance(paths, (str, Path)):
            raise TypeError("load_many expects an iterable of paths, e.g. [path1, path2]")
        paths = tuple(Path(path) for path in paths)
        if not paths:
            raise ValueError("at least one result file is required")
        if labels is not None:
            if isinstance(labels, str):
                raise TypeError("labels must be an iterable of file labels, not a string")
            labels = tuple(labels)
            if len(labels) != len(paths):
                raise ValueError("provide exactly one label per result file")
            if any(not isinstance(label, str) or not label.strip() for label in labels):
                raise ValueError("file labels must be nonempty strings")
        results = []
        for index, path in enumerate(paths):
            try:
                result = cls.load(path)
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"cannot load {path}: {exc}") from exc
            if labels is not None:
                label = labels[index]
                result = result.renamed_provers({prover: label if len(result.provers) == 1
                                                 else f"{label}/{prover}" for prover in result.provers})
            results.append(result)
        if len(results) == 1:
            return results[0]  # For one file, return what the usual loader returns.
        try:
            return cls.merge(*results)
        except ValueError as exc:
            raise ValueError(f"cannot combine {', '.join(str(path) for path in paths)}: {exc}") from exc

    def save(self, path: str | Path) -> None:
        """Save the results without truncating a previous file if writing fails.

        Write and flush a temporary file in the same directory, then replace
        the destination in one filesystem operation. A remote drive may still
        need time to persist its writes. Only one benchmark may write this file.
        """
        path = Path(path)
        content = json.dumps(self.to_dict(), indent=2, allow_nan=False) + "\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                             prefix=f".{path.name}.", suffix=".tmp",
                                             delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @classmethod
    def load(cls, path: str | Path) -> BenchmarkResult:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
