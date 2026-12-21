import hashlib
import os
import re

import pandas as pd

from . import timestamp as _ts
from .detect import is_masked_column
from .read_write import read_units


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_report(file, header_rows=None, quiet=False):
    """Checks a masked file against its report.

    Checks that masked files have not changed since their report was written,
    and, when the report was timestamped (``mask_survey(timestamp=True)``),
    that the report itself has not changed since it was timestamped. Also
    lists the columns that are masked in each file. No key and no internet
    connection are needed.

    ``file`` is a masked file (its report is looked for in the same folder) or
    a report (``..._report.txt``, also a renamed copy; every file it lists is
    looked for next to it), or a list of these. A masked file that was only
    renamed is recognized by its content.

    Returns a DataFrame with one row per masked file: ``report``, ``file``,
    ``listed_as`` (the name in the report), ``renamed``, ``matches_report``,
    ``timestamp`` (``"valid"``, ``"changed"``, ``"invalid"``, ``"missing"`` or
    ``"none"``), ``timestamped_at`` and ``masked_columns`` (for Excel files
    with several sheets, by sheet: ``"Data: workerId; Pilot: workerId"``). The
    summary is printed unless ``quiet=True``.
    """
    buf = []

    def say(*parts):
        buf.append("".join(map(str, parts)))

    # Which files to check, grouped by report: each file's path with the name
    # the report lists it under ("" when no report lists it).
    groups = {}

    def add(report, path, listed):
        groups.setdefault(report, []).append((path, listed))

    items = [file] if isinstance(file, (str, os.PathLike)) else list(file)
    for f in map(os.fspath, items):
        if not os.path.exists(f):
            raise FileNotFoundError(f"File not found: {f}")
        if f.lower().endswith(".txt"):
            if not is_report(f):
                raise ValueError(f"{os.path.basename(f)} is not a surveyIDmasker report.")
            hashes = report_hashes(f)
            for listed, h in hashes.items():
                path = os.path.join(os.path.dirname(f), listed)
                # A renamed file is found by its content.
                if not os.path.exists(path):
                    path = find_by_hash(os.path.dirname(f), h) or path
                add(f, path, listed)
        else:
            hit = find_report(f)
            if hit is None:
                say(f"{os.path.basename(f)}: no report in its folder lists this file.\n")
                add("(none)", f, "")
            else:
                add(hit[0], f, hit[1])

    rows = []
    for report, files in groups.items():
        files = list(dict.fromkeys(files))
        if report == "(none)":
            ts, hashes = {"status": None}, {}
        else:
            ts = _ts.report_timestamp(report)
            hashes = report_hashes(report)
            say(f"Report: {os.path.basename(report)}\n")
            say(f"  Timestamp: {timestamp_text(ts)}\n")
        for f, listed in files:
            found = os.path.exists(f)
            renamed = (os.path.basename(f) != listed) if (listed and found) else None
            h = hashes.get(listed)
            matches = (_sha256(f) == h) if (found and listed and h) else None
            # The masked columns, by sheet for Excel files with several sheets.
            masked = []
            if found:
                units = read_units(f, header_rows)
                by_part = {u: [c for c in x.data.columns if is_masked_column(x.data[c])]
                           for u, x in units.items()}
                if len(units) > 1:
                    masked = [f"{units[u].sheet}: {', '.join(map(str, c))}"
                              for u, c in by_part.items() if c]
                else:
                    masked = [str(c) for c in next(iter(by_part.values()))]
            sep = "; " if any(": " in m for m in masked) else ", "
            if report != "(none)":
                say(f"  {os.path.basename(f)}\n")
                if not found:
                    ans = "file not found next to the report"
                elif matches is None:
                    ans = "cannot tell, the report has no fingerprint for it"
                elif matches and renamed:
                    ans = f"yes, only the file name changed (the report lists it as {listed})"
                elif matches:
                    ans = "yes"
                else:
                    ans = "NO, the file was changed after it was masked"
                say(f"    Matches the report: {ans}\n")
            else:
                say(f"  Masked columns in {os.path.basename(f)}: ")
            if found:
                if report != "(none)":
                    say("    Masked columns:     ")
                say(sep.join(masked) if masked else "none", "\n")
            rows.append({
                "report": None if report == "(none)" else os.path.basename(report),
                "file": os.path.basename(f), "listed_as": listed or None, "renamed": renamed,
                "matches_report": matches, "timestamp": ts["status"],
                "timestamped_at": ts.get("time"), "masked_columns": sep.join(masked)})
    out = pd.DataFrame(rows, columns=["report", "file", "listed_as", "renamed", "matches_report",
                                      "timestamp", "timestamped_at", "masked_columns"])
    text = "".join(buf)
    out.attrs["text"] = text.split("\n")[:-1] if text.endswith("\n") else text.split("\n")
    if not quiet:
        print(text, end="")
    return out


def timestamp_text(ts):
    when = ts["time"].strftime("%Y-%m-%d %H:%M:%S UTC") if ts.get("time") else None
    return {
        "valid": lambda: f"valid. The report has not changed since {when}\n"
                         f"             (timestamped by {ts['service']}).",
        "changed": lambda: f"THE REPORT WAS CHANGED after it was timestamped on {when}.",
        "invalid": lambda: f"NOT VALID: {ts.get('why')}.",
        "missing": lambda: "MISSING. The report says it was timestamped, but the timestamp at its end was removed.",
        "none": lambda: "none (not requested when masking).",
    }[ts["status"]]()


def report_hashes(report):
    """The SHA-256 of each masked file listed in a report, named by file. Only
    the part above a timestamp is read, as only that part is timestamped."""
    name, out = None, {}
    text = _ts.split_timestamp(report)["content"].decode("utf-8", "replace")
    for line in re.split(r"\r?\n", text):
        if line.startswith("Masked file:"):
            name = line[len("Masked file:"):].strip()
            out[name] = None
        elif re.match(r"^[0-9]+\. .* -> ", line):
            name = re.sub(r"^.* -> ", "", line)
            out[name] = None
        elif re.match(r"^\s*SHA-256 of masked file:", line) and name is not None:
            out[name] = line.split(":", 1)[1].strip()
    return out


def find_report(file):
    """The report in the file's folder that lists it (the newest, if several
    do), and the name it is listed under: found by the file's name or, for a
    renamed file, by its content (fingerprint). None when no report lists it."""
    folder = os.path.dirname(os.path.abspath(file))
    reports = [os.path.join(folder, n) for n in os.listdir(folder) if n.lower().endswith(".txt")]
    reports = sorted((r for r in reports if is_report(r)), key=os.path.getmtime, reverse=True)
    hashes = [report_hashes(r) for r in reports]
    for r, h in zip(reports, hashes):
        if os.path.basename(file) in h:
            return r, os.path.basename(file)
    digest = _sha256(file)
    for r, h in zip(reports, hashes):
        same = [k for k, v in h.items() if v == digest]
        if same:
            return r, same[0]
    return None


def find_by_hash(directory, digest):
    """The survey file in ``directory`` with this fingerprint, or None."""
    if not digest:
        return None
    for n in sorted(os.listdir(directory)):
        if re.search(r"\.(csv|sav|dta|xlsx)$", n, re.I):
            path = os.path.join(directory, n)
            if _sha256(path) == digest:
                return path
    return None


def is_report(path):
    """A report written by mask_survey(), recognized by its content (its first
    line, or a masked file's fingerprint), so renamed copies and edited
    reports are recognized too."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return False
    return bool(lines) and (lines[0] == "surveyIDmasker report"
                            or any(re.match(r"^\s*SHA-256 of masked file:", ln) for ln in lines))
