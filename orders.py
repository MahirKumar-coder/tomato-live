import hashlib
import hmac
import os
import time
import re

from typing import Literal
from fastapi import Header, Request
from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool

from core import (
    app,
    db,
    Body,
    Point,
    User,
    require
)

class Create(Body):
    restaurant_id: int = Field(
        gt=0,
        lt=2**63
    )

    total: int = Field(
        gt=0,
        le=100000000
    )

    dropoff: Point | None = None


class Change(Body):
    status: Literal[
        "ACCEPTED",
        "READY",
        "PICKED_UP",
        "DELIVERED",
        "CANCELLED"
    ]

def lookup(c, oid):

    row = c.execute(
        "SELECT * FROM orders WHERE id=?",
        (oid,)
    ).fetchone()

    require(
        row,
        404,
        "Order not found"
    )

    return dict(row)


def public(row):

    return {
        k: v
        for k, v in row.items()
        if k not in ("idem", "payload")
    }


def visible(c, oid, user):

    order = lookup(c, oid)

    uid, role = user

    require(
        role == "admin"
        or order.get(role + "_id") == uid,
        403,
        "You cannot access this order"
    )

    return public(order)

@app.post("/api/orders", status_code=201)
def create(
    body: Create,
    user: User,
    key: str = Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=128
    )
):

    uid, role = user

    require(
        role == "customer",
        403,
        "Only customers can create orders"
    )

    require(
        key.strip(),
        422,
        "Empty Idempotency-Key"
    )

    payload = body.model_dump_json()

    with db(True) as c:

        old = c.execute(
            """
            SELECT * FROM orders
            WHERE customer_id=?
            AND idem=?
            """,
            (uid, key)
        ).fetchone()

        if old:

            require(
                old["payload"] == payload,
                409,
                "Key reused with different request"
            )

            return public(dict(old))

        restaurant = c.execute(
            """
            SELECT id FROM actors
            WHERE id=?
            AND role='restaurant'
            """,
            (body.restaurant_id,)
        ).fetchone()

        require(
            restaurant,
            404,
            "Restaurant not found"
        )

        point = body.dropoff

        if point is None:

            customer = c.execute(
                """
                SELECT lat, lng
                FROM actors
                WHERE id=?
                """,
                (uid,)
            ).fetchone()

            point = Point(**dict(customer))

        now = time.time()

        oid = c.execute(
            """
            INSERT INTO orders(
                customer_id,
                restaurant_id,
                total,
                lat,
                lng,
                created,
                changed,
                idem,
                payload
            )
            VALUES(?,?,?,?,?,?,?,?,?)
            """,
            (
                uid,
                body.restaurant_id,
                body.total,
                point.lat,
                point.lng,
                now,
                now,
                key,
                payload
            )
        ).lastrowid

        return public(lookup(c, oid))

@app.get("/api/orders/{id}")
def get_order(
    id: int,
    user: User
):

    with db() as c:

        return visible(
            c,
            id,
            user
        )

@app.post("/api/orders/{id}/status")
def change(
    id: int,
    body: Change,
    user: User
):

    with db(True) as c:

        order = visible(c, id, user)

        target = body.status

        role = user[1]

        if target == "CANCELLED":

            allowed = {
                "customer": {
                    "PLACED"
                },

                "restaurant": {
                    "PLACED",
                    "ACCEPTED"
                },

                "admin": {
                    "PLACED",
                    "ACCEPTED",
                    "READY"
                }
            }

            require(
                role in allowed,
                403,
                "Cannot cancel order"
            )

            require(
                order["status"] in allowed[role],
                409,
                "Too late to cancel"
            )

            c.execute(
                """
                DELETE FROM jobs
                WHERE order_id=?
                """,
                (id,)
            )

            c.execute(
                """
                UPDATE offers
                SET state='VOID'
                WHERE order_id=?
                AND state='OPEN'
                """,
                (id,)
            )

        else:

            transitions = {

                "ACCEPTED": (
                    "PLACED",
                    "restaurant"
                ),

                "READY": (
                    "ACCEPTED",
                    "restaurant"
                ),

                "PICKED_UP": (
                    "READY",
                    "rider"
                ),

                "DELIVERED": (
                    "PICKED_UP",
                    "rider"
                )
            }

            previous, owner = transitions[target]

            require(
                role in (owner, "admin"),
                403,
                "Wrong role"
            )

            require(
                order["status"] == previous,
                409,
                "Invalid status transition"
            )

            require(
                order["paid"],
                409,
                "Payment not completed"
            )

            if owner == "rider":

                require(
                    order["rider_id"],
                    409,
                    "No rider assigned"
                )

            if target == "READY":

                c.execute(
                    """
                    INSERT INTO jobs(
                        order_id,
                        due
                    )
                    VALUES(?,?)
                    """,
                    (
                        id,
                        time.time()
                    )
                )

        c.execute(
            """
            UPDATE orders
            SET status=?,
                changed=?
            WHERE id=?
            """,
            (
                target,
                time.time(),
                id
            )
        )

        return public(lookup(c, id))

class Payment(Body):

    order_id: int = Field(
        gt=0,
        lt=2**63
    )

    amount: int = Field(
        gt=0,
        le=100000000
    )


class Event(Body):

    id: str = Field(
        min_length=1,
        max_length=200
    )

    type: Literal["payment.succeeded"]

    data: Payment 

def apply_payment(event):

    with db(True) as c:

        order = lookup(
            c,
            event.data.order_id
        )

        require(
            order["status"] == "PLACED"
            and not order["paid"],
            409,
            "Already paid or closed"
        )

        require(
            order["total"] == event.data.amount,
            409,
            "Payment amount mismatch"
        )

        existing = c.execute(
            """
            SELECT 1
            FROM payments
            WHERE event=?
            """,
            (event.id,)
        ).fetchone()

        require(
            not existing,
            409,
            "Duplicate payment event"
        )

        c.execute(
            """
            INSERT INTO payments(
                event,
                order_id
            )
            VALUES(?,?)
            """,
            (
                event.id,
                order["id"]
            )
        )

        c.execute(
            """
            UPDATE orders
            SET paid=1
            WHERE id=?
            """,
            (order["id"],)
        )

        return {
            "received": True
        }

@app.post(
    "/api/payments/webhook",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "example": {
                        "id": "evt_001",
                        "type": "payment.succeeded",
                        "data": {
                            "order_id": 1,
                            "amount": 25000
                        }
                    }
                }
            }
        }
    }
)
async def webhook(
    request: Request,
    x_signature: str = Header(default="")
):

    raw = await request.body()

    match = re.fullmatch(
        r"t=([0-9]{1,12}),\s*v1=([a-fA-F0-9]{64})",
        x_signature
    )

    require(
        match
        and abs(
            time.time() - int(match[1])
        ) <= 300,
        401,
        "Invalid timestamp or signature"
    )

    secret = os.environ["WEBHOOK_SECRET"]

    signed_payload = (
        match[1].encode()
        + b"."
        + raw
    )

    expected_signature = hmac.new(
        secret.encode(),
        signed_payload,
        hashlib.sha256
    ).hexdigest()

    require(
        hmac.compare_digest(
            expected_signature,
            match[2].lower()
        ),
        401,
        "Invalid signature"
    )

    try:

        event = Event.model_validate_json(raw)

    except ValidationError:

        require(
            False,
            422,
            "Invalid payment event"
        )

    return await run_in_threadpool(
        apply_payment,
        event
    )