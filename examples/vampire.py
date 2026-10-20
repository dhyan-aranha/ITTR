"""Vampire prover interface."""
from __future__ import annotations

import logging
import re
import subprocess
import tempfile
from collections import deque
from pathlib import Path
from typing import TextIO

from tpbench import Function, Problem, Status, ThmProver, Variable

_SAFE = re.compile(r"(?:[a-z][A-Za-z0-9_]*|[0-9]+)\Z")
_SZS = re.compile(r"^\s*%\s*SZS status\s+(\w+)", re.IGNORECASE)


def to_tptp(problem: Problem) -> str:
    """Serialize clauses with collision-free renaming of unsafe identifiers."""
    vocabulary = problem.vocabulary
    used = {name for name, _ in vocabulary.functions | vocabulary.relations}
    names = {}

    def symbol(name):
        if _SAFE.fullmatch(name):
            return name
        if name not in names:
            n = len(names)
            while f"tp_symbol_{n}" in used:
                n += 1
            names[name] = f"tp_symbol_{n}"
            used.add(names[name])
        return names[name]

    def term(value, variables):
        if isinstance(value, Variable):
            if value not in variables:
                variables[value] = f"V{len(variables)}"
            return variables[value]
        if not isinstance(value, Function):
            raise TypeError(f"unsupported term: {value!r}")
        fun = symbol(value.name)
        return fun + ("(" + ",".join(term(a, variables) for a in value.args) + ")"
                      if value.args else "")

    lines = []
    for i, clause in enumerate(problem.clauses):
        variables = {}
        literals = []
        for literal in clause.literals:
            atom = literal.atom
            if atom.name == "=":
                if len(atom.args) != 2:
                    raise ValueError("equality must have two arguments")
                left, right = (term(a, variables) for a in atom.args)
                literals.append(f"{left}{'=' if literal.positive else '!='}{right}")
            else:
                head = symbol(atom.name)
                if atom.args:
                    head += "(" + ",".join(term(a, variables) for a in atom.args) + ")"
                literals.append(head if literal.positive else "~" + head)
        lines.append(f"cnf(c{i},axiom,({' | '.join(literals) or '$false'})).")
    return "\n".join(lines) + "\n"


class VampireProver(ThmProver):
    supports_native_equality = True

    def __init__(self, *, executable: str = "vampire", mode: str = "vampire",
                 schedule: str | None = None, saturation_algorithm: str | None = None,
                 selection: int | None = None,
                 log_level: int = logging.WARNING, stream: TextIO | None = None):
        super().__init__(log_level=log_level, stream=stream)
        if mode not in ("vampire", "portfolio") or (schedule and mode != "portfolio"):
            raise ValueError("mode must be vampire/portfolio; schedule requires portfolio")
        if saturation_algorithm not in (None, "discount", "otter", "lrs", "fmb", "z3"):
            raise ValueError("invalid saturation_algorithm")
        if selection is not None and not isinstance(selection, int):
            raise ValueError("selection must be an integer")
        self.executable, self.mode, self.schedule = executable, mode, schedule
        self.saturation_algorithm, self.selection = saturation_algorithm, selection
        self._temporary: tempfile.TemporaryDirectory | None = None
        self._path: Path | None = None

    @property
    def label(self):
        return (f"Vampire({self.mode},schedule={self.schedule},"
                f"algorithm={self.saturation_algorithm},selection={self.selection},"
                f"equality={'native' if self.supports_native_equality else 'axioms'})")

    def load(self, problem: Problem) -> None:
        self.close()
        super().load(problem)
        self._temporary = tempfile.TemporaryDirectory()
        self._path = Path(self._temporary.name) / "problem.p"
        try:
            self._path.write_text(to_tptp(self.problem), encoding="utf-8")
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None
            self._path = None

    def solve(self) -> Status:
        if self._path is None:
            raise ValueError("no problem loaded (or prover closed)")
        # Disable Vampire's built-in defaults: the benchmark harness alone
        # owns wall-time and memory limits for both native and CLI solvers.
        command = [self.executable, "--input_syntax", "tptp", "--mode", self.mode,
                   "--time_limit", "0", "--memory_limit", "0"]
        for key, value in (("schedule", self.schedule),
                           ("saturation_algorithm", self.saturation_algorithm),
                           ("selection", self.selection)):
            if value is not None:
                command.extend(("--" + key, str(value)))
        command.append(str(self._path))
        self.logger.info("Running %s", command)
        with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as output:
            with subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT) as process:
                process.wait()
            output.seek(0)
            statuses = []
            tail = deque(maxlen=20)
            for line in output:
                match = _SZS.match(line)
                if match:
                    statuses.append(match.group(1).lower())
                tail.append(line[-500:])
                if self.logger.isEnabledFor(logging.DEBUG):
                    self.logger.debug("%s", line.rstrip())
        if process.returncode or not statuses:
            raise RuntimeError(f"Vampire exited {process.returncode}: {''.join(tail)[-1000:]}")
        result = {Status.UNSAT if s in ("unsatisfiable", "theorem", "contradictoryaxioms") else
                  Status.SAT if s in ("satisfiable", "countersatisfiable") else Status.UNKNOWN
                  for s in statuses}
        if len(result) != 1:
            raise RuntimeError(f"conflicting Vampire statuses: {statuses}")
        return result.pop()
