"""Mask participant identifiers in survey exports (Python port of the
surveyIDmasker R package; key files and codes are interchangeable)."""
__version__ = "0.3.3"

from .check import check_survey
from .detect import suggest_id_columns
from .key import new_key_file
from .mask import mask_values
from .read_write import read_survey
from .reidentify import reidentify
from .scan_text import scan_text
from .survey import list_columns, mask_survey
from .verify import verify_report


def citation():
    return (f"Zanibellato, F. (2026). surveyIDmasker: Mask participant identifiers in survey "
            f"exports (Python port) (Version {__version__}). Zenodo. https://doi.org/10.5281/zenodo.25502684")


__all__ = ["check_survey", "list_columns", "mask_survey", "mask_values", "new_key_file", "read_survey",
           "reidentify", "scan_text", "suggest_id_columns", "verify_report", "citation"]
