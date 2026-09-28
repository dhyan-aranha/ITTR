%------------------------------------------------------------------------------
% Robbins conjecture in TPTP CNF
%
% add(X,Y) = X v Y
% neg(X)   = complement of X
%------------------------------------------------------------------------------

cnf(commutativity, axiom,
    add(X,Y) = add(Y,X)
).

cnf(associativity, axiom,
    add(add(X,Y),Z) = add(X,add(Y,Z))
).

% Robbins axiom:
% ~( ~(X v Y) v ~(X v ~Y) ) = X

cnf(robbins_axiom, axiom,
    neg(
        add(
            neg(add(X,Y)),
            neg(add(X,neg(Y)))
        )
    ) = X
).

cnf(huntington_negated, negated_conjecture,
    add(
        neg(add(neg(a),neg(b))),
        neg(add(neg(a),b))
    ) != a
).
