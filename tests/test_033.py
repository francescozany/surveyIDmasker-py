"""Tests for the additions of R 0.3.1-0.3.3: Excel files with several sheets,
timestamped reports, verify_report(), and the smaller fixes."""
import ast
import hashlib
import os
import re
import shutil
import socket

import openpyxl
import pandas as pd
import pyreadstat
import pytest

from surveyidmasker import (check_survey, list_columns, mask_survey, new_key_file, read_survey,
                            reidentify, scan_text, suggest_id_columns, verify_report)
from surveyidmasker import survey
from surveyidmasker import timestamp as ts
from surveyidmasker.key import derive_key, read_key_file
from surveyidmasker.mask import Codebook
from surveyidmasker.read_write import read_units, unit_file
from surveyidmasker.scan_text import find_text_ids, row_text

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def lines(path):
    with open(path, encoding="utf-8") as f:
        return f.read().splitlines()


def write_lines(path, ls):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(ls) + "\n")


@pytest.fixture
def fake_workbook(tmp_path):
    """A made-up Excel file with several sheets: a Qualtrics-like "Data" sheet,
    a "Pilot" sheet with one participant in common, a "Notes" sheet without
    identifiers and an empty sheet."""
    path = str(tmp_path / "study.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    for row in [
        ["StartDate", "IPAddress", "PROLIFIC_PID", "comment"],
        ["Start Date", "IP Address", "PROLIFIC_PID", "Any comments?"],
        ["2026-01-01 10:00:00", "1.2.3.4", "5f1a2b3c4d5e6f7a8b9c0d1e", "nice"],
        ["2026-01-01 11:00:00", "5.6.7.8", "aaaaaaaaaaaaaaaaaaaaaaaa", "my id is aaaaaaaaaaaaaaaaaaaaaaaa"],
        ["2026-01-01 12:00:00", "1.2.3.4", None, "fine"],
    ]:
        ws.append(row)
    pilot = wb.create_sheet("Pilot")
    for row in [["workerId", "score"], ["5f1a2b3c4d5e6f7a8b9c0d1e", 3], ["bbbbbbbbbbbbbbbbbbbbbbbb", 5]]:
        pilot.append(row)
    notes = wb.create_sheet("Notes")
    for row in [["note"], ["Pilot run in January"], ["Data cleaned by RA"]]:
        notes.append(row)
    wb.create_sheet("Empty")
    wb.save(path)
    return path


def sheet_names(path):
    wb = openpyxl.load_workbook(path, read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


# --- Excel files with several sheets ----------------------------------------------

def test_every_sheet_of_an_excel_file_is_masked_with_one_key(fake_workbook, capsys):
    res = mask_survey(fake_workbook, columns="suggested", ip="full", mask_text=True, interactive=False)
    assert "4 sheets" in capsys.readouterr().out
    assert isinstance(res.output, str)
    assert sheet_names(res.output) == ["Data", "Pilot", "Notes", "Empty"]
    data = read_survey(res.output, sheet="Data")
    pilot = read_survey(res.output, sheet="Pilot").data
    notes = read_survey(res.output, sheet="Notes").data
    assert len(data.header) == 2
    assert all(v.startswith("MSK") for v in data.data["PROLIFIC_PID"])
    assert all(v.startswith("MSK") for v in data.data["IPAddress"])
    assert not any("aaaaaaaa" in v for v in data.data["comment"])
    assert all(v.startswith("MSK") for v in pilot["workerId"])
    assert list(pilot["score"]) == [3, 5]
    # The same participant gets the same code in both sheets.
    assert data.data["PROLIFIC_PID"][0] == pilot["workerId"][0]
    assert notes.equals(read_survey(fake_workbook, sheet="Notes").data)
    assert read_survey(res.output, sheet="Empty").data.shape[1] == 0
    assert [os.path.basename(k) for k in res.data] == ["study.xlsx [Data]", "study.xlsx [Pilot]"]

    report = lines(res.report)
    assert "Sheets: 4 (Data, Pilot, Notes, Empty)" in report
    assert 'Sheet "Notes": not masked (no columns to mask)' in report
    assert 'Sheet "Empty": empty' in report
    assert "  Masked columns: workerId" in report
    assert sum(ln.startswith("SHA-256 of masked file") for ln in report) == 1

    v = verify_report(res.output, quiet=True)
    assert bool(v["matches_report"][0])
    assert v["masked_columns"][0] == "Data: IPAddress, PROLIFIC_PID; Pilot: workerId"

    back = reidentify(res.output, res.key_file, quiet=True)
    assert list(back["data"]) == ["Data", "Pilot", "Notes", "Empty"]
    assert list(back["data"]["Pilot"]["workerId"]) == ["5f1a2b3c4d5e6f7a8b9c0d1e", "bbbbbbbbbbbbbbbbbbbbbbbb"]
    assert list(back["data"]["Data"]["comment"]) == list(read_survey(fake_workbook, sheet="Data").data["comment"])

    assert len(check_survey(res.output, quiet=True)) == 0
    assert list(dict.fromkeys(check_survey(fake_workbook, quiet=True)["file"])) == \
        ["study.xlsx [Data]", "study.xlsx [Pilot]"]


def test_read_survey_and_list_columns_take_a_sheet(fake_workbook, capsys):
    assert list(read_survey(fake_workbook, sheet="Pilot").data.columns) == ["workerId", "score"]
    assert read_survey(fake_workbook, sheet=2).sheet == "Pilot"
    with pytest.raises(ValueError, match="has no sheet Nope. Its sheets: Data, Pilot"):
        read_survey(fake_workbook, sheet="Nope")
    cols = list_columns(fake_workbook, sheet="Pilot")
    out = capsys.readouterr().out
    assert 'Sheet "Pilot" (other sheets' in out and "workerId" in out
    assert list(cols["column"]) == ["workerId", "score"]
    assert list(read_units(fake_workbook)) == [f"{fake_workbook} [{s}]" for s in
                                               ("Data", "Pilot", "Notes", "Empty")]
    assert unit_file(f"{fake_workbook} [Pilot]") == fake_workbook


def test_the_repeat_command_runs_when_pasted_also_with_windows_paths():
    paths = ["C:\\Users\\me\\study.xlsx [Data]", "C:\\Users\\me\\study.xlsx [Pilot]"]
    cols = {paths[0]: ["PROLIFIC_PID"], paths[1]: ["work\\er", 'say "hi"']}
    cmd = survey._repeat_command(paths, cols, {p: False for p in paths},
                                 ip_of={paths[0]: "full", paths[1]: "country_state"}, latlon_of={},
                                 ip_db=None, key_file="C:\\Users\\me\\key.csv", mask_text=False)
    call = ast.parse(cmd).body[0].value
    kw = {k.arg: ast.literal_eval(k.value) for k in call.keywords}
    assert ast.literal_eval(call.args[0]) == "C:/Users/me/study.xlsx"
    assert kw["key_file"] == "C:/Users/me/key.csv"
    assert kw["columns"]["study.xlsx [Pilot]"] == ["work\\er", 'say "hi"']
    assert kw["ip"] == {"study.xlsx [Data]": "full", "study.xlsx [Pilot]": "country_state"}
    # A file named with backslashes or forward slashes is the same file.
    assert survey._columns_for({"C:/Users/me/a.csv": ["id"]}, "C:\\Users\\me\\a.csv",
                               ["C:\\Users\\me\\a.csv"]) == ["id"]


def test_columns_can_be_given_by_sheet_and_a_sheet_left_out_is_not_masked(fake_workbook):
    res = mask_survey(fake_workbook, columns={"study.xlsx [Data]": "PROLIFIC_PID"}, quiet=True,
                      interactive=False)
    assert all(v.startswith("MSK") for v in read_survey(res.output, sheet="Data").data["PROLIFIC_PID"])
    assert read_survey(res.output, sheet="Pilot").data["workerId"][1] == "bbbbbbbbbbbbbbbbbbbbbbbb"
    assert 'Sheet "Pilot": not masked (no columns to mask)' in lines(res.report)
    with pytest.raises(ValueError, match="sheet to sheet"):
        mask_survey(fake_workbook, columns=2, quiet=True, interactive=False)


def test_the_repeat_command_gives_the_same_masking_for_a_workbook(fake_workbook, tmp_path, capsys):
    res = mask_survey(fake_workbook, columns={"study.xlsx [Data]": ["PROLIFIC_PID", "IPAddress"],
                                              "study.xlsx [Pilot]": "workerId"},
                      ip="full", interactive=False)
    out = capsys.readouterr().out
    cmd = out[out.index("To repeat this masking in one line:") :].split("\n", 1)[1].strip()
    assert "study.xlsx [Pilot]" in cmd
    call = ast.parse(cmd).body[0].value
    kw = {k.arg: ast.literal_eval(k.value) for k in call.keywords}
    again = mask_survey(ast.literal_eval(call.args[0]), overwrite=True, quiet=True, interactive=False,
                        output=str(tmp_path / "again.xlsx"), **kw)
    for s in ("Data", "Pilot"):
        assert read_survey(again.output, sheet=s).data.equals(read_survey(res.output, sheet=s).data)


def test_the_guided_mode_asks_for_the_columns_of_each_sheet(fake_workbook, monkeypatch, capsys):
    answers = ["", "", "", "n"]   # Data: Enter; Pilot: Enter; Notes: skip; timestamp: no
    monkeypatch.setattr("builtins.input", lambda prompt="": answers.pop(0))
    res = mask_survey(fake_workbook, ip="full", mask_text=False, interactive=True)
    out = capsys.readouterr().out
    assert answers == []
    assert "Sheet 1 of 4: study.xlsx [Data]" in out and "Sheet 3 of 4: study.xlsx [Notes]" in out
    assert "Sheet 4 of 4" not in out   # no question for the empty sheet
    assert sheet_names(res.output) == ["Data", "Pilot", "Notes", "Empty"]


def test_a_workbook_in_a_batch_with_other_files(fake_workbook, fake_export):
    res = mask_survey([fake_workbook, fake_export], columns="suggested", ip="full", latlon="full",
                      quiet=True, interactive=False)
    assert len(res.output) == 2
    assert verify_report(res.report, quiet=True)["matches_report"].all()
    report = lines(res.report)
    assert any(re.match(r"^1\. study.xlsx -> study_masked_", ln) for ln in report) or \
        any(ln.startswith("1. study.xlsx -> ") for ln in report)
    assert "   Sheets: 4 (Data, Pilot, Notes, Empty)" in report
    assert any("one key for all 2 files" in ln for ln in report)


# --- smaller changes ---------------------------------------------------------------

def test_columns_already_masked_are_not_suggested_again(fake_export):
    res = mask_survey(fake_export, columns="suggested", ip="full", latlon="full", quiet=True,
                      interactive=False)
    assert len(suggest_id_columns(read_survey(res.output).data)) == 0
    with pytest.raises(ValueError, match="already masked"):
        mask_survey(res.output, columns="suggested", key_file=res.key_file, quiet=True, interactive=False)


def test_the_end_of_a_random_id_in_a_file_name_is_not_a_worker_id():
    d = pd.DataFrame({"pic": ["1ABC23D4-56E7-8F90-A123-A4BC56789012.jpg", "worker A1B2C3D4E5F6G7"]})
    found = scan_text(d)
    assert list(found["type"]) == ["MTurk worker ID"]
    assert list(found["rows"]) == ["2"]


def test_codes_next_to_a_dash_inside_text_are_restored_by_the_key(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text("pid,note\nA1B2C3D4E5F6G7,img-A1B2C3D4E5F6G7-v2.jpg\n")
    res = mask_survey(str(path), columns="pid", mask_text=True, quiet=True, interactive=False)
    assert "A1B2C3D4E5F6G7" not in read_survey(res.output).data["note"][0]
    back = reidentify(res.output, res.key_file, quiet=True)
    assert back["data"]["note"][0] == "img-A1B2C3D4E5F6G7-v2.jpg"


def test_found_identifiers_are_listed_with_their_rows():
    d = pd.DataFrame({"c": ["a 5f1a2b3c4d5e6f7a8b9c0d1e", "5f1a2b3c4d5e6f7a8b9c0d1e", "x"]})
    assert list(scan_text(d)["rows"]) == ["1, 2"]
    assert list(find_text_ids(d, first_row=4)["rows"]) == ["4, 5"]
    assert row_text(["7", "1, 2", ", ".join(map(str, range(1, 13)))]) == \
        ["row 7", "rows 1, 2", "rows 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 and 2 more"]


def test_quiet_silences_every_function(fake_export, capsys):
    res = mask_survey(fake_export, columns="suggested", quiet=True, interactive=False)
    reidentify(res.output, key_file=res.key_file, quiet=True)
    verify_report(res.output, quiet=True)
    check_survey(res.output, quiet=True)
    cap = capsys.readouterr()
    assert cap.out == "" and cap.err == ""


def test_results_are_returned_and_printed_unless_quiet(fake_export, capsys):
    res = mask_survey(fake_export, columns="suggested", ip="full", latlon="full", quiet=True,
                      interactive=False)
    v = verify_report(res.output)
    assert "Matches the report: yes" in capsys.readouterr().out
    assert bool(v["matches_report"][0])
    check_survey(fake_export)
    out = capsys.readouterr().out
    assert "Still looks identifying" in out and "PROLIFIC_PID" in out


def test_credamo_sav_names_with_full_width_punctuation_round_trip(tmp_path, fixed_stamp):
    path = str(tmp_path / "c.sav")
    d = pd.DataFrame({"用户ID": ["u1", "u2"], "您的性别？": [1.0, 2.0], "年龄，岁": [30.0, 41.0]})
    pyreadstat.write_sav(d, path)
    res = mask_survey(path, columns="suggested", quiet=True, interactive=False)
    out, _ = pyreadstat.read_sav(res.output)
    assert list(out.columns) == list(d.columns)
    assert list(out["您的性别？"]) == [1.0, 2.0] and out["用户ID"][0].startswith("MSK")
    back, _ = pyreadstat.read_sav(reidentify(res.output, res.key_file, quiet=True)["output"])
    assert list(back["用户ID"]) == ["u1", "u2"]


# --- the guided mode asks about identifiers in other columns --------------------

def guided(monkeypatch, fake_export, answers):
    monkeypatch.setattr("builtins.input", lambda prompt="": answers.pop(0))
    return mask_survey(fake_export, ip="full", latlon="full", interactive=True)


def test_the_guided_mode_shows_found_identifiers_before_saving_and_asks(fake_export, monkeypatch, capsys):
    # Columns: Enter; timestamp: n; replace in text: Enter (yes)
    answers = ["", "n", ""]
    res = guided(monkeypatch, fake_export, answers)
    out = capsys.readouterr().out
    assert answers == []
    assert "Some identifiers also appear in the following file," in out
    # Rows as in the file: the first response is below the 3 header rows.
    pattern = r"comment +Prolific ID +1 cell\(s\): row 4$"
    assert any(re.search(pattern, ln) for ln in out.splitlines())
    assert any(re.search(pattern, ln) for ln in lines(res.report))
    assert "5f1a2b3c4d5e6f7a8b9c0d1e" not in read_survey(res.output).data["comment"][0]
    assert any("(masked)" in ln for ln in lines(res.report))
    assert "mask_text=True" in out
    # The question comes before anything is written.
    assert out.index("Some identifiers also appear") < out.index("Masked file:")

    # Declined: left as they are, and the repeat command has no mask_text.
    os.remove(res.output), os.remove(res.report), os.remove(res.key_file)
    answers = ["", "n", "n"]
    res = guided(monkeypatch, fake_export, answers)
    out = capsys.readouterr().out
    assert "5f1a2b3c4d5e6f7a8b9c0d1e" in read_survey(res.output).data["comment"][0]
    assert any("NOT masked" in ln for ln in lines(res.report))
    assert "mask_text=True" not in out


def test_mask_text_and_replacing_after_the_question_give_the_same_file(fake_export, tmp_path):
    key = new_key_file(str(tmp_path / "k.txt"))
    a = mask_survey(fake_export, columns="suggested", ip="full", latlon="full", key_file=key,
                    mask_text=True, output=str(tmp_path / "a.csv"), quiet=True, interactive=False)
    x = read_survey(fake_export)
    cols = list(suggest_id_columns(x.data)["column"])
    cb = Codebook(read_key_file(key))
    originals = [v.strip() for c in cols for v in x.data[c] if v]
    ip_cols = [c for c in cols if c == "IPAddress"]
    r = survey._mask_one(x, cols, cb, "full", "full", ip_cols, None, True, False, originals)
    r = survey._mask_found_text(r, cb, originals)
    assert r["data"].equals(a.data)
    assert any("were replaced" in n for n in r["notes"])


# --- timestamps ----------------------------------------------------------------------

def stamped(tmp_path):
    """Copies the stamped example (masked file and its timestamped report) to a
    temporary folder."""
    report = next(n for n in os.listdir(FIXTURES) if re.match(r"example_survey_masked_.*_report\.txt$", n))
    file = report.replace("_report.txt", ".csv")
    for n in (report, file):
        shutil.copy(os.path.join(FIXTURES, n), tmp_path)
    return str(tmp_path / report), str(tmp_path / file)


def replace_token(report, token):
    """Writes the report back with another timestamp at its end (or none)."""
    content = ts.split_timestamp(report)["content"]
    with open(report, "wb") as f:
        f.write(content)
    if token is not None:
        ts.append_timestamp(report, token)


def test_der_lengths_are_written_in_short_and_long_form():
    assert ts.der(0x04, bytes([1, 2, 3])) == bytes([0x04, 3, 1, 2, 3])
    assert ts.der(0x04, bytes(200))[:3] == bytes([0x04, 0x81, 200])
    assert ts.der(0x04, bytes(300))[:4] == bytes([0x04, 0x82, 0x01, 0x2c])
    assert ts.der_read(ts.der(0x30, ts.der(0x04, bytes(300))))["value"] == ts.der(0x04, bytes(300))


def test_timestamps_from_digicert_and_sectigo_at_the_end_of_the_report_are_valid(tmp_path):
    report, _ = stamped(tmp_path)
    ls = lines(report)
    assert ls.count(ts.TS_BEGIN) == 1 and ls[-1] == ts.TS_END
    parts = ts.split_timestamp(report)
    token = ts.read_timestamp(parts["token"])
    assert token["imprint"] == hashlib.sha256(parts["content"]).digest()
    v = ts.verify_token(token)
    assert v["valid"] and "DigiCert" in v["service"]
    assert ts.report_timestamp(report)["status"] == "valid"
    sectigo = os.path.join(FIXTURES, "sectigo_report.txt")
    v = ts.verify_token(ts.read_timestamp(ts.split_timestamp(sectigo)["token"]))
    assert v["valid"] and "Sectigo" in v["service"]
    assert ts.report_timestamp(sectigo)["status"] == "valid"


def test_the_timestamp_is_read_back_with_windows_line_endings_too(tmp_path):
    report, _ = stamped(tmp_path)
    token = ts.split_timestamp(report)["token"]
    path = str(tmp_path / "r.txt")
    with open(path, "wb") as f:
        f.write(b"line one\r\nline two\r\n\r\n")
    ts.append_timestamp(path, token)
    raw = open(path, "rb").read()
    assert not re.search(rb"[^\r]\n", raw)
    parts = ts.split_timestamp(path)
    assert parts["token"] == token
    assert parts["content"] == b"line one\r\nline two\r\n\r\n"


def test_a_timestamp_from_a_service_without_a_trusted_certificate_is_not_valid():
    with open(os.path.join(FIXTURES, "freetsa.tsr"), "rb") as f:
        v = ts.verify_token(ts.read_timestamp(f.read()))
    assert not v["valid"] and "trusted authority" in v["why"]


def test_a_damaged_or_altered_timestamp_is_not_valid(tmp_path):
    report, _ = stamped(tmp_path)
    token = ts.split_timestamp(report)["token"]
    t = ts.read_timestamp(token)
    # Change one byte of the signature.
    at = token.index(t["signature"]) + 10
    bad = bytearray(token)
    bad[at] ^= 0xff
    replace_token(report, bytes(bad))
    assert ts.report_timestamp(report)["status"] == "invalid"
    # Change the time inside the signed content.
    bad = bytearray(token)
    at = token.index(t["time"].strftime("%Y%m%d").encode())
    bad[at + 3] += 1
    replace_token(report, bytes(bad))
    assert ts.report_timestamp(report)["status"] == "invalid"
    replace_token(report, token[:100])
    assert ts.report_timestamp(report)["status"] == "invalid"
    # Letters that are not base64, or no end line.
    replace_token(report, token)
    ls = lines(report)
    ls[-4] = "not a timestamp !!"
    write_lines(report, ls)
    assert ts.report_timestamp(report)["status"] == "invalid"
    write_lines(report, ls[:-1])
    res = ts.report_timestamp(report)
    assert res["status"] == "invalid" and "damaged" in res["why"]


def test_verify_report_finds_edits_to_the_masked_file_the_report_or_a_missing_timestamp(tmp_path, capsys):
    report, file = stamped(tmp_path)
    res = verify_report(file, quiet=True)
    assert bool(res["matches_report"][0]) and res["timestamp"][0] == "valid"
    assert res["masked_columns"][0] == "IPAddress, LocationLatitude, LocationLongitude, PROLIFIC_PID"
    assert bool(verify_report(report, quiet=True)["matches_report"][0])
    verify_report(file)
    assert "valid. The report has not changed since" in capsys.readouterr().out

    ls = lines(file)
    ls[3] = ls[3].replace("MSK", "MSX", 1)
    write_lines(file, ls)
    res = verify_report(file, quiet=True)
    assert not res["matches_report"][0] and res["timestamp"][0] == "valid"
    verify_report(file)
    assert "NO, the file was changed" in capsys.readouterr().out

    ls = lines(report)
    write_lines(report, ["Rows: 6" if ln.startswith("Rows") else ln for ln in ls])
    assert verify_report(file, quiet=True)["timestamp"][0] == "changed"
    verify_report(file)
    assert "THE REPORT WAS CHANGED" in capsys.readouterr().out

    replace_token(report, None)
    assert verify_report(file, quiet=True)["timestamp"][0] == "missing"
    verify_report(file)
    assert "timestamp at its end was removed" in capsys.readouterr().out


def test_a_renamed_copy_of_a_report_is_recognized(tmp_path):
    report, file = stamped(tmp_path)
    copy = report.replace("_report.txt", "_report copy.txt")
    os.rename(report, copy)
    res = verify_report(copy, quiet=True)
    assert bool(res["matches_report"][0]) and res["timestamp"][0] == "valid"
    assert verify_report(file, quiet=True)["report"][0] == os.path.basename(copy)
    ls = lines(copy)
    ls[0] = "My report"
    write_lines(copy, ls)
    assert verify_report(copy, quiet=True)["timestamp"][0] == "changed"
    other = tmp_path / "notes.txt"
    other.write_text("not a report\n")
    with pytest.raises(ValueError, match="not a surveyIDmasker report"):
        verify_report(str(other))


def test_a_masked_file_that_was_only_renamed_is_recognized_by_its_content(tmp_path, capsys):
    report, file = stamped(tmp_path)
    assert not verify_report(file, quiet=True)["renamed"][0]
    new = str(tmp_path / "Study 1 data.csv")
    os.rename(file, new)
    for res in (verify_report(new, quiet=True), verify_report(report, quiet=True)):
        assert res["file"][0] == "Study 1 data.csv"
        assert res["listed_as"][0] == os.path.basename(file)
        assert res["renamed"][0] and res["matches_report"][0] and res["timestamp"][0] == "valid"
    verify_report(new)
    assert "yes, only the file name changed" in capsys.readouterr().out
    # Renamed and changed: nothing connects it to the report anymore.
    ls = lines(new)
    ls[3] = ls[3].replace("MSK", "MSX", 1)
    write_lines(new, ls)
    assert pd.isna(verify_report(new, quiet=True)["report"][0])
    res = verify_report(report, quiet=True)
    assert pd.isna(res["matches_report"][0])
    verify_report(report)
    assert "file not found" in capsys.readouterr().out


def test_a_report_whose_fingerprint_line_was_damaged_still_lists_the_file(tmp_path, capsys):
    report, file = stamped(tmp_path)
    write_lines(report, [ln.replace("SHA-256 of masked file", "SHA-266 of masked file", 1) if
                         ln.startswith("SHA-256 of masked file") else ln for ln in lines(report)])
    res = verify_report(report, quiet=True)
    assert res["file"][0] == os.path.basename(file)
    assert pd.isna(res["matches_report"][0]) and res["timestamp"][0] == "changed"
    verify_report(report)
    assert "cannot tell" in capsys.readouterr().out


def test_text_added_after_the_timestamp_is_a_change_and_its_fingerprints_are_not_used(tmp_path):
    report, file = stamped(tmp_path)
    ls = lines(file)
    ls[3] = ls[3].replace("MSK", "MSX", 1)
    write_lines(file, ls)
    # Someone adds the fingerprint of the edited file after the timestamp.
    with open(report, "a", encoding="utf-8") as f:
        f.write(f"\nMasked file:     {os.path.basename(file)}\n"
                f"SHA-256 of masked file: {hashlib.sha256(open(file, 'rb').read()).hexdigest()}\n")
    res = verify_report(file, quiet=True)
    assert res["timestamp"][0] == "changed" and not res["matches_report"][0]


def test_verify_report_works_without_a_timestamp_and_for_files_without_a_report(fake_export):
    res = mask_survey(fake_export, columns="suggested", ip="full", latlon="full", quiet=True,
                      interactive=False)
    out = verify_report(res.output, quiet=True)
    assert bool(out["matches_report"][0]) and out["timestamp"][0] == "none"
    assert res.timestamped is False
    assert not any(ln.startswith("Timestamp:") for ln in lines(res.report))
    os.remove(res.report)
    out = verify_report(res.output, quiet=True)
    assert pd.isna(out["report"][0]) and pd.isna(out["matches_report"][0])
    assert "PROLIFIC_PID" in out["masked_columns"][0]


def test_verify_report_checks_every_file_of_a_batch_report(fake_export):
    second = os.path.join(os.path.dirname(fake_export), "study2.csv")
    shutil.copy(fake_export, second)
    res = mask_survey([fake_export, second], columns="suggested", ip="full", latlon="full",
                      quiet=True, interactive=False)
    out = verify_report(res.report, quiet=True)
    assert len(out) == 2 and out["matches_report"].all()
    assert bool(verify_report(res.output[second], quiet=True)["matches_report"][0])


def test_without_an_answer_from_the_services_masking_still_works_and_the_report_says_so(
        fake_export, monkeypatch):
    monkeypatch.setattr(ts, "request_timestamp", lambda url, request: None)
    res = mask_survey(fake_export, columns="suggested", ip="full", latlon="full", timestamp=True,
                      quiet=True, interactive=False)
    assert res.timestamped is False and os.path.exists(res.output)
    assert any(re.match(r"^Timestamp: +not obtained", ln) for ln in lines(res.report))
    assert ts.split_timestamp(res.report)["token"] is None
    assert verify_report(res.output, quiet=True)["timestamp"][0] == "none"


def test_a_timestamp_of_another_file_is_not_kept(fake_export, tmp_path, monkeypatch):
    report, _ = stamped(tmp_path)
    other = ts.split_timestamp(report)["token"]
    monkeypatch.setattr(ts, "request_timestamp", lambda url, request: other)
    res = mask_survey(fake_export, columns="suggested", ip="full", latlon="full", timestamp=True,
                      quiet=True, interactive=False)
    assert res.timestamped is False
    assert ts.split_timestamp(res.report)["token"] is None


def test_a_timestamp_that_checks_out_is_added_at_the_end_of_the_report(fake_export, monkeypatch):
    """A fake service that returns the fixture's token with the right imprint
    and nonce is not possible without its key, so check the flow with a
    stand-in for the checks."""
    def fake_stamp(path, services=None):
        ts.append_timestamp(path, b"token")
        return "Test service"
    monkeypatch.setattr(ts, "stamp_file", fake_stamp)
    res = mask_survey(fake_export, columns="suggested", ip="full", latlon="full", timestamp=True,
                      quiet=True, interactive=False)
    assert res.timestamped is True
    ls = lines(res.report)
    assert "Timestamp:       at the end of this report" in ls
    assert ls[-1] == ts.TS_END and ls[-3] == ts.TS_BEGIN and ls[-4] == ""


def test_the_guided_mode_asks_for_a_timestamp_and_enter_means_yes(monkeypatch, capsys):
    answers = ["maybe", ""]
    monkeypatch.setattr("builtins.input", lambda prompt="": answers.pop(0))
    assert survey._choose_timestamp() is True
    assert "Please type y or n" in capsys.readouterr().out
    answers[:] = ["n"]
    assert survey._choose_timestamp() is False
    assert "independent timestamp" in capsys.readouterr().out


def _online(host="timestamp.sectigo.com"):
    try:
        socket.create_connection((host, 443), timeout=3).close()
        return True
    except OSError:
        return False


@pytest.mark.skipif(not _online(), reason="needs an internet connection")
def test_a_real_timestamp_can_be_obtained_and_checked(fake_export):
    res = mask_survey(fake_export, columns="suggested", ip="full", latlon="full", timestamp=True,
                      quiet=True, interactive=False)
    assert res.timestamped is True
    assert verify_report(res.output, quiet=True)["timestamp"][0] == "valid"
