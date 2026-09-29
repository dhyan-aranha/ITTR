
%--------------------------------------------------------------------------
% File     : HEN009-3 : TPTP v9.3.1. Released v1.0.0.
% Domain   : Henkin Models
% Problem  : Define X' as identity/X. Then X' = X'''
% Version  : [MOW76] axioms.
% English  :

% Refs     : [MOW76] McCharen et al. (1976), Problems and Experiments for a
% Source   : [ANL]
% Names    : HP9 [ANL]

% Status   : Unsatisfiable
% Rating   : 0.00 v9.1.0, 0.08 v9.0.0, 0.06 v8.2.0, 0.00 v8.1.0, 0.11 v7.5.0, 0.10 v7.4.0, 0.22 v7.2.0, 0.25 v7.1.0, 0.29 v7.0.0, 0.14 v6.3.0, 0.17 v6.2.0, 0.00 v6.1.0, 0.20 v6.0.0, 0.33 v5.5.0, 0.44 v5.4.0, 0.47 v5.3.0, 0.58 v5.2.0, 0.38 v5.1.0, 0.29 v4.1.0, 0.22 v4.0.1, 0.17 v3.3.0, 0.00 v3.1.0, 0.11 v2.7.0, 0.00 v2.6.0, 0.29 v2.5.0, 0.00 v2.2.1, 0.33 v2.2.0, 0.43 v2.1.0, 0.80 v2.0.0
% Syntax   : Number of clauses     :   12 (   9 unt;   0 nHn;   8 RR)
%            Number of literals    :   16 (   8 equ;   6 neg)
%            Maximal clause size   :    3 (   1 avg)
%            Maximal term depth    :    4 (   1 avg)
%            Number of predicates  :    2 (   1 usr;   0 prp; 2-2 aty)
%            Number of functors    :    7 (   7 usr;   6 con; 0-2 aty)
%            Number of variables   :   13 (   3 sgn)
% SPC      : CNF_UNS_RFO_SEQ_HRN

% Comments :
%--------------------------------------------------------------------------
%----Include Henkin model axioms for equality formulation

%--------------------------------------------------------------------------
% File     : HEN002-0 : TPTP v9.3.1. Released v1.0.0.
% Domain   : Henkin Models
% Axioms   : Henkin model axioms
% Version  : [MOW76] axioms.
% English  :

% Refs     : [MOW76] McCharen et al. (1976), Problems and Experiments for a
% Source   : [ANL]
% Names    :

% Status   : Satisfiable
% Syntax   : Number of clauses     :    7 (   4 unt;   0 nHn;   3 RR)
%            Number of literals    :   11 (   3 equ;   4 neg)
%            Maximal clause size   :    3 (   1 avg)
%            Maximal term depth    :    3 (   1 avg)
%            Number of predicates  :    2 (   1 usr;   0 prp; 2-2 aty)
%            Number of functors    :    3 (   3 usr;   2 con; 0-2 aty)
%            Number of variables   :   13 (   3 sgn)
% SPC      : CNF_SAT_RFO_EQU_NUE

% Comments :
%--------------------------------------------------------------------------
%----A0: Definition of less_equal
cnf(quotient_less_equal1,axiom,
    ( ~ less_equal(X,Y)
    | divide(X,Y) = zero ) ).

cnf(quotient_less_equal2,axiom,
    ( divide(X,Y) != zero
    | less_equal(X,Y) ) ).

%----A1: x/y <= x
cnf(quotient_smaller_than_numerator,axiom,
    less_equal(divide(X,Y),X) ).

%----A2: (x/z) / (y/z) <= (x/y) / z
cnf(quotient_property,axiom,
    less_equal(divide(divide(X,Z),divide(Y,Z)),divide(divide(X,Y),Z)) ).

%----A3: 0<=x
cnf(zero_is_smallest,axiom,
    less_equal(zero,X) ).

%----A4: x <= y and y <= x implies that x = y
cnf(less_equal_and_equal,axiom,
    ( ~ less_equal(X,Y)
    | ~ less_equal(Y,X)
    | X = Y ) ).

%----A5: x <= identity (Thus an implicative model with unit )
cnf(identity_is_largest,axiom,
    less_equal(X,identity) ).

%----Implicit in equality formulation: '/' is well defined
%--------------------------------------------------------------------------

%--------------------------------------------------------------------------
cnf(part_of_theorem,hypothesis,
    divide(identity,a) != divide(identity,divide(identity,divide(identity,a))) ).

cnf(id_divide_a_is_b,hypothesis,
    divide(identity,a) = b ).

cnf(id_divide_b_is_c,hypothesis,
    divide(identity,b) = c ).

cnf(id_divide_c_is_d,hypothesis,
    divide(identity,c) = d ).

cnf(prove_b_equals_d,negated_conjecture,
    b != d ).

%--------------------------------------------------------------------------
