import csv
import io
import os
import re
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from .utils import make_unique, to_str

HEADER_LABELS = {"Start Date", "End Date", "Response Type", "Response ID",
                 "Recorded Date", "IP Address"}


@dataclass
class Survey:
    """A survey file: ``data`` (DataFrame), extra ``header`` rows (list of
    rows, Qualtrics question text / ImportId), original column ``names`` and
    ``format``."""
    data: pd.DataFrame
    format: str
    header: Optional[list] = None
    names: Optional[list] = None
    bom: bool = False
    sheet: Optional[str] = None
    meta: dict = field(default_factory=dict)


def detect_header_rows(rows):
    """Qualtrics CSV/Excel exports have the variable names in row 1, the
    question text in row 2 and (in newer CSVs) ImportId JSON in row 3."""
    row2 = rows[1] if len(rows) >= 2 else []
    row3 = rows[2] if len(rows) >= 3 else []
    if any(str(c).startswith('{"ImportId"') for c in row3):
        return 3
    if any(c in HEADER_LABELS for c in row2):
        return 2
    return 1


def read_survey(path, header_rows=None, sheet=1) -> Survey:
    """Read a CSV, SPSS (.sav), Stata (.dta) or Excel (.xlsx) survey file, keeping any extra
    header rows so the file can be written back unchanged apart from the
    masked columns. For Excel files ``sheet`` is the sheet to read (name or
    number, 1 = first); ``mask_survey`` masks every sheet."""
    path = os.fspath(path)
    if not os.path.exists(path):
        raise FileNotFoundError(f"File not found: {path}")
    if os.path.getsize(path) == 0:
        raise ValueError(f"{os.path.basename(path)} is empty.")
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext == "csv":
        return _read_csv(path, header_rows)
    if ext == "sav":
        return _read_stats(path, "sav")
    if ext == "dta":
        return _read_stats(path, "dta")
    if ext == "xlsx":
        return _read_xlsx(path, header_rows, sheet)
    raise ValueError(f"Unsupported file type '.{ext}'. Use a .csv, .sav, .dta or .xlsx file.")


def _frame(names, body):
    df = pd.DataFrame(body, columns=make_unique(list(names)), dtype=object)
    return df


def _read_csv(path, header_rows):
    with open(path, "rb") as f:
        content = f.read()
    bom = content[:3] == b"\xef\xbb\xbf"
    # CSV files must be UTF-8 (with or without BOM). Other encodings (e.g. GBK
    # from Excel in China, or UTF-16) would turn non-English text into garbage.
    try:
        if b"\x00" in content:
            raise UnicodeDecodeError("utf-8", b"", 0, 1, "NUL byte")
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise ValueError(
            f"{os.path.basename(path)} is not saved as UTF-8 text, the encoding surveyIDmasker "
            "reads.\nSave it again as UTF-8, e.g. in Excel: File > Save As > \"CSV UTF-8 "
            "(Comma delimited)\". Check afterwards that non-English text (e.g. Chinese) "
            "looks right.") from e
    raw = list(csv.reader(io.StringIO(text, newline="")))
    width = max((len(r) for r in raw), default=0)
    raw = [r + [""] * (width - len(r)) for r in raw]
    h = detect_header_rows(raw) if header_rows is None else header_rows
    names = raw[0] if raw else []
    return Survey(data=_frame(names, raw[h:]), format="csv", header=raw[:h],
                  names=names, bom=bom)


def _read_xlsx(path, header_rows, sheet=1):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        names = wb.sheetnames
        name = names[sheet - 1] if isinstance(sheet, int) and 1 <= sheet <= len(names) else sheet
        if not isinstance(name, str) or name not in names:
            raise ValueError(f"{os.path.basename(path)} has no sheet {sheet}. "
                             f"Its sheets: {', '.join(names)}")
        ws = wb[name]
        ws.reset_dimensions()  # some writers omit the sheet size
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    while rows and all(v is None for v in rows[-1]):
        rows.pop()
    width = max((len(r) for r in rows), default=0)
    rows = [r + [None] * (width - len(r)) for r in rows]
    top = [[to_str(v) or "" for v in r] for r in rows[:3]]
    if not top:
        return Survey(data=pd.DataFrame(), format="xlsx", header=[], names=[], sheet=name)
    h = detect_header_rows(top) if header_rows is None else header_rows
    names_ = top[0]
    return Survey(data=_frame(names_, rows[h:]), format="xlsx", header=top[:h],
                  names=names_, sheet=name)


def xlsx_sheets(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def read_units(path, header_rows=None):
    """The parts of a file that are masked: each sheet of an Excel file, or
    the whole file. Named by ``path``, or ``"path [sheet]"`` for Excel files
    with several sheets (sheet names cannot contain "[" or "]")."""
    path = os.fspath(path)
    if os.path.splitext(path)[1].lower() != ".xlsx":
        return {path: read_survey(path, header_rows)}
    sheets = xlsx_sheets(path)
    if len(sheets) == 1:
        return {path: read_survey(path, header_rows)}
    return {f"{path} [{s}]": read_survey(path, header_rows, sheet=s) for s in sheets}


def unit_file(unit):
    """The file a part belongs to."""
    return re.sub(r" \[[^\]\[]*\]$", "", unit)


def unit_label(unit):
    """How a part is called on screen and in reports."""
    return os.path.basename(unit)


def units_summary(units):
    """"study.xlsx: 3 sheets (Data: 120 rows, 30 columns; ...)" or
    "study.csv: 120 rows, 30 columns"."""
    def size(x):
        return f"{len(x.data)} rows, {x.data.shape[1]} columns"
    first = next(iter(units))
    if len(units) == 1:
        return f"{os.path.basename(unit_file(first))}: {size(units[first])}"
    return (f"{os.path.basename(unit_file(first))}: {len(units)} sheets ("
            + "; ".join(f"{x.sheet}: {size(x)}" for x in units.values()) + ")")


def _read_stats(path, fmt):
    import pyreadstat
    df, meta = (pyreadstat.read_sav if fmt == "sav" else pyreadstat.read_dta)(path)
    return Survey(data=df, format=fmt, meta={
        "column_labels": dict(zip(meta.column_names, meta.column_labels)),
        "value_labels": meta.variable_value_labels,
        "measure": meta.variable_measure,
        "display_width": meta.variable_display_width,
        "missing_ranges": getattr(meta, "missing_ranges", None),
        "missing_user_values": getattr(meta, "missing_user_values", None),
        "file_label": meta.file_label,
    })


def write_survey(x: Survey, path, changed=()):
    path = os.fspath(path)
    d = x.data
    if x.format == "csv":
        body = [["" if (v is None or v != v) else to_str(v) for v in row]
                for row in d.itertuples(index=False, name=None)]
        with open(path, "w", encoding="utf-8-sig" if x.bom else "utf-8", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(list(x.header) + body)
    elif x.format in ("sav", "dta"):
        _write_stats(x, path, changed)
    elif x.format == "xlsx":
        write_workbook([x], path)
    return path


def write_workbook(sheets, path):
    """Writes the sheets (results of read_survey) into one Excel file, in
    order. Only the values are written."""
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for x in sheets:
        ws = wb.create_sheet(x.sheet or "Sheet1")
        for r in (x.header or []):
            ws.append(list(r))
        if x.data.shape[1]:
            for row in x.data.itertuples(index=False, name=None):
                ws.append([None if (v is None or v != v) else v for v in row])
    wb.save(path)
    return path


def _truncate_bytes(s, n=256):
    b = s.encode("utf-8")
    return s if len(b) <= n else b[:n].decode("utf-8", errors="ignore")


def long_labels(x: Survey):
    labels = x.meta.get("column_labels", {})
    return [c for c in x.data.columns if len((labels.get(c) or "").encode("utf-8")) > 256]


def _write_stats(x: Survey, path, changed):
    import pyreadstat
    m, d = x.meta, x.data
    changed = set(changed)
    cols = list(d.columns)
    labels = {c: _truncate_bytes(m["column_labels"][c]) for c in cols
              if m["column_labels"].get(c)}
    # Value labels and missing ranges belong to the original numeric values.
    keep = lambda dct: {k: v for k, v in (dct or {}).items() if k in cols and k not in changed}
    kwargs = dict(
        column_labels=[labels.get(c) for c in cols],
        variable_value_labels=keep(m.get("value_labels")),
    )
    if x.format == "sav":
        kwargs.update(
            missing_ranges=keep(m.get("missing_ranges")),
            variable_display_width={k: v for k, v in (m.get("display_width") or {}).items() if k in cols},
            variable_measure={k: v for k, v in (m.get("measure") or {}).items() if k in cols},
        )
    else:
        kwargs["missing_user_values"] = keep(m.get("missing_user_values"))
    if m.get("file_label"):
        kwargs["file_label"] = m["file_label"]
    out = d.copy()
    for c in cols:
        if c in changed:
            out[c] = pd.Series([None if v is None else str(v) for v in out[c]],
                               index=out.index, dtype=object)
    if x.format == "sav":
        pyreadstat.write_sav(out, path, **kwargs)
    else:
        pyreadstat.write_dta(out, path, **kwargs)
