import pytest
import torch
from ittr.lexer import Lexer


from ittr.ittr import (
    Node, Vocab, flatten_to_tensor, ITTR, parse_tptp_cnf,
    find_divergencies, parse_term, batched_unify, occurs_check,
    standardize_apart_chunks, normalize_variables, concat_ittr,
    compute_shift, compute_substitution_forest, apply_sigma
)

from ittr.saturation import(
    ClauseSet,
    fiber_product,
    hash_ittr,
    hash_clauses,
    hashed_pairs,
    easy_subsumption,
    extract_given_clauses,
    batched_collect_res_subs,
    batched_collect_fact_subs,
    build_new_res_clauses,
    build_new_fact_clause,
    saturate_batched
)

def test_fiber_product():
    """
    Check the fiber product finds all bipartite match permutations.
    """
    a = torch.tensor([10, 20, 10, 30])
    b = torch.tensor([20, 40, 10, 10])

    f, f_to_a, f_to_b = fiber_product(a, b)

    # 10 in 'a' (indices 0 , 2) mathces 10 in b (indices 2, 3) -> 4 matches
    # 20 in 'a' (indices 1) matches 20 in b (indices 0) -> 1 match
    # total matches = 5
    assert f.item() == 5

    match_pairs = list(zip(f_to_a.tolist(), f_to_b.tolist()))
    expected_pairs = [(0, 2), (0, 3), (1, 0), (2,2), (2,3)]

    assert match_pairs == expected_pairs


def test_hash_ittr(make_clause_set, vocab):
    """Verifies structural tree hashing is deterministic and order-sensitive."""
    # We extract raw ITTRs from ClauseSets to test the base hash function
    cset1 = make_clause_set(["cnf(c1, axiom, f(X, Y))."])
    cset2 = make_clause_set(["cnf(c2, axiom, f(X, Y))."])
    cset3 = make_clause_set(["cnf(c3, axiom, f(Y, X))."]) # Flipped arguments
    
    h1 = hash_ittr(cset1.lits)
    h2 = hash_ittr(cset2.lits)
    h3 = hash_ittr(cset3.lits)
    
    assert torch.equal(h1, h2)
    assert not torch.equal(h1, h3)


def test_hash_clauses(make_clause_set):
    """Verifies that clause-level hashing correctly reduces literal hashes."""
    formulas = [
        "cnf(c1, axiom, f(a) | g(b)).",
        "cnf(c2, axiom, f(a) | g(b)).",  # Identical to c1
        "cnf(c3, axiom, f(b) | g(a))."   # Different constants
    ]
    cset = make_clause_set(formulas)
    hashes = hash_clauses(cset)
    
    assert hashes.size(0) == 3
    assert hashes[0].item() == hashes[1].item()
    assert hashes[0].item() != hashes[2].item()


def test_hashed_pairs_ignores_polarity(make_clause_set):
    """
    Demonstrates the subsumption bug in hashed_pairs.
    A positive literal and a negative literal with the same tree structure 
    are currently (incorrectly) evaluated as identical clauses.
    """
    # Left clause set contains a positive literal
    left_cset = make_clause_set(["cnf(c1, axiom, p(a))."])
    
    # Right clause set contains a negative literal
    right_cset = make_clause_set(["cnf(c2, axiom, ~p(a))."])
    
    # Run the collision detection
    same, f_to_left, f_to_right = hashed_pairs(left_cset, right_cset)
    
    # THE BUG IN ACTION: 
    # Because hashed_pairs only checks T[:, 2] (symbols) and depth, but not polarity,
    # it will incorrectly report exactly 1 match between p(a) and ~p(a).
    # Once the bug is fixed in saturation.py, this assertion will fail, 
    # and you will need to change it to: assert same.item() == 0
    assert same.item() == 0, "If this assertion fails, the polarity bug has been fixed!"


def test_hashed_pairs(make_clause_set):
    """Verifies collision detection isolates perfectly matching clauses."""
    f_left = [
        "cnf(c1, axiom, p(a)).", 
        "cnf(c2, axiom, q(b, c))."
    ]
    f_right = [
        "cnf(c3, axiom, q(b, c)).",  # Matches left index 1
        "cnf(c4, axiom, r(d))."
    ]
    
    left_cset = make_clause_set(f_left)
    right_cset = make_clause_set(f_right)
    
    same, f_to_left, f_to_right = hashed_pairs(left_cset, right_cset)
    
    assert same.item() == 1
    assert f_to_left[0].item() == 1  # 'q(b, c)' is index 1 in left
    assert f_to_right[0].item() == 0 # 'q(b, c)' is index 0 in right


def test_easy_subsumption(make_clause_set):
    """Verifies duplicate clauses are selected out of the new batch."""
    f_new = [
        "cnf(n1, axiom, p(a)).",       # Unique
        "cnf(n2, axiom, q(X, Y)).",    # Subsumed
        "cnf(n3, axiom, r(b))."        # Unique
    ]
    f_old = [
        "cnf(o1, axiom, q(Y, X)).",    # Subsumes n2
        "cnf(o2, axiom, s(c))."
    ]
    
    new_cset = make_clause_set(f_new)
    old_cset = make_clause_set(f_old)
    
    filtered_cset = easy_subsumption(new_cset, old_cset)
    
    # Original batch had 3 clauses; 1 was subsumed, leaving 2.
    assert filtered_cset.num_clauses == 2
    
    # Check that the surviving clauses are exactly p(a) and r(b)
    # The literal sizes for these are 1 and 1.
    assert filtered_cset.clause_sizes.tolist() == [1, 1]
    
    # We can use hash_clauses to assert the exact identity of the survivors
    h_filtered = hash_clauses(filtered_cset)
    h_new = hash_clauses(new_cset)
    
    assert h_filtered[0].item() == h_new[0].item() # p(a)
    assert h_filtered[1].item() == h_new[2].item() # r(b)


def test_clause_extraction(make_clause_set):
    """
    Extracting a batch of 2 clauses selects the first two clauses, we test both the filtering and
    unfiltered versions. 
    """
    clauses  = [
        "cnf(n1, axiom, p(a) | h(c, d) | f(X)).",      
        "cnf(n2, axiom, q(X, Y)).",    
        "cnf(n3, axiom, r(b))."        
    ]

    cset = make_clause_set(clauses)

    # Invert set to true to remove the hardcoded filters on clauses sizes etc. 
    extr = extract_given_clauses(cset, 2, invert = True)

    assert extr[0] == torch.tensor([0, 1])[0]
    assert extr[1] == torch.tensor([0, 1])[1]

    cset.CLAUSE_SIZE_BOUND = 10
    cset.LITERAL_SIZE_BOUND = 5
    cset.VARIABLE_BOUND = 1

    extr = extract_given_clauses(cset, 2, invert = False)

    assert extr[0] == torch.tensor([0])
    assert extr[1] == torch.tensor([2])



def test_resolution(make_clause_set, vocab):
    """
    Resolve c0 : ~p(X,Y) | f(a) | q(X) against c1 : p(c,d) | f(Y) 

    output : (f(a))(q(c))(f(V_5)) 
    """
    clauses = [
        "cnf(c0, axiom, ~p(X,Y) | f(a) | q(X)).",
        "cnf(c1, axiom, p(c,d) | f(Y))."
    ]
    cset = make_clause_set(clauses)
    cset.status = torch.tensor([0, 1])
    given_idx = extract_given_clauses(cset, 1, invert = True)

    res_L, res_R, r_g_lits, r_p_lits = batched_collect_res_subs(given_idx, cset)

    global_shift = compute_shift(cset.lits)

    assert global_shift.item() == 3

    succ, Sigma_R, pair_stride = compute_substitution_forest (res_L, res_R, global_shift, is_factoring=False)

    Sigma_R_string = "".join(Sigma_R.to_strings(vocab).split())
    Sigma_out = "".join("(X(c)) (Y(d))".split())

    assert Sigma_R_string == Sigma_out

    new_clause = build_new_res_clauses(cset, r_g_lits, r_p_lits, succ, Sigma_R, pair_stride, global_shift)
    new_clause_string = "".join(new_clause.lits.to_strings(vocab).split())
    output = "".join("(f(a))(q(c))(f(V_5))".split())

    assert new_clause_string == output



def test_factorization(make_clause_set, vocab):
    """
    factorizaion test
    """

    clause = ["cnf(c0, axiom, p(X) | p(a) | q(X))."]

    cset = make_clause_set(clause)
    given_idx = extract_given_clauses(cset, 1, invert =True)

    fact_S, fact_T, f_idx1, _  = batched_collect_fact_subs(given_idx, cset)
    global_shift = compute_shift(cset.lits)

    succ, Sigma_F, pair_stride = compute_substitution_forest(fact_S, fact_T, global_shift, is_factoring=True)
    new_fact_set = build_new_fact_clause(cset, f_idx1, succ, Sigma_F, pair_stride, global_shift)
    new_fact_string = "".join(new_fact_set.lits.to_strings(vocab).split())

    out = "".join("(p(a))(q(a))".strip())

    assert new_fact_string == out



def test_saturation_loop (make_clause_set, vocab):
    """
    Tests the saturation loop to derived false. 
    """
    
    # Given clause: p(a)
    # ~p(X) | q(X) 
    # ~q(a)

    clauses = [
        "cnf(c1, axiom, p(a)).",
        "cnf(c2, axiom, ~p(X) | q(X)).",
        "cnf(c3, negated_conjecture, ~q(a))."
    ]
    
    cset = make_clause_set(clauses)

    cset.CLAUSE_SIZE_BOUND = 10
    cset.LITERAL_SIZE_BOUND = 20
    cset.VARIABLE_BOUND = 10

    final_cset = saturate_batched(
        batch_size=1,
        clause_set=cset,
        vocab = vocab,
        bypass_size=1,
        steps=50
    )

    empty_clauses = (final_cset.clause_sizes == 0)
    assert empty_clauses.any() 
    
    empty_idx = torch.nonzero(empty_clauses)[0].item()
    assert final_cset.history_rules[empty_idx].item() == ClauseSet.RULE_RESOLUTION