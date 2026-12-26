import sys

from core import db


def audit():

    failures = []

    with db() as c:

        print("\nDATABASE AUDIT")

        print("=" * 45)

        rows = c.execute(
            """
            SELECT
                status,
                COUNT(*) AS total

            FROM orders

            GROUP BY status
            """
        ).fetchall()

        for row in rows:

            print(
                f"{row['status']}: {row['total']}"
            )

        checks = {

            "Duplicate winning offers": """

                SELECT order_id

                FROM offers

                WHERE state = 'WON'

                GROUP BY order_id

                HAVING COUNT(*) > 1
            """,

            "Capacity violations": """

                SELECT
                    o.rider_id,
                    COUNT(*) AS active_orders,

                    MAX(a.capacity) AS capacity

                FROM orders o

                JOIN actors a

                ON a.id = o.rider_id

                WHERE o.status IN (
                    'READY',
                    'PICKED_UP'
                )

                GROUP BY o.rider_id

                HAVING COUNT(*) > MAX(a.capacity)
            """,

            "Missing winning offers": """

                SELECT o.id

                FROM orders o

                WHERE o.rider_id IS NOT NULL

                AND NOT EXISTS (

                    SELECT 1

                    FROM offers f

                    WHERE f.order_id = o.id

                    AND f.rider_id = o.rider_id

                    AND f.state = 'WON'
                )
            """,

            "Unpaid accepted orders": """

                SELECT id

                FROM orders

                WHERE paid = 0

                AND status IN (
                    'ACCEPTED',
                    'READY',
                    'PICKED_UP',
                    'DELIVERED'
                )
            """,

            "Delivered orders without riders": """

                SELECT id

                FROM orders

                WHERE status = 'DELIVERED'

                AND rider_id IS NULL
            """,

            "Duplicate idempotency keys": """

                SELECT customer_id, idem

                FROM orders

                GROUP BY customer_id, idem

                HAVING COUNT(*) > 1
            """,

            "Invalid dispatch jobs": """

                SELECT j.order_id

                FROM jobs j

                JOIN orders o

                ON o.id = j.order_id

                WHERE o.status != 'READY'

                OR o.rider_id IS NOT NULL
            """,

            "Missing dispatch jobs": """

                SELECT o.id

                FROM orders o

                WHERE o.status = 'READY'

                AND o.rider_id IS NULL

                AND NOT EXISTS (

                    SELECT 1

                    FROM jobs j

                    WHERE j.order_id = o.id
                )
            """,

            "Duplicate payments": """

                SELECT order_id

                FROM payments

                GROUP BY order_id

                HAVING COUNT(*) > 1
            """,

            "Paid orders without payment records": """

                SELECT o.id

                FROM orders o

                WHERE o.paid = 1

                AND NOT EXISTS (

                    SELECT 1

                    FROM payments p

                    WHERE p.order_id = o.id
                )
            """
        }

        print("\nConsistency checks")

        print("-" * 45)

        for name, query in checks.items():

            result = c.execute(
                query
            ).fetchall()

            if result:

                print(
                    f"[FAIL] {name}: {len(result)}"
                )

                failures.append(name)

                for row in result[:5]:

                    print(dict(row))

            else:

                print(
                    f"[PASS] {name}"
                )

        foreign_keys = c.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if foreign_keys:

            failures.append(
                "Foreign key violations"
            )

            print(
                "[FAIL] Foreign key integrity"
            )

        else:

            print(
                "[PASS] Foreign key integrity"
            )

        total = c.execute(
            "SELECT COUNT(*) FROM orders"
        ).fetchone()[0]

        delivered = c.execute(
            """
            SELECT COUNT(*)
            FROM orders
            WHERE status = 'DELIVERED'
            """
        ).fetchone()[0]

        pending = c.execute(
            "SELECT COUNT(*) FROM jobs"
        ).fetchone()[0]

        print("\nTotal orders:", total)

        print("Delivered orders:", delivered)

        print("Pending jobs:", pending)

        if len(sys.argv) > 1:

            expected = int(sys.argv[1])

            if (
                total != expected
                or delivered != expected
                or pending != 0
            ):

                failures.append(
                    "Expected order count mismatch"
                )

    print("\n" + "=" * 45)

    if failures:

        print("DATABASE AUDIT FAILED")

        for failure in failures:

            print("-", failure)

        raise SystemExit(1)

    print("ALL DATABASE CHECKS PASSED")


if __name__ == "__main__":

    audit()