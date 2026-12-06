"""`quiron find` query language (Inkdrop-style filters).

    status:learning   tag:rl   path:02-Topics   doubts:>0   due:>0
    understanding:encountered   todos:>0   -status:done   free words

Terms are ANDed. `-` negates a term. Numeric fields accept >N, <N, >=N,
<=N, =N or N. Free words match title or body, case-insensitive.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable

from .errors import QuironError
from .notes import Note
from .status import normalize

NUM_RE = re.compile(r"^(>=|<=|>|<|=)?(\d+)$")
NUMERIC = {
    "doubts": lambda n: n.open_doubts,
    "due": lambda n: n.due,
    "todos": lambda n: len(n.todos),
    "concepts": lambda n: len(n.concepts),
}


def _num(expr: str) -> Callable[[int], bool]:
    m = NUM_RE.match(expr)
    if not m:
        raise QuironError("BAD_QUERY", f"not a number filter: {expr!r}", exit_code=2)
    op, val = m.group(1) or "=", int(m.group(2))
    return {
        ">": lambda x: x > val, "<": lambda x: x < val, ">=": lambda x: x >= val,
        "<=": lambda x: x <= val, "=": lambda x: x == val,
    }[op]


def compile_query(query: str) -> Callable[[Note], bool]:
    preds: list[Callable[[Note], bool]] = []
    for term in shlex.split(query):
        neg = term.startswith("-") and len(term) > 1
        if neg:
            term = term[1:]
        key, sep, value = term.partition(":")
        key = key.lower()
        if not sep:
            word = term.lower()
            pred = lambda n, w=word: w in n.title.lower() or w in n.body.lower()
        elif key == "status":
            canonical, _ = normalize(value)
            target = canonical or value.lower()
            pred = lambda n, t=target: n.status == t
        elif key == "tag":
            t = value.lstrip("#").lower()
            pred = lambda n, t=t: any(x == t or x.startswith(t + "/") for x in n.tags)
        elif key == "path":
            pred = lambda n, v=value: n.path.startswith(v)
        elif key == "understanding":
            pred = lambda n, v=value.lower(): v in n.understanding
        elif key in NUMERIC:
            cmp, get = _num(value), NUMERIC[key]
            pred = lambda n, c=cmp, g=get: c(g(n))
        else:
            raise QuironError("BAD_QUERY", f"unknown filter {key!r}", exit_code=2)
        preds.append((lambda n, p=pred: not p(n)) if neg else pred)
    return lambda n: all(p(n) for p in preds)


def find(notes: list[Note], query: str) -> list[Note]:
    match = compile_query(query)
    return [n for n in notes if match(n)]
