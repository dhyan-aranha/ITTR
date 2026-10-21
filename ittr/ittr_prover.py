"""Prover using ITTR."""
from pathlib import Path
import sys

import torch
import logging
from typing import TextIO

from tpbench import Atom, Clause, Function, Literal, Problem, Status, ThmProver, Variable
from tpbench import benchmark, load_problem

from .ittr import(
    concat_ittr,
    Vocab,
    flatten_to_tensor,
    ITTR
)
from .saturation import (
    ClauseSet,
    saturate_batched,
)

def add_tptp_line(clause, all_ittrs, clause_sizes, all_pols, vocab):
    lits = [lit.atom for lit in clause.literals]
    pols = [lit.positive for lit in clause.literals]
    tensor_data = flatten_to_tensor(lits, vocab)
    all_ittrs.append(ITTR(tensor_data))
    clause_sizes.append(len(lits))
    all_pols.extend(pols)

class ITTRProver(ThmProver):
    """Prover using ITTR."""
    supports_warmup = True
    supports_native_equality = False
    
    def __init__(self, log_level: int = logging.WARNING, stream: TextIO | None = None):
        super().__init__(log_level=log_level, stream=stream)
        self._initial: tuple[Clause, ...] = ()
    
    def load(self, problem: Problem) -> None:
        super().load(problem)
        problem = self.problem
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.logger.info(f"Running on device: {self.device}")
        
        all_ittrs, clause_sizes, all_pols = [], [], []
        self.vocab = Vocab()
        
        for clause in problem.clauses:
            add_tptp_line(clause, all_ittrs, clause_sizes, all_pols, self.vocab)
        
        clauses_ittr = all_ittrs[0]
        for ittr in all_ittrs[1:]:
            clauses_ittr = concat_ittr(clauses_ittr, ittr)
        
        sizes_tensor = torch.tensor(clause_sizes, dtype=torch.long)
        pols_tensor = torch.tensor(all_pols, dtype=torch.bool)
        
        self.Context = ClauseSet(clauses_ittr, sizes_tensor, pols_tensor)
        
        # Set bounds on the size of clauses, literals and variables to prevent combinatorial explosion. 
        self.Context.CLAUSE_SIZE_BOUND = 10000
        self.Context.LITERAL_SIZE_BOUND = 50000
        self.Context.VARIABLE_BOUND = 10000
        
        # Make sure we are using the correct device (CPU or GPU)
        self.Context = self.Context.to(self.device)
        
    def metrics(self) -> dict[str, int]:
        return {"number of clauses": self.Context.num_clauses}
    
    def solve(self) -> Status:
        self.Context = saturate_batched(32, self.Context, self.vocab, bypass_size=500, steps=500)
        return Status.SAT
