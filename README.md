# Contributors

(in alphabetical order) **Dhyan Aranha, Jérémie Marquès, and Carlos Simpson**

# ITTR

Insertable Tensor Representations are a datastructure used to represent syntactic trees in the form of 3×N tensors where N is the number of nodes of the tree. Each line corresponds to a node of the tree and contains `[L, R, id]` where:
* `L` is the index of the left parenthesis of the node, when the syntactic expression is written in the standard style,
* `R` is the index of the right parenthesis of the node,
* `id` is the identifier of the label of the node (a function symbol or a variable).

This repository contains the following folders:
* `ittr/` contains the main source code:
  * `ittr.py`: the code for the ITTR class as well as several helper functions and the unification loop.
  * `saturation.py`: a batched version of Robinson's saturation algorithm using ITTR.
  * `ittr_prover.py`: a TPBench prover (see below) using `ittr.py` and `saturation.py `.
* `problems/` contains several very easy problem taken from the TPTP database (https://www.tptp.org/).
* `tpbench/` is a vibe-coded framework to parse TPTP problems, benchmark provers and visualize the results. It converts first order formulas into CNF form using Skolemization and the Tseytin transformation. For usage, see `examples/bench.py` and `examples/visualize.py`.
* `examples/` contains:
  * Two TPBench prover implementations. One is based on Vampire (https://vprover.github.io/). The other is based on PyRes (https://github.com/eprover/PyRes/).
  * `bench.py` benchmarks the ITTR prover against the PyRes-like prover.
  * `visualize.py` is a small command line wrapper around TPBench visualizer.
* `tests/`: **(NOT WORKING)** a battery of unit tests using pytest. They still use the old ITTR code. They should be adapted to TPBench. To run the tests use `pytest --cov=ittr --cov-report=term-missing`

The following graph has been obtained on google colab's Intel(R) Xeon(R) CPU @ 2.00GHz and Tesla T4.

![Comparison ITTR vs PyRes-simple](<ITTR vs PyRes-simple.png>)

# Relevant papers and resources

* Efficient Neural Clause-Selection Reinforcement (2025) by Martin Suda <https://arxiv.org/abs/2503.07792>
* Learning Guided Automated Reasoning: A Brief Survey (2024) <https://arxiv.org/abs/2403.04017>
* Learning to Guide a Saturation-Based Theorem Prover (2021) <https://arxiv.org/abs/2106.03906>
* Comparing Unification Algorithms in First-Order Theorem Proving <https://www.cs.man.ac.uk/~hoderk/ubench/unification_full.pdf>
* <https://gitlab.inria.fr/mellies/Malinca-Groupe-de-lecture>
