"""Spreadsheet imports stop before a compressed file can expand without limit."""

import pytest
from fastapi import HTTPException

from file_utils import iter_spreadsheet_rows


def test_csv_import_rejects_more_than_the_row_cap(monkeypatch):
    import file_utils

    monkeypatch.setattr(file_utils, "MAX_IMPORT_ROWS", 2)
    content = b"name,sku\nA,A-1\nB,B-1\nC,C-1\n"
    with pytest.raises(HTTPException) as caught:
        list(file_utils.iter_spreadsheet_rows(content, ".csv"))
    assert caught.value.status_code == 413
