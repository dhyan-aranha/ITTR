import pytest
import torch
from ittr.lexer import Lexer
from ittr.ittr import Vocab, flatten_to_tensor, ITTR, parse_tptp_cnf, concat_ittr
from ittr.saturation import ClauseSet


@pytest.fixture
def vocab():
    return Vocab()

@pytest.fixture
def make_ittr(vocab):
    """Helper to parse a TPTP clause directly into an ITTR forest."""
    def _make(clause_str: str):
        lexer = Lexer(clause_str)
        lits, pols = parse_tptp_cnf(lexer)
        tensor_data = flatten_to_tensor(lits, vocab)
        return ITTR(tensor_data), pols, len(lits)
    return _make


@pytest.fixture
def make_clause_set(vocab):
    """Compiles a list of TPTP strings into a fully initialized ClauseSet tensor."""
    def _make(formulas):
        if not formulas:
            return None
            
        all_ittrs, clause_sizes, all_pols = [], [], []
        for line in formulas:
            lexer = Lexer(line)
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
        return ClauseSet(clauses_ittr, sizes_tensor, pols_tensor)
    return _make