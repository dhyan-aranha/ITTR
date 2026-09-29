
%--------------------------------------------------------------------------
% File     : FLD061-2 : TPTP v9.3.1. Bugfixed v2.1.0.
% Domain   : Field Theory (Ordered fields)
% Problem  : The resulting inequality of a summation of two inequalities
% Version  : [Dra93] axioms : Especial.
%            Theorem formulation : Relational with glxx axiom set.
% English  :

% Refs     : [Dra93] Draeger (1993), Anwendung des Theorembeweisers SETHEO
% Source   : [Dra93]
% Names    :

% Status   : Unsatisfiable
% Rating   : 0.00 v9.3.0, 0.31 v9.1.0, 0.27 v9.0.0, 0.25 v8.2.0, 0.29 v7.5.0, 0.33 v7.1.0, 0.67 v7.0.0, 0.62 v6.3.0, 0.43 v6.2.0, 0.22 v6.1.0, 0.29 v5.5.0, 0.38 v5.4.0, 0.40 v5.2.0, 0.30 v5.1.0, 0.36 v5.0.0, 0.43 v4.1.0, 0.25 v4.0.1, 0.40 v4.0.0, 0.43 v3.7.0, 0.57 v3.5.0, 0.43 v3.4.0, 0.25 v3.3.0, 0.33 v2.7.0, 0.12 v2.6.0, 0.33 v2.5.0, 0.40 v2.4.0, 0.80 v2.3.0, 0.67 v2.2.1, 1.00 v2.1.0
% Syntax   : Number of clauses     :   38 (  14 unt;   3 nHn;  38 RR)
%            Number of literals    :   84 (   0 equ;  45 neg)
%            Maximal clause size   :    4 (   2 avg)
%            Maximal term depth    :    3 (   1 avg)
%            Number of predicates  :    3 (   3 usr;   0 prp; 1-2 aty)
%            Number of functors    :   12 (  12 usr;   8 con; 0-2 aty)
%            Number of variables   :   50 (   0 sgn)
% SPC      : CNF_UNS_RFO_NEQ_NHN

% Comments :
% Bugfixes : v2.1.0 - Bugfix in FLD001-0.ax
%--------------------------------------------------------------------------

%--------------------------------------------------------------------------
% File     : FLD001-0 : TPTP v9.3.1. Released .0.
% Domain   : Field Theory (Ordered fields)
% Axioms   : Ordered field axioms (axiom formulation glxx)
% Version  : [Dra93] axioms : Especial.
% English  :

% Refs     : [Dra93] Draeger (1993), Anwendung des Theorembeweisers SETHEO
% Source   : [Dra93]
% Names    :

% Status   : Satisfiable
% Syntax   : Number of clauses     :   27 (   3 unt;   3 nHn;  27 RR)
%            Number of literals    :   73 (   0 equ;  44 neg)
%            Maximal clause size   :    4 (   2 avg)
%            Maximal term depth    :    3 (   1 avg)
%            Number of predicates  :    3 (   3 usr;   0 prp; 1-2 aty)
%            Number of functors    :    6 (   6 usr;   2 con; 0-2 aty)
%            Number of variables   :   50 (   0 sgn)
% SPC      : CNF_SAT_RFO_NEQ

% Comments : The missing equality axioms can be derived.
%          : Currently it is unknown if this axiomatization is complete.
%            It is definitely tuned for SETHEO.
% Bugfixes : .0 - Added different_identities clause.
%--------------------------------------------------------------------------
cnf(associativity_addition,axiom,
    ( equalish(add(X,add(Y,Z)),add(add(X,Y),Z))
    | ~ defined(X)
    | ~ defined(Y)
    | ~ defined(Z) ) ).

cnf(existence_of_identity_addition,axiom,
    ( equalish(add(additive_identity,X),X)
    | ~ defined(X) ) ).

cnf(existence_of_inverse_addition,axiom,
    ( equalish(add(X,additive_inverse(X)),additive_identity)
    | ~ defined(X) ) ).

cnf(commutativity_addition,axiom,
    ( equalish(add(X,Y),add(Y,X))
    | ~ defined(X)
    | ~ defined(Y) ) ).

cnf(associativity_multiplication,axiom,
    ( equalish(multiply(X,multiply(Y,Z)),multiply(multiply(X,Y),Z))
    | ~ defined(X)
    | ~ defined(Y)
    | ~ defined(Z) ) ).

cnf(existence_of_identity_multiplication,axiom,
    ( equalish(multiply(multiplicative_identity,X),X)
    | ~ defined(X) ) ).

cnf(existence_of_inverse_multiplication,axiom,
    ( equalish(multiply(X,multiplicative_inverse(X)),multiplicative_identity)
    | ~ defined(X)
    | equalish(X,additive_identity) ) ).

cnf(commutativity_multiplication,axiom,
    ( equalish(multiply(X,Y),multiply(Y,X))
    | ~ defined(X)
    | ~ defined(Y) ) ).

cnf(distributivity,axiom,
    ( equalish(add(multiply(X,Z),multiply(Y,Z)),multiply(add(X,Y),Z))
    | ~ defined(X)
    | ~ defined(Y)
    | ~ defined(Z) ) ).

cnf(well_definedness_of_addition,axiom,
    ( defined(add(X,Y))
    | ~ defined(X)
    | ~ defined(Y) ) ).

cnf(well_definedness_of_additive_identity,axiom,
    defined(additive_identity) ).

cnf(well_definedness_of_additive_inverse,axiom,
    ( defined(additive_inverse(X))
    | ~ defined(X) ) ).

cnf(well_definedness_of_multiplication,axiom,
    ( defined(multiply(X,Y))
    | ~ defined(X)
    | ~ defined(Y) ) ).

cnf(well_definedness_of_multiplicative_identity,axiom,
    defined(multiplicative_identity) ).

cnf(well_definedness_of_multiplicative_inverse,axiom,
    ( defined(multiplicative_inverse(X))
    | ~ defined(X)
    | equalish(X,additive_identity) ) ).

cnf(antisymmetry_of_order_relation,axiom,
    ( equalish(X,Y)
    | ~ less_or_equal(X,Y)
    | ~ less_or_equal(Y,X) ) ).

cnf(transitivity_of_order_relation,axiom,
    ( less_or_equal(X,Z)
    | ~ less_or_equal(X,Y)
    | ~ less_or_equal(Y,Z) ) ).

cnf(totality_of_order_relation,axiom,
    ( less_or_equal(X,Y)
    | less_or_equal(Y,X)
    | ~ defined(X)
    | ~ defined(Y) ) ).

cnf(compatibility_of_order_relation_and_addition,axiom,
    ( less_or_equal(add(X,Z),add(Y,Z))
    | ~ defined(Z)
    | ~ less_or_equal(X,Y) ) ).

cnf(compatibility_of_order_relation_and_multiplication,axiom,
    ( less_or_equal(additive_identity,multiply(Y,Z))
    | ~ less_or_equal(additive_identity,Y)
    | ~ less_or_equal(additive_identity,Z) ) ).

cnf(reflexivity_of_equality,axiom,
    ( equalish(X,X)
    | ~ defined(X) ) ).

cnf(symmetry_of_equality,axiom,
    ( equalish(X,Y)
    | ~ equalish(Y,X) ) ).

cnf(transitivity_of_equality,axiom,
    ( equalish(X,Z)
    | ~ equalish(X,Y)
    | ~ equalish(Y,Z) ) ).

cnf(compatibility_of_equality_and_addition,axiom,
    ( equalish(add(X,Z),add(Y,Z))
    | ~ defined(Z)
    | ~ equalish(X,Y) ) ).

cnf(compatibility_of_equality_and_multiplication,axiom,
    ( equalish(multiply(X,Z),multiply(Y,Z))
    | ~ defined(Z)
    | ~ equalish(X,Y) ) ).

cnf(compatibility_of_equality_and_order_relation,axiom,
    ( less_or_equal(Y,Z)
    | ~ less_or_equal(X,Z)
    | ~ equalish(X,Y) ) ).

cnf(different_identities,axiom,
    ~ equalish(additive_identity,multiplicative_identity) ).

%--------------------------------------------------------------------------

%--------------------------------------------------------------------------
cnf(a_is_defined,hypothesis,
    defined(a) ).

cnf(b_is_defined,hypothesis,
    defined(b) ).

cnf(c_is_defined,hypothesis,
    defined(c) ).

cnf(d_is_defined,hypothesis,
    defined(d) ).

cnf(u_is_defined,hypothesis,
    defined(u) ).

cnf(v_is_defined,hypothesis,
    defined(v) ).

cnf(add_equals_u_7,negated_conjecture,
    equalish(add(a,c),u) ).

cnf(add_equals_v_8,negated_conjecture,
    equalish(add(d,b),v) ).

cnf(less_or_equal_9,negated_conjecture,
    less_or_equal(a,b) ).

cnf(less_or_equal_10,negated_conjecture,
    less_or_equal(c,d) ).

cnf(not_less_or_equal_11,negated_conjecture,
    ~ less_or_equal(u,v) ).

%--------------------------------------------------------------------------
