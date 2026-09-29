
%--------------------------------------------------------------------------
% File     : LCL242-3 : TPTP v9.3.1. Released v2.3.0.
% Domain   : Logic Calculi (Propositional)
% Problem  : Principia Mathematica 3.3
% Version  : [WR27] axioms.
% English  :

% Refs     : [WR27]  Whitehead & Russell (1927), Principia Mathematica
% Source   : [WR27]
% Names    : Problem 3.3 [WR27]

% Status   : Unsatisfiable
% Rating   : 0.00 v9.3.0, 0.17 v9.1.0, 0.38 v9.0.0, 0.56 v8.2.0, 0.67 v8.1.0, 0.44 v7.5.0, 0.60 v7.4.0, 0.56 v7.3.0, 0.67 v7.2.0, 0.62 v7.1.0, 0.71 v6.3.0, 0.67 v6.2.0, 0.00 v6.1.0, 0.60 v6.0.0, 0.78 v5.5.0, 0.94 v5.4.0, 0.80 v5.3.0, 0.92 v5.2.0, 0.62 v5.1.0, 0.57 v4.1.0, 0.67 v4.0.1, 0.50 v4.0.0, 0.67 v3.5.0, 0.50 v3.3.0, 0.57 v3.1.0, 0.78 v2.7.0, 0.83 v2.6.0, 0.71 v2.5.0, 0.40 v2.4.0, 0.67 v2.3.0
% Syntax   : Number of clauses     :   10 (   8 unt;   0 nHn;   3 RR)
%            Number of literals    :   13 (   2 equ;   4 neg)
%            Maximal clause size   :    3 (   1 avg)
%            Maximal term depth    :    4 (   2 avg)
%            Number of predicates  :    3 (   2 usr;   0 prp; 1-2 aty)
%            Number of functors    :    7 (   7 usr;   3 con; 0-2 aty)
%            Number of variables   :   18 (   1 sgn)
% SPC      : CNF_UNS_RFO_SEQ_HRN

% Comments :
%--------------------------------------------------------------------------
%----Include axioms of propositional logic
include('Axioms/LCL004-0.ax').
include('Axioms/LCL004-1.ax').
%--------------------------------------------------------------------------
cnf(prove_this,negated_conjecture,
    ~ theorem(implies(implies(and(p,q),r),implies(p,implies(q,r)))) ).

%--------------------------------------------------------------------------
