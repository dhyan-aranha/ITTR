### Example template ####

## to run this script:
## python -m ittr.ittr_example
## for optimial running which does not print debug statements use:
## python -O -m ittr.ittr_example

import torch
import logging
from ittr.lexer import Lexer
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

# Set level to logging.DEBUG or logging.INFO for more fine-grained output.  
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

if __name__ == "__main__":

    logging.basicConfig(level=logging.WARNING, format="%(message)s")

    # automatically choose GPU if available
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    logger.info(f"Running on device: {device}")

    # Note here we add axioms about equality by hand. 
    tptp_formulas = [
                  "cnf(eL,axiom,~eq(X, Y)|look(X)).",
                  "cnf(e2,axiom,~eq(X, Y)|eq(Y, X)).",
                  "cnf(e3,axiom,~eq(X, Y)| ~eq(Y,Z)| eq(X,Z)).",
                  "cnf(i1,axiom,~look(m(X,Z)) | ~eq(X,Y)| eq(m(X,Z),m(Y,Z) ) ).",
                  "cnf(i2,axiom,~look(m(X,Y)) | ~eq(Y,Z)| eq(m(X,Y),m(X,Z) ) ).",
                  "cnf(aa1,axiom,~look(m(m(X,Y),Z)) | eq(m(m(X,Y),Z), m(Y,m(Z,X)))).",
                  "cnf(aab1,axiom,~look(m(Y,m(Z,X))) | look(m(m(X,Y),Z))).",
                  "cnf(lm1,axiom,~look(m(X,Y)) |look(X) ).",
                  "cnf(lm2,axiom,~look(m(X,Y)) |look(Y) ).",
                  "cnf(l_conj,axiom,look(m(m(a, b),m(c,d))) ).",
                  "cnf(aa,negated_conjecture,~eq(m(m(a, b),m(c,d)), m(m(b, a), m(d, c))))."]
    
                  
    

    vocab = Vocab()
    all_ittrs, clause_sizes, all_pols = [], [], []

    # Convert to input strings into ITTR then convert the ITTR into ClauseSet
    for line in tptp_formulas:
        lexer = Lexer(line.strip())
        lits, pols = parse_tptp_cnf(lexer)
        tensor_data = flatten_to_tensor(lits, vocab)
        all_ittrs.append(ITTR(tensor_data))
        clause_sizes.append(len(lits))
        all_pols.extend(pols)

    clauses_ittr = all_ittrs[0]
    for ittr in all_ittrs[1:]:
        clauses_ittr = concat_ittr(clauses_ittr, ittr)

    sizes_tensor = torch.tensor(clause_sizes, dtype=torch.long)
    pols_tensor = torch.tensor(all_pols, dtype=torch.bool)

    Context = ClauseSet(clauses_ittr, sizes_tensor, pols_tensor)

    # Set bounds on the size of clauses, literals and variables to prevent combinatorial explosion. 
    Context.CLAUSE_SIZE_BOUND = 1
    Context.LITERAL_SIZE_BOUND = 50
    Context.VARIABLE_BOUND = 0
    
    # Make sure we are using the correct device (CPU or GPU)
    Context = Context.to(device)

    # Run batched saturation. bypass_size further filters the unprocessed pool, 
    # this may destroy completeness you can set it to none if this bothers you. 
    saturate_batched(32, Context, vocab, bypass_size=500, steps=500)








