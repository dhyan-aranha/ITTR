"""Vibe-coded re-implementation of PyRes (https://github.com/eprover/PyRes/) in the TPBench framework."""
from __future__ import annotations

import logging
from typing import TextIO

from tpbench import Atom, Clause, Function, Literal, Problem, Status, ThmProver, Variable


def _subst_term(term, substitution):
    while isinstance(term, Variable) and term in substitution:
        term = substitution[term]
    if isinstance(term, Function):
        return Function(term.name, tuple(_subst_term(a, substitution) for a in term.args))
    return term


def _occurs(variable, term, substitution):
    term = _subst_term(term, substitution)
    return (variable == term if isinstance(term, Variable) else
            any(_occurs(variable, a, substitution) for a in term.args))


def _unify(left, right, substitution):
    left, right = _subst_term(left, substitution), _subst_term(right, substitution)
    if left == right:
        return True
    if isinstance(left, Variable):
        if _occurs(left, right, substitution):
            return False
        substitution[left] = right
        return True
    if isinstance(right, Variable):
        return _unify(right, left, substitution)
    return (left.name == right.name and len(left.args) == len(right.args)
            and all(_unify(a, b, substitution) for a, b in zip(left.args, right.args)))


def _unify_atoms(left, right):
    if left.name != right.name or len(left.args) != len(right.args):
        return None
    substitution = {}
    if all(_unify(a, b, substitution) for a, b in zip(left.args, right.args)):
        return substitution
    return None


def _apply(literal, substitution):
    return Literal(Atom(literal.atom.name,
                        tuple(_subst_term(a, substitution) for a in literal.atom.args)),
                   literal.positive)


def _clause(literals):
    return Clause(tuple(dict.fromkeys(literals)))


def _rename(clause, counter):
    """Standardize each clause apart, including derived and input clauses."""
    names = {}
    def term(value):
        if isinstance(value, Variable):
            if value not in names:
                names[value] = Variable(f"_resolution_{counter}_{len(names)}")
            return names[value]
        return Function(value.name, tuple(term(a) for a in value.args))
    return Clause(tuple(Literal(Atom(l.atom.name, tuple(term(a) for a in l.atom.args)),
                                l.positive) for l in clause.literals), clause.name, clause.role)


def _weight(clause):
    def size(term):
        return 1 if isinstance(term, Variable) else 1 + sum(size(a) for a in term.args)
    return sum(1 + sum(size(a) for a in l.atom.args) for l in clause.literals)


def _tautology(clause):
    return any(Literal(l.atom, not l.positive) in clause.literals for l in clause.literals)


def _match(pattern, target, binding):
    """One-way matching: only variables in the subsumer may be bound."""
    if isinstance(pattern, Variable):
        if pattern in binding:
            return binding[pattern] == target
        binding[pattern] = target
        return True
    if isinstance(target, Variable) or pattern.name != target.name or len(pattern.args) != len(target.args):
        return False
    return all(_match(a, b, binding) for a, b in zip(pattern.args, target.args))


def _subsumes(small, large):
    """Backtracking clause matching with shared variable bindings."""
    if len(small.literals) > len(large.literals):
        return False
    def search(index, bindings):
        if index == len(small.literals):
            return True
        literal = small.literals[index]
        for candidate in large.literals:
            if (literal.positive != candidate.positive or
                literal.atom.name != candidate.atom.name or
                len(literal.atom.args) != len(candidate.atom.args)):
                continue
            next_bindings = bindings.copy()
            if all(_match(a, b, next_bindings) for a, b in
                   zip(literal.atom.args, candidate.atom.args)) and search(index + 1, next_bindings):
                return True
        return False
    return search(0, {})


def _selected(clause, selector):
    if selector is None:
        return range(len(clause.literals))
    negatives = [i for i, lit in enumerate(clause.literals) if not lit.positive]
    if not negatives:
        return range(len(clause.literals))
    if selector == "first":
        return (negatives[0],)
    if selector == "smallest":
        return (min(negatives, key=lambda i: _weight(Clause((clause.literals[i],)))),)
    if selector == "largest":
        return (max(negatives, key=lambda i: _weight(Clause((clause.literals[i],)))),)
    def variable_count(i):
        def variables(term):
            return {term} if isinstance(term, Variable) else set().union(*(variables(a) for a in term.args))
        return len(set().union(*(variables(a) for a in clause.literals[i].atom.args)))
    return (min(negatives, key=lambda i: (variable_count(i),
                                          _weight(Clause((clause.literals[i],)))
                                          if selector == "eqleastvars" else 0)),)


class PyResProver(ThmProver):
    """Three configurations of the given-clause calculus: simple/cnf/fof.

    simple: FIFO, full resolution/factoring. cnf: optional heuristics,
    tautology deletion, subsumption and negative selection. fof: cnf plus
    literal indexing. Equality axioms are supplied by the framework in every mode.
    Input is always CNF;
    the framework, not this prover, handles FOF clausification.
    """
    supports_native_equality = False
    HEURISTICS = ("FIFO", "SymbolCount", "PickGiven5", "PickGiven2")
    SELECTORS = ("first", "smallest", "largest", "leastvars", "eqleastvars")

    def __init__(self, *, mode: str = "simple", heuristic: str | None = None,
                 negative_selection: str | None = None,
                 delete_tautologies: bool = False, forward_subsumption: bool = False,
                 backward_subsumption: bool = False, indexing: bool = False,
                 equality_axioms: bool | None = None, max_steps: int | None = None,
                 log_level: int = logging.WARNING, stream: TextIO | None = None):
        super().__init__(log_level=log_level, stream=stream)
        if mode not in ("simple", "cnf", "fof"):
            raise ValueError("mode must be simple, cnf or fof")
        if heuristic is not None and heuristic not in self.HEURISTICS:
            raise ValueError(f"heuristic must be one of {self.HEURISTICS}")
        if negative_selection is not None and negative_selection not in self.SELECTORS:
            raise ValueError(f"negative_selection must be one of {self.SELECTORS}")
        if mode == "simple" and (heuristic or negative_selection or delete_tautologies
                                 or forward_subsumption or backward_subsumption or indexing):
            raise ValueError("simple mode has no search options")
        if mode != "fof" and indexing:
            raise ValueError("indexing requires fof mode")
        if max_steps is not None and max_steps < 1:
            raise ValueError("max_steps must be positive")
        self.mode, self.heuristic = mode, heuristic or ("FIFO" if mode == "simple" else "PickGiven5")
        self.negative_selection = negative_selection
        self.delete_tautologies = delete_tautologies
        self.forward_subsumption = forward_subsumption
        self.backward_subsumption = backward_subsumption
        self.indexing = indexing
        # Legacy keyword is accepted for existing factories. Equality handling
        # is now framework-owned and cannot be disabled for this non-native solver.
        if equality_axioms is not None and type(equality_axioms) is not bool:
            raise TypeError("equality_axioms must be a boolean or None")
        self.equality_axioms = True
        self.max_steps = max_steps
        self._initial: tuple[Clause, ...] = ()
        self._initial_keys: frozenset[str] = frozenset()
        self._counter = 0
        self.steps = 0
        self.number_of_clauses = 0
        self.number_of_unifications = 0

    def metrics(self) -> dict[str, int]:
        return {"steps": self.steps,
                "number of clauses": self.number_of_clauses,
                "number of unifications": self.number_of_unifications}

    @property
    def label(self):
        return (f"PyRes({self.mode},H={self.heuristic},n={self.negative_selection},"
                f"tfb={int(self.delete_tautologies)}{int(self.forward_subsumption)}"
                f"{int(self.backward_subsumption)},index={self.indexing},"
                f"equality={'native' if self.supports_native_equality else 'axioms'},steps={self.max_steps})")

    def load(self, problem: Problem) -> None:
        super().load(problem)
        prepared = self.problem
        self._counter = 0
        self.steps = 0
        self._initial = tuple(self._fresh(c) for c in prepared.clauses)
        self._initial_keys = frozenset(repr(_rename(c, 0).literals) for c in self._initial)
        self.number_of_clauses = len(self._initial)
        self.number_of_unifications = 0

    def _fresh(self, clause):
        self._counter += 1
        return _rename(clause, self._counter)

    def solve(self) -> Status:
        if self.problem is None:
            raise ValueError("no problem loaded")
        self.steps = 0
        self.number_of_clauses = len(self._initial)
        self.number_of_unifications = 0
        pending = list(self._initial)
        # Eliminate exact alpha-renamed duplicates, even in simple mode: without
        # this minimal guard a finite ground problem can loop indefinitely.
        seen = set(self._initial_keys)
        processed: list[Clause] = []
        index: dict[tuple[str, bool], list[Clause]] = {}
        steps = 0
        while pending:
            if self.max_steps is not None and steps >= self.max_steps:
                return Status.UNKNOWN
            # Weighted/FIFO ratio guarantees FIFO clauses are not starved.
            if self.heuristic == "FIFO" or (
                    self.heuristic.startswith("PickGiven") and
                    steps % (int(self.heuristic[-1]) + 1) == 0):
                position = 0
            else:
                position = min(range(len(pending)), key=lambda i: (_weight(pending[i]), i))
            given = pending.pop(position)
            steps += 1
            self.steps = steps
            if given.literals == ():
                return Status.UNSAT
            if self.delete_tautologies and _tautology(given):
                continue
            if self.forward_subsumption and any(_subsumes(c, given) for c in processed):
                continue
            if self.backward_subsumption:
                removed = {id(c) for c in processed if _subsumes(given, c)}
                if removed:
                    processed = [c for c in processed if id(c) not in removed]
                    if self.indexing:
                        for key in index:
                            index[key] = [c for c in index[key] if id(c) not in removed]
            selected = set(_selected(given, self.negative_selection))
            generated: list[Clause] = []
            for i, a in enumerate(given.literals):
                for j in range(i + 1, len(given.literals)):
                    b = given.literals[j]
                    if a.positive != b.positive or not (i in selected or j in selected):
                        continue
                    self.number_of_unifications += 1
                    binding = _unify_atoms(a.atom, b.atom)
                    if binding is not None:
                        generated.append(_clause(_apply(l, binding) for k, l in
                                                 enumerate(given.literals) if k != j))
                if i not in selected:
                    continue
                candidates = (index.get((a.atom.name, not a.positive), [])
                              if self.indexing else processed)
                for partner in candidates:
                    for j in _selected(partner, self.negative_selection):
                        b = partner.literals[j]
                        if a.positive == b.positive:
                            continue
                        self.number_of_unifications += 1
                        binding = _unify_atoms(a.atom, b.atom)
                        if binding is not None:
                            remaining = (l for k, l in enumerate(given.literals) if k != i)
                            other = (l for k, l in enumerate(partner.literals) if k != j)
                            generated.append(_clause(_apply(l, binding) for l in (*remaining, *other)))
            processed.append(given)
            if self.indexing:
                keys = {(given.literals[i].atom.name, given.literals[i].positive)
                        for i in selected}
                for key in keys:
                    index.setdefault(key, []).append(given)
            for clause in generated:
                key = repr(_rename(clause, 0).literals)
                if key not in seen:
                    seen.add(key)
                    pending.append(self._fresh(clause))
                    self.number_of_clauses += 1
            self.logger.debug("step=%d pending=%d processed=%d", steps, len(pending), len(processed))
        return Status.SAT
