# 1.0
"""File name patterns (spec 8.3, 10.1; Phase 8). No Qt.

A pattern is text with tokens in curly brackets; the extension is added by the program:

    {date}     20261209          {year}  2026
    {time}     153012            {month} 12
    {counter}  0007 (at least 4 digits, the next free number in the day folder; REQUIRED, exactly once)
                                 {day}   09

Default "{date}_{time}_{counter}" gives 20261209_153012_0007.CR3, the names of Phases 5 to 7. Letters, digits, space, _ - . +
are allowed besides the tokens, at most 80 characters, no folder separators, no leading dot. render() makes a name,
regex() makes the expression that finds the counter in names of the same pattern (used to continue the numbering after a
restart, to count the shots of a day, and to leave other files alone). Two files of one shot with the same extension get
_b, _c ... before the extension, as before.
"""

import re

DEFAULT_PATTERN = "{date}_{time}_{counter}"
MAX_LENGTH = 80
LITERAL_OK = re.compile(r"^[\w .+\-]*$")

_TOKENS = {
    "date": (r"\d{8}", lambda w, c: f"{w:%Y%m%d}"),
    "time": (r"\d{6}", lambda w, c: f"{w:%H%M%S}"),
    "year": (r"\d{4}", lambda w, c: f"{w:%Y}"),
    "month": (r"\d{2}", lambda w, c: f"{w:%m}"),
    "day": (r"\d{2}", lambda w, c: f"{w:%d}"),
    "counter": (r"(?P<counter>\d{4,})", lambda w, c: f"{c:04d}"),
}
TOKEN_LIST = ", ".join("{" + k + "}" for k in _TOKENS)


def _parts(pattern):
    """The pattern as [("lit", text) or ("tok", name)]. Raises ValueError with a sentence for the user."""
    if not isinstance(pattern, str) or not pattern.strip():
        raise ValueError("the pattern is empty")
    if len(pattern) > MAX_LENGTH:
        raise ValueError(f"the pattern is longer than {MAX_LENGTH} characters")
    out = []
    for piece in re.split(r"(\{[^{}]*\})", pattern):
        if not piece:
            continue
        if piece.startswith("{") and piece.endswith("}"):
            name = piece[1:-1]
            if name not in _TOKENS:
                raise ValueError(f"{piece} is not known, use {TOKEN_LIST}")
            out.append(("tok", name))
        else:
            if "{" in piece or "}" in piece:
                raise ValueError("a curly bracket is not closed")
            if not LITERAL_OK.match(piece):
                raise ValueError("only letters, digits, space and _ - . + are allowed besides the tokens")
            out.append(("lit", piece))
    if sum(1 for k, v in out if k == "tok" and v == "counter") != 1:
        raise ValueError("the pattern needs {counter} exactly once")
    if out[0][0] == "lit" and out[0][1].startswith("."):
        raise ValueError("the name must not start with a dot")
    return out


def validate(pattern):
    """(True, "") or (False, sentence)."""
    try:
        _parts(pattern)
        return True, ""
    except ValueError as e:
        return False, str(e)


def render(pattern, when, counter, suffix=""):
    """The name without extension. suffix: '' or '_b' ..."""
    return "".join(text if kind == "lit" else _TOKENS[text][1](when, counter) for kind, text in _parts(pattern)) + suffix


def regex(pattern):
    """Compiled expression for whole file names of this pattern (with extension); group "counter" is the number."""
    body = "".join(re.escape(text) if kind == "lit" else _TOKENS[text][0] for kind, text in _parts(pattern))
    return re.compile(r"^" + body + r"(?:_[b-z])?\.[A-Za-z0-9]+$")
