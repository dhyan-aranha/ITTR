"""Library to load tptp problems, benchmark provers and plot their results."""

from .logic import Atom, Clause, Function, Literal, Problem, Variable, Vocabulary
from .parser import ParseError, load_problem
from .prover import Status, ThmProver
from .benchmark import benchmark
from .results import BenchmarkResult, CaseResult, Run
from .plot_data import comparison_points, comparison_provers, scatter_points, metric_points
from .visualize import show_benchmark
from .plots import make_figure

__all__ = ["Atom", "Clause", "Function", "Literal", "Problem", "Variable", "Vocabulary",
           "ParseError", "load_problem", "Status", "ThmProver", "Run",
           "BenchmarkResult", "CaseResult", "benchmark", "scatter_points",
           "comparison_points", "comparison_provers", "make_figure",
           "metric_points", "show_benchmark"]
