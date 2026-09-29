
%--------------------------------------------------------------------------
% File     : BOO011-2 : TPTP v9.3.1. Bugfixed v1.2.1.
% Domain   : Boolean Algebra
% Problem  : Inverse of additive identity = Multiplicative identity
% Version  : [ANL] (equality) axioms.
% English  : The inverse of the additive identity is the multiplicative
%            identity.

% Refs     :
% Source   : [ANL]
% Names    : prob7.ver2.in [ANL]

% Status   : Unsatisfiable
% Rating   : 0.00 v7.4.0, 0.04 v7.3.0, 0.00 v7.0.0, 0.05 v6.4.0, 0.11 v6.3.0, 0.12 v6.2.0, 0.14 v6.1.0, 0.06 v6.0.0, 0.10 v5.5.0, 0.05 v5.4.0, 0.00 v2.0.0
% Syntax   : Number of clauses     :   15 (  15 unt;   0 nHn;   1 RR)
%            Number of literals    :   15 (  15 equ;   1 neg)
%            Maximal clause size   :    1 (   1 avg)
%            Maximal term depth    :    3 (   1 avg)
%            Number of predicates  :    1 (   0 usr;   0 prp; 2-2 aty)
%            Number of functors    :    5 (   5 usr;   2 con; 0-2 aty)
%            Number of variables   :   24 (   0 sgn)
% SPC      : CNF_UNS_RFO_PEQ_UEQ

% Comments :
% Bugfixes : v1.2.1 - Clause prove_inverse_of_1_is_0 fixed.
%--------------------------------------------------------------------------
%----Include boolean algebra axioms for equality formulation

%--------------------------------------------------------------------------
% File     : BOO003-0 : TPTP v9.3.1. Released v1.0.0.
% Domain   : Boolean Algebra
% Axioms   : Boolean algebra (equality) axioms
% Version  : [ANL] (equality) axioms.
% English  :

% Refs     :
% Source   : [ANL]
% Names    :

% Status   : Satisfiable
% Syntax   : Number of clauses     :   14 (  14 unt;   0 nHn;   0 RR)
%            Number of literals    :   14 (  14 equ;   0 neg)
%            Maximal clause size   :    1 (   1 avg)
%            Maximal term depth    :    3 (   2 avg)
%            Number of predicates  :    1 (   0 usr;   0 prp; 2-2 aty)
%            Number of functors    :    5 (   5 usr;   2 con; 0-2 aty)
%            Number of variables   :   24 (   0 sgn)
% SPC      : CNF_SAT_RFO_PEQ_UEQ

% Comments :
%--------------------------------------------------------------------------
cnf(commutativity_of_add,axiom,
    add(X,Y) = add(Y,X) ).

cnf(commutativity_of_multiply,axiom,
    multiply(X,Y) = multiply(Y,X) ).

cnf(distributivity1,axiom,
    add(multiply(X,Y),Z) = multiply(add(X,Z),add(Y,Z)) ).

cnf(distributivity2,axiom,
    add(X,multiply(Y,Z)) = multiply(add(X,Y),add(X,Z)) ).

cnf(distributivity3,axiom,
    multiply(add(X,Y),Z) = add(multiply(X,Z),multiply(Y,Z)) ).

cnf(distributivity4,axiom,
    multiply(X,add(Y,Z)) = add(multiply(X,Y),multiply(X,Z)) ).

cnf(additive_inverse1,axiom,
    add(X,inverse(X)) = multiplicative_identity ).

cnf(additive_inverse2,axiom,
    add(inverse(X),X) = multiplicative_identity ).

cnf(multiplicative_inverse1,axiom,
    multiply(X,inverse(X)) = additive_identity ).

cnf(multiplicative_inverse2,axiom,
    multiply(inverse(X),X) = additive_identity ).

cnf(multiplicative_id1,axiom,
    multiply(X,multiplicative_identity) = X ).

cnf(multiplicative_id2,axiom,
    multiply(multiplicative_identity,X) = X ).

cnf(additive_id1,axiom,
    add(X,additive_identity) = X ).

cnf(additive_id2,axiom,
    add(additive_identity,X) = X ).

%--------------------------------------------------------------------------

%--------------------------------------------------------------------------
cnf(prove_inverse_of_1_is_0,negated_conjecture,
    inverse(additive_identity) != multiplicative_identity ).

%--------------------------------------------------------------------------
