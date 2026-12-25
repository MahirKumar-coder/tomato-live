import math
import time
import logging

from core import (
    app,
    db,
    init,
    User,
    Point,
    ping,
    distance,
    require
)

from orders import (
    public,
    lookup
)


RADIUS = 5

OFFER_TIMEOUT = 30

OFFLINE_TIMEOUT = 60

RETRY_INTERVAL = 1

RIDER_COOLDOWN = 30

LOAD = """
(
    SELECT COUNT(*)
    FROM orders o
    WHERE o.rider_id = a.id
    AND o.status IN (
        'READY',
        'PICKED_UP'
    )
)
"""


RESERVED = """
(
    SELECT COUNT(*)
    FROM offers f
    WHERE f.rider_id = a.id
    AND f.state = 'OPEN'
    AND f.expires > ?
)
"""

def self_only(user, uid):

    require(
        user == (uid, "rider"),
        403,
        "Rider identity mismatch"
    )


@app.post("/api/riders/{id}/location")
def location(
    id: int,
    body: Point,
    user: User
):

    self_only(user, id)

    with db(True) as c:

        ping(
            c,
            id,
            body
        )

    return {
        "ok": True,
        "message": "Location updated successfully"
    }

def nearest(c, oid, now):

    restaurant = c.execute(
        """
        SELECT a.lat, a.lng
        FROM orders o

        JOIN actors a
        ON a.id = o.restaurant_id

        WHERE o.id = ?
        """,
        (oid,)
    ).fetchone()

    if not restaurant:
        return None

    lat = restaurant["lat"]

    lng = restaurant["lng"]

    dy = RADIUS / 110

    dx = dy / math.cos(
        math.radians(
            abs(lat) + dy
        )
    )

    lo = lng - dx

    hi = lng + dx

    if lo < -180 or hi > 180:

        lo = -180

        hi = 180

    rows = c.execute(
        f"""
        SELECT
            a.id,
            a.lat,
            a.lng

        FROM geo g

        JOIN actors a
        ON g.id = a.id

        WHERE g.maxlat >= ?

        AND g.minlat <= ?

        AND g.maxlng >= ?

        AND g.minlng <= ?

        AND a.role = 'rider'

        AND a.seen > ?

        AND {LOAD} + {RESERVED} < a.capacity

        AND NOT EXISTS (

            SELECT 1

            FROM offers f

            WHERE f.order_id = ?

            AND f.rider_id = a.id

            AND f.expires > ?

        )
        """,
        (
            lat - dy,
            lat + dy,
            lo,
            hi,
            now - OFFLINE_TIMEOUT,
            now,
            oid,
            now - RIDER_COOLDOWN
        )
    )

    km, uid = min(

        (
            (
                distance(
                    lat,
                    lng,
                    rider["lat"],
                    rider["lng"]
                ),

                rider["id"]
            )

            for rider in rows
        ),

        default=(math.inf, None)
    )

    if km <= RADIUS:

        return uid

    return None

def tick():

    with db(True) as c:

        now = time.time()

        job = c.execute(
            """
            SELECT order_id

            FROM jobs

            WHERE due <= ?

            ORDER BY due

            LIMIT 1
            """,
            (now,)
        ).fetchone()

        if not job:

            return False

        oid = job["order_id"]

        order = lookup(c, oid)

        if (
            order["status"] != "READY"
            or order["rider_id"] is not None
        ):

            c.execute(
                """
                DELETE FROM jobs
                WHERE order_id = ?
                """,
                (oid,)
            )

            return True

        c.execute(
            """
            UPDATE offers

            SET state = 'EXPIRED'

            WHERE order_id = ?

            AND state = 'OPEN'

            AND expires <= ?
            """,
            (
                oid,
                now
            )
        )

        existing = c.execute(
            """
            SELECT expires

            FROM offers

            WHERE order_id = ?

            AND state = 'OPEN'

            AND expires > ?
            """,
            (
                oid,
                now
            )
        ).fetchone()

        if existing:

            c.execute(
                """
                UPDATE jobs
                SET due = ?
                WHERE order_id = ?
                """,
                (
                    existing["expires"],
                    oid
                )
            )

            return True

        uid = nearest(
            c,
            oid,
            now
        )

        if uid is not None:

            due = time.time() + OFFER_TIMEOUT

            c.execute(
                """
                INSERT INTO offers(
                    order_id,
                    rider_id,
                    state,
                    expires
                )

                VALUES(?,?,'OPEN',?)
                """,
                (
                    oid,
                    uid,
                    due
                )
            )

            logging.info(
                "Order %s offered to rider %s",
                oid,
                uid
            )

        else:

            due = time.time() + RETRY_INTERVAL

        c.execute(
            """
            UPDATE jobs

            SET due = ?

            WHERE order_id = ?
            """,
            (
                due,
                oid
            )
        )

        return True

@app.get("/api/riders/{id}/offers")
def offers(
    id: int,
    user: User
):

    self_only(user, id)

    with db() as c:

        rows = c.execute(
            """
            SELECT

                id AS offer_id,

                order_id

            FROM offers

            WHERE rider_id = ?

            AND state = 'OPEN'

            AND expires > ?

            ORDER BY expires
            """,
            (
                id,
                time.time()
            )
        )

        return {

            "offers": [

                dict(row)

                for row in rows

            ]
        }

@app.post(
    "/api/riders/{id}/offers/{offerId}/accept"
)
def accept(
    id: int,
    offerId: int,
    user: User
):

    self_only(user, id)

    with db(True) as c:

        now = time.time()

        offer = c.execute(
            """
            SELECT *

            FROM offers

            WHERE id = ?

            AND rider_id = ?
            """,
            (
                offerId,
                id
            )
        ).fetchone()

        require(
            offer,
            404,
            "Offer not found"
        )

        require(
            offer["state"] == "OPEN",
            409,
            "Offer already closed"
        )

        require(
            offer["expires"] > now,
            409,
            "Offer expired"
        )

        available = c.execute(
            f"""
            SELECT 1

            FROM actors a

            WHERE a.id = ?

            AND a.role = 'rider'

            AND a.seen > ?

            AND {LOAD} < a.capacity
            """,
            (
                id,
                now - OFFLINE_TIMEOUT
            )
        ).fetchone()

        require(
            available,
            409,
            "Rider offline or capacity full"
        )

        oid = offer["order_id"]

        updated = c.execute(
            """
            UPDATE orders

            SET rider_id = ?

            WHERE id = ?

            AND rider_id IS NULL

            AND status = 'READY'
            """,
            (
                id,
                oid
            )
        )

        require(
            updated.rowcount == 1,
            409,
            "Order already assigned or unavailable"
        )

        c.execute(
            """
            UPDATE offers

            SET state = 'WON'

            WHERE id = ?
            """,
            (offerId,)
        )

        c.execute(
            """
            DELETE FROM jobs

            WHERE order_id = ?
            """,
            (oid,)
        )

        logging.info(
            "Order %s assigned to rider %s",
            oid,
            id
        )

        return public(
            lookup(
                c,
                oid
            )
        )

if __name__ == "__main__":

    init()

    logging.basicConfig(
        level=logging.INFO,

        format=(
            "%(asctime)s | "
            "%(levelname)s | "
            "%(message)s"
        )
    )

    logging.info(
        "Tomato dispatch worker started"
    )

    while True:

        try:

            processed = tick()

            if not processed:

                time.sleep(0.15)

        except KeyboardInterrupt:

            logging.info(
                "Dispatch worker stopped"
            )

            break

        except Exception:

            logging.exception(
                "Dispatch worker failed"
            )

            time.sleep(1)