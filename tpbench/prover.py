"""Base class for provers; the framework handles loading, timing and limits."""
from __future__ import annotations

import logging
import sys
from abc import ABC, abstractmethod
from enum import Enum
from typing import TextIO

from .logic import Problem, Vocabulary
from .parser import load_problem


class Status(str, Enum):
    UNSAT = "unsat"
    SAT = "sat"
    UNKNOWN = "unknown"


class ThmProver(ABC):
    # True allows warm-up and reuse of the same solver across tests.
    # load() must reset its search state, including after close() on a timeout.
    supports_warmup: bool = False
    # Set this to True only if the prover handles equality itself, for example
    # with superposition. Otherwise, the framework adds equality axioms.
    supports_native_equality: bool = False

    def __init__(self, *, log_level: int = logging.WARNING, stream: TextIO | None = None):
        self.problem: Problem | None = None
        self.logger = logging.Logger(f"{type(self).__name__}.{id(self)}")
        self.logger.setLevel(log_level)
        self.logger.propagate = False
        handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        self.logger.addHandler(handler)

    @property
    def label(self) -> str:
        """Describe the solver and its settings for the saved results."""
        return type(self).__name__

    @property
    def vocabulary(self) -> Vocabulary:
        """Return the function and relation names in the loaded problem."""
        if self.problem is None:
            raise ValueError("no problem loaded")
        return self.problem.vocabulary

    def prepare_problem(self, problem: Problem) -> Problem:
        """Add equality axioms if this prover needs them, without adding duplicates."""
        if type(self.supports_native_equality) is not bool:
            raise TypeError("supports_native_equality must be a boolean")
        return problem if self.supports_native_equality else problem.with_equality_axioms()

    def load(self, problem: Problem) -> None:
        # Solver subclasses must use self.problem after calling super().load(),
        # because it may include added equality axioms. Workers also prepare
        # the input before calling a subclass's load() method.
        self.problem = self.prepare_problem(problem)
        self.logger.info("Loaded %d clauses from %s", len(self.problem.clauses), self.problem.source)

    def load_file(self, path: str, *, equality_axioms: bool = False) -> None:
        self.load(self.prepare_problem(load_problem(path, equality_axioms=equality_axioms)))

    def metrics(self) -> dict[str, float | int | None]:
        """Return measurements from the most recent solve, or an empty dictionary.

        Use the same measurement names for the same solver settings. The
        framework supplies wall_seconds, solved and names starting with gpu_;
        do not use those names for custom measurements.
        """
        return {}

    def close(self) -> None:
        """Release the solver's resources; the default implementation does nothing."""

    @abstractmethod
    def solve(self) -> Status:
        """Solve the loaded problem and return UNSAT, SAT or UNKNOWN.

        Call load() first. The framework calls it again before every repetition,
        even when it reuses the same solver instance.
        """
