import os

import pandas as pd

from .detect import is_masked_column, suggest_id_columns
from .read_write import read_units, unit_label
from .scan_text import scan_text
from .survey import expand_files
from .utils import is_blank, to_str


def check_survey(file, header_rows=None, quiet=False):
    """Lists what still looks identifying in a survey file (e.g. a masked file
    before you share it): identifier columns that are not masked, and
    identifiers typed into other columns. No key is needed and the file is not
    changed. Every sheet of an Excel file is checked.

    ``file`` is a path to a survey file (.csv, .sav, .dta or .xlsx), a list of
    such paths, or a folder. Returns a DataFrame with one row per finding:
    ``file``, ``column``, ``issue`` and ``cells``. The summary is printed
    unless ``quiet=True``.
    """
    found, summary = [], []

    def say(msg):
        summary.append(msg)

    for f in expand_files(file):
        for u, x in read_units(f, header_rows).items():
            data = x.data
            masked = [c for c in data.columns if is_masked_column(data[c])]
            cols = suggest_id_columns(data)
            cols = cols[~cols["column"].isin(masked)]
            skip = set(masked) | set(cols["column"])
            text = scan_text(data, [c for c in data.columns if c not in skip])
            rows = [(c, reason, sum(1 for v in map(to_str, data[c]) if not is_blank(v)))
                    for c, reason in zip(cols["column"], cols["reason"])]
            rows += [(c, f"{t} in text", n) for c, t, n in zip(text["column"], text["type"], text["cells"])]
            say(f"{unit_label(u)}: {len(data)} rows, {data.shape[1]} columns")
            if masked:
                say("  Masked columns: " + ", ".join(map(str, masked)))
            if rows:
                say("  Still looks identifying:")
                for c, issue, n in rows:
                    say(f"    {str(c):<28} {issue:<36} {n} cell(s)")
            else:
                say("  Nothing else that looks identifying was found.")
            found += [(unit_label(u), c, issue, n) for c, issue, n in rows]
    if not quiet:
        print("\n".join(summary))
    out = pd.DataFrame(found, columns=["file", "column", "issue", "cells"])
    out.attrs["text"] = summary
    return out
