"""The two fixed warm-up problems, independent of the benchmark dataset.

The inference test has four short clauses. It exercises factoring, substitution,
resolution and rejection of cyclic substitutions. The equality test contains
both a=a and its negation. Provers without native equality receive the three
basic equality axioms; no function or predicate congruence axioms are needed.

benchmark(warmup_problems=2) uses both tests; 1 uses only the inference test,
and the default, 0, skips warm-up. The tests run outside solve timing, under
warm-up time and RAM limits. They do not prepare every GPU kernel or size that
a larger benchmark problem might require.
"""
from .logic import Atom, Clause, Function, Literal, Problem, Variable


_variable = Variable("WarmupX")
_constant = Function("warmup_a")
_function = Function("warmup_f", (_variable,))

WARMUP_PROBLEMS = (
    Problem((
        Clause((Literal(Atom("warmup_p", (_variable,))),
                Literal(Atom("warmup_p", (_function,)))), "warmup_occurs_check"),
        Clause((Literal(Atom("warmup_q", (_variable,))),
                Literal(Atom("warmup_q", (_constant,)))), "warmup_factoring"),
        Clause((Literal(Atom("warmup_p", (_constant,)), False),), "warmup_resolution"),
        Clause((Literal(Atom("warmup_q", (_constant,)), False),), "warmup_refutation"),
    ), source="framework:warmup/inference"),
    Problem((
        Clause((Literal(Atom("=", (_constant, _constant))),), "warmup_equality_positive"),
        Clause((Literal(Atom("=", (_constant, _constant)), False),), "warmup_equality_negative"),
    ), source="framework:warmup/equality"),
)


def deterministic_warmups(count: int) -> tuple[Problem, ...]:
    """Return no tests for 0, the inference test for 1, or both fixed tests for 2+."""
    if type(count) is not int or count < 0:
        raise ValueError("warmup_problems must be a nonnegative integer")
    return WARMUP_PROBLEMS[:count]
