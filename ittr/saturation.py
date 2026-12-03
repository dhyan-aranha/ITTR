import logging
import torch
import copy
from functools import reduce

from .ittr import (
    apply_sigma, 
    get_chunk_sizes, 
    compute_shift, 
    compute_substitution_forest, 
    Vocab, 
    flatten_to_tensor, 
    ITTR, 
    concat_ittr, 
    sawtooth, 
    normalize_variables,
    standardize_apart_chunks
)

logger = logging.getLogger(__name__)

# Helper function for recording statistics about the newly derived clauses
# in each pass of the saturation loop. 
def moyenne(the_tensor):
    length = the_tensor.size(0)
    numerator = the_tensor.to(torch.float).sum(0)
    denominator = torch.tensor(length, dtype=torch.float, device=the_tensor.device)
    avg = numerator / denominator
    return torch.round(avg, decimals=1)


class ClauseSet:
    """
    A class to represent and manage a set of clauses during the saturation loop.
    Integrates filtering bounds, subsumption logic, and tensor-based history tracing.
    """
    UNPROCESSED = 0
    PROCESSED = 1

    # Hardcoded bounds to help with combinatorial explosion. 
    # These should be specified at before initializing the
    # main saturation loop.
    CLAUSE_SIZE_BOUND = 6
    LITERAL_SIZE_BOUND = 20
    VARIABLE_BOUND = 0

    # Rule Encodings for history tracing
    RULE_AXIOM = 0
    RULE_FACTORING = 1
    RULE_RESOLUTION = 2

    def __init__(self, lit_ittr, clause_sizes, polarity, history_parents=None, history_rules=None):
        """
        clause_sizes: number of its in each clause
        polarity: Boolean tensor of size = total_number_lits = sum(clause_sizes, 0) with the polarity of each literal
        """

        self.device = lit_ittr.T.device
        self.lits = lit_ittr
        self.clause_sizes = clause_sizes.to(self.device)
        self.polarity = polarity.to(self.device)

        self.depth = self.lits.get_depth()
        self.root_indices = torch.nonzero(self.depth == 0).squeeze(-1)
        self.nodes_per_lit = get_chunk_sizes(self.lits)

        self.num_clauses = self.clause_sizes.size(0)
        self.status = torch.full((self.num_clauses,), self.UNPROCESSED, dtype=torch.long, device=self.device)
        self.clauses_per_step = torch.zeros([1], dtype=torch.long, device=self.device)

        if history_parents is None:
            self.history_parents = torch.full((self.num_clauses, 2), -1, dtype=torch.long, device=self.device)
            self.history_rules = torch.zeros((self.num_clauses,), dtype=torch.uint8, device=self.device)
        else:
            self.history_parents = history_parents.to(self.device)
            self.history_rules = history_rules.to(self.device)

    def to(self, device):
        device = torch.device(device)
        if device == self.device:
            return self
        
        lits_moved = self.lits.to(device) if hasattr(self.lits, 'to') else ITTR(self.lits.T.to(device))
        
        new_set = ClauseSet(
            lits_moved,
            self.clause_sizes.to(device),
            self.polarity.to(device),
            history_parents=self.history_parents.to(device),
            history_rules=self.history_rules.to(device)
        )
        new_set.status = self.status.to(device)
        new_set.CLAUSE_SIZE_BOUND = self.CLAUSE_SIZE_BOUND
        new_set.LITERAL_SIZE_BOUND = self.LITERAL_SIZE_BOUND
        new_set.VARIABLE_BOUND = self.VARIABLE_BOUND
        return new_set

    def literal_to_clause_map(self):
        """
        Returns a 1D tensor [num_lits] mapping each literal to its parent clause ID.
        Ex: If we have 3 clauses and 5 literals 
        (with 2 literals in clause 0, 1 literal in clause 1, 2 literals in clause 2)
        Return [0, 0, 1, 2, 2]
        """

        return torch.repeat_interleave(
            torch.arange(self.num_clauses, device=self.device), 
            self.clause_sizes
        )
    
    def node_to_clause_map(self):
        """
        Returns a 1D tensor [num_nodes] mapping every node to its parent clause ID.
        eg: If we have 2 clauses and 7 nodes, the first three 3 in clause 0 and the next 4 in clause 1. 
        Return [0, 0, 0, 1, 1, 1, 1]
        """
        return torch.repeat_interleave(
            self.literal_to_clause_map(),
            self.nodes_per_lit
        )

    def nodes_per_clause(self):
        """
        Warning: fails when the clause set contains the empty clause. 
        """

        n = len(self.nodes_per_lit)
        nlc = sawtooth(self.clause_sizes)
        initial_lits = (nlc == 0)
        initial_lit_loc = torch.arange(n, dtype=torch.int64, device=self.device)[initial_lits]
        last_lits = initial_lit_loc + self.clause_sizes - 1 # size = num of clauses
        nodes_cumsum = torch.cumsum(self.nodes_per_lit, 0)
        result = nodes_cumsum[last_lits]
        m = len(self.clause_sizes)
        shift = torch.zeros((m,), device = self.device)
        shift[1:m] = result[0: m-1]
        result = result - shift
        return result
    
    
    def get_first_lits(self):
        """
        Get the position of the first literal of each clause.
        Returns a tensor of size # of clauses.
        """
        n = len(self.clause_sizes)
        result = torch.cumsum(self.nodes_per_clause(), dim=0)
        shift = torch.zeros((n,), device=self.device)
        shift[1:n] = result[0:n-1]
        result = shift
        return result
    
    def get_last_nodes(self):
        """
        Get the position of the last literal of each clause.
        Returns a tensor of size # of clauses.
        """
        first_lits = self.get_first_lits()
        last_nodes = first_lits + self.nodes_per_clause() - 1
        return last_nodes
    
    def add_polarities (self):
        """
        Adds the polarities tensor to the ITTR object. 
        Returns: ITTR object of shape (n, u+1).
        Use case: Neural clause selection. 
        """
        X = torch.repeat_interleave(self.polarity.int(), self.nodes_per_lit)
        n, u = self.lits.T.size()
        out = torch.zeros((n,u+1), device = self.device)
        out[:, 0:u] = self.lits.T
        out[:, u] = X
        return out
    
    def get_max_symbol(self):
        _, u = self.lits.T.size()
        return torch.max(self.lits.T[:, 2:u])

    def clause_to_ittr(self, clause_symbols=None):

        T = self.lits.T
        t, u = T.size()
        r = self.num_clauses
        f = t + r 
        
        if clause_symbols is None:
            clause_symbols = torch.zeros((r,), dtype=torch.int64, device=self.device)
        else:
            clause_symbols = clause_symbols.to(self.device)

        F = torch.zeros((f, u), dtype=torch.int64, device=self.device)
        node_to_clause = self.node_to_clause_map()
        N_rho = torch.bincount(node_to_clause, minlength=r)
        
        N_new = N_rho + 1
        shifted_N = torch.cat((torch.tensor([0], device=self.device), N_new[:-1]), 0)
        root_indices = torch.cumsum(shifted_N, dim=0)
        
        F[root_indices, 0] = 2 * root_indices 
        F[root_indices, 1] = 2 * root_indices + (2 * N_rho) + 1
        F[root_indices, 2] = clause_symbols

        is_root_node = torch.zeros((f,), dtype=torch.bool, device=self.device)
        is_root_node[root_indices] = True
        is_target_node = ~is_root_node
        
        F[is_target_node, 2:u] = T[:, 2:u]
        shifts = 2 * node_to_clause + 1
        
        F[is_target_node, 0] = T[:, 0] + shifts 
        F[is_target_node, 1] = T[:, 1] + shifts
        return ITTR(F)

    def check_literal_bound(self):

        number = self.num_clauses
        overbound = torch.zeros((number,), dtype=torch.bool, device=self.device)
        overbound[self.literal_to_clause_map()[self.nodes_per_lit > self.LITERAL_SIZE_BOUND]] = True
        return overbound

    def check_variable_bound(self):

        pos_clause_sizes = self.clause_sizes[self.clause_sizes > 0]
        if pos_clause_sizes.numel() == 0:
            return torch.zeros((self.num_clauses,), dtype=torch.bool, device=self.device)
        
        lits_clone = ITTR(self.lits.T.clone())
        normalized_forest = normalize_variables(lits_clone, pos_clause_sizes)

        name_ids = normalized_forest.T[:, 2]
        excess_variable = (name_ids < -self.VARIABLE_BOUND)
        
        overbound = torch.zeros((self.num_clauses,), dtype=torch.bool, device=self.device)
        overbound[self.node_to_clause_map()[excess_variable]] = True
        return overbound

    def check_size_bound(self):

        return self.clause_sizes > self.CLAUSE_SIZE_BOUND

    def boolean_select(self, subset_boolean):

        subset_boolean = subset_boolean.to(self.device)
        literal_subset = subset_boolean[self.literal_to_clause_map()]
        sub_roots = self.root_indices[literal_subset]
        
        sub_clause_set = ClauseSet(
            self.lits.extract(sub_roots),
            self.clause_sizes[subset_boolean],
            self.polarity[literal_subset],
            history_parents=self.history_parents[subset_boolean],
            history_rules=self.history_rules[subset_boolean]
        )

        sub_clause_set.status = self.status[subset_boolean]
        
        sub_clause_set.CLAUSE_SIZE_BOUND = self.CLAUSE_SIZE_BOUND
        sub_clause_set.LITERAL_SIZE_BOUND = self.LITERAL_SIZE_BOUND
        sub_clause_set.VARIABLE_BOUND = self.VARIABLE_BOUND
        
        return sub_clause_set

    def get_filter(self):

        if __debug__:
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug(f"filter {self.lits.T.size(0)}")

        do_not_satisfy_filter = self.check_literal_bound() | self.check_variable_bound() | self.check_size_bound()
        return ~do_not_satisfy_filter

    def node_locations_in_clause(self):
        return sawtooth(self.nodes_per_clause().long())
    

    def extract_clause(self, clause_idx:int):
        """
        input : index of a cluase in the clause set
        output: the clause as a clause set with the polarities inverted. 
        """
        beginning = self.get_first_lits()[clause_idx]
        lits = torch.where(self.literal_to_clause_map() == clause_idx)
        A = self.root_indices[lits]
        ittr = self.lits.extract(A)
        sizes = get_chunk_sizes(ittr)
        polarities = self.polarity[lits]
        new_clause = ClauseSet(ittr, torch.tensor([len(sizes)]) , polarities )
        return new_clause

    @classmethod
    def concat(cls, set_A, set_B):
        if __debug__:
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug(f"concat {set_A.lits.T.size(0)} {set_B.lits.T.size(0)}")
        merged = cls(
            concat_ittr(set_A.lits, set_B.lits), 
            torch.cat([set_A.clause_sizes, set_B.clause_sizes]), 
            torch.cat([set_A.polarity, set_B.polarity]),
            history_parents=torch.cat([set_A.history_parents, set_B.history_parents], dim=0),
            history_rules=torch.cat([set_A.history_rules, set_B.history_rules], dim=0)
        )
        merged.status = torch.cat([set_A.status, set_B.status])
        merged.clauses_per_step = set_A.clauses_per_step
        merged.CLAUSE_SIZE_BOUND = set_A.CLAUSE_SIZE_BOUND
        merged.LITERAL_SIZE_BOUND = set_A.LITERAL_SIZE_BOUND
        merged.VARIABLE_BOUND = set_A.VARIABLE_BOUND
        return merged
    
    @classmethod
    def clone(cls, A):
        cloned = cls(
            ITTR.clone(A.lits),
            A.clause_sizes.clone(),
            A.polarity.clone(),
            A.history_parents.clone(),
            A.history_rules.clone()
        )
        cloned.status = A.status.clone()
        cloned.clauses_per_step = A.clauses_per_step.clone()
        cloned.CLAUSE_SIZE_BOUND = A.CLAUSE_SIZE_BOUND
        cloned.LITERAL_SIZE_BOUND = A.LITERAL_SIZE_BOUND
        cloned.VARIABLE_BOUND = A.VARIABLE_BOUND
        return cloned

def negate_clause(clause_set:ClauseSet, m :torch.Tensor):
    """
    input: A clause set with a SINGLE clause consisting of n literals
    output: a clause set of n clauses consiting of the single literals, instantiated with constants and with polarities reversed. 
    """
    clause_set = ClauseSet.clone(clause_set)
    device = clause_set.device
    n, u = clause_set.lits.T.size()
    x = clause_set.lits.T[:, 2:u].squeeze(-1)
    negative_mask = x < 0
    if negative_mask.any():
        neg_values = x[negative_mask]
        negs, inverse_ind = torch.unique(neg_values, return_inverse=True)
        num_unique_neg = negs.numel()
        m_vals = sawtooth(
            torch.tensor([num_unique_neg], dtype=torch.long, device=device),
            m.reshape(1).to(dtype=torch.long, device=device),
        )
        x[negative_mask] = m_vals[inverse_ind]
    clause_list = []

    for i, _ in enumerate(clause_set.polarity):
        root_i = clause_set.root_indices[i]
        ittr_i = clause_set.lits.extract(root_i.unsqueeze(0))
        polarity_i = clause_set.polarity[i].unsqueeze(0)
        clause_i = ClauseSet(ittr_i, torch.tensor([1], dtype=torch.long, device=device), polarity_i)
        clause_list.append(clause_i)
    
    result = reduce(ClauseSet.concat, clause_list)
    result.polarity = ~result.polarity
    return result
    





def fiber_product(a_to_c, b_to_c):
    """
    Computes the fiber product over a common key space:
        {(i, j) | a_to_c[i] == b_to_c[j]}
    Returns:
        f: total number of matching pairs
        f_to_a: 1D index tensor into a_to_c
        f_to_b: 1D index tensor into b_to_c
    """

    device = a_to_c.device
    if a_to_c.numel() == 0 or b_to_c.numel() == 0:
        empty = torch.zeros((0,), dtype=torch.long, device=device)
        return torch.tensor(0, device=device), empty, empty

    # Sort b to enable binary search slice lookups
    b_sorted, b_perm = torch.sort(b_to_c)

    # Find contiguous match windows [starts, ends) in b_sorted for each key in a_to_c
    starts = torch.searchsorted(b_sorted, a_to_c, side="left")
    ends = torch.searchsorted(b_sorted, a_to_c, side="right")
    match_counts = ends - starts

    # Filter keys in 'a' that have at least one match in 'b'
    matched_a_mask = match_counts > 0
    if not matched_a_mask.any():
        empty = torch.zeros((0,), dtype=torch.long, device=device)
        return torch.tensor(0, device=device), empty, empty

    active_a_indices = torch.nonzero(matched_a_mask).squeeze(-1)
    active_counts = match_counts[active_a_indices]
    active_starts = starts[active_a_indices]

    # Total pair count and mapping back to 'a'
    f_to_a = torch.repeat_interleave(active_a_indices, active_counts)
    f = f_to_a.numel()

    # Expand contiguous ranges to map back to original 'b' indices
    # (Uses sawtooth to generate local offsets [0, 1, ..., count-1])
    b_sorted_positions = sawtooth(active_counts, initials=active_starts)
    f_to_b = b_perm[b_sorted_positions]

    return torch.tensor(f, device=device), f_to_a, f_to_b

def hash_ittr(the_ittr, prime=43969):

    device = the_ittr.T.device
    length = the_ittr.T.size(0)

    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"hash_ittr {length}")
    
    root_locations = torch.arange((length), dtype=torch.int64, device=device)[the_ittr.get_depth() == 0]
    
    name_id = the_ittr.T[:, 2]
    N = get_chunk_sizes(the_ittr)
    chunk_ends = torch.cumsum(N, 0) - 1
    sawt = sawtooth(N)
    
    sawt2_mod = torch.remainder((sawt * sawt), prime)
    sawt4_mod = torch.remainder((sawt2_mod * sawt2_mod), prime)
    sawt8_mod = torch.remainder((sawt4_mod * sawt4_mod), prime)
    sawt12_mod = torch.remainder((sawt4_mod * sawt8_mod), prime)
    
    local_hash = sawt12_mod * name_id
    hash_cumsum = torch.cumsum(local_hash, 0)
    
    hash_chunk_end = hash_cumsum[chunk_ends]  
    hash_before_chunk = hash_cumsum[root_locations] - local_hash[root_locations]
    
    return hash_chunk_end - hash_before_chunk


def hash_clauses(clauses):

    clause_sizes = clauses.clause_sizes
    n = clause_sizes.size(0)
    clause_hash = torch.zeros(n, dtype=torch.int64, device=clause_sizes.device)
    
    valid_mask = clause_sizes > 0
    if not valid_mask.any():
        return clause_hash

    normalized_forest = normalize_variables(clauses.lits, clause_sizes[valid_mask])
    hash_lits = hash_ittr(normalized_forest)
    
    pol_multiplier = clauses.polarity.to(torch.int64) * 8191 + 1
    hash_lits = hash_lits * pol_multiplier
    
    lits_sawtooth = sawtooth(clause_sizes)
    lits_circle = torch.remainder(lits_sawtooth * 627908034 + 752773, 1003301473)
    hash_circle = hash_lits * lits_circle
    hash_circle_cumsum = torch.cumsum(hash_circle, 0)
    
    upper = clause_sizes.cumsum(0)
    lower = torch.zeros((n,), dtype=torch.int64, device=upper.device)
    if n > 1:
        lower[1:n] = upper[0:n-1] 
    
    valid_upper, valid_lower = upper[valid_mask], lower[valid_mask]
    hash_lower = hash_circle_cumsum[valid_lower] - hash_circle[valid_lower]
    clause_hash[valid_mask] = hash_circle_cumsum[valid_upper - 1] - hash_lower
    
    return clause_hash

def hashed_pairs(left_clauses, right_clauses):

    left_hash = hash_clauses(left_clauses)
    right_hash = hash_clauses(right_clauses)
    f, f_to_left, f_to_right = fiber_product(left_hash, right_hash)

    if __debug__:
        if logger.isEnabledFor(logging.INFO):
            logger.warning(f"found {f} collisions")
    
    left_ittr = left_clauses.clause_to_ittr()
    right_ittr = right_clauses.clause_to_ittr()
    
    chunk_size_mask = (get_chunk_sizes(left_ittr)[f_to_left] == get_chunk_sizes(right_ittr)[f_to_right])
    lit_count_mask = (left_clauses.clause_sizes[f_to_left] == right_clauses.clause_sizes[f_to_right])
    valid_mask = chunk_size_mask & lit_count_mask
    
    f_to_left_masked = f_to_left[valid_mask]
    f_to_right_masked = f_to_right[valid_mask]
    
    li_root_locations = torch.arange(left_ittr.T.size(0), device=left_ittr.T.device)[left_ittr.get_depth() == 0]
    ri_root_locations = torch.arange(right_ittr.T.size(0), device=right_ittr.T.device)[right_ittr.get_depth() == 0]
    
    hash_fiprod_left_ittr = left_ittr.extract(li_root_locations[f_to_left_masked])
    hash_fiprod_right_ittr = right_ittr.extract(ri_root_locations[f_to_right_masked])
    
    hf_chunk_sizes = get_chunk_sizes(hash_fiprod_left_ittr)
    hf = hf_chunk_sizes.size(0)
    hf_nodes_to_roots = torch.repeat_interleave(torch.arange(hf, device=hf_chunk_sizes.device), hf_chunk_sizes)
    
    different_nodes = (hash_fiprod_left_ittr.T[:, 2] != hash_fiprod_right_ittr.T[:, 2]) | (hash_fiprod_left_ittr.get_depth() != hash_fiprod_right_ittr.get_depth())
    hf_different = torch.zeros((hf,), dtype=torch.bool, device=hf_chunk_sizes.device)
    hf_different[hf_nodes_to_roots[different_nodes]] = True
    
    sizes = left_clauses.clause_sizes[f_to_left_masked]
    
    starts_L = left_clauses.clause_sizes.cumsum(0) - left_clauses.clause_sizes
    lits_L = sawtooth(sizes, initials=starts_L[f_to_left_masked])
    
    starts_R = right_clauses.clause_sizes.cumsum(0) - right_clauses.clause_sizes
    lits_R = sawtooth(sizes, initials=starts_R[f_to_right_masked])
    
    diff_pols = left_clauses.polarity[lits_L] != right_clauses.polarity[lits_R]
    
    lit_to_hf = torch.repeat_interleave(torch.arange(hf, device=hf_chunk_sizes.device), sizes)
    hf_different[lit_to_hf[diff_pols]] = True
    
    hf_same = ~hf_different  
    same = hf_same.to(torch.int64).sum(0)
    
    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"found {same} hashed pairs of clauses")
    
    return same, f_to_left_masked[hf_same], f_to_right_masked[hf_same]


def easy_subsumption(new_clauses, old_clauses):

    _, f_to_left, _ = hashed_pairs(new_clauses, old_clauses)
    bad_subset = torch.zeros((new_clauses.num_clauses,), dtype=torch.bool, device=new_clauses.lits.T.device)
    bad_subset[f_to_left] = True
    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"easy_subsumption {new_clauses.num_clauses} {old_clauses.num_clauses}")
    return new_clauses.boolean_select(~bad_subset)



def get_clause_string(cset, clause_idx, vocab):
    lit_to_clause = cset.literal_to_clause_map()
    lits = torch.nonzero(lit_to_clause == clause_idx).squeeze(-1)
    
    if lits.numel() == 0:
        return "[] (Contradiction)"
        
    pols = cset.polarity[lits].cpu().tolist()
    roots = cset.root_indices[lits]
    
    return " | ".join([
        ("~" if not pols[i] else "") + cset.lits.extract(roots[i:i+1]).to_strings(vocab) 
        for i in range(lits.numel())
    ])

def log_first_clauses(number_to_print, clause_set, vocab, filter=False):
    if __debug__:
        if not logger.isEnabledFor(logging.INFO):
            return

    if clause_set is True or clause_set is False:
        logger.info(f"no clauses to log, clause set was {clause_set}")
        return
    if filter:
        pass_filter = clause_set.get_filter()
        clause_set = clause_set.boolean_select(pass_filter)
        
    upper = min(clause_set.num_clauses, number_to_print)
    for i in range(upper):
        clause_str = get_clause_string(clause_set, i, vocab)
        status_str = "PROCESSED" if clause_set.status[i] == 1 else "UNPROCESSED"
        logger.info(f"{clause_str}     {status_str}")

def print_proof_trace(clause_set, target_clause_idx, vocab):
    """
    Recursively walks back through the PyTorch history tensors to print the derivation.
    """
    
    parents_cpu = clause_set.history_parents.cpu()
    rules_cpu = clause_set.history_rules.cpu()
    visited = set()
    trace_steps = []

    def walk(idx):
        if idx in visited: return
        visited.add(idx)
        
        p1, p2 = parents_cpu[idx].tolist()
        rule = rules_cpu[idx].item()
        
        if p1 != -1: walk(p1)
        if p2 != -1: walk(p2)
            
        clause_str = get_clause_string(clause_set, idx, vocab)
        
        if rule == ClauseSet.RULE_AXIOM:
            trace_steps.append(f"[{idx}] {clause_str} \n      (Axiom)")
        elif rule == ClauseSet.RULE_FACTORING:
            trace_steps.append(f"[{idx}] {clause_str} \n      (Factoring from [{p1}])")
        elif rule == ClauseSet.RULE_RESOLUTION:
            trace_steps.append(f"[{idx}] {clause_str} \n      (Resolution between [{p1}] and [{p2}])")

    walk(target_clause_idx)
    
    print("\n--- PROOF TRACE ---")
    for step in trace_steps:
        print(step)
        print("-" * 40)

def get_training_data (clause_set, target_clause_idx):

    parents = clause_set.history_parents
    visited = set()

    def walk(idx):
        if idx in visited:
            return 
        visited.add(idx)
        p1, p2 = parents[idx].tolist()
        if p1 != -1: walk(p1)
        if p2 != -1: walk(p2)

    walk(target_clause_idx)
    return visited


def extract_given_clauses(clause_set, batch_no=1, invert=False):

    unprocessed_mask = clause_set.status == ClauseSet.UNPROCESSED
    satisfy_filter = clause_set.get_filter()
    extraction_mask = unprocessed_mask & ~satisfy_filter if invert else unprocessed_mask & satisfy_filter
    
    extraction_indices = torch.nonzero(extraction_mask).squeeze(-1)
    if extraction_indices.numel() == 0:
        return None
    return extraction_indices[:min(batch_no, extraction_indices.numel())]




def batched_collect_fact_subs(given_indices, clause_set):

    lit_to_clause = clause_set.literal_to_clause_map()
    given_lits = torch.nonzero(torch.isin(lit_to_clause, given_indices)).squeeze(-1)

    if given_lits.numel() < 2:
        return None, None, None, None
    
    pred_symbols = clause_set.lits.T[clause_set.root_indices[given_lits], 2]
    pols = clause_set.polarity[given_lits]
    parent_clauses = lit_to_clause[given_lits]

    idx1, idx2 = torch.triu_indices(given_lits.numel(), given_lits.numel(), offset=1, device=clause_set.device)

    match_mask = (pred_symbols[idx1] == pred_symbols[idx2]) & \
                 (pols[idx1] == pols[idx2]) & \
                 (parent_clauses[idx1] == parent_clauses[idx2])

    valid_idx1, valid_idx2 = given_lits[idx1[match_mask]], given_lits[idx2[match_mask]]

    if valid_idx1.numel() == 0:
        return None, None, None, None
    
    S_ittr = clause_set.lits.extract(clause_set.root_indices[valid_idx1])
    T_ittr = clause_set.lits.extract(clause_set.root_indices[valid_idx2])
    return S_ittr, T_ittr, valid_idx1, valid_idx2

def build_new_fact_clause(clause_set, f_lits, succ, Sigma_R, pair_stride, global_shift):
    
    f_lits_succ = f_lits[succ]
    N = f_lits_succ.size(0)
    
    if N == 0:
        return None

    lit_to_clause = clause_set.literal_to_clause_map()
    f_1_clause = lit_to_clause[f_lits_succ] 
    
    sizes = clause_set.clause_sizes
    sizes_G = sizes[f_1_clause]
    g_all_lits = sawtooth(sizes_G, initials=(sizes.cumsum(0) - sizes)[f_1_clause])
    
    pair_ids_G = torch.repeat_interleave(torch.arange(N, device=clause_set.device), sizes_G)
    kept_mask_G = g_all_lits != f_lits_succ[pair_ids_G]
    flat_kept = g_all_lits[kept_mask_G]

    if flat_kept.numel() == 0:
        final_ittr = ITTR(torch.zeros((0, clause_set.lits.T.size(1)), dtype=torch.int64, device=clause_set.device))
    else:
        remainders_ittr = clause_set.lits.extract(clause_set.root_indices[flat_kept])
        succ_pair_ids_G = torch.repeat_interleave(torch.arange(succ.size(0), device=clause_set.device)[succ], sizes_G)
        flat_shifts = succ_pair_ids_G[kept_mask_G] * pair_stride
        final_ittr = apply_sigma(standardize_apart_chunks(remainders_ittr, flat_shifts), Sigma_R)

    history_parents = torch.stack([f_1_clause, torch.full_like(f_1_clause, -1)], dim=1)
    history_rules = torch.full((N,), ClauseSet.RULE_FACTORING, dtype=torch.uint8, device=clause_set.device)

    ctx = ClauseSet(
        final_ittr, 
        sizes_G - 1, 
        clause_set.polarity[flat_kept],
        history_parents=history_parents,
        history_rules=history_rules
    )
    
    ctx.CLAUSE_SIZE_BOUND = clause_set.CLAUSE_SIZE_BOUND
    ctx.LITERAL_SIZE_BOUND = clause_set.LITERAL_SIZE_BOUND
    ctx.VARIABLE_BOUND = clause_set.VARIABLE_BOUND
    
    return ctx

def batched_collect_res_subs(given_clauses, clause_set):
    lit_to_clause = clause_set.literal_to_clause_map()
    given_lits = torch.nonzero(torch.isin(lit_to_clause, given_clauses)).squeeze(-1)
    processed_lits = torch.nonzero(clause_set.status[lit_to_clause]).squeeze(-1)

    target_lits = torch.cat([processed_lits, given_lits])
    
    Given_root_symbols = clause_set.lits.T[clause_set.root_indices[given_lits], 2].unsqueeze(1)
    Given_polarities = clause_set.polarity[given_lits].unsqueeze(1)
    target_root_symbols = clause_set.lits.T[clause_set.root_indices[target_lits], 2].unsqueeze(0)
    target_polarities = clause_set.polarity[target_lits].unsqueeze(0)
    
    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"matching root symbols {Given_root_symbols.numel()} {target_root_symbols.numel()}")

    symmetry_breaker = ~torch.isin(target_lits, given_lits).unsqueeze(0) | (lit_to_clause[given_lits].unsqueeze(1) < lit_to_clause[target_lits].unsqueeze(0))
    valid_pairs = (Given_root_symbols == target_root_symbols) & (Given_polarities != target_polarities) & symmetry_breaker
        
    g_idx, p_idx = torch.nonzero(valid_pairs, as_tuple=True)
    valid_given_lits, valid_target_lits = given_lits[g_idx], target_lits[p_idx]
    
    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"valid given lits {valid_given_lits.numel()}")

    if valid_given_lits.numel() == 0:
        return None, None, None, None
        
    return clause_set.lits.extract(clause_set.root_indices[valid_given_lits]), clause_set.lits.extract(clause_set.root_indices[valid_target_lits]), valid_given_lits, valid_target_lits

def build_new_res_clauses(clause_set, r_g_lits, r_p_lits, succ, Sigma_R, pair_stride, global_shift):

    g_lits_succ, p_lits_succ = r_g_lits[succ], r_p_lits[succ]
    N = g_lits_succ.size(0)
    
    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"build_new_res_clauses N is {N} this is the number of elements in the succ mask")

    if N == 0:
        return None
    
    lit_to_clause = clause_set.literal_to_clause_map()
    g_clause, p_clauses = lit_to_clause[g_lits_succ], lit_to_clause[p_lits_succ]
    
    sizes = clause_set.clause_sizes
    literal_starts = sizes.cumsum(0) - sizes
    sizes_G, sizes_P = sizes[g_clause], sizes[p_clauses]
    succ_idx = torch.arange(succ.size(0), device=clause_set.device)[succ]

    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"sum of sizes_G {sizes_G.sum(0)}")
            
    g_all_lits = sawtooth(sizes_G, initials=literal_starts[g_clause])
    pair_ids_G = torch.repeat_interleave(torch.arange(N, device=clause_set.device), sizes_G)
    kept_mask_G = g_all_lits != g_lits_succ[pair_ids_G]
    kept_succ_pairs_ids_G = torch.repeat_interleave(succ_idx, sizes_G)[kept_mask_G]

    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"sum of sizes_P {sizes_P.sum(0)}")
            
    p_all_lits = sawtooth(sizes_P, initials=literal_starts[p_clauses])
    pair_ids_P = torch.repeat_interleave(torch.arange(N, device=clause_set.device), sizes_P)
    kept_mask_P = p_all_lits != p_lits_succ[pair_ids_P]
    kept_succ_pairs_ids_P = torch.repeat_interleave(succ_idx, sizes_P)[kept_mask_P]

    all_kept_lits = torch.cat([g_all_lits[kept_mask_G], p_all_lits[kept_mask_P]])
    all_pairs_ids = torch.cat([pair_ids_G[kept_mask_G], pair_ids_P[kept_mask_P]])

    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"all_pairs_ids has {all_pairs_ids.size(0)} elements")
    
    sort_idx = torch.argsort(all_pairs_ids, stable=True)
    flat_kept = all_kept_lits[sort_idx]

    if flat_kept.numel() == 0:
        final_ittr = ITTR(torch.zeros((0, clause_set.lits.T.size(1)), dtype=torch.int64, device=clause_set.device))
    else:
        remainders_ittr = clause_set.lits.extract(clause_set.root_indices[flat_kept])


        if __debug__:
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug(f"remainders_ittr has number of nodes {remainders_ittr.T.size(0)}")
        
        flat_shifts = torch.cat([kept_succ_pairs_ids_G * pair_stride, (kept_succ_pairs_ids_P * pair_stride) + global_shift])[sort_idx]
        remainders_ittr = standardize_apart_chunks(remainders_ittr, flat_shifts)

        if __debug__:
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug("finished standardize apart chunks")
        
        final_ittr = apply_sigma(remainders_ittr, Sigma_R)

        if __debug__:
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug("finished apply sigma")

    history_parents = torch.stack([g_clause, p_clauses], dim=1)
    history_rules = torch.full((N,), ClauseSet.RULE_RESOLUTION, dtype=torch.uint8, device=clause_set.device)
    
    ctx = ClauseSet(
        final_ittr, 
        sizes_G + sizes_P - 2, 
        clause_set.polarity[flat_kept],
        history_parents=history_parents,
        history_rules=history_rules
    )
    
    ctx.CLAUSE_SIZE_BOUND = clause_set.CLAUSE_SIZE_BOUND
    ctx.LITERAL_SIZE_BOUND = clause_set.LITERAL_SIZE_BOUND
    ctx.VARIABLE_BOUND = clause_set.VARIABLE_BOUND
    
    return ctx

# It could be interesting to play with the counter parameter, which specifies after how many
# iterations we check for the empty clause.
def process_clause_batched (given_idx, clause_set:ClauseSet, vocab, bypass_size=None):
    
    node_to_clause = clause_set.node_to_clause_map()

    # Factorization
    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"factorize {clause_set.lits.T.size(0)}")

    num_added_clauses = torch.zeros(1, dtype=torch.long, device=clause_set.device)

    fact_S, fact_T, f_idx1, _ = batched_collect_fact_subs(given_idx, clause_set)

    if fact_S is not None:
        
        # Compute the shift
        given_node_mask = torch.isin(node_to_clause, given_idx)
        min_var = clause_set.lits.T[given_node_mask, 2].min()
        global_shift = torch.clamp(-min_var, min = 0) + 1


        succ, Sigma_F, pair_stride = compute_substitution_forest(fact_S, fact_T, global_shift, is_factoring=True)

        if succ.any():
            new_fact_set = build_new_fact_clause(clause_set, f_idx1, succ, Sigma_F, pair_stride, global_shift)
            
            if new_fact_set is not None:
                new_fact_set = easy_subsumption(new_fact_set, clause_set)
                num_added_clauses += new_fact_set.clause_sizes.size(0)
                
                if __debug__:
                    if logger.isEnabledFor(logging.INFO) and new_fact_set.num_clauses > 0:
                        logger.info("= = = = = = = = = = = =")
                        logger.info(f"new clauses from factoring {new_fact_set.num_clauses}")
                        log_first_clauses(20, new_fact_set, vocab, filter=True)
                        logger.info("= = = = = = = = = = = =")
                
                if new_fact_set.num_clauses > 0:
                    clause_set = ClauseSet.concat(clause_set, new_fact_set)
                    
    node_to_clause = clause_set.node_to_clause_map()
    # Resolution
    if __debug__:
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"resolve {given_idx.size(0)} {clause_set.lits.T.size(0)}")
            logger.debug(f"num_clauses {clause_set.num_clauses} avg clause sizes {moyenne(clause_set.clause_sizes)} avg nodes per lit {moyenne(clause_set.nodes_per_lit)}")
    
    res_L, res_R, r_g_lits, r_p_lits = batched_collect_res_subs(given_idx, clause_set)
    if res_L is not None:

        # Compute the shift
        processed_idx = torch.nonzero(clause_set.status == ClauseSet.PROCESSED).squeeze(-1)
        active_idx = torch.cat([given_idx, processed_idx])
        active_node_mask = torch.isin(node_to_clause, active_idx)
        min_var = clause_set.lits.T[active_node_mask, 2].min()
        global_shift = torch.clamp( -min_var, min = 0) + 1

        succ, Sigma_R, pair_stride = compute_substitution_forest(res_L, res_R, global_shift, is_factoring=False)

        if succ.any():
            new_clause = build_new_res_clauses(clause_set, r_g_lits, r_p_lits, succ, Sigma_R, pair_stride, global_shift)
            
            if new_clause is not None:
                new_clause = easy_subsumption(new_clause, clause_set)
                num_added_clauses += new_clause.clause_sizes.size(0)
                
                if __debug__:
                    if logger.isEnabledFor(logging.INFO) and new_clause.num_clauses > 0:
                        logger.info("= = = = = = = = = = = =")
                        logger.info(f"new clauses from resolution {new_clause.num_clauses}")
                        log_first_clauses(20, new_clause, vocab, filter=True)
                        logger.info("= = = = = = = = = = = =")
                
                if new_clause.num_clauses > 0:
                    clause_set = ClauseSet.concat(clause_set, new_clause)

    clause_set.clauses_per_step = torch.concat([clause_set.clauses_per_step, num_added_clauses])

    clause_set.status[given_idx] = ClauseSet.PROCESSED
    
    if bypass_size != None:
        # take some elements not satisfying the filters
        anti_idx = extract_given_clauses(clause_set, bypass_size, invert=True)
        if anti_idx != None:
            # and declare them to be processed
            clause_set.status[anti_idx] = ClauseSet.PROCESSED

    return clause_set

def saturate_batched(batch_size, clause_set:ClauseSet, vocab, bypass_size=None, steps=1000):

    anti_idx = extract_given_clauses(clause_set, clause_set.clause_sizes.size(0), invert=True)

    if anti_idx is not None:
        clause_set.status[anti_idx] = ClauseSet.PROCESSED

    log_first_clauses(10, clause_set, vocab)
    
    step_counter = 0
    
    while True:
        given_idx = extract_given_clauses(clause_set, batch_size)

        # If the unprocessed pool is empty we saturated the search space.
        if given_idx is None:
            if __debug__:
                if logger.isEnabledFor(logging.INFO):
                    logger.info(f"\nCompleted: Satisfiable (Search space exhausted in {step_counter} steps).")
                    log_first_clauses(500, clause_set, vocab, filter=True)
            return clause_set

        # Proceed to pick clauses to resolve
        res = process_clause_batched (given_idx, clause_set, vocab, bypass_size=bypass_size)
        step_counter += 1

        # If we generated the empty clause : torch.tensor([]) we have found a contradiciton. 
        empty_mask = res.clause_sizes == 0
        if empty_mask.any():
            empty_idx = torch.nonzero(empty_mask)[0].item()
            print("\n" + "=" * 40)
            print(f"Contradiction derived at Clause {empty_idx}")
            print("=" * 40)
            print_proof_trace(res, empty_idx, vocab)
            print("---------\n"*4)
            return res
        
        # We exceeded the number of steps. 
        if step_counter > steps:
            if __debug__:
                if logger.isEnabledFor(logging.INFO):
                    logger.info(f"\nCompleted: Stopped after {step_counter} steps (Step limit reached).")
                    log_first_clauses(500, res, vocab, filter=True)
            return res 
        
        # We didn't didn't prove SAT or UNSAT and we are within the step limits. 
        # So we run loop agin on the new clause set. 
        clause_set = res
