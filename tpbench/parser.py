"""Read first-order formulas and clauses from TPTP files.

Convert formulas into clauses for a prover to refute, negating the conjecture
when one is present. Replace existential variables with new function symbols
(Skolemization), and introduce predicates to avoid producing too many clauses.
Types, higher-order logic and arithmetic are not supported.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .logic import Atom, Clause, Function, Literal, Problem, Term, Variable


class ParseError(ValueError):
    """The TPTP input is invalid or uses a feature this parser does not support."""


_TOKEN = re.compile(r"\s+|%[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\])*'|<=>|<~>|=>|<=|!=|[!?:(),.\[\]~&|=]|[A-Za-z_$][A-Za-z_0-9$]*|[0-9]+", re.S)
_BINARY = {"<=>": (1, "iff"), "<~>": (1, "xor"), "=>": (2, "implies"), "<=": (2, "reverse"), "|": (3, "or"), "&": (4, "and")}


def _tokens(text: str, source: str) -> list[str]:
    result = []
    pos = 0
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if match is None:
            raise ParseError(f"{source}: unexpected character at offset {pos}: {text[pos:pos+20]!r}")
        token = match.group()
        if not token.isspace() and not token.startswith(("%", "/*")):
            result.append(token)
        pos = match.end()
    return result


def _unquote(token: str) -> str:
    if token.startswith("'"):
        return re.sub(r"\\(.)", lambda m: m.group(1), token[1:-1])
    return token


class _Reader:
    def __init__(self, tokens: list[str], source: str):
        self.tokens = tokens
        self.source = source
        self.pos = 0

    def peek(self) -> str:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else "<EOF>"

    def take(self) -> str:
        value = self.peek()
        if value == "<EOF>":
            raise ParseError(f"{self.source}: unexpected end of input")
        self.pos += 1
        return value

    def expect(self, value: str) -> None:
        if self.take() != value:
            raise ParseError(f"{self.source}: expected {value!r} near token {self.pos}")

    def term(self) -> Term:
        name = self.take()
        if not (name[0].isalnum() or name[0] in "'$_"):
            raise ParseError(f"{self.source}: expected term, got {name!r}")
        if name[0].isupper() or name[0] == "_":
            if self.peek() == "(":
                raise ParseError(f"{self.source}: variable applied as function")
            return Variable(name)
        args = self.arguments() if self.peek() == "(" else ()
        return Function(_unquote(name), args)

    def arguments(self) -> tuple[Term, ...]:
        self.expect("(")
        args = [self.term()]
        while self.peek() == ",":
            self.take()
            args.append(self.term())
        self.expect(")")
        return tuple(args)

    def formula(self, min_precedence: int = 0):
        token = self.peek()
        if token == "~":
            self.take()
            left = ("not", self.formula(5))
        elif token in ("!", "?"):
            self.take()
            self.expect("[")
            names = [self.take()]
            while self.peek() == ",":
                self.take()
                names.append(self.take())
            self.expect("]")
            self.expect(":")
            left = ("forall" if token == "!" else "exists", tuple(names), self.formula())
        elif token == "(":
            self.take()
            left = self.formula()
            self.expect(")")
        else:
            first = self.term()
            if self.peek() in ("=", "!="):
                op = self.take()
                atom = Atom("=", (first, self.term()))
                left = atom if op == "=" else ("not", atom)
            elif isinstance(first, Function):
                if first.name == "$true" and not first.args:
                    left = True
                elif first.name == "$false" and not first.args:
                    left = False
                else:
                    left = Atom(first.name, first.args)
            else:
                raise ParseError(f"{self.source}: variable cannot be a predicate")
        while self.peek() in _BINARY and _BINARY[self.peek()][0] >= min_precedence:
            precedence, op = _BINARY[self.take()]
            right = self.formula(precedence + 1)
            left = (op, left, right)
        return left


def _free(formula, bound=frozenset()) -> set[str]:
    result = set()
    pending = [(formula, bound)]
    while pending:
        node, current_bound = pending.pop()
        if isinstance(node, Atom):
            terms = list(node.args)
            while terms:
                term = terms.pop()
                if isinstance(term, Variable):
                    if term.name not in current_bound:
                        result.add(term.name)
                else:
                    terms.extend(term.args)
        elif not isinstance(node, bool):
            if node[0] in ("forall", "exists"):
                pending.append((node[2], current_bound | frozenset(node[1])))
            else:
                pending.extend((child, current_bound) for child in node[1:])
    return result


class _Clausifier:
    def __init__(self, reserved: set[str]):
        self.reserved = reserved
        self.counter = 0

    def fresh(self, prefix: str) -> str:
        while True:
            self.counter += 1
            name = f"__tp_{prefix}_{self.counter}"
            if name not in self.reserved:
                self.reserved.add(name)
                return name

    def convert(self, formula, name: str, role: str) -> list[Clause]:
        if role == "conjecture":
            formula = ("not", formula)
        free = {var: Variable(self.fresh("v")) for var in sorted(_free(formula))}

        def term(t: Term, env: dict[str, Term]) -> Term:
            if isinstance(t, Variable):
                return env[t.name]
            return Function(t.name, tuple(term(arg, env) for arg in t.args))

        # Give each distinct formula a number based on its immediate children.
        # This avoids repeatedly hashing entire nested formulas.
        node_ids = {}
        node_refs = {}  # Keep formula objects alive so Python cannot reuse their IDs.
        signatures = {}

        def formula_id(root):
            pending = [(root, False)]
            while pending:
                node, ready = pending.pop()
                identity = id(node)
                if identity in node_ids:
                    continue
                node_refs[identity] = node
                if isinstance(node, (Atom, bool)):
                    signature = (type(node), node)
                elif not ready:
                    pending.append((node, True))
                    children = node[2:] if node[0] in ("forall", "exists") else node[1:]
                    pending.extend((child, False) for child in reversed(children))
                    continue
                elif node[0] in ("forall", "exists"):
                    signature = (node[0], node[1], node_ids[id(node[2])])
                else:
                    signature = (node[0], *(node_ids[id(child)] for child in node[1:]))
                node_ids[identity] = signatures.setdefault(signature, len(signatures))
            return node_ids[id(root)]

        cache = {}

        def key(node, sign, env, universals):
            return (formula_id(node), sign, tuple(sorted(env.items())), universals)

        # Use a stack instead of recursive calls for long formulas. Process
        # children before their parents and introduce names from left to right.
        universals = tuple(free.values())
        root_key = key(formula, True, free, universals)
        pending = [("visit", formula, True, free, universals)]
        while pending:
            task = pending.pop()
            if task[0] == "alias":
                _, parent_key, child_key = task
                cache[parent_key] = cache[child_key]
                continue
            if task[0] == "join":
                _, parent_key, connective, left_key, right_key = task
                cache[parent_key] = (connective, cache[left_key], cache[right_key])
                continue
            _, node, sign, env, universals = task
            node_key = key(node, sign, env, universals)
            if node_key in cache:
                continue
            if isinstance(node, bool):
                cache[node_key] = node if sign else not node
                continue
            if isinstance(node, Atom):
                cache[node_key] = Literal(Atom(node.name, tuple(term(t, env) for t in node.args)), sign)
                continue
            op = node[0]
            child_env, child_universals, child_sign = env, universals, sign
            if op == "not":
                child, child_sign = node[1], not sign
            elif op in ("forall", "exists"):
                universal = (op == "forall") == sign
                child_env = env.copy()
                current = list(universals)
                for var in node[1]:
                    if universal:
                        value = Variable(self.fresh("v"))
                        current.append(value)
                    else:
                        value = Function(self.fresh("sk"), tuple(current))
                    child_env[var] = value
                child, child_universals = node[2], tuple(current)
            elif op == "implies":
                child = ("or", ("not", node[1]), node[2])
            elif op == "reverse":
                child = ("or", node[1], ("not", node[2]))
            elif op == "iff":
                a, b = node[1:]
                child = ("and", ("or", ("not", a), b), ("or", ("not", b), a))
            elif op == "xor":
                child = ("not", ("iff", node[1], node[2]))
            else:
                a, b = node[1:]
                connective = op if sign else ("and" if op == "or" else "or")
                pending.append(("join", node_key, connective,
                                key(a, sign, env, universals), key(b, sign, env, universals)))
                pending.append(("visit", b, sign, env, universals))
                pending.append(("visit", a, sign, env, universals))
                continue
            child_key = key(child, child_sign, child_env, child_universals)
            pending.append(("alias", node_key, child_key))
            pending.append(("visit", child, child_sign, child_env, child_universals))

        tree = cache[root_key]
        clauses: list[Clause] = []

        def add(literals):
            # Drop false literals. Skip clauses containing true or both a
            # literal and its negation, since they are always satisfied.
            if True in literals:
                return
            unique = dict.fromkeys(x for x in literals if x is not False)
            items = tuple(unique)
            if any(Literal(x.atom, not x.positive) in unique for x in items):
                return
            clauses.append(Clause(items, name, role))

        def negate(value):
            if isinstance(value, bool):
                return not value
            return Literal(value.atom, not value.positive)

        def encode(root):
            definitions = {}
            variable_sets = {}
            pending = [(root, False)]
            while pending:
                node, ready = pending.pop()
                identity = id(node)
                if identity in definitions:
                    continue
                if isinstance(node, (bool, Literal)):
                    found = set()
                    terms = [] if isinstance(node, bool) else list(node.atom.args)
                    while terms:
                        value = terms.pop()
                        if isinstance(value, Variable):
                            found.add(value)
                        else:
                            terms.extend(value.args)
                    definitions[identity] = node
                    variable_sets[identity] = found
                    continue
                if not ready:
                    pending.append((node, True))
                    pending.append((node[2], False))
                    pending.append((node[1], False))
                    continue
                left, right = id(node[1]), id(node[2])
                a, b = definitions[left], definitions[right]
                found = variable_sets[left] | variable_sets[right]
                args = tuple(sorted(found, key=lambda v: v.name))
                p = Literal(Atom(self.fresh("def"), args))
                definitions[identity] = p
                variable_sets[identity] = found
                if node[0] == "and":
                    add((negate(p), a))
                    add((negate(p), b))
                    add((p, negate(a), negate(b)))
                else:
                    add((negate(p), a, b))
                    add((p, negate(a)))
                    add((p, negate(b)))
            return definitions[id(root)]

        # If the input is already a clause, keep its literal names and order
        # rather than introducing extra predicates.
        def disjunction(root):
            literals = []
            pending = [root]
            while pending:
                node = pending.pop()
                if isinstance(node, (bool, Literal)):
                    literals.append(node)
                elif node[0] == "or":
                    pending.extend((node[2], node[1]))
                else:
                    return None
            return tuple(literals)

        direct = disjunction(tree)
        if direct is not None:
            add(direct)
        else:
            add((encode(tree),))
        return clauses


def load_problem(path: str | Path, *, equality_axioms: bool = False) -> Problem:
    """Read a TPTP file and its included files, and return clauses for refutation.

    Look for included files beside the file that includes them, then in the
    directory named by the TPTP environment variable. An include's selection
    list filters named statements in that file. Nested includes are processed
    separately, using their own selection lists.
    Invalid formulas and unsupported TPTP formats raise ParseError.
    Normally, the framework adds equality axioms when the prover needs them.
    Set equality_axioms=True to add them here instead; the returned problem is
    marked so they will not be added a second time.
    """
    root = Path(path).resolve()
    entries = []
    reserved: set[str] = set()

    def collect(file: Path, active: frozenset[Path], selection: set[str] | None = None):
        file = file.resolve()
        if file in active:
            raise ParseError(f"cyclic include: {file}")
        try:
            text = file.read_text(encoding="utf-8")
        except OSError as exc:
            raise ParseError(f"cannot read {file}: {exc}") from exc
        tokens = _tokens(text, str(file))
        reserved.update(_unquote(t) for t in tokens if t and (t[0].isalnum() or t[0] in "'$_"))
        reader = _Reader(tokens, str(file))
        while reader.peek() != "<EOF>":
            kind = reader.take()
            reader.expect("(")
            if kind == "include":
                target = _unquote(reader.take())
                selected = None
                if reader.peek() == ",":
                    reader.take()
                    reader.expect("[")
                    selected = set()
                    while reader.peek() != "]":
                        selected.add(_unquote(reader.take()))
                        if reader.peek() != "]":
                            reader.expect(",")
                    reader.expect("]")
                reader.expect(")")
                reader.expect(".")
                location = file.parent / target
                if not location.is_file() and os.environ.get("TPTP"):
                    location = Path(os.environ["TPTP"]) / target
                collect(location, active | {file}, selected)
            elif kind in ("fof", "cnf"):
                name = _unquote(reader.take())
                reader.expect(",")
                role = reader.take()
                reader.expect(",")
                formula = reader.formula()
                # Skip optional source and extra-information annotations;
                # they describe the formula but do not change its meaning.
                if reader.peek() == ",":
                    reader.take()
                    depth = 0
                    while reader.peek() != "<EOF>":
                        token = reader.peek()
                        if token == ")" and depth == 0:
                            break
                        token = reader.take()
                        if token in ("(", "["):
                            depth += 1
                        elif token in (")", "]"):
                            depth -= 1
                reader.expect(")")
                reader.expect(".")
                if selection is None or name in selection:
                    entries.append((formula, name, role))
            else:
                raise ParseError(f"{file}: unsupported statement type {kind!r}")

    collect(root, frozenset())
    if sum(role == "conjecture" for _, _, role in entries) > 1:
        raise ParseError("multiple conjectures require separate refutation tasks")
    converter = _Clausifier(reserved)
    clauses = tuple(clause for formula, name, role in entries
                    for clause in converter.convert(formula, name, role))
    result = Problem(clauses, str(root))
    return result.with_equality_axioms() if equality_axioms else result
