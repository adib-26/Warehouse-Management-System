"""Optimistic concurrency tokens derived from a row's id and updated_at."""

from fastapi import HTTPException


def row_etag(row: dict) -> str:
    stamp = row.get("updated_at") or ""
    return f'"{row["id"]}-{stamp}"'


def enforce_if_match(header: str | None, row: dict) -> None:
    """Reject an update that did not send the ETag from the copy it edited."""
    expected = row_etag(row)
    if header is None or header == "":
        raise HTTPException(
            status_code=428,
            detail="Send the If-Match header from the record's ETag.",
        )
    if header != expected and header != "*":
        raise HTTPException(
            status_code=412,
            detail="The record was updated by someone else. Refresh and try again.",
        )
