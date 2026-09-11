import pytest
import torch
from ittr.lexer import Lexer
from ittr.ittr import (
    Node, Vocab, flatten_to_tensor, ITTR, parse_tptp_cnf,
    find_divergencies, parse_term, batched_unify, occurs_check,
    standardize_apart_chunks, normalize_variables, concat_ittr,
    compute_shift, compute_substitution_forest, apply_sigma
)

def test_flatten_and_depth(vocab):
    # term: f(g(X), a)
    tree = Node("f", [Node("g", [Node("X")]), Node("a")])
    tensor = flatten_to_tensor([tree], vocab)
    forest = ITTR(tensor)

    assert forest.num_roots().item() == 1
    depth = forest.get_depth()
    # Root depth is 0; children should have positive depth
    assert depth[0].item() == 0
    assert torch.all(depth[1:] > 0)

def test_find_divergencies(make_ittr, vocab):
    """
    Caculate find divergencies for the forests:
    (f(X)(g(h(Y))(a)))  (g(X)(b))
    (f(X)(g(h(r(p)(a)))(a)))  (a)
    """

    ittr0, _, _ = make_ittr("cnf(c0, axiom, f(X, g(h(Y), a)) | g (X, b)).")
    ittr1, _, _ = make_ittr("cnf(c1, axiom, f(X, g(h(r(p, a)), a)) | a).")

    first_diff_S, first_diff_T = find_divergencies(ittr0, ittr1)

   
    assert first_diff_S.shape == (2,)
    assert first_diff_T.shape == (2,)
    assert first_diff_S[0].item() != -1
    assert first_diff_T[0].item() != -1
    assert first_diff_S[1].item() != -1
    assert first_diff_T[1].item() != -1

    
    diff_node_S = first_diff_S[0].item()
    diff_node_T = first_diff_T[0].item()
    diff_node_S1 = first_diff_S[1].item()
    diff_node_T1 = first_diff_T[1].item()

    sym_id_S = ittr0.T[diff_node_S, 2].item()
    sym_id_T = ittr1.T[diff_node_T, 2].item()
    sym_id_S1 = ittr0.T[diff_node_S1, 2].item()
    sym_id_T1 = ittr1.T[diff_node_T1, 2].item()

    assert vocab.get_sym(sym_id_S) == "Y"
    assert vocab.get_sym(sym_id_T) == "r"

    assert vocab.get_sym(sym_id_S1) == "g"
    assert vocab.get_sym(sym_id_T1) == "a"


def test_extract(make_ittr, vocab):
    ittr0, _, _ = make_ittr("cnf(c0, axiom, f(X, g(h(Y), a)) | g (X, b)).")
    A = torch.tensor([2, 6])
    blah = ittr0.extract(A)
    
    assert blah.num_roots().item() == 2
    assert blah.T.size(0) == 7  # 4 nodes for g(h(Y), a) + 3 nodes for g(X, b)

    root_indices = torch.nonzero(blah.get_depth() == 0).squeeze(-1)
    assert root_indices.tolist() == [0, 4]

    
    tree_0 = blah.extract(root_indices[0:1])
    tree_1 = blah.extract(root_indices[1:2])

    assert tree_0.to_strings(vocab) == "(g(h(Y))(a))"
    assert tree_1.to_strings(vocab) == "(g(X)(b))"
    
def test_standardize_apart_by_fixed_constants (make_ittr, vocab):
    ittr, _, _ = make_ittr("cnf(c0, axiom, f(X, g(h(Y), a)) | g (X, b)).")

    # We shift chunk 0 by -5, and chunk 1 by -10. 
    A = torch.tensor([5, 10])

    ittr_sa = standardize_apart_chunks(ittr, A)
    ittr_sa_vals = ittr_sa.T[0:, 2]

    # Constants/functions (i.e. rigid symbols) dont get shifted.
    assert ittr_sa_vals[0].item() == 0

    # Variables get shifted: X has val -1 and now has val -6.
    assert ittr_sa_vals[1].item() == -6

    # g in literal 1 should have value 1 even after standardizing apart. 
    assert ittr_sa_vals[6] == 1

    # X in literal 2 should have value - 11 = -10 -1. 
    assert ittr_sa_vals[7] == -11


def test_batched_unify_success(vocab):
    # Unify f(X, b) with f(a, Y) -> success with X=a, Y=b
    t1 = Node("f", [Node("X"), Node("b")])
    t2 = Node("f", [Node("a"), Node("Y")])

    ittr1 = ITTR(flatten_to_tensor([t1], vocab))
    ittr2 = ITTR(flatten_to_tensor([t2], vocab))

    succ, u_s, u_t = batched_unify(ittr1, ittr2)
    assert succ.item() is True
    assert torch.equal(u_s.T[:, 2], u_t.T[:, 2])

def test_batched_unify_occurs_check_failure(vocab):
    # Unify X with f(X) -> fails occurs check
    t1 = Node("X")
    t2 = Node("f", [Node("X")])

    ittr1 = ITTR(flatten_to_tensor([t1], vocab))
    ittr2 = ITTR(flatten_to_tensor([t2], vocab))

    succ, _, _ = batched_unify(ittr1, ittr2)
    assert succ.item() is False


def test_batched_substitution_isolates_identical_variables_across_chunks_for_factorization(make_ittr, vocab):
    """
    Verifies that when factoring a single clause yields multiple simultaneous candidate
    pairs over the same variables, `compute_substitution_forest(..., is_factoring=True)`
    and `standardize_apart_chunks` assign unique namespace offsets per candidate pair so
    `apply_sigma` does not collapse distinct branch bindings to the first match.
    """
    f_unify_L = "cnf(c1, axiom, solo(X, Y) | solo(X, Y) | solo(X, Y))."
    f_unify_R = (
        "cnf(c2, axiom, solo(coltrane, miles) | solo(monk, mingus) | solo(jazz(evans, bird), dizzy))."
    )
    f_remainders = "cnf(rem, axiom, rhythm(X, Y) | rhythm(X, Y) | rhythm(X, Y))."

    Left, _, _ = make_ittr(f_unify_L)
    Right, _, _ = make_ittr(f_unify_R)
    Remainders, _, _ = make_ittr(f_remainders)

    # Compute substitution forest using the production pipeline
    shift = compute_shift(Left, Right)
    succ, Sigma, pair_stride = compute_substitution_forest(
        Left, Right, shift, is_factoring=True
    )
    assert succ.all()

    # Standardize remainders using the exact same offsets
    num_chunks = Remainders.num_roots()
    chunk_shifts = torch.arange(num_chunks, device=Remainders.T.device) * pair_stride
    Remainders_safe = standardize_apart_chunks(Remainders, chunk_shifts)

    # Apply substitution and verify that bindings are preserved independently per chunk
    sound_res = apply_sigma(Remainders_safe, Sigma)
    sound_out = sound_res.to_strings(vocab)

    expected = "(rhythm(coltrane)(miles)) (rhythm(monk)(mingus)) (rhythm(jazz(evans)(bird))(dizzy)) "

    # Compares the strings up to igorning white space
    assert "".join(sound_out.split()) == "".join(expected.split())


def test_batched_substitution_isolates_identical_variables_across_chunks_for_resolution (make_ittr, vocab):

    """
    Tests that variable shifting correctly isolates variables during resolution. 

    We peform two resolution in one batch:

    Batch 0 : 
    Clause G0 : solo(X, a) | rhythm_g(X)
    Clause P0 : ~solo(coltrane, Y) | rythm_p(Y)

    Batch 1:
    Clause G1 : solo(X, b) | rhythm_g(X)
    Clause P1 : ~solo(monk, Y) | rhythm_p(Y)

    Expected output:
    Batch 0: 
    Pair solo(X, a) with ~solo(coltrane, Y)
    Compute mgu : X -> coltrane, Y -> a
    Expected resolvent: rhythm_g(coltrane) | rhythm_p(a)

    Batch 1: 
    Pair solo(X, b) with ~solo(monk, Y)
    compute mgu : X -> monk, Y -> b
    Expected resolvent : rhythm_g(monk) | rhythm_p(b)

    Why the shift logic is needed:

    1) G0 and P0 both (similarly G1 and P1) have local variabl id's
    and `global_shift` makes sure that X and Y do not collide during unification. 

    2) G0 and G1 (similarly P0 and P1) are in different batches yet share variable names. 
    `pair_stride = 2*global_shift` togther with `shift_L` and `shift_R` ensure that batch 0
    bindings do not collide with batch 1 bindings during `apply_sigma`
    """

    Unify_1 = "cnf(c1, axiom, solo(X, a) | solo(X, b))."
    Unify_2 = "cnf(c2, axiom, solo(coltrane, Y) | solo(monk, Y))."


    Rem_g = "cnf(rem_g, axiom, rhythm_g(X) | rhythm_g(X))."
    Rem_p = "cnf(rem_p, axiom, rhythm_p(Y) | rhythm_p(Y))."

    G_lits, _, _ = make_ittr(Unify_1)
    P_lits, _, _ = make_ittr(Unify_2)
    Rem_G, _, _ = make_ittr(Rem_g)
    Rem_P, _, _ = make_ittr(Rem_p)

    global_shift = compute_shift(G_lits, P_lits, Rem_G, Rem_P)

    # compute the substitutions via compute_subsitution_forest with is_factoring = False
    # pair_stride = 2*global_shift
    # shifts_L = [0 * pair_stride, 1 * pair_stride]
    # shifts_R = shifts_L + global_shift


    succ, Sigma, pair_stride = compute_substitution_forest(G_lits, P_lits, global_shift, is_factoring=False)

    assert succ.all()
    assert pair_stride == 2*global_shift

    # We need to now shif the remainders correctly in order to apply the subsitution. 
    num_pairs = G_lits.num_roots()
    Shifts_rem_G = torch.arange(num_pairs, device=Rem_G.T.device) * pair_stride
    Shifts_rem_P = Shifts_rem_G + global_shift

    Rem_G_shifted = standardize_apart_chunks(Rem_G, Shifts_rem_G)
    Rem_P_shifted = standardize_apart_chunks(Rem_P, Shifts_rem_P)

    # Apply sigma

    Res_G = apply_sigma(Rem_G_shifted, Sigma)
    Res_P = apply_sigma (Rem_P_shifted, Sigma)

    out_G = "".join(Res_G.to_strings(vocab).split())
    out_P = "".join(Res_P.to_strings(vocab).split())

    expected_G = "".join("(rhythm_g(coltrane))(rhythm_g(monk))".split())
    expected_P = "".join("(rhythm_p(a))(rhythm_p(b))".split())

    assert out_G == expected_G
    assert out_P == expected_P

def test_normalize_variables_multi_clause_sharing(make_ittr, vocab):
    
    ittr0, _, size0 = make_ittr("cnf(c0, axiom, f(X, Y, X)).")
    ittr1, _, size1 = make_ittr("cnf(c1, axiom, g(X, Z)).")

    forest = concat_ittr(ittr0, ittr1)
    clause_sizes = torch.tensor([size0, size1], dtype=torch.long)

    normalized = normalize_variables(forest, clause_sizes)

    # Clause 0 symbols: [f, X, Y, X]
    syms_c0 = normalized.T[:4, 2]
    var_X_c0 = syms_c0[1].item()
    var_Y_c0 = syms_c0[2].item()

    # Clause 1 symbols: [g, X, Z]
    syms_c1 = normalized.T[4:, 2]
    var_X_c1 = syms_c1[1].item()
    var_Z_c1 = syms_c1[2].item()

    # Intra-clause checks
    assert var_X_c0 != var_Y_c0
    assert syms_c0[1].item() == syms_c0[3].item()  # First X equals second X in c0
    assert var_X_c1 != var_Z_c1

    # Inter-clause comparisons (Scope reset verification)
    # Both clauses have two unique variables, so their canonical sets must both be {-1, -2}
    assert {var_X_c0, var_Y_c0} == {-1, -2}
    assert {var_X_c1, var_Z_c1} == {-1, -2}
    
    # Despite sharing the name 'X' in the input string, their canonical IDs are assigned 
    # strictly by their local order of appearance in their respective clauses
    assert var_X_c0 == -1
    assert var_X_c1 == -1
    assert var_Y_c0 == var_Z_c1

    # In Clause 0: X and Y should map locally to distinct negative IDs, and both 'X's must match
    assert syms_c0[1].item() < 0
    assert syms_c0[2].item() < 0
    assert syms_c0[1].item() != syms_c0[2].item()
    assert syms_c0[1].item() == syms_c0[3].item() # X == X

    # In Clause 1: Local variable IDs should start resetting locally from -1
    assert syms_c1[1].item() < 0
    assert syms_c1[2].item() < 0
    assert syms_c1[1].item() != syms_c1[2].item()
    # IDs in Clause 1 should be localized, not continuing arbitrarily downwards
    assert syms_c1[1].item() in [-1, -2]

def test_normalize_variables_order_of_appearance(vocab):
   
    formula1 = "cnf(c0, axiom, g(R, S))."
    formula2 = "cnf(c1, axiom, g(Y, X))."

    lits1, _ = parse_tptp_cnf(Lexer(formula1))
    lits2, _ = parse_tptp_cnf(Lexer(formula2))

    f1 = ITTR(flatten_to_tensor(lits1, vocab))
    f2 = ITTR(flatten_to_tensor(lits2, vocab))

    # Manually inject arbitrary/inverted negative variable IDs to simulate
    # post-resolution/factoring shifts where -10 < -5
    f1.T[:, 2] = torch.tensor([vocab.get_id("g"), -10, -5], dtype=torch.long)
    f2.T[:, 2] = torch.tensor([vocab.get_id("g"), -3, -7], dtype=torch.long)

    forest = concat_ittr(f1, f2)
    clause_sizes = torch.tensor([len(lits1), len(lits2)], dtype=torch.long)

    nforest = normalize_variables(forest, clause_sizes)

    # In Clause 0:
    # First variable seen is at node 1 (injected as -10) -> must map to -1
    # Second variable seen is at node 2 (injected as -5)  -> must map to -2
    syms_c0 = nforest.T[:3, 2]
    assert syms_c0[0].item() == vocab.get_id("g")
    assert syms_c0[1].item() == -1
    assert syms_c0[2].item() == -2

    # In Clause 1:
    # First variable seen is at node 4 (injected as -3) -> must map to -1
    # Second variable seen is at node 5 (injected as -7) -> must map to -2
    syms_c1 = nforest.T[3:, 2]
    assert syms_c1[0].item() == vocab.get_id("g")
    assert syms_c1[1].item() == -1
    assert syms_c1[2].item() == -2

    # Both clauses are structurally g(V_1, V_2), so their canonical variable sequences match
    assert torch.equal(syms_c0, syms_c1)