from pathlib import Path
import random

from .pyres import PyResProver
from .vampire import VampireProver
from ittr.ittr_prover import ITTRProver

from tpbench import benchmark, load_problem

problems_dir = Path(__file__).resolve().parent.parent / "problems" / "very_easy"
print("Loading problems...")
problems = {path.name: load_problem(path) for path in sorted(problems_dir.glob("*.p"))}
#paths = sorted(problems_dir.glob("*.p"))
#selected = sorted(random.Random(43).sample(paths, 200))
#problems = {path.name: (print(path.name), load_problem(path))[1] for path in selected}
print("Finished loading problems.")

pyres_cnfp = lambda: PyResProver(
        mode="cnf",
        equality_axioms=True,
        heuristic="PickGiven5",          # FIFO, SymbolCount, PickGiven5, PickGiven2
        negative_selection="smallest",   # first, smallest, largest, leastvars, eqleastvars
        delete_tautologies=True,
        forward_subsumption=True,
        backward_subsumption=True,
    )

provers = {
    #"Vampire": lambda: VampireProver(mode="portfolio", schedule="casc"),
    #"PyRes/cnf+": pyres_cnfp,
    #"PyRes/cnf": lambda: PyResProver(mode="cnf", equality_axioms=True, max_steps=500),
    #"PyRes/simple": lambda: PyResProver(mode="simple", equality_axioms=True, max_steps=500),
    "ITTRProver": lambda: ITTRProver(),
}

benchmark(provers, problems, repeats=3, time_limit_s=3,
  memory_limit_mib=4096, show_progress=True,
  result_path=Path(__file__).with_name("results.json"))
