# surveyIDmasker (Python)

Mask participant identifiers in survey exports before sharing them. This is the
Python port of the [surveyIDmasker R package](https://github.com/francescozany/surveyIDmasker).

**Works with survey data files** in CSV, SPSS `.sav`, Stata `.dta` and Excel `.xlsx`
format: Qualtrics exports (extra header rows are kept), Credamo exports (Chinese column
names) and lab data files with one header row.

Prolific, CloudResearch Connect and MTurk IDs, IP addresses, locations and
emails are replaced with `MSK` plus an encrypted code, for example
`MSKBccdxZewIPBZRaFxcnEafypOrWP6dPsTkW2x`. The same value always gets the same
code within the file, so repeat participants can still be spotted. Blank cells
become `MSKblank`.

**Compatible with the R version.** The encryption is identical, so one
`_KEY_*.txt` file gives the same codes in R and in Python, and either language
can `reidentify` files masked by the other.

## Install

Python 3.11 or newer. (R users: `install.packages("surveyIDmasker")`.)

```bash
pip install git+https://github.com/francescozany/surveyIDmasker-py.git
```

To install a specific release, add `@v0.3.3` after `.git`. (From a checkout: `pip install -e .`.)

## Use

```python
from surveyidmasker import mask_survey
mask_survey()          # guided: pick the file, confirm columns, choose options
```

Type `q` at any question to exit. Nothing is saved until the end. The original
file is never changed. Files written:

- `<name>_masked_<date>_<time>.<ext>`: the file to share;
- `<name>_masked_<date>_<time>_report.txt`: what was masked, when, and with which key
  (shown only by the time it was created), plus a sentence ready to paste into
  your methods section or replication README;
- `<name>_KEY_<date>_<time>.txt`: the private key. **Keep it, never share it.**

### Several files with the same key

Mask several studies in one run, so the same participant gets the same code in
all of them:

```python
mask_survey(["study1.csv", "study2.sav", "pilot.xlsx"], columns="suggested")
mask_survey("my_project_folder", columns="suggested")   # every survey file in it
```

In the guided mode, give several paths (drag the files into the terminal).
Files with no identifier columns are skipped and listed in the report.
Rules can differ by file, e.g. studies with different IRB rules on what can be
shared:

```python
mask_survey(["study1.csv", "other_folder/study2.sav"],
            columns={"study1.csv": "suggested", "study2.sav": ["PROLIFIC_PID", "IPAddress"]},
            ip="full",
            latlon={"study1.csv": "country_state", "study2.sav": "full"})
```

A run with several files writes one masked file next to each original, plus,
in the folder of the first file, one `batch_KEY_<date>_<time>.txt` and one
`batch_masked_<date>_<time>_report.txt`. The report lists every file with its
masked columns and checksum, and names the key only by when it was created.
The key file keeps the list of every file masked with it. `reidentify()` also
takes several files or a folder.

### Excel files with several sheets

Every sheet is masked, with the same key, and the masked file keeps all of them
(values only, not the formatting). Sheets are named like `study.xlsx [Data]`, so
rules can differ by sheet:

```python
mask_survey("study.xlsx", columns={"study.xlsx [Data]": "suggested",
                                   "study.xlsx [Pilot]": ["workerId"]})
list_columns("study.xlsx", sheet="Pilot")     # one sheet at a time
```

### Timestamped report and checking it

```python
res = mask_survey("my_study.csv", columns="suggested", timestamp=True)
verify_report(res.output)     # or verify_report("my_study_masked_..._report.txt")
```

`timestamp=True` gets an independent [RFC 3161](https://www.rfc-editor.org/rfc/rfc3161)
timestamp of the report from a public service (only its SHA-256 fingerprint is sent, and
an internet connection is needed). It is added at the end of the report and shows that the
report existed at that time and has not changed since. `verify_report()` also checks
that the masked files still match the fingerprints in the report (a renamed file or report
is recognized) and lists their masked columns. If no service answers, everything is still
saved and the report says so.

### In one line (scripts, AI agents)

Anything you pass is not asked:

```python
from surveyidmasker import list_columns, mask_survey, reidentify

list_columns("my_study.sav")      # column numbers; * = suggested
res = mask_survey("my_study.sav",
                  columns=[4, 14, 15, 36],      # numbers, names, or "suggested"
                  ip="full",                    # "full" or "country_state"
                  latlon="country_state")       # "full" or "country_state"
reidentify(res.output, key_file=res.key_file)
```

Command line:

```bash
surveyidmasker columns my_study.sav
surveyidmasker mask my_study.csv --columns suggested --ip full --latlon full
surveyidmasker mask study1.csv study2.sav --columns suggested     # one key for both
surveyidmasker check my_study_masked_*.csv                           # anything still identifying?
surveyidmasker mask my_study.csv --columns suggested --timestamp     # timestamped report
surveyidmasker verify my_study_masked_*.csv                          # file and report unchanged?
surveyidmasker reidentify my_study_masked_*.csv --key-file my_study_KEY_*.txt
```

## Good to know

- **The key file.** Codes are the identifiers encrypted with a private key.
  Keep it with the original data and **never share it**: without it nobody can
  turn the codes back; with it you can run `reidentify`.
- **Same codes across studies**: mask them together (above) or pass `key_file=` to reuse a key.
- **Spotting repeat participants**: the same platform ID code means the same
  person. Equal IP or location codes only mean the same network or estimated
  place, so treat them as supporting evidence, not proof.
- **Country / state** (`latlon="country_state"`) uses an offline database of
  places. Points within about 10 km of a border or coast, or far from any
  place, get a plain `MSK...` code (for the US, the country only: `MSKUS_...`). Codes that keep a region look like `MSKIT_...` or `MSKUS-CT_...`: the region is always the part between `MSK` and `_`.
  This can differ slightly from the R version, which uses a world map. It only
  changes the readable prefix, never the encrypted part.
- **IP addresses with country/state** need the free DB-IP "IP to City Lite" CSV
  from <https://db-ip.com/db/lite.php> (`ip_db="path/to/dbip-city-lite.csv"`).
  IP geolocation by DB-IP (db-ip.com), CC BY 4.0: please credit it.
- **Free text**: other columns are checked for things that look like IDs,
  emails, IP addresses or phone numbers, and the rows where they were found are listed.
  Use `mask_text=True` to replace them too (the guided mode asks before saving).
- **Location details** such as `zip`, `city` or `region` columns (added by some
  geolocation steps) are suggested too: a zip code can identify a person.
- **CSV files must be UTF-8**, as Qualtrics and most tools save them. Other
  encodings (e.g. CSVs saved by Excel in China) are refused with an error: save
  the file again as "CSV UTF-8" first.
- **Excel files** keep all their sheets, but only values are written, not the formatting.
- **Before sharing**, `check_survey("my_study_masked_....csv")` lists anything
  that still looks identifying.
- Your survey responses never leave your computer. How the codes are made is
  explained in [CODES.md](CODES.md).

## Tests

```bash
pip install -e ".[dev]" && pytest
```

## Cite

> Zanibellato, F. (2026). *surveyIDmasker: Mask participant identifiers in
> survey exports (Python port)* (Version 0.3.3). Zenodo. https://doi.org/10.5281/zenodo.25502684

The R package has its own record: https://doi.org/10.5281/zenodo.23599338
