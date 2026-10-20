
%--------------------------------------------------------------------------
% File     : MGT053-1 : TPTP v9.3.1. Released v2.4.0.
% Domain   : Management (Organisation Theory)
% Problem  : The dissimilarity relation is symmetric
% Version  : [Han98] axioms.
% English  :

% Refs     : [Kam00] Kamps (2000), Email to G. Sutcliffe
%          : [CH00]  Carroll & Hannan (2000), The Demography of Corporation
%          : [Han98] Hannan (1998), Rethinking Age Dependence in Organizati
% Source   : [TPTP]
% Names    :

% Status   : Unsatisfiable
% Rating   : 0.00 v4.0.1, 0.20 v3.7.0, 0.00 v2.4.0
% Syntax   : Number of clauses     :   22 (   0 unt;   9 nHn;  17 RR)
%            Number of literals    :   58 (   5 equ;  29 neg)
%            Maximal clause size   :    4 (   2 avg)
%            Maximal term depth    :    1 (   1 avg)
%            Number of predicates  :    8 (   7 usr;   0 prp; 1-3 aty)
%            Number of functors    :    3 (   3 usr;   3 con; 0-0 aty)
%            Number of variables   :   44 (   4 sgn)
% SPC      : CNF_UNS_EPR_SEQ_NHN

% Comments : See MGT042+1.p for the mnemonic names.
%          : Created with tptp2X -f tptp -t clausify:otter MGT053+1.p
%--------------------------------------------------------------------------

%--------------------------------------------------------------------------
% File     : MGT001-0 : TPTP v9.3.1. Released v2.4.0.
% Domain   : Management (Organisation Theory)
% Axioms   : Inequalities.
% Version  : [Han98] axioms.
% English  :

% Refs     : [Kam00] Kamps (2000), Email to G. Sutcliffe
%            [CH00]  Carroll & Hannan (2000), The Demography of Corporation
%            [Han98] Hannan (1998), Rethinking Age Dependence in Organizati
% Source   : [Kam00]
% Names    :

% Status   : Satisfiable
% Syntax   : Number of clauses     :   11 (   0 unt;   3 nHn;  10 RR)
%            Number of literals    :   26 (   5 equ;  12 neg)
%            Maximal clause size   :    3 (   2 avg)
%            Maximal term depth    :    1 (   1 avg)
%            Number of predicates  :    5 (   4 usr;   0 prp; 2-2 aty)
%            Number of functors    :    0 (   0 usr;   0 con; --- aty)
%            Number of variables   :   23 (   0 sgn)
% SPC      : CNF_SAT_EPR_EQU_NUE

% Comments : Created with tptp2X -f tptp -t clausify:otter MGT001+0.ax
%--------------------------------------------------------------------------
cnf(definition_smaller_or_equal_1,axiom,
    ( ~ smaller_or_equal(A,B)
    | smaller(A,B)
    | A = B ) ).

cnf(definition_smaller_or_equal_2,axiom,
    ( ~ smaller(A,B)
    | smaller_or_equal(A,B) ) ).

cnf(definition_smaller_or_equal_3,axiom,
    ( A != B
    | smaller_or_equal(A,B) ) ).

cnf(definition_greater_or_equal_4,axiom,
    ( ~ greater_or_equal(A,B)
    | greater(A,B)
    | A = B ) ).

cnf(definition_greater_or_equal_5,axiom,
    ( ~ greater(A,B)
    | greater_or_equal(A,B) ) ).

cnf(definition_greater_or_equal_6,axiom,
    ( A != B
    | greater_or_equal(A,B) ) ).

cnf(definition_smaller_7,axiom,
    ( ~ smaller(A,B)
    | greater(B,A) ) ).

cnf(definition_smaller_8,axiom,
    ( ~ greater(A,B)
    | smaller(B,A) ) ).

cnf(meaning_postulate_greater_strict_9,axiom,
    ( ~ greater(A,B)
    | ~ greater(B,A) ) ).

cnf(meaning_postulate_greater_transitive_10,axiom,
    ( ~ greater(A,B)
    | ~ greater(B,C)
    | greater(A,C) ) ).

cnf(meaning_postulate_greater_comparable_11,axiom,
    ( smaller(A,B)
    | A = B
    | greater(A,B) ) ).

%--------------------------------------------------------------------------

%--------------------------------------------------------------------------
cnf(definition_2_29,axiom,
    ( ~ dissimilar(A,B,C)
    | organization(A) ) ).

cnf(definition_2_30,axiom,
    ( ~ dissimilar(A,B,C)
    | is_aligned(A,B)
    | is_aligned(A,C) ) ).

cnf(definition_2_31,axiom,
    ( ~ dissimilar(A,B,C)
    | ~ is_aligned(A,B)
    | ~ is_aligned(A,C) ) ).

cnf(definition_2_32,axiom,
    ( ~ organization(A)
    | ~ is_aligned(A,B)
    | is_aligned(A,B)
    | dissimilar(A,B,C) ) ).

cnf(definition_2_33,axiom,
    ( ~ organization(A)
    | ~ is_aligned(A,B)
    | is_aligned(A,C)
    | dissimilar(A,B,C) ) ).

cnf(definition_2_34,axiom,
    ( ~ organization(A)
    | ~ is_aligned(A,B)
    | is_aligned(A,C)
    | dissimilar(A,C,B) ) ).

cnf(definition_2_35,axiom,
    ( ~ organization(A)
    | ~ is_aligned(A,B)
    | is_aligned(A,B)
    | dissimilar(A,C,B) ) ).

cnf(lemma_7_36,negated_conjecture,
    ( dissimilar(sk1,sk2,sk3)
    | dissimilar(sk1,sk3,sk2) ) ).

cnf(lemma_7_37,negated_conjecture,
    ( dissimilar(sk1,sk2,sk3)
    | ~ dissimilar(sk1,sk2,sk3) ) ).

cnf(lemma_7_38,negated_conjecture,
    ( ~ dissimilar(sk1,sk3,sk2)
    | dissimilar(sk1,sk3,sk2) ) ).

cnf(lemma_7_39,negated_conjecture,
    ( ~ dissimilar(sk1,sk3,sk2)
    | ~ dissimilar(sk1,sk2,sk3) ) ).

%--------------------------------------------------------------------------
