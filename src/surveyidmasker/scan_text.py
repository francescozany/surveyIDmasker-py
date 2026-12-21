import re

import pandas as pd

from .utils import is_blank

# Patterns for identifiers typed inside free text.
TEXT_PATTERNS = {
    "Prolific ID": r"\b[0-9a-f]{24}\b",
    # Not the last part of a random ID such as a file name
    # 1ABC23D4-56E7-8F90-A123-A4BC56789012.jpg, which can look the same.
    "MTurk worker ID": (r"(?<![0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-)"
                        r"\bA(?=[0-9A-Z]*[0-9])[0-9A-Z]{11,20}\b"),
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    "IP address": r"\b(?:\d{1,3}\.){3}\d{1,3}\b(?<!\.0\.0\.0)",
    # North American numbers written with separators, e.g. (203) 555-0147,
    # +1 203.555.0147, and Chinese mobile numbers (11 digits starting 13-19)
    # that are not part of a longer code such as a Connect ID.
    "phone number": (r"(?<![\w.])(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w.])"
                     r"|(?<![A-Za-z0-9])(?:\+?86[ -]?)?1[3-9]\d{9}(?![A-Za-z0-9])"),
}
_TEXT_RE = {k: re.compile(v, re.ASCII) for k, v in TEXT_PATTERNS.items()}


def usable_ids(ids):
    """Short values, numbers and dates are too common to search for in text."""
    seen = []
    for i in ids:
        if (i is not None and not is_blank(i) and len(i) >= 6
                and not re.fullmatch(r"[-0-9.:/ ]+", i) and i not in seen):
            seen.append(i)
    return seen


def _is_text(series):
    return series.dtype == object or pd.api.types.is_string_dtype(series)


def scan_text(data, columns=None, known_ids=()):
    """Look for identifiers left in text columns.

    Returns a DataFrame with ``column``, ``type``, ``cells`` (number of cells
    with a match) and ``rows`` (the rows of ``data`` with a match, as text).
    No matched values are returned.
    """
    return find_text_ids(data, columns, known_ids)


def find_text_ids(data, columns=None, known_ids=(), first_row=1):
    """scan_text(), with row numbers counted from ``first_row`` (e.g. the row
    of the first response in the file, below the header rows)."""
    known = usable_ids(list(known_ids))
    columns = list(data.columns) if columns is None else list(columns)
    rows = []

    def add(col, kind, hit):
        rows.append((col, kind, sum(hit),
                     ", ".join(str(i + first_row) for i, h in enumerate(hit) if h)))

    for col in columns:
        if not _is_text(data[col]):
            continue
        x = ["" if (v is None or v != v) else str(v) for v in data[col]]
        hit_any = [False] * len(x)
        for kind, rx in _TEXT_RE.items():
            hit = [bool(rx.search(v)) for v in x]
            hit_any = [a or b for a, b in zip(hit_any, hit)]
            if any(hit):
                add(col, kind, hit)
        if known:
            hit = [any(k in v for k in known) and not a for v, a in zip(x, hit_any)]
            if any(hit):
                add(col, "known ID", hit)
    return pd.DataFrame(rows, columns=["column", "type", "cells", "rows"])


def row_text(rows, maximum=10):
    """"row 5" or "rows 5, 9, 12", shortened after ``maximum`` rows."""
    out = []
    for r in rows:
        parts = r.split(", ")
        shown = ", ".join(parts[:maximum])
        if len(parts) > maximum:
            shown += f" and {len(parts) - maximum} more"
        out.append(("row " if len(parts) == 1 else "rows ") + shown)
    return out


def mask_in_text(x, cb, known_ids=()):
    """Replace identifiers found inside text with their masked codes."""
    na = [v is None or v != v for v in x]
    out = ["" if n else str(v) for v, n in zip(x, na)]
    for rx in _TEXT_RE.values():
        out = [rx.sub(lambda m: "MSK" + cb.codes_for([m.group(0)])[0], v) for v in out]
    # Longest first, so an ID that contains a shorter one is replaced whole.
    for i in sorted(usable_ids(list(known_ids)), key=lambda s: -len(s)):
        code = None
        for j, v in enumerate(out):
            if i in v:
                code = code or "MSK" + cb.codes_for([i])[0]
                out[j] = v.replace(i, code)
    return [None if n else v for v, n in zip(out, na)]
