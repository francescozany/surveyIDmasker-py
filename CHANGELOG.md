# surveyidmasker (Python) 0.3.3

Port of surveyIDmasker (R) 0.3.3. Codes and key files are unchanged, so R and Python
stay interchangeable.

* **Excel files with several sheets**: every sheet is masked with the same key, and the
  masked file keeps all the sheets (values only, not formatting). Sheets are listed as
  `study.xlsx [Data]` in the screen output, the report (one section per sheet) and the
  `columns=`, `ip=` and `latlon=` rules. `check_survey()`, `reidentify()` and
  `verify_report()` read every sheet; `read_survey()` and `list_columns()` take `sheet=`.
* Columns that are already masked are not suggested again, and a file with nothing else to
  mask gives the error "This file is already masked".
* The free-text scan lists the rows where each identifier was found ("row 5", "rows 5, 9, 12"),
  on screen and in the report, and no longer mistakes the end of a random ID in a file name
  for an MTurk worker ID.
* `reidentify()` restores codes written next to a dash (`img-MSK...-v2.jpg`).
* Guided mode shows identifiers found in other columns before saving and asks whether to
  replace them with the same codes as in the masked columns. In one-line calls this happens
  only with `mask_text=True`.
* **Timestamped reports**: `mask_survey(timestamp=True)` (`--timestamp`) gets an independent
  RFC 3161 timestamp of the report from a public service (only the report's SHA-256
  fingerprint is sent) and adds it at the end of the report. If no service answers, everything
  is still saved and the report says so. Needs the `certifi` package (installed with it).
* New `verify_report()` (`surveyidmasker verify`): checks that masked files have not changed
  since their report was written, that a timestamped report has not changed since it was
  timestamped, and lists the masked columns. Renamed files and reports are recognized.
* The one-line command printed at the end uses forward slashes, which work on every system,
  and `columns=`, `ip=` and `latlon=` accept file names written with either kind of slash.
* `quiet=True` silences the messages of `mask_survey()`, `reidentify()`, `check_survey()` and
  `verify_report()`.

# surveyidmasker (Python) 0.3.0

Port of surveyIDmasker (R) 0.3.0.

* Several files can be masked in one run with the same key: give a list of files
  or a folder to `mask_survey()` (or several files to the command line). The same
  identifier gets the same code in every file, and one combined report lists every
  file, its masked columns and checksum.
* Columns and IP/location rules can be set per file with a dict keyed by file name,
  e.g. studies with different IRB rules on what can be shared.
* Reports say which key was used by the time it was created (never the key itself);
  the key file keeps the list of every file masked with it.
* Identifiers from all files being masked are looked for in the free text of each file.
* Codes that keep a region now separate it from the code with `_`, and US states are
  written the ISO 3166-2 way: `MSKIT_...`, `MSKUS-CT_...`. Codes made before (no `_`)
  can still be re-identified.
* `reidentify()` takes several files (or a folder) at once, and a wrong key says when
  it was created.
* `reverse_geocoder` is now installed with the package (no `[location]` extra).
* Stata `.dta` files are supported.
* `check_survey()` (and `surveyidmasker check`) lists what still looks identifying in a
  file, e.g. a masked file before sharing it.
* Location and contact columns such as `zip`, `city`, `region`, `areacode` and `phone` are
  suggested, and phone numbers are looked for in free text.
* The report ends with a sentence ready to paste into a methods section or a replication
  README, followed by the reference.
* IDs stored as numbers (SPSS, Stata, Excel) are written in full before masking, so
  `100000` gets the same code as the text `"100000"` in a CSV.
* CSV files must be UTF-8 (a clear error otherwise); an empty file gives a clear error.
* When an ID contains another, the longer one is replaced whole in free text.
* `CODES.md` explains how the codes are made, with test values (checked in the tests).
* In the guided mode, files are given as paths (drag them into the terminal) instead
  of a file window.
* Checked against R 0.3.0 (current): identical output on the example files (CSV, SPSS, Stata, Excel), single and
  batch, apart from the readable region prefix and trailing spaces in Excel cells
  (R trims them).

# surveyidmasker (Python) 0.2.0

First release of the Python port of the surveyIDmasker R package (R version 0.2.0).

* Same functions as the R package: `mask_survey()`, `mask_values()`, `reidentify()`,
  `list_columns()`, `suggest_id_columns()`, `scan_text()`, `new_key_file()`,
  `read_survey()`, plus a `surveyidmasker` command-line tool.
* Codes and key files are byte-compatible with the R package.
* Checked against the R package on 52 example survey files (Qualtrics, Credamo,
  lab data; CSV, SPSS, Excel): identical output wherever R produces output.
* Country/state of coordinates (`latlon="country_state"`) uses the offline
  `reverse_geocoder` database. Points within about 10 km of a border or coast
  get a plain `MSK` code (or the country only, for the US) instead of a
  possibly wrong region.
* Excel/CSV cells keep trailing spaces (R's Excel reader trims them).
