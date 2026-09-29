### Example template ####

## to run this script:
## python -m ittr.ittr_example
## for optimial running which does not print debug statements use:
## python -O -m ittr.ittr_example

import torch
import logging
import sys
from pathlib import Path

# For now, we are reusing PyRes' code in a very hacky way.
# Ugly temporary fix for PyRes self-imports resolution:
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pyres"))

from pyres.lexer import Lexer
from pyres.signature import Signature
from pyres.eqaxioms import generateEquivAxioms, generateCompatAxioms

from ittr.ittr import(
    concat_ittr,
    Vocab,
    parse_tptp_cnf,
    flatten_to_tensor,
    ITTR
)
from ittr.saturation import (
    ClauseSet,
    saturate_batched,
)

# Level options: logging.WARNING, logging.INFO, logging.DEBUG.
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

def add_to_signature(n,sig):
    """
    Add the symbols in a Node tree to sig.
    """
    sig.addPred(n.symbol, len(n.children))

    def visit(x):
        if not x.symbol[0].isupper():
          sig.addFun(x.symbol, len(x.children))
        for y in x.children:
            visit(y)

    for x in n.children:
        visit(x)

def add_tptp_line(line, all_ittrs, clause_sizes, all_pols, vocab, sig):
    lexer = Lexer(line.strip())
    lits, pols = parse_tptp_cnf(lexer)
    for n in lits:
        add_to_signature(n,sig)
    tensor_data = flatten_to_tensor(lits, vocab)
    all_ittrs.append(ITTR(tensor_data))
    clause_sizes.append(len(lits))
    all_pols.extend(pols)

if __name__ == "__main__":
    print("WARNING!! This prover assumes the domain could be empty (unlike Vampire).")
    
    logging.basicConfig(level=logging.WARNING, format="%(message)s")

    # automatically choose GPU if available
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    logger.info(f"Running on device: {device}")
    
    # Note here we add axioms about equality by hand.
    tptp_contents = Path(sys.argv[1]).read_text()
    tptp_formulas = [
        cnf.strip() + "."
        for cnf in "\n".join(
            line for line in tptp_contents.splitlines()
            if not line.startswith("%")
        ).split(".")
        if cnf.strip().startswith("cnf(")
    ]
    
    all_ittrs, clause_sizes, all_pols = [], [], []
    vocab = Vocab()
    sig = Signature()
    
    # Convert to input strings into ITTR then convert the ITTR into ClauseSet
    for line in tptp_formulas:
        add_tptp_line(line, all_ittrs, clause_sizes, all_pols, vocab, sig)
    
    if sig.isPred("="):
        res = generateEquivAxioms()
        res.extend(generateCompatAxioms(sig))
        for line in res:
            add_tptp_line(str(line), all_ittrs, clause_sizes, all_pols, vocab, sig)
    
    clauses_ittr = all_ittrs[0]
    for ittr in all_ittrs[1:]:
        clauses_ittr = concat_ittr(clauses_ittr, ittr)

    sizes_tensor = torch.tensor(clause_sizes, dtype=torch.long)
    pols_tensor = torch.tensor(all_pols, dtype=torch.bool)

    Context = ClauseSet(clauses_ittr, sizes_tensor, pols_tensor)

    # Set bounds on the size of clauses, literals and variables to prevent combinatorial explosion. 
    Context.CLAUSE_SIZE_BOUND = 10000
    Context.LITERAL_SIZE_BOUND = 50000
    Context.VARIABLE_BOUND = 10000
    
    # Make sure we are using the correct device (CPU or GPU)
    Context = Context.to(device)

    # Run batched saturation. bypass_size further filters the unprocessed pool, 
    # this may destroy completeness you can set it to none if this bothers you. 
    saturate_batched(32, Context, vocab, bypass_size=500, steps=500)
