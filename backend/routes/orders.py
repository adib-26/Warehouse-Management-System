"""Purchase orders, sales orders, and cycle counts."""

from fastapi import APIRouter, Depends, HTTPException

from database import get_db
from schemas import CycleCountCreate, PurchaseOrderCreate, SalesOrderCreate
from security import log_audit, require_permission
from stock import InsufficientStock, apply_warehouse_delta, warehouse_quantity

router = APIRouter()


def _insert_order(cur, table, party_column, party_id, warehouse_id, reference, notes):
    cur.execute(
        f"""
        INSERT INTO {table}
            ({party_column}, warehouse_id, reference, notes, status)
        VALUES (?, ?, ?, ?, 'open')
        """,
        (party_id, warehouse_id, reference, notes),
    )
    return int(cur.lastrowid)


@router.post("/purchase-orders", status_code=201)
def create_purchase_order(
    body: PurchaseOrderCreate,
    user: dict = Depends(require_permission("inbound", "write")),
):
    conn = get_db()
    try:
        cur = conn.cursor()
        supplier = cur.execute(
            "SELECT id FROM suppliers WHERE id=? AND deleted=0", (body.supplier_id,)
        ).fetchone()
        if supplier is None:
            raise HTTPException(status_code=404, detail="Supplier not found")
        warehouse = cur.execute(
            "SELECT id FROM warehouses WHERE id=? AND active=1 AND is_forecast_test=0",
            (body.warehouse_id,),
        ).fetchone()
        if warehouse is None:
            raise HTTPException(
                status_code=404, detail="Warehouse not found or inactive"
            )
        order_id = _insert_order(
            cur,
            "purchase_orders",
            "supplier_id",
            body.supplier_id,
            body.warehouse_id,
            body.reference,
            body.notes,
        )
        for line in body.lines:
            cur.execute(
                """
                INSERT INTO purchase_order_lines (purchase_order_id, product_id, quantity)
                VALUES (?, ?, ?)
                """,
                (order_id, line.product_id, line.quantity),
            )
        log_audit(
            cur,
            user,
            "CREATE",
            "inbound",
            "purchase_order",
            order_id,
            "Created purchase order",
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {"id": order_id, "status": "open"}


@router.post("/purchase-orders/{order_id}/receive", status_code=201)
def receive_purchase_order(
    order_id: int, user: dict = Depends(require_permission("inbound", "write"))
):
    """Receive every remaining line into the order's warehouse."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        order = cur.execute(
            "SELECT * FROM purchase_orders WHERE id=? FOR UPDATE", (order_id,)
        ).fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Purchase order not found")
        if order["status"] == "received":
            raise HTTPException(
                status_code=409, detail="Purchase order is already received"
            )
        lines = cur.execute(
            "SELECT * FROM purchase_order_lines WHERE purchase_order_id=?",
            (order_id,),
        ).fetchall()
        for line in lines:
            remaining = line["quantity"] - line["received_quantity"]
            if remaining <= 0:
                continue
            product = cur.execute(
                "SELECT id, batch_tracking_enabled_at FROM products "
                "WHERE id=? AND deleted=0 AND is_forecast_test=0 FOR UPDATE",
                (line["product_id"],),
            ).fetchone()
            if product is None:
                raise HTTPException(status_code=404, detail="Product not found")
            if product["batch_tracking_enabled_at"]:
                raise HTTPException(
                    status_code=409,
                    detail="Receive batch-tracked products through inventory batches.",
                )
            apply_warehouse_delta(cur, product["id"], order["warehouse_id"], remaining)
            cur.execute(
                "UPDATE products SET quantity=quantity+?, updated_at=UTC_TIMESTAMP() WHERE id=?",
                (remaining, product["id"]),
            )
            cur.execute(
                """
                INSERT INTO movements
                    (product_id, action_type, delta, reason, source, warehouse_id, created_by)
                VALUES (?, 'STOCK_IN', ?, ?, 'purchase-order', ?, ?)
                """,
                (
                    product["id"],
                    remaining,
                    f"Purchase order #{order_id}",
                    order["warehouse_id"],
                    user["id"],
                ),
            )
            cur.execute(
                "UPDATE purchase_order_lines SET received_quantity=quantity WHERE id=?",
                (line["id"],),
            )
        cur.execute(
            "UPDATE purchase_orders SET status='received' WHERE id=?", (order_id,)
        )
        log_audit(
            cur,
            user,
            "RECEIVE",
            "inbound",
            "purchase_order",
            order_id,
            "Received purchase order",
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {"id": order_id, "status": "received"}


@router.post("/sales-orders", status_code=201)
def create_sales_order(
    body: SalesOrderCreate,
    user: dict = Depends(require_permission("outbound", "write")),
):
    conn = get_db()
    try:
        cur = conn.cursor()
        customer = cur.execute(
            "SELECT id FROM customers WHERE id=? AND deleted=0", (body.customer_id,)
        ).fetchone()
        if customer is None:
            raise HTTPException(status_code=404, detail="Customer not found")
        order_id = _insert_order(
            cur,
            "sales_orders",
            "customer_id",
            body.customer_id,
            body.warehouse_id,
            body.reference,
            body.notes,
        )
        for line in body.lines:
            cur.execute(
                """
                INSERT INTO sales_order_lines (sales_order_id, product_id, quantity)
                VALUES (?, ?, ?)
                """,
                (order_id, line.product_id, line.quantity),
            )
        log_audit(
            cur,
            user,
            "CREATE",
            "outbound",
            "sales_order",
            order_id,
            "Created sales order",
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {"id": order_id, "status": "open"}


@router.post("/cycle-counts", status_code=201)
def record_cycle_count(
    body: CycleCountCreate,
    user: dict = Depends(require_permission("stock", "write")),
):
    """Set a warehouse balance to the counted quantity and post the difference."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        product = cur.execute(
            "SELECT id, name, quantity, batch_tracking_enabled_at FROM products "
            "WHERE id=? AND deleted=0 AND archived=0 AND is_forecast_test=0 FOR UPDATE",
            (body.product_id,),
        ).fetchone()
        if product is None:
            raise HTTPException(status_code=404, detail="Product not found")
        if product["batch_tracking_enabled_at"]:
            raise HTTPException(
                status_code=409, detail="Cycle-count batch-tracked stock on its lots."
            )
        expected = warehouse_quantity(cur, body.product_id, body.warehouse_id)
        delta = body.counted_quantity - expected
        if delta != 0:
            try:
                apply_warehouse_delta(cur, body.product_id, body.warehouse_id, delta)
            except InsufficientStock as exc:
                raise HTTPException(
                    status_code=409, detail="Count is below zero"
                ) from exc
            cur.execute(
                "UPDATE products SET quantity=quantity+?, updated_at=UTC_TIMESTAMP() "
                "WHERE id=? AND quantity+?>=0",
                (delta, body.product_id, delta),
            )
            if cur.rowcount != 1:
                raise HTTPException(
                    status_code=409, detail="Count would make stock negative"
                )
            cur.execute(
                """
                INSERT INTO movements
                    (product_id, action_type, delta, reason, source, warehouse_id, created_by)
                VALUES (?, 'STOCK_ADJUST', ?, ?, 'cycle-count', ?, ?)
                """,
                (
                    body.product_id,
                    delta,
                    body.notes or "Cycle count",
                    body.warehouse_id,
                    user["id"],
                ),
            )
        cur.execute(
            """
            INSERT INTO cycle_counts
                (warehouse_id, product_id, expected_quantity, counted_quantity, notes)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                body.warehouse_id,
                body.product_id,
                expected,
                body.counted_quantity,
                body.notes,
            ),
        )
        count_id = int(cur.lastrowid)
        log_audit(
            cur,
            user,
            "CYCLE_COUNT",
            "stock",
            "cycle_count",
            count_id,
            f"Counted '{product['name']}' as {body.counted_quantity} (was {expected})",
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {
        "id": count_id,
        "expected_quantity": str(expected),
        "counted_quantity": str(body.counted_quantity),
    }


@router.get("/notifications")
def list_notifications(user: dict = Depends(require_permission("reports", "read"))):
    """Low-stock products and open purchase orders waiting to be received."""
    conn = get_db()
    try:
        low_stock = conn.execute(
            """
            SELECT id, sku, name, quantity, low_stock
            FROM products
            WHERE deleted=0 AND archived=0 AND is_forecast_test=0 AND quantity <= low_stock
            ORDER BY sku
            LIMIT 100
            """
        ).fetchall()
        open_orders = conn.execute(
            """
            SELECT id, reference, status FROM purchase_orders
            WHERE status='open' ORDER BY id DESC LIMIT 50
            """
        ).fetchall()
    finally:
        conn.close()
    return {
        "low_stock": [dict(row) for row in low_stock],
        "open_purchase_orders": [dict(row) for row in open_orders],
    }
