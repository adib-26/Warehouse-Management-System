"""Per-warehouse balances. products.quantity stays the derived total."""

from decimal import Decimal


class InsufficientStock(Exception):
    """The warehouse does not hold enough units for this change."""


def as_decimal(value) -> Decimal:
    return Decimal(str(value if value is not None else 0))


def warehouse_quantity(cur, product_id: int, warehouse_id: int) -> Decimal:
    row = cur.execute(
        "SELECT quantity FROM stock_balances WHERE product_id=? AND warehouse_id=?",
        (product_id, warehouse_id),
    ).fetchone()
    if row is None:
        return Decimal("0")
    return as_decimal(row["quantity"])


def allocated_quantity(cur, product_id: int) -> Decimal:
    row = cur.execute(
        "SELECT COALESCE(SUM(quantity), 0) AS quantity FROM stock_balances WHERE product_id=?",
        (product_id,),
    ).fetchone()
    return as_decimal(row["quantity"] if row else 0)


def apply_warehouse_delta(cur, product_id: int, warehouse_id: int, delta) -> None:
    """Add ``delta`` to one warehouse. Negative deltas cannot cross zero.

    Does not change ``products.quantity``. The caller updates that total in the
    same transaction when the company-wide balance changes.
    """
    amount = as_decimal(delta)
    if warehouse_id is None:
        raise InsufficientStock("A warehouse is required")
    if amount == 0:
        return
    if amount < 0:
        cur.execute(
            "UPDATE stock_balances SET quantity=quantity+?, updated_at=UTC_TIMESTAMP() "
            "WHERE product_id=? AND warehouse_id=? AND quantity+?>=0",
            (amount, product_id, warehouse_id, amount),
        )
        if cur.rowcount != 1:
            raise InsufficientStock("Insufficient stock at this warehouse")
        return
    cur.execute(
        """
        INSERT INTO stock_balances (product_id, warehouse_id, quantity)
        VALUES (?, ?, ?) AS incoming
        ON DUPLICATE KEY UPDATE
            quantity=stock_balances.quantity+incoming.quantity,
            updated_at=UTC_TIMESTAMP()
        """,
        (product_id, warehouse_id, amount),
    )
