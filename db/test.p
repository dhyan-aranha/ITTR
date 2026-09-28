cnf(eL,axiom,~eq(X, Y)|look(X)).
cnf(e2,axiom,~eq(X, Y)|eq(Y, X)).
cnf(e3,axiom,~eq(X, Y)| ~eq(Y,Z)| eq(X,Z)).
cnf(i1,axiom,~look(m(X,Z)) | ~eq(X,Y)| eq(m(X,Z),m(Y,Z) ) ).
cnf(i2,axiom,~look(m(X,Y)) | ~eq(Y,Z)| eq(m(X,Y),m(X,Z) ) ).
cnf(aa1,axiom,~look(m(m(X,Y),Z)) | eq(m(m(X,Y),Z), m(Y,m(Z,X)))).
cnf(aab1,axiom,~look(m(Y,m(Z,X))) | look(m(m(X,Y),Z))).
cnf(lm1,axiom,~look(m(X,Y)) |look(X) ).
cnf(lm2,axiom,~look(m(X,Y)) |look(Y) ).
cnf(l_conj,axiom,look(m(m(a, b),m(c,d))) ).
cnf(aa,negated_conjecture,~eq(m(m(a, b),m(c,d)), m(m(b, a), m(d, c)))).
