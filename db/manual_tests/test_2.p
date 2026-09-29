cnf(eL,axiom,X != Y|look(X)).
cnf(i1,axiom,~look(m(X,Z)) | X != Y | m(X,Z) = m(Y,Z) ).
cnf(i2,axiom,~look(m(X,Y)) | Y != Z | m(X,Y) = m(X,Z) ).
cnf(aa1,axiom,~look(m(m(X,Y),Z)) | m(m(X,Y),Z) = m(Y,m(Z,X))).
cnf(aab1,axiom,~look(m(Y,m(Z,X))) | look(m(m(X,Y),Z))).
cnf(lm1,axiom,~look(m(X,Y)) | look(X) ).
cnf(lm2,axiom,~look(m(X,Y)) | look(Y) ).
cnf(l_conj,axiom,look(m(m(a, b),m(c,d))) ).
cnf(aa,negated_conjecture, m(m(a, b),m(c,d)) != m(m(b, a), m(d, c))).
