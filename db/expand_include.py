#!/usr/bin/env python3

# This script expands the "include" statements in .p files

import html
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from html.parser import HTMLParser
from pathlib import Path, PurePosixPath


SEE_TPTP = "https://tptp.org/cgi-bin/SeeTPTP"
CACHE_DIR = Path(".tptp_axiom_cache")
LOCAL_TPTP = os.environ.get("TPTP")


INCLUDE_RE = re.compile(
    r"""^include\s*\(\s*
        ['"]([^'"]+)['"]
        \s*
        (?:,\s*\[(.*?)\]\s*)?
        \)\s*\.\s*$
    """,
    re.IGNORECASE | re.DOTALL | re.VERBOSE,
)

ANNOTATED_RE = re.compile(
    r"^([A-Za-z][A-Za-z0-9_]*)\s*\(",
    re.DOTALL,
)

NAME_RE = re.compile(
    r"""^[A-Za-z][A-Za-z0-9_]*\s*\(\s*
        ('(?:\\.|[^'])*'|[A-Za-z0-9_$]+)
        \s*,
    """,
    re.DOTALL | re.VERBOSE,
)


# ---------------------------------------------------------------------------
# Comment handling
# ---------------------------------------------------------------------------

def strip_comments(text):
    """
    Return a copy of text with comments removed.

    IMPORTANT:
    This is ONLY used internally for parsing/validation.
    The actual output file retains its comments.
    """
    out = []

    i = 0
    quote = None

    while i < len(text):
        c = text[i]

        if quote is not None:
            out.append(c)

            if c == "\\" and i + 1 < len(text):
                i += 1
                out.append(text[i])

            elif c == quote:
                quote = None

            i += 1
            continue

        if c in ("'", '"'):
            quote = c
            out.append(c)
            i += 1
            continue

        # TPTP line comment
        if c == "%":
            while i < len(text) and text[i] != "\n":
                i += 1

            if i < len(text):
                # Keep the newline so line structure is not collapsed.
                out.append("\n")
                i += 1

            continue

        # TPTP block comment
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)

            if end == -1:
                raise RuntimeError(
                    "unterminated /* ... */ comment"
                )

            out.append(" ")
            i = end + 2
            continue

        out.append(c)
        i += 1

    return "".join(out)


def extract_comments(text):
    """
    Extract comments appearing inside a statement.

    This is mainly relevant in the unusual case of:

        include(
            /* comment */
            'Axioms/foo.ax'
        ).

    We preserve such comments even though the include statement itself
    is being replaced.
    """
    comments = []

    i = 0
    quote = None

    while i < len(text):
        c = text[i]

        if quote is not None:
            if c == "\\" and i + 1 < len(text):
                i += 2
                continue

            if c == quote:
                quote = None

            i += 1
            continue

        if c in ("'", '"'):
            quote = c
            i += 1
            continue

        if c == "%":
            end = text.find("\n", i)

            if end == -1:
                comments.append(text[i:])
                break

            comments.append(text[i:end + 1])
            i = end + 1
            continue

        if text.startswith("/*", i):
            end = text.find("*/", i + 2)

            if end == -1:
                raise RuntimeError(
                    "unterminated /* ... */ comment"
                )

            comments.append(text[i:end + 2])
            i = end + 2
            continue

        i += 1

    return "".join(comments)


def leading_trivia_end(text):
    """
    Return the position where leading whitespace/comments end.

    For example:

        % hello
        /* world */
        include(...).

    returns the position immediately before 'include'.

    This lets us replace include(...) without losing comments before it.
    """
    i = 0

    while True:
        before = i

        while i < len(text) and text[i].isspace():
            i += 1

        if i < len(text) and text[i] == "%":
            end = text.find("\n", i)

            if end == -1:
                return len(text)

            i = end + 1
            continue

        if text.startswith("/*", i):
            end = text.find("*/", i + 2)

            if end == -1:
                raise RuntimeError(
                    "unterminated /* ... */ comment"
                )

            i = end + 2
            continue

        if i == before:
            return i


# ---------------------------------------------------------------------------
# Split TPTP into top-level statements
# ---------------------------------------------------------------------------

def iter_top_level_chunks(text):
    """
    Yield top-level TPTP statements, preserving the original text.

    Comments and whitespace preceding a statement remain attached to it.

    A statement ends at a '.' occurring outside:
      - parentheses
      - brackets
      - quoted strings
      - comments
    """
    start = 0
    i = 0

    paren = 0
    bracket = 0
    quote = None

    while i < len(text):
        c = text[i]

        # Quoted string / atom
        if quote is not None:
            if c == "\\" and i + 1 < len(text):
                i += 2
                continue

            if c == quote:
                quote = None

            i += 1
            continue

        if c in ("'", '"'):
            quote = c
            i += 1
            continue

        # % comment
        if c == "%":
            end = text.find("\n", i)

            if end == -1:
                i = len(text)
            else:
                i = end + 1

            continue

        # /* ... */ comment
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)

            if end == -1:
                raise RuntimeError(
                    "unterminated /* ... */ comment"
                )

            i = end + 2
            continue

        if c == "(":
            paren += 1

        elif c == ")":
            paren -= 1

            if paren < 0:
                raise RuntimeError(
                    "unbalanced ')' in TPTP input"
                )

        elif c == "[":
            bracket += 1

        elif c == "]":
            bracket -= 1

            if bracket < 0:
                raise RuntimeError(
                    "unbalanced ']' in TPTP input"
                )

        elif (
            c == "."
            and paren == 0
            and bracket == 0
        ):
            yield text[start:i + 1]
            start = i + 1

        i += 1

    if quote is not None:
        raise RuntimeError(
            "unterminated quoted string in TPTP input"
        )

    if paren != 0 or bracket != 0:
        raise RuntimeError(
            "unbalanced parentheses/brackets in TPTP input"
        )

    # Preserve trailing comments/whitespace.
    if start < len(text):
        yield text[start:]


# ---------------------------------------------------------------------------
# TPTP web response handling
# ---------------------------------------------------------------------------

class PreExtractor(HTMLParser):
    """
    Extract <pre> blocks from SeeTPTP's HTML output.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)

        self.depth = 0
        self.current = []
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()

        if tag == "pre":
            self.depth += 1

            if self.depth == 1:
                self.current = []

        elif self.depth and tag == "br":
            self.current.append("\n")

    def handle_endtag(self, tag):
        if tag.lower() == "pre" and self.depth:
            self.depth -= 1

            if self.depth == 0:
                self.blocks.append(
                    "".join(self.current)
                )

    def handle_data(self, data):
        if self.depth:
            self.current.append(data)


def tptp_statement_score(text):
    """
    Count how many lines look like TPTP statements.

    Used only to locate the actual source inside an HTML page.
    """
    clean = strip_comments(text)

    return len(
        re.findall(
            r"""(?mix)
            ^\s*
            (?:
                include |
                cnf |
                fof |
                tff |
                thf |
                tcf |
                tpi |
                dhf |
                txf |
                nhf |
                nxf
            )
            \s*\(
            """,
            clean,
        )
    )


def extract_tptp_response(body, content_type):
    """
    Convert the SeeTPTP HTTP response into the actual TPTP source.
    """
    text = body.decode(
        "utf-8",
        errors="replace",
    )

    # If the server gives us raw TPTP, use it directly.
    if (
        "html" not in (content_type or "").lower()
        and tptp_statement_score(text) > 0
    ):
        return text

    # Usually SeeTPTP gives us HTML containing a <pre> block.
    parser = PreExtractor()
    parser.feed(text)

    candidates = [
        (tptp_statement_score(block), block)
        for block in parser.blocks
    ]

    candidates = [
        item
        for item in candidates
        if item[0] > 0
    ]

    if candidates:
        # Pick the <pre> block containing the most TPTP statements.
        candidates.sort(
            key=lambda item: item[0],
            reverse=True,
        )

        return candidates[0][1]

    # Fallback if the website HTML layout changes.
    plain = re.sub(
        r"(?is)<script\b.*?</script>|<style\b.*?</style>",
        "",
        text,
    )

    plain = re.sub(
        r"(?i)<br\s*/?>",
        "\n",
        plain,
    )

    plain = html.unescape(
        re.sub(
            r"(?s)<[^>]+>",
            "",
            plain,
        )
    )

    if tptp_statement_score(plain) > 0:
        return plain

    raise RuntimeError(
        "TPTP returned a page, but no TPTP source "
        "could be extracted"
    )


# ---------------------------------------------------------------------------
# Download / resolve included files
# ---------------------------------------------------------------------------

def normalize_include_path(filename):
    p = PurePosixPath(filename)

    if (
        p.is_absolute()
        or not p.parts
        or ".." in p.parts
    ):
        raise RuntimeError(
            f"unsafe include path: {filename!r}"
        )

    return str(p)


def fetch_tptp_file(filename):
    """
    Resolve an included TPTP file.

    Order:

      1. Local $TPTP installation
      2. Local cache
      3. https://tptp.org/cgi-bin/SeeTPTP
    """
    filename = normalize_include_path(filename)

    # --------------------------------------------------------
    # 1. Local TPTP installation
    # --------------------------------------------------------

    if LOCAL_TPTP:
        local = Path(LOCAL_TPTP).joinpath(
            *PurePosixPath(filename).parts
        )

        if local.is_file():
            print(f"  using local {local}")

            return local.read_text(
                encoding="utf-8",
                errors="replace",
            )

    # --------------------------------------------------------
    # 2. Cache
    # --------------------------------------------------------

    cached = CACHE_DIR.joinpath(
        *PurePosixPath(filename).parts
    )

    if cached.is_file():
        print(f"  using cached {filename}")

        return cached.read_text(
            encoding="utf-8",
            errors="replace",
        )

    # --------------------------------------------------------
    # 3. Remote TPTP
    # --------------------------------------------------------

    parts = PurePosixPath(filename).parts

    if (
        len(parts) != 2
        or parts[0] != "Axioms"
    ):
        raise RuntimeError(
            f"cannot resolve remote include {filename!r}; "
            "expected Axioms/<file>.ax"
        )

    query = urllib.parse.urlencode({
        "Category": "Axioms",
        "File": parts[1],
    })

    url = SEE_TPTP + "?" + query

    print(f"  downloading {url}")

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent":
                "Mozilla/5.0 (TPTP CNF include expander)",
            "Accept":
                "text/html,text/plain;q=0.9,*/*;q=0.1",
        },
    )

    last_error = None

    # Retry once for transient network/server errors.
    for attempt in range(2):
        try:
            with urllib.request.urlopen(
                request,
                timeout=30,
            ) as response:

                body = response.read()

                content_type = response.headers.get(
                    "Content-Type",
                    "",
                )

            source = extract_tptp_response(
                body,
                content_type,
            )

            if tptp_statement_score(source) == 0:
                raise RuntimeError(
                    f"downloaded data for {filename} "
                    "does not look like TPTP"
                )

            cached.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            cached.write_text(
                source,
                encoding="utf-8",
            )

            return source

        except (
            urllib.error.URLError,
            urllib.error.HTTPError,
            TimeoutError,
            RuntimeError,
        ) as e:

            last_error = e

            if attempt == 0:
                time.sleep(1)

    raise RuntimeError(
        f"could not retrieve {filename}: {last_error}"
    )


# ---------------------------------------------------------------------------
# include(..., [name1,name2,...]) handling
# ---------------------------------------------------------------------------

def parse_selection(selection):
    """
    Parse:

        foo,bar,'strange name'

    into a set of formula names.
    """
    names = []
    buf = []

    quote = None
    i = 0

    while i < len(selection):
        c = selection[i]

        if quote is not None:
            buf.append(c)

            if c == "\\" and i + 1 < len(selection):
                i += 1
                buf.append(selection[i])

            elif c == quote:
                quote = None

        elif c in ("'", '"'):
            quote = c
            buf.append(c)

        elif c == ",":
            value = "".join(buf).strip()

            if value:
                names.append(value)

            buf = []

        else:
            buf.append(c)

        i += 1

    value = "".join(buf).strip()

    if value:
        names.append(value)

    return set(names)


def formula_name(clean_statement):
    """
    Example:

        cnf(foo,axiom,...)

    returns:

        foo
    """
    match = NAME_RE.match(clean_statement)

    if not match:
        return None

    return match.group(1)


def select_named_statements(text, selection):
    """
    Implement:

        include('Axioms/foo.ax', [a,b,c]).

    Comments belonging to selected statements are preserved.
    """
    wanted = parse_selection(selection)

    out = []

    for chunk in iter_top_level_chunks(text):
        clean = strip_comments(chunk).strip()

        if not clean:
            continue

        if formula_name(clean) in wanted:
            out.append(chunk)

    return "".join(out)


# ---------------------------------------------------------------------------
# Recursive include expansion
# ---------------------------------------------------------------------------

def expand_includes(text, stack=()):
    """
    Recursively replace include(...) statements with their contents.

    Existing comments and comments from included files are preserved.
    """
    out = []

    for chunk in iter_top_level_chunks(text):
        clean = strip_comments(chunk).strip()

        # Pure comments / whitespace
        if not clean:
            out.append(chunk)
            continue

        include = INCLUDE_RE.fullmatch(clean)

        # Ordinary formula: preserve exactly as it appeared.
        if not include:
            out.append(chunk)
            continue

        filename = normalize_include_path(
            include.group(1)
        )

        selection = include.group(2)

        if filename in stack:
            raise RuntimeError(
                "recursive include: "
                + " -> ".join(
                    (*stack, filename)
                )
            )

        # Preserve whitespace/comments before include(...).
        prefix_end = leading_trivia_end(chunk)

        prefix = chunk[:prefix_end]
        core = chunk[prefix_end:]

        # Also preserve comments written inside the include statement.
        internal_comments = extract_comments(core)

        included = fetch_tptp_file(filename)

        # Recursively expand includes inside the axiom file.
        included = expand_includes(
            included,
            (*stack, filename),
        )

        # Handle:
        #
        # include('foo.ax',[name1,name2]).
        #
        if selection is not None:
            included = select_named_statements(
                included,
                selection,
            )

        out.append(prefix)

        if internal_comments:
            out.append(internal_comments)

            if not internal_comments.endswith("\n"):
                out.append("\n")

        out.append(included)

        # Prevent the next statement from accidentally being glued
        # directly to the final character of the included file.
        if included and not included.endswith("\n"):
            out.append("\n")

    return "".join(out)


# ---------------------------------------------------------------------------
# CNF validation
# ---------------------------------------------------------------------------

def validate_cnf_only(text):
    """
    Check the fully expanded problem.

    Comments and whitespace are allowed.

    Every actual top-level TPTP statement must be:

        cnf(...).

    Returns:

        (number_of_cnf_statements, incompatible_types)
    """
    count = 0
    incompatible = set()

    for chunk in iter_top_level_chunks(text):
        clean = strip_comments(chunk).strip()

        # Comments / whitespace only.
        if not clean:
            continue

        match = ANNOTATED_RE.match(clean)

        if not match:
            incompatible.add("unknown")
            continue

        kind = match.group(1).lower()

        if kind == "cnf":
            count += 1
        else:
            incompatible.add(kind)

    return count, incompatible


# ---------------------------------------------------------------------------
# Process one .p file
# ---------------------------------------------------------------------------

def process(path):
    print(f"Processing {path}")

    original = path.read_text(
        encoding="utf-8",
        errors="replace",
    )

    try:
        expanded = expand_includes(original)

        count, incompatible = validate_cnf_only(
            expanded
        )

    except Exception as e:
        # Important:
        # downloader/parser failures do NOT destroy the source file.
        print(
            f"  ERROR: {e}",
            file=sys.stderr,
        )

        print(
            "  left unchanged",
            file=sys.stderr,
        )

        return False

    # --------------------------------------------------------
    # Delete anything that contains non-CNF TPTP statements.
    # --------------------------------------------------------

    if incompatible:
        print(
            "  DELETE: contains non-CNF top-level "
            "statement(s): "
            + ", ".join(
                sorted(incompatible)
            )
        )

        path.unlink()

        return True

    # --------------------------------------------------------
    # Nothing useful in the file.
    # --------------------------------------------------------

    if count == 0:
        print(
            "  DELETE: no CNF statements"
        )

        path.unlink()

        return True

    # --------------------------------------------------------
    # Valid CNF-only problem.
    #
    # Write the ENTIRE expanded source, not reconstructed CNF
    # statements. Therefore all comments are preserved.
    # --------------------------------------------------------

    path.write_text(
        expanded,
        encoding="utf-8",
    )

    print(
        f"  OK: expanded ({count} CNF clauses); "
        "comments preserved"
    )

    return True


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    files = sorted(
        Path(".").glob("*.p")
    )

    if not files:
        print(
            "No .p files found in the current directory."
        )
        return

    print(
        f"Found {len(files)} .p files."
    )

    print(
        f"Remote resolver: {SEE_TPTP}"
    )

    if LOCAL_TPTP:
        print(
            f"Local TPTP installation: {LOCAL_TPTP}"
        )

    print()

    failures = 0

    for path in files:
        try:
            if not process(path):
                failures += 1

        except Exception as e:
            failures += 1

            print(
                f"  ERROR processing {path}: {e}",
                file=sys.stderr,
            )

            print(
                "  left unchanged",
                file=sys.stderr,
            )

        print()

    if failures:
        print(
            f"Finished with {failures} error(s). "
            "Files with errors were left unchanged.",
            file=sys.stderr,
        )

        sys.exit(1)

    print(
        "Finished successfully."
    )


if __name__ == "__main__":
    main()
