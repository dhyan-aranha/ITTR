from pyres.lexer import Lexer, Token
import torch
import logging

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())

class Node:

    def __init__(self, symbol, children=None):
        self.symbol = symbol
        self.children = children if children is not None else []
    
    def __repr__(self):
        if not self.children:
            return self.symbol
        return f"{self.symbol}({', '.join(map(str, self.children))})"


# Return tree of Node objects   
def parse_term(lexer):

    # grabs the first token
    token = lexer.Next()
    valid_types = [Token.IdentLower, Token.IdentUpper, Token.DefFunctor]

    if token.type in valid_types:
        symbol = token.literal
        children = []
    
        if lexer.Look().type == Token.OpenPar:
            lexer.AcceptTok(Token.OpenPar)
            children.append(parse_term(lexer))
            while lexer.Look().type == Token.Comma:
                lexer.AcceptTok(Token.Comma)
                children.append(parse_term(lexer))
            lexer.AcceptTok(Token.ClosePar)

        return Node(symbol, children)
    else:
        raise Exception(f"Unexpected token while parsing term: {token}")
    
    
def parse_literal(lexer):
    """
    Parse a literal into (tree of nodes, polarity). We also add
    support for =, and != ( which is syntaic sugar for ~ ( ? = ?)).
    """

    is_positive = True

    # If we see a negative polarity record it and consume it and set is_postive to False.
    if lexer.Look().type == Token.Negation:
        lexer.AcceptTok(Token.Negation)
        is_positive = False

    left_term = parse_term(lexer)

    # =
    if lexer.Look().type == Token.EqualSign:
        lexer.AcceptTok(Token.EqualSign)
        right_term = parse_term(lexer)
        return Node("=", [left_term, right_term]), is_positive
    
    # !=
    elif lexer.Look().type == Token.NotEqualSign:
        lexer.AcceptTok(Token.NotEqualSign)
        right_term = parse_term(lexer)
        return Node("=", [left_term, right_term]), not is_positive
    
    return left_term, is_positive


def parse_clause(lexer):
    """
    Parse a clause which is a disjunction of literals, separated by |.
    Returns a list of parsed literals and a list of their polarities.
    """

    literals = []
    polarities = []
    
    if lexer.TestTok(Token.OpenPar):
      lexer.AcceptTok(Token.OpenPar)
      literals_, polarities_ = parse_clause(lexer)
      literals += literals_
      polarities += polarities_
      lexer.AcceptTok(Token.ClosePar)
    else:
      node, pol = parse_literal(lexer)
      literals.append(node)
      polarities.append(pol)
    
    if lexer.TestTok(Token.Or):
      lexer.AcceptTok(Token.Or)
      literals_, polarities_ = parse_clause(lexer)
      literals += literals_
      polarities += polarities_

    return literals, polarities


def parse_tptp_cnf (lexer):
    """
    typical tptp format for clauses is cnf(name, role, formula),
    we strip this wrapper and extract the clause.
    """

    lexer.AcceptTok(Token.IdentLower)
    lexer.AcceptTok(Token.OpenPar)
    name = lexer.Next().literal
    lexer.AcceptTok(Token.Comma)
    role = lexer.Next().literal
    lexer.AcceptTok(Token.Comma)
    
    clause_lits, clause_pols = parse_clause(lexer)
    
    lexer.AcceptTok(Token.ClosePar)
    lexer.AcceptTok(Token.FullStop)

    return clause_lits, clause_pols


# This class allows us to map our strings to tensors and tensors back to strings.
class Vocab:

    def __init__(self):

        # dictionary: symbols -> integers
        self.sym2id = {}
        # dicitionary: integers -> symbols
        self.id2sym = {}
        
        # nonvarible symbols are assigned non-negative integers, we start at 0
        self.next_rigid_id = 0

        # variables are assigned negative integers, we start at -1
        self.next_var_id = -1

    def get_id(self, symbol):

        if symbol not in self.sym2id:
            if symbol[0].isupper():
                new_id = self.next_var_id
                self.next_var_id -= 1
            else:
                new_id = self.next_rigid_id
                self.next_rigid_id += 1

            self.sym2id[symbol] = new_id
            self.id2sym[new_id] = symbol

        return self.sym2id[symbol]
    
    def get_sym(self, id):

        if id in self.id2sym:
            return self.id2sym[id]
        else:
            return f"V_{abs(id)}"
        
def flatten_to_tensor(forest, vocab):
    """
    Goes through the tree of nodes and produces a pytorch tensor of the shape
    [L(V), R(V), symbol_id]
    """

    all_rows = []
    current_paren_idx = 0

    def _flatten(node, vocab, paren_idx):

        L = paren_idx
        paren_idx += 1

        # Placeholder row: [L, R (to be updated), symbol_id]
        dummy_row = [L, -1, vocab.get_id(node.symbol)]
        rows = [dummy_row]

        for child in node.children:
            child_rows, paren_idx = _flatten(child, vocab, paren_idx)
            rows.extend(child_rows)
        
        R = paren_idx
        paren_idx += 1
        dummy_row [1] = R

        return rows, paren_idx
    for root in forest:
        root_rows, current_paren_idx = _flatten(root, vocab, current_paren_idx)
        all_rows.extend(root_rows)

    return torch.tensor(all_rows, dtype=torch.long)


def sawtooth (W, initials = None):
    """
    Calculates the chunk/tree index map \nu. (W.size(0) == initials.size(0))
    sawtooth(W, intials = A) = plateu(W, values=A) + sawtooth(W).

    Intuitively, W contains the lengths of the of the intervals, and initials
    contains their starting values. 

    1)  input: W = [1, 5, 3], initials = None
        output: [0, 0, 1, 2, 3, 4, 0, 1, 2]

    2)  input W = [1, 5, 3], initials = [4, 2, 7]
        output: [4, 2, 3, 4, 5, 6, 7, 8, 9]
    """

    w = W.size(0)
    n = W.sum()

    if initials is None:
        initials = torch.zeros(w, dtype=W.dtype, device = W.device)

    plateau_A = torch.repeat_interleave(initials, W)

    W_shift = torch.zeros(w, dtype=W.dtype, device=W.device)
    W_shift[1:w] = W[0:(w-1)]

    chunk_start = torch.cumsum(W_shift, 0)
    subtraction = torch.repeat_interleave(chunk_start, W)
    sawtooth_base = torch.arange(n, device=W.device) - subtraction
    return plateau_A + sawtooth_base
        
class ITTR:
    """
    T is a 2D tensor of shape [N, Featrues]. 
    T[:, 0] are the left parentheses L(V).
    T[:, 1] are the right parentheses R(V).
    T[:, 2:] are extra featrures like the symbol ID. 
    """
    def __init__(self, tensor):

        self.T = tensor
    
    def __repr__(self):

        return f"ITTR(\n{self.T}\n)"
    
    def to(self, device):
        """
        Specify the cpu or gpu
        """
        return ITTR(self.T.to(device))
    
    def get_depth(self):
        """
        Calculates the depth tensor of the ITTR object. 
        depth (T) :=  number of parentheses which have been opened but not closed. 
        Let n = T.size(0)
        depth(T) = 2 * torch.arange(n) - T[:, 0]
        """
        n = self.T.size(0)
        Vt = torch.arange(n, device=self.T.device)
        return 2 * Vt - self.T[:, 0]

    def num_roots(self):

        depth = self.get_depth()
        is_root = (0 == depth)

        return is_root.to(torch.int64).sum(0)
    

    def to_strings(self, vocab):
        L = self.T[:, 0].tolist()
        R = self.T[:, 1].tolist()

        max_id = max(R) if R else 0
        out = [""] * (max_id + 1)

        for i in range(self.T.size(0)):
            sym_id = self.T[i, 2].item()
            out[L[i]] = f"({vocab.get_sym(sym_id)}"
            out[R[i]] = ")"
        return "".join(out)
    

    def extract(self, A):
        """
        Extract a batch of subtreees indexed by A.
        Note: the entries of A must be between [0, T.size(0))
        """
        A = torch.as_tensor(A, dtype = torch.long, device =self.T.device)
        t, u = self.T.size()

        L = self.T[:, 0]
        R = self.T[:, 1]

        # N[i]  = number of nodes contained in the subtree with root in position i. 
        N = (R + 1 - L) // 2

        W = N[A]
        f = W.sum(0)
        nu = sawtooth(W,A)

        F = torch.zeros((f, u), dtype=self.T.dtype, device=self.T.device)

        F[:, 2:u] = self.T[nu, 2: u]

        # Pull back depths
        depth_T = self.get_depth()
        depth_A = depth_T[A]
        depth_subtraction = torch.repeat_interleave(depth_A, W)
        depth_F = depth_T[nu] - depth_subtraction

        # Once we know the depth can calculate L_F and R_F
        L_F = 2*torch.arange(f, device=self.T.device) - depth_F
        delta_T = R - L
        delta_F = delta_T[nu]
        R_F = L_F + delta_F

        F[:, 0] = L_F
        F[:, 1] = R_F
        return ITTR(F)
    

    def insert_forest(self, A, S):
        """
        Given forests T and S and an index set A, such that a = len(A) = # roots of S
        we create a new forest with the trees of S inserted at the leaf nodes that A points to. 

        Assumptions about A: A is strictly increasing. 
        """
        A = torch.as_tensor(A, dtype=torch.long, device=self.T.device)
        t, u = self.T.size()
        s, v = S.T.size()

        a = len(A)

        depth_S = S.get_depth()
        is_root_S = (depth_S == 0)
        
        L_T = self.T[:, 0]
        R_T = self.T[:, 1]

        L_S = S.T[:, 0]
        R_S = S.T[:, 1]
        N_S = (R_S + 1 - L_S) // 2

        rho = torch.arange(s, device=self.T.device)[is_root_S]
        N_rho = N_S[rho]

        # Must subtract a to avoid double counting
        f = t + s - a
        F = torch.zeros((f, u), dtype=self.T.dtype, device=self.T.device)

        # Node mapping
        T_to_F_nodes_increment = torch.ones(t, dtype=torch.long, device=self.T.device)
        T_to_F_n_index = (A + 1)[A + 1 < t]
        T_to_F_nodes_increment[T_to_F_n_index] = N_rho[A + 1 < t]
        T_to_F_nodes_increment[0] -= 1
        T_to_F_nodes = torch.cumsum(T_to_F_nodes_increment, 0)

        # Parentheses mapping
        T_to_F_par_increment = torch.ones(2 * t, dtype=torch.long, device=self.T.device)
        T_to_F_par_increment[R_T[A]] = (2 * (N_rho - 1)) + 1
        T_to_F_par_increment[0] -= 1
        T_to_F_par = torch.cumsum(T_to_F_par_increment, 0)

        A_to_F_nodes = T_to_F_nodes[A]
        S_to_F_nodes = sawtooth(N_rho, A_to_F_nodes)

        A_to_F_Lpar = T_to_F_par[L_T[A]]
        S_to_F_par = sawtooth(2 * N_rho, A_to_F_Lpar)

        # Features
        F[T_to_F_nodes, 2:u] = self.T[:, 2:u]
        F[S_to_F_nodes, 2:u] = S.T[:, 2:u]

        # Brackets for T
        F[T_to_F_nodes, 0] = T_to_F_par[L_T]
        F[T_to_F_nodes, 1] = T_to_F_par[R_T]

        # Brackets for S
        F[S_to_F_nodes, 0] = S_to_F_par[L_S]
        F[S_to_F_nodes, 1] = S_to_F_par[R_S]

        return ITTR(F)

def find_divergencies(S_ittr, T_ittr):
    """
    Compares two ITTR objects: S and T and identifies the first divergencies in the 0-th dimension
    relative to S and relative to T. 
    """
    
    S = S_ittr.T
    T = T_ittr.T
    s, u = S.size()
    t, v = T.size()

    assert u == v

    depth_S = 2*torch.arange(s, device = S.device) - S[:, 0]
    is_root_S = (depth_S == 0)
    num_roots_S = is_root_S.to(torch.int64).sum(0)
    n = num_roots_S
    L_S = S[:, 0]
    R_S = S[:, 1]
    N_S = ((R_S + 1 - L_S)//2).to(torch.int64)

    # Location of the roots of S
    rho_S = torch.arange(s, device=S.device)[is_root_S] 

    # Sizes of the subtrees at the roots of S
    N_rho_S = N_S [rho_S]
    assert ( s == N_rho_S.sum(0))

    depth_T = 2*torch.arange(t, device=T.device) - T[:, 0]
    is_root_T = (depth_T == 0)
    L_T = T[:,0]
    R_T = T[:,1]
    N_T = ((R_T +1 - L_T)//2).to(torch.int64)

    # Location of the roots of T
    rho_T = torch.arange(t, device = T.device)[is_root_T]

    assert len(rho_S) == len(rho_T)

    # Sizes of the subtrees at the roots of T
    N_rho_T = N_T[rho_T]
    assert (t ==N_rho_T.sum(0))

    # Compute the minimum tree lengths
    N_rho_min = torch.minimum(N_rho_S, N_rho_T)
    m = N_rho_min.sum(0)

    sawtooth_to_S = sawtooth(N_rho_min, initials = rho_S)
    sawtooth_to_T = sawtooth(N_rho_min, initials = rho_T)
    
    # Note the root positions are now the same in S_min and T_min
    S_min = S[sawtooth_to_S]
    T_min = T[sawtooth_to_T]

    is_root_min = is_root_S[sawtooth_to_S]
    rho_min = torch.arange(m, device=S.device)[is_root_min]

    # We just compare the features which are not L or R
    different = (S_min[:, 2:u] != T_min[:, 2:u]).any(dim=1)
    depth_S_min = depth_S[sawtooth_to_S]
    depth_T_min = depth_T[sawtooth_to_T]

    # Now we add the further filter of depth. 
    different = different | (depth_S_min != depth_T_min)

    which_chunk = torch.repeat_interleave(torch.arange(N_rho_min.size(0), device=S.device), N_rho_min)

    # Get the last node of each tree/chunk in S_min
    chunk_last = rho_min + N_rho_min -1

    count_diffs = torch.cumsum(different.to(torch.int64), 0)
    prev_cumul_diffs = torch.zeros((n,), dtype=torch.int64, device=S.device)
    prev_cumul_diffs[1:n] = count_diffs[chunk_last[0:(n-1)]]

    # Returns the number of differences in each chunk.
    diffs_in_chunk = count_diffs[chunk_last] - prev_cumul_diffs
    
    # A chunk coincides only if diffs are 0 and sizes match
    coincide = (diffs_in_chunk == 0) & (N_rho_S == N_rho_T)

    diverge = ~coincide
    d = diverge.to(torch.int64).sum(0)

    size_mismatch = (diffs_in_chunk == 0) & (N_rho_S != N_rho_T)
    
    # Find the coordinate of the first different location in each chunk for which there is a difference.
    target_count = torch.repeat_interleave(prev_cumul_diffs, N_rho_min) + 1
    first_diff_in_chunk = (count_diffs == target_count) & different

    # Artificially flag the root node of size-mismatched chunks as the divergence
    first_diff_in_chunk[rho_min[size_mismatch]] = True

    has_first_diff = torch.zeros((n,), dtype = torch.bool, device = S.device)
    has_first_diff[which_chunk[first_diff_in_chunk]] = True
    assert (has_first_diff == diverge).all(0)
    assert first_diff_in_chunk.to(torch.int64).sum(0) == d

    # Convert back to indicies of S and T.
    first_diff_min = torch.full((n,), -1, dtype=torch.int64, device=S.device)
    first_diff_min [diverge] = torch.arange(m, device=S.device)[first_diff_in_chunk]

    first_diff_S = first_diff_min.clone()
    first_diff_T = first_diff_min.clone()

    first_diff_S[diverge] = sawtooth_to_S [first_diff_min[diverge]]
    first_diff_T[diverge] = sawtooth_to_T [first_diff_min[diverge]]

    return first_diff_S, first_diff_T


def occurs_check(ittr, X):
    """
    Checks if variable IDs in X occur within their respective chunks in the ittr forest.
    
    Parameters: 
        ittr : The ITTR forest object containing the target trees.
        X : Tensor of shape (r,) representing the variable IDs to search for.
    """
    N_rho = get_chunk_sizes(ittr)
    
    T = ittr.T
    r = N_rho.size(0)
    u = T.size(1)

    chunk_indices = torch.arange(r, device=T.device)
    plateau_N_rho = torch.repeat_interleave(chunk_indices, N_rho)

    T_features = T[:, 2:u]
    if X.dim() == 1:
        X = X.unsqueeze(1) 

    # .all(dim=1) ensures that if vocab uses multiple columns all must match. 
    occurs_loc = (T_features == X[plateau_N_rho]).all(dim=1) 

    occurs = torch.zeros((r,), dtype=torch.bool, device=T.device)
    occurs[plateau_N_rho[occurs_loc]] = True
    
    return occurs


def get_chunk_sizes(ittr):
    """ calculate size of each chunk in the forest."""
    depth = ittr.get_depth()
    is_root = (depth == 0)
    rho = torch.arange(ittr.T.size(0), device=ittr.T.device)[is_root]
    L = ittr.T[:, 0]
    R = ittr.T[:, 1]
    N = (R + 1 - L) // 2
    return N[rho]

def concat_ittr(F1, F2):
    T1 = F1.T
    T2 = F2.T

    n1 = T1.size(0)
    n2 = T2.size(0)
    u = T1.size(1)
    F = torch.empty((n1 + n2, u), dtype=T1.dtype, device=T1.device)

    F[:n1] = T1
    F[n1:] = T2

    F[n1:, 0:2] += 2 * n1
    
    return ITTR(F)


def standardize_apart_chunks(ittr_forest, chunk_shifts):
    """
    chunk_shifts: A 1D tensor integer offsets, sized to match the number of chunks (roots).
    """
    T = ittr_forest.T
    N_rho = get_chunk_sizes(ittr_forest)
    
    # Propagate the shift down to every node in the chunk
    node_shifts = torch.repeat_interleave(chunk_shifts, N_rho)
    
    is_var = T[:, 2] < 0
    if is_var.any():
        T[is_var, 2] -= node_shifts[is_var]
        
    return ittr_forest

def apply_substitution(ittr, active_mask, var_symbols, Target_Forest):
    """
    Finds all occurrences of var_symbols in the active chunks of ittr.
    """
    n = active_mask.size(0)
    N_rho = get_chunk_sizes(ittr)
    
    chunk_indices = torch.arange(N_rho.size(0), device=ittr.T.device)
    chunk_map = torch.repeat_interleave(chunk_indices, N_rho)
    
    syms = ittr.T[:, 2]
    node_vars = var_symbols[chunk_map]
    
   
    is_occurrence = (syms == node_vars) & active_mask[chunk_map]
    A = torch.arange(ittr.T.size(0), device=ittr.T.device)[is_occurrence]
    
    if A.size(0) == 0:
        return ittr # No substitution needed in this forest
        
    chunk_of_A = chunk_map[A]
    counts_per_chunk = torch.bincount(chunk_of_A, minlength=n)
    counts_active = counts_per_chunk[active_mask]

   
    target_depth = Target_Forest.get_depth()
    target_roots = torch.arange(Target_Forest.T.size(0), device=ittr.T.device)[target_depth == 0]
    roots_to_extract = torch.repeat_interleave(target_roots, counts_active)
    S_insert = Target_Forest.extract(roots_to_extract)
    
    return ittr.insert_forest(A, S_insert)

def substitution_datum(var_symbols, target_forest):

    T = target_forest.T
    device = T.device
    r = var_symbols.size(0)
    t, u = T.size()

    N_rho = get_chunk_sizes(target_forest)
    
    f = t + r
    F = torch.zeros((f, u), dtype=T.dtype, device=device)
    
    N_new = N_rho + 1
    shifted_N = torch.cat([torch.tensor([0], device=device), N_new[:-1]])
    root_indices = torch.cumsum(shifted_N, dim=0)
    
    F[root_indices, 0] = 2 * root_indices
    F[root_indices, 1] = 2 * root_indices + (2 * N_rho) + 1
    F[root_indices, 2] = var_symbols
    
    is_root_node = torch.zeros(f, dtype=torch.bool, device=device)
    is_root_node[root_indices] = True
    is_target_node = ~is_root_node
    
    F[is_target_node, 2:u] = T[:, 2:u]
    
    target_tree_indices = torch.arange(r, device=device)
    node_to_tree_map = torch.repeat_interleave(target_tree_indices, N_rho)
    shifts = 2 * node_to_tree_map + 1
    
    F[is_target_node, 0] = T[:, 0] + shifts
    F[is_target_node, 1] = T[:, 1] + shifts
    
    return ITTR(F)

def batched_unify(S_ittr, T_ittr):
    """
    Executes the Martelli-Montanari unification algorithm across a batch of trees.
    """
    n = S_ittr.num_roots()
    device = S_ittr.T.device
    
    active = torch.ones(n, dtype=torch.bool, device=device)
    failed = torch.zeros(n, dtype=torch.bool, device=device)


    while active.any():
        if not active.any():
            break
            
        # Find the first structural or feature mismatch
        diff_S, diff_T = find_divergencies(S_ittr, T_ittr)
        
        solved_this_step = (diff_S == -1) & active
        active = active & ~solved_this_step
        
        if not active.any():
            break
            
        diverge_mask = active.clone()
        dS = diff_S[diverge_mask]
        dT = diff_T[diverge_mask]
        
        sym_S = S_ittr.T[dS, 2]
        sym_T = T_ittr.T[dT, 2]
        
        is_var_S = sym_S < 0
        is_var_T = sym_T < 0
        
        # non-variable clash f != g
        clash = ~(is_var_S | is_var_T)
        
        if clash.any():
            # Create a blank global mask, and inject the local clashes into the active slots
            clashing_chunks = torch.zeros_like(diverge_mask)
            clashing_chunks[diverge_mask] = clash
            
            failed[clashing_chunks] = True
            active[clashing_chunks] = False
            
        bind_mask = (is_var_S | is_var_T) & active[diverge_mask]
        
        if bind_mask.any():
            global_bind_mask = torch.zeros_like(active)
            global_bind_mask[diverge_mask] = bind_mask
            
            var_is_S = is_var_S[bind_mask]
            
            # Identify the variable and the target term
            term_indices = torch.where(var_is_S, dT[bind_mask], dS[bind_mask])
            var_symbols_active = torch.where(var_is_S, sym_S[bind_mask], sym_T[bind_mask])
            
            var_symbols = torch.zeros(n, dtype=sym_S.dtype, device=device)
            var_symbols[global_bind_mask] = var_symbols_active
            
            
            ST_ittr = concat_ittr(S_ittr, T_ittr)
            offset = S_ittr.T.size(0)
            
            term_indices_ST = torch.where(var_is_S, term_indices + offset, term_indices)
            Target_Forest = ST_ittr.extract(term_indices_ST)
            
            
            # Occurs_check
            occurs = occurs_check(Target_Forest, var_symbols_active)
            
            if occurs.any():
                occurs_global = global_bind_mask.clone().masked_scatter_(global_bind_mask, occurs)
                failed[occurs_global] = True
                active[occurs_global] = False
                
            
            safe_to_bind = global_bind_mask & ~failed
            
            if safe_to_bind.any():
                # Filter out the subtrees that failed the occurs check
                Target_Forest_Safe = ST_ittr.extract(term_indices_ST[~occurs])
                
                # substitutiion
                S_ittr = apply_substitution(S_ittr, safe_to_bind, var_symbols, Target_Forest_Safe)
                T_ittr = apply_substitution(T_ittr, safe_to_bind, var_symbols, Target_Forest_Safe)

    return ~failed, S_ittr, T_ittr



def extract_sub(Original_ittr, Unified_ittr):
    """
    Pass 2: Matches Original against Unified to harvest the substitutions.
    Returns a single ITTR forest representing all bindings (Sigma_ITTR).
    """
    n = Original_ittr.num_roots()
    device = Original_ittr.T.device
    
    active = torch.ones(n, dtype=torch.bool, device=device)

    u = Original_ittr.T.size(1)
    
    empty_tensor = torch.empty((0, u), dtype=Original_ittr.T.dtype, device=device)
    Sigma = ITTR(empty_tensor)
    
    while active.any():
        if not active.any():
            break
            
        diff_S, diff_T = find_divergencies(Original_ittr, Unified_ittr)
        
        solved_this_step = (diff_S == -1) & active
        active = active & ~solved_this_step
        
        if not active.any():
            break
            
        diverge_mask = active.clone()
        dS = diff_S[diverge_mask]
        dT = diff_T[diverge_mask]
        
        sym_S = Original_ittr.T[dS, 2]
        is_var_S = sym_S < 0
        
        
        bind_mask = is_var_S & active[diverge_mask]
        
        if bind_mask.any():
            global_bind_mask = torch.zeros_like(active)
            global_bind_mask[diverge_mask] = bind_mask
            
            var_symbols_active = sym_S[bind_mask]
            
            var_symbols = torch.zeros(n, dtype=sym_S.dtype, device=device)
            var_symbols[global_bind_mask] = var_symbols_active
            
            
            term_indices = dT[bind_mask]
            Target_Forest = Unified_ittr.extract(term_indices)
            
            step_sigma = substitution_datum(var_symbols_active, Target_Forest)
            
       
            Sigma = concat_ittr(Sigma, step_sigma)
            
            Original_ittr = apply_substitution(Original_ittr, global_bind_mask, var_symbols, Target_Forest)

    return Sigma

def compute_shift(*forests):
    """
    Computes the absolute minimum variable ID across any number of forests.
    """
    device = forests[0].T.device
    min_vars = []
    
    for f in forests:
        syms = f.T[:, 2]
        is_var = syms < 0
        if is_var.any():
            min_vars.append(torch.min(syms[is_var]))
            
    if not min_vars:
        return torch.tensor(1, device = device)
        
    global_min = torch.min(torch.stack(min_vars))
    return torch.abs(global_min) + 1


def compute_substitution_forest(ittr_L, ittr_R, global_shift, is_factoring=False):

    n = ittr_L.num_roots()
    device = ittr_L.T.device
    
    if is_factoring:
        # Factoring: Both literals come from the same clause so we can shift both by the same ammount. 
        pair_stride = global_shift
        shifts_L = torch.arange(n, device=device) * pair_stride
        shifts_R = torch.arange(n, device=device) * pair_stride
    else:
        # Resolution: Literals come from different clauses. 
        pair_stride = 2 * global_shift
        shifts_L = torch.arange(n, device=device) * pair_stride
        shifts_R = shifts_L + global_shift  

    ittr_L_safe = standardize_apart_chunks(ittr_L, shifts_L)
    ittr_R_safe = standardize_apart_chunks(ittr_R, shifts_R)


    succ, Unified_L, Unified_R = batched_unify(ittr_L_safe, ittr_R_safe)
    
    if not succ.any():
        return succ, ITTR(torch.empty((0, ittr_L.T.size(1)), dtype=ittr_L.T.dtype, device=device)), pair_stride

    Sigma = concat_ittr(extract_sub(ittr_L_safe, Unified_L), extract_sub(ittr_R_safe, Unified_R))

    return succ, Sigma, pair_stride


def apply_sigma (resolvent_ittr, Sigma):
    
    sig_roots = torch.nonzero(Sigma.get_depth() == 0).squeeze(-1)
    if sig_roots.numel() == 0:
        return resolvent_ittr
        
    sigma_vars = Sigma.T[sig_roots, 2]
    
    res_syms = resolvent_ittr.T[:, 2]
    is_var = res_syms < 0
    matches = is_var & torch.isin(res_syms, sigma_vars)
    A = torch.nonzero(matches).squeeze(-1)
    
    if A.size(0) == 0:
        return resolvent_ittr
    
    matched_vars = res_syms[A]
    match_matrix = (matched_vars.unsqueeze(1) == sigma_vars.unsqueeze(0))
    target_indices = torch.argmax(match_matrix.long(), dim=1)

    roots_to_extract = sig_roots[target_indices]
    
    S_insert = Sigma.extract(roots_to_extract + 1)

    return resolvent_ittr.insert_forest(A, S_insert)


# This function is only used in the the logic/code for easy subsumpstion in 
# saturation.py. 
def normalize_variables(ittr_forest, clause_sizes):

    T = ittr_forest.T
    device = T.device
    is_var = T[:, 2] < 0
    
    if not is_var.any():
        return ittr_forest
        
    roots = torch.nonzero(ittr_forest.get_depth() == 0).squeeze(-1)
    clause_starts_lits = torch.cat([torch.tensor([0], device=device), clause_sizes.cumsum(0)[:-1]])
    clause_start_nodes = roots[clause_starts_lits]
    
    clause_end_nodes = torch.empty_like(clause_start_nodes)
    clause_end_nodes[:-1] = clause_start_nodes[1:]
    clause_end_nodes[-1] = T.size(0)
    nodes_per_clause = clause_end_nodes - clause_start_nodes
    
    node_to_clause = torch.repeat_interleave(
        torch.arange(clause_sizes.size(0), device=device), 
        nodes_per_clause
    )
    
    c_ids = node_to_clause[is_var]
    var_ids = T[is_var, 2]
    
    # Deduplicate while preserving first appearance order
    pairs = torch.stack([c_ids, var_ids], dim=1)
    uniques, inverse_indices = torch.unique(pairs, dim=0, return_inverse=True)
    
    # Find the earliest node index where each unique (clause_id, var_id) appears
    node_indices = torch.arange(T.size(0), device=device)[is_var]
    first_seen_pos = torch.zeros(uniques.size(0), dtype=torch.long, device=device)
    first_seen_pos.scatter_reduce_(
        0, inverse_indices, node_indices, reduce="amin", include_self=False
    )
    
    # Sort uniques by clause ID first, then by earliest encounter index
    unique_c_ids = uniques[:, 0]
    sort_keys = unique_c_ids * (T.size(0) + 1) + first_seen_pos
    order = torch.argsort(sort_keys)
    
    # Map back to relative IDs [1, 2, ...] in order of traversal
    vars_per_clause = torch.bincount(unique_c_ids)
    first_occurrences = torch.cat([
        torch.tensor([0], device=device), 
        vars_per_clause.cumsum(0)[:-1]
    ])
    
    relative_ids = torch.empty_like(order)
    relative_ids[order] = torch.arange(uniques.size(0), device=device) - first_occurrences[unique_c_ids[order]] + 1
    
    # Overwrite tensor with normalized IDs (first seen is always -1)
    T[is_var, 2] = -relative_ids[inverse_indices]
    
    return ittr_forest

