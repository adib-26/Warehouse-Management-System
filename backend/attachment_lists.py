"""Load every attachment for a page of shipments in one query."""


def group_attachments(cur, entity_type: str, rows: list[dict]) -> None:
    if not rows:
        return
    ids = [row["id"] for row in rows]
    placeholders = ", ".join("?" for _ in ids)
    found = cur.execute(
        f"""
        SELECT id, filename, file_size, mime_type, entity_id
        FROM attachments
        WHERE entity_type=? AND entity_id IN ({placeholders})
        ORDER BY id
        """,
        [entity_type, *ids],
    ).fetchall()
    grouped = {}
    for item in found:
        grouped.setdefault(item["entity_id"], []).append(
            {
                "id": item["id"],
                "filename": item["filename"],
                "file_size": item["file_size"],
                "mime_type": item["mime_type"],
            }
        )
    for row in rows:
        row["attachments"] = grouped.get(row["id"], [])
