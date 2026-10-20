"""Represent terms, literals and clauses as objects that cannot be changed.

Variables are different from constants. Each clause's variables mean "for all"
and are independent of variables in other clauses, even when their names match.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, TypeAlias


@dataclass(frozen=True, slots=True)
class Variable:
    name: str


@dataclass(frozen=True, slots=True)
class Function:
    name: str
    args: tuple[Term, ...] = ()


Term: TypeAlias = Variable | Function


@dataclass(frozen=True, slots=True)
class Atom:
    name: str
    args: tuple[Term, ...] = ()


@dataclass(frozen=True, slots=True)
class Literal:
    atom: Atom
    positive: bool = True


@dataclass(frozen=True, slots=True)
class Clause:
    literals: tuple[Literal, ...]
    name: str = ""
    role: str = "axiom"


@dataclass(frozen=True, slots=True)
class Vocabulary:
    """List function and relation names together with their number of arguments.

    Constants have zero arguments; equality is recorded as ("=", 2).
    """
    functions: frozenset[tuple[str, int]]
    relations: frozenset[tuple[str, int]]

    @classmethod
    def from_clauses(cls, clauses: Iterable[Clause]) -> Vocabulary:
        functions: set[tuple[str, int]] = set()
        relations: set[tuple[str, int]] = set()

        def visit(term: Term) -> None:
            if isinstance(term, Function):
                functions.add((term.name, len(term.args)))
                for arg in term.args:
                    visit(arg)

        for clause in clauses:
            for literal in clause.literals:
                atom = literal.atom
                relations.add((atom.name, len(atom.args)))
                for arg in atom.args:
                    visit(arg)
        return cls(frozenset(functions), frozenset(relations))


@dataclass(frozen=True, slots=True)
class Problem:
    clauses: tuple[Clause, ...]
    source: str = ""
    equality_axiomatized: bool = False

    @property
    def vocabulary(self) -> Vocabulary:
        """Return the function and relation names used in these clauses.

        Include names introduced while converting formulas to clauses.
        """
        return Vocabulary.from_clauses(self.clauses)

    def with_equality_axioms(self) -> Problem:
        """Add equality axioms for the functions and relations used in this problem.

        Leave the original unchanged. Return it as-is if equality is absent or
        its axioms have already been added.
        """
        if self.equality_axiomatized:
            return self
        vocabulary = self.vocabulary
        if ("=", 2) not in vocabulary.relations:
            return self
        x, y, z = (Variable(f"_eq_{n}") for n in ("x", "y", "z"))
        eq = lambda a, b: Literal(Atom("=", (a, b)))
        neg = lambda a, b: Literal(Atom("=", (a, b)), False)
        extra = [
            Clause((eq(x, x),), "equality_reflexive"),
            Clause((neg(x, y), eq(y, x)), "equality_symmetric"),
            Clause((neg(x, y), neg(y, z), eq(x, z)), "equality_transitive"),
        ]
        for name, arity in sorted(vocabulary.functions):
            if arity == 0:
                continue
            left = tuple(Variable(f"_eq_l{i}") for i in range(arity))
            right = tuple(Variable(f"_eq_r{i}") for i in range(arity))
            extra.append(Clause(
                tuple(neg(a, b) for a, b in zip(left, right))
                + (eq(Function(name, left), Function(name, right)),),
                f"equality_function_{name}_{arity}",
            ))
        for name, arity in sorted((name, arity) for name, arity in vocabulary.relations
                                  if name != "="):
            if arity == 0:
                continue
            left = tuple(Variable(f"_eq_l{i}") for i in range(arity))
            right = tuple(Variable(f"_eq_r{i}") for i in range(arity))
            extra.append(Clause(
                tuple(neg(a, b) for a, b in zip(left, right))
                + (Literal(Atom(name, left), False), Literal(Atom(name, right))),
                f"equality_predicate_{name}_{arity}",
            ))
        return Problem(self.clauses + tuple(extra), self.source, equality_axiomatized=True)
