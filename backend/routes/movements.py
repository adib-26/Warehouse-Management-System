from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from database import get_db
from idempotency import claim_idempotency, complete_idempotency, replay_response, request_hash
from schemas import MovementCreate, StockTransferCreate
from security import require_permission, log_audit
from stock import InsufficientStock, allocated_quantity, apply_warehouse_delta, as_decimal
from typing import Optional
from decimal import Decimal

router = APIRouter()


@router.get("")
def list_movements(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    after_id: Optional[int] = Query(default=None, ge=1),
    action_type: Optional[str] = None,
    product_id: Optional[int] = None,
    user: dict = Depends(require_permission("reports", "read")),
):
    conn = get_db()
    cur = conn.cursor()

    # Keep the M5 test catalog out of operational reports and controls.
    where = "WHERE p.is_forecast_test=0"
    params = []

    if action_type:
        where += " AND m.action_type = ?"
        params.append(action_type.upper())

    if product_id:
        where += " AND m.product_id = ?"
        params.append(product_id)

    if after_id is not None:
        where += " AND m.id < ?"
        params.append(after_id)
        offset = 0

    total = cur.execute(
        f"SELECT COUNT(*) FROM movements m JOIN products p ON p.id = m.product_id {where}",
        params,
    ).fetchone()[0]

    rows = cur.execute(
        f"""
        SELECT m.id, m.product_id, m.action_type, m.delta, m.reason, m.source,
               m.batch_id, m.warehouse_id, m.reverses_movement_id, w.warehouse_code, m.created_at,
               p.name, p.sku, p.tags
        FROM movements m
        JOIN products p ON p.id = m.product_id
        LEFT JOIN warehouses w ON w.id=m.warehouse_id
        {where}
        ORDER BY m.id DESC LIMIT ? OFFSET ?
        """,
        params + [limit, offset],
    ).fetchall()
    conn.close()

    return {
        "data": [dict(r) for r in rows],
        "meta": {"total": total, "limit": limit, "offset": offset},
    }


@router.post("", status_code=201)
def create_movement(
    m: MovementCreate,
    response: Response,
    user: dict = Depends(require_permission("stock", "write")),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        replay = claim_idempotency(
            cur,
            user,
            idempotency_key,
            request_hash(m.model_dump(mode="json")),
            "POST",
            "/v1/movements",
        )
        if replay is not None:
            conn.rollback()
            return replay_response(replay)

        product = cur.execute(
            "SELECT id, quantity, low_stock, name, batch_tracking_enabled_at FROM products "
            "WHERE sku=? AND deleted=0 AND archived=0 AND is_forecast_test=0 FOR UPDATE",
            (m.sku,),
        ).fetchone()

        if not product:
            raise HTTPException(status_code=404, detail="Product not found")

        if product["batch_tracking_enabled_at"]:
            raise HTTPException(
                status_code=409,
                detail="Batch-tracked stock can only be changed through inventory batches.",
            )

        new_qty = Decimal(str(product["quantity"])) + m.delta
        if new_qty < 0:
            raise HTTPException(status_code=400, detail="Insufficient stock")
        if m.warehouse_id is not None:
            warehouse = cur.execute(
                "SELECT id FROM warehouses WHERE id=? AND active=1 AND is_forecast_test=0",
                (m.warehouse_id,),
            ).fetchone()
            if warehouse is None:
                raise HTTPException(status_code=404, detail="Warehouse not found or inactive")
            if m.delta < 0:
                try:
                    apply_warehouse_delta(cur, product["id"], m.warehouse_id, m.delta)
                except InsufficientStock as exc:
                    raise HTTPException(status_code=400, detail="Insufficient stock at this warehouse") from exc
            else:
                apply_warehouse_delta(cur, product["id"], m.warehouse_id, m.delta)
        elif m.delta < 0:
            unallocated = as_decimal(product["quantity"]) - allocated_quantity(cur, product["id"])
            if unallocated + m.delta < 0:
                raise HTTPException(
                    status_code=400,
                    detail="Insufficient unallocated stock. Choose the warehouse that holds it.",
                )

        action_type = "STOCK_IN" if m.delta > 0 else "STOCK_OUT"

        cur.execute(
            "UPDATE products SET quantity=quantity + ?, updated_at=datetime('now') "
            "WHERE id=? AND is_forecast_test=0 AND quantity + ? >= 0",
            (m.delta, product["id"], m.delta),
        )
        if cur.rowcount != 1:
            raise HTTPException(status_code=400, detail="Insufficient stock")

        cur.execute(
            "INSERT INTO movements "
            "(product_id, action_type, delta, reason, source, warehouse_id, created_by) "
            "VALUES (?, ?, ?, ?, 'manual', ?, ?)",
            (product["id"], action_type, m.delta, m.reason, m.warehouse_id, user["id"]),
        )
        movement_id = cur.lastrowid

        log_audit(cur, user, action_type, "stock", "product", product["id"], f"Adjusted '{product['name']}' by {m.delta:+.2f} ({m.reason or 'no reason'})")

        row = cur.execute("SELECT * FROM movements WHERE id=?", (movement_id,)).fetchone()
        resource = dict(row)
        resource["product_name"] = product["name"]
        resource["sku"] = m.sku
        resource["quantity_after"] = int(new_qty) if new_qty == new_qty.to_integral_value() else float(new_qty)
        resource["low_stock_warning"] = new_qty <= Decimal(str(product["low_stock"]))
        complete_idempotency(cur, user, idempotency_key, 201, resource)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    response.headers["Location"] = f"/v1/movements/{movement_id}"
    return resource


@router.post("/transfers", status_code=201)
def transfer_stock(
    body: StockTransferCreate,
    response: Response,
    user: dict = Depends(require_permission("stock", "write")),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    """Move quantity between warehouses, or from the unallocated pool into a warehouse."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        replay = claim_idempotency(
            cur,
            user,
            idempotency_key,
            request_hash(body.model_dump(mode="json")),
            "POST",
            "/v1/movements/transfers",
        )
        if replay is not None:
            conn.rollback()
            return replay_response(replay)
        product = cur.execute(
            "SELECT id, name, quantity, batch_tracking_enabled_at FROM products "
            "WHERE sku=? AND deleted=0 AND archived=0 AND is_forecast_test=0 FOR UPDATE",
            (body.sku,),
        ).fetchone()
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        if product["batch_tracking_enabled_at"]:
            raise HTTPException(
                status_code=409,
                detail="Transfer batch-tracked stock by updating the lot's warehouse.",
            )
        destination = cur.execute(
            "SELECT id FROM warehouses WHERE id=? AND active=1 AND is_forecast_test=0",
            (body.to_warehouse_id,),
        ).fetchone()
        if destination is None:
            raise HTTPException(status_code=404, detail="Destination warehouse not found or inactive")
        if body.from_warehouse_id == body.to_warehouse_id:
            raise HTTPException(status_code=400, detail="Choose two different warehouses")
        if body.from_warehouse_id is None:
            unallocated = as_decimal(product["quantity"]) - allocated_quantity(cur, product["id"])
            if unallocated < body.quantity:
                raise HTTPException(status_code=400, detail="Insufficient unallocated stock")
        else:
            source = cur.execute(
                "SELECT id FROM warehouses WHERE id=? AND active=1 AND is_forecast_test=0",
                (body.from_warehouse_id,),
            ).fetchone()
            if source is None:
                raise HTTPException(status_code=404, detail="Source warehouse not found or inactive")
            try:
                apply_warehouse_delta(cur, product["id"], body.from_warehouse_id, -body.quantity)
            except InsufficientStock as exc:
                raise HTTPException(status_code=400, detail="Insufficient stock at the source warehouse") from exc
        apply_warehouse_delta(cur, product["id"], body.to_warehouse_id, body.quantity)
        reason = body.reason or "Warehouse transfer"
        cur.execute(
            """
            INSERT INTO movements
                (product_id, action_type, delta, reason, source, warehouse_id, created_by)
            VALUES (?, 'STOCK_OUT', ?, ?, 'transfer', ?, ?)
            """,
            (product["id"], -body.quantity, reason, body.from_warehouse_id, user["id"]),
        )
        cur.execute(
            """
            INSERT INTO movements
                (product_id, action_type, delta, reason, source, warehouse_id, created_by)
            VALUES (?, 'STOCK_IN', ?, ?, 'transfer', ?, ?)
            """,
            (product["id"], body.quantity, reason, body.to_warehouse_id, user["id"]),
        )
        log_audit(
            cur,
            user,
            "TRANSFER",
            "stock",
            "product",
            product["id"],
            f"Transferred {body.quantity} of '{product['name']}' to warehouse {body.to_warehouse_id}",
        )
        payload = {
            "product_id": product["id"],
            "sku": body.sku,
            "quantity": float(body.quantity) if body.quantity != body.quantity.to_integral_value() else int(body.quantity),
            "from_warehouse_id": body.from_warehouse_id,
            "to_warehouse_id": body.to_warehouse_id,
            "quantity_after": product["quantity"],
        }
        complete_idempotency(cur, user, idempotency_key, 201, payload)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    response.headers["Location"] = f"/v1/products/{product['id']}"
    return payload


@router.post("/mine/undo", status_code=204)
def undo_my_last_manual_movement(user: dict = Depends(require_permission("stock", "write"))):
    """Reverse the signed-in user's newest manual adjustment that is still open."""
    conn = get_db()
    try:
        row = conn.execute(
            """
            SELECT m.id
            FROM movements m
            WHERE m.created_by=? AND m.source='manual'
              AND NOT EXISTS (
                  SELECT 1 FROM movements reversal WHERE reversal.reverses_movement_id=m.id
              )
            ORDER BY m.id DESC
            LIMIT 1
            """,
            (user["id"],),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="You have no manual adjustment to undo")
    return delete_movement(int(row["id"]), user)


@router.delete("/{movement_id}", status_code=204)
def delete_movement(movement_id: int, user: dict = Depends(require_permission("stock", "write"))):
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()

        movement = cur.execute(
            "SELECT id, product_id, delta, source, warehouse_id FROM movements WHERE id=? FOR UPDATE",
            (movement_id,),
        ).fetchone()

        if not movement:
            raise HTTPException(status_code=404, detail="Movement not found")

        if movement["source"] != "manual":
            raise HTTPException(
                status_code=409,
                detail="Only standalone manual stock adjustments can be undone",
            )

        # Match create_movement: deleted and archived products cannot change stock.
        product = cur.execute(
            "SELECT quantity, batch_tracking_enabled_at FROM products "
            "WHERE id=? AND deleted=0 AND archived=0 AND is_forecast_test=0 FOR UPDATE",
            (movement["product_id"],),
        ).fetchone()
        if not product:
            raise HTTPException(
                status_code=404,
                detail="The product for this movement no longer exists or is archived",
            )
        if product["batch_tracking_enabled_at"]:
            raise HTTPException(
                status_code=409,
                detail="Manual movements cannot be reversed after batch tracking is enabled.",
            )
        if Decimal(str(product["quantity"])) - Decimal(str(movement["delta"])) < 0:
            raise HTTPException(status_code=409, detail="Reversing this movement would make stock negative")
        already = cur.execute(
            "SELECT id FROM movements WHERE reverses_movement_id=?",
            (movement_id,),
        ).fetchone()
        if already:
            raise HTTPException(status_code=409, detail="This movement has already been reversed")

        cur.execute(
            "UPDATE products SET quantity = quantity - ?, updated_at=datetime('now') "
            "WHERE id=? AND is_forecast_test=0 AND quantity - ? >= 0",
            (movement["delta"], movement["product_id"], movement["delta"]),
        )
        if cur.rowcount != 1:
            raise HTTPException(status_code=409, detail="Stock changed; refresh and try again")
        if movement["warehouse_id"] is not None:
            try:
                apply_warehouse_delta(
                    cur,
                    movement["product_id"],
                    movement["warehouse_id"],
                    -Decimal(str(movement["delta"])),
                )
            except InsufficientStock as exc:
                raise HTTPException(
                    status_code=409,
                    detail="Reversing this movement would make the warehouse balance negative",
                ) from exc

        cur.execute(
            """
            INSERT INTO movements
                (product_id, action_type, delta, reason, source, warehouse_id, reverses_movement_id, created_by)
            VALUES (?, 'REVERSAL', ?, ?, 'reversal', ?, ?, ?)
            """,
            (
                movement["product_id"],
                -Decimal(str(movement["delta"])),
                f"Reversal of movement {movement_id}",
                movement["warehouse_id"],
                movement_id,
                user["id"],
            ),
        )

        log_audit(cur, user, "UNDO", "stock", "movement", movement_id, f"Reversed movement {movement_id} (delta {movement['delta']:+.2f})")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return Response(status_code=204)


stats_router = APIRouter()


@stats_router.get("")
def get_stats(
    activity_days: int = Query(default=7, ge=1, le=90),
    user: dict = Depends(require_permission("reports", "read")),
):
    conn = get_db()
    cur = conn.cursor()

    total_products = cur.execute(
        "SELECT COUNT(*) FROM products "
        "WHERE deleted=0 AND archived=0 AND is_forecast_test=0"
    ).fetchone()[0]

    total_stock = cur.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM products "
        "WHERE deleted=0 AND archived=0 AND is_forecast_test=0"
    ).fetchone()[0]

    low_stock_count = cur.execute(
        "SELECT COUNT(*) FROM products "
        "WHERE deleted=0 AND archived=0 AND is_forecast_test=0 AND quantity <= low_stock"
    ).fetchone()[0]

    activity_window = activity_days - 1
    recent_activity = cur.execute(
        "SELECT COUNT(*) FROM movements m JOIN products p ON p.id=m.product_id "
        "WHERE p.is_forecast_test=0 "
        "AND m.created_at >= DATE_SUB(UTC_DATE(), INTERVAL ? DAY)",
        (activity_window,),
    ).fetchone()[0]

    activity_by_day = cur.execute(
        "SELECT date(m.created_at) AS activity_date, COUNT(*) AS total "
        "FROM movements m JOIN products p ON p.id=m.product_id "
        "WHERE p.is_forecast_test=0 "
        "AND m.created_at >= DATE_SUB(UTC_DATE(), INTERVAL ? DAY) "
        "GROUP BY date(m.created_at) ORDER BY activity_date",
        (activity_window,),
    ).fetchall()

    conn.close()

    return {
        "total_products": total_products,
        "total_stock": total_stock,
        "low_stock_count": low_stock_count,
        "recent_activity": recent_activity,
        "activity_days": activity_days,
        "activity_by_day": [dict(row) for row in activity_by_day],
    }
