import os
import time
import unittest
import tempfile
import secrets

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient


os.environ["ENABLE_EVAL"] = "1"

os.environ["JWT_SECRET"] = secrets.token_hex(32)

os.environ["WEBHOOK_SECRET"] = "test-secret"

os.environ["DB_PATH"] = ":memory:"


import core

from main import app

from dispatch import tick

from demo import (
    auth,
    setup,
    place,
    signed,
    status
)


class DispatchTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        core.DB = os.path.join(
            self.temp.name,
            "test.db"
        )

        core.init()

        self.client = TestClient(app)

        self.addCleanup(self.client.close)

        self.actors = setup(
            self.client,
            n=2,
            cap=1
        )

        self.restaurant = (
            self.actors["restaurants"][0]
        )

        self.rider1 = self.actors["riders"][0]

        self.rider2 = self.actors["riders"][1]


    def ready_order(self, key):

        order = place(
            self.client,
            self.actors,
            key
        )

        oid = order["id"]

        payment = signed(
            oid,
            order["total"]
        )

        self.client.post(
            "/api/payments/webhook",
            **payment
        ).raise_for_status()

        for state in [
            "ACCEPTED",
            "READY"
        ]:

            status(
                self.client,
                oid,
                self.restaurant,
                state
            ).raise_for_status()

        return oid


    def get_offers(self, rider):

        rid = rider["id"]

        response = self.client.get(
            f"/api/riders/{rid}/offers",
            headers=auth(rider)
        )

        response.raise_for_status()

        return response.json()["offers"]


    def accept_offer(self, rider, offer):

        rid = rider["id"]

        fid = offer["offer_id"]

        response = self.client.post(
            f"/api/riders/{rid}/offers/{fid}/accept",
            headers=auth(rider)
        )

        return response.status_code


    def test_nearest_rider(self):

        self.ready_order("nearest")

        rid = self.rider1["id"]

        self.client.post(

            f"/api/riders/{rid}/location",

            headers=auth(self.rider1),

            json={
                "lat": 25.62,
                "lng": 85.14
            }

        ).raise_for_status()

        tick()

        offers1 = self.get_offers(self.rider1)

        offers2 = self.get_offers(self.rider2)

        self.assertEqual(
            len(offers1),
            0
        )

        self.assertEqual(
            len(offers2),
            1
        )


    def test_offline_rider(self):

        self.ready_order("offline")

        with core.db(True) as c:

            c.execute(
                """
                UPDATE actors
                SET seen = ?
                WHERE id = ?
                """,
                (
                    time.time() - 61,
                    self.rider1["id"]
                )
            )

        tick()

        offers = self.get_offers(
            self.rider2
        )

        self.assertEqual(
            len(offers),
            1
        )


    def test_parallel_accept(self):

        self.ready_order("parallel")

        tick()

        offer = self.get_offers(
            self.rider1
        )[0]

        with ThreadPoolExecutor(
            max_workers=10
        ) as pool:

            results = list(

                pool.map(

                    lambda _: self.accept_offer(
                        self.rider1,
                        offer
                    ),

                    range(20)
                )
            )

        self.assertEqual(
            results.count(200),
            1
        )

        self.assertEqual(
            results.count(409),
            19
        )


    def test_capacity_limit(self):

        for i in range(10):

            self.ready_order(
                f"capacity-{i}"
            )

        with ThreadPoolExecutor(
            max_workers=5
        ) as pool:

            list(
                pool.map(
                    lambda _: tick(),
                    range(10)
                )
            )

        offers1 = self.get_offers(
            self.rider1
        )

        offers2 = self.get_offers(
            self.rider2
        )

        self.assertEqual(
            len(offers1),
            1
        )

        self.assertEqual(
            len(offers2),
            1
        )

        self.assertNotEqual(
            offers1[0]["order_id"],
            offers2[0]["order_id"]
        )

        self.assertEqual(
            self.accept_offer(
                self.rider1,
                offers1[0]
            ),
            200
        )

        self.assertEqual(
            self.accept_offer(
                self.rider2,
                offers2[0]
            ),
            200
        )

        with core.db(True) as c:

            c.execute(
                "UPDATE jobs SET due = 0"
            )

        tick()

        self.assertEqual(
            len(self.get_offers(self.rider1)),
            0
        )

        self.assertEqual(
            len(self.get_offers(self.rider2)),
            0
        )


    def test_offer_timeout(self):

        self.ready_order("timeout")

        tick()

        old_offer = self.get_offers(
            self.rider1
        )[0]

        with core.db(True) as c:

            c.execute(
                """
                UPDATE offers
                SET expires = ?
                """,
                (time.time() - 1,)
            )

            c.execute(
                """
                UPDATE jobs
                SET due = 0
                """
            )

        result = self.accept_offer(
            self.rider1,
            old_offer
        )

        self.assertEqual(
            result,
            409
        )

        tick()

        new_offers = self.get_offers(
            self.rider2
        )

        self.assertEqual(
            len(new_offers),
            1
        )

        self.assertEqual(
            self.accept_offer(
                self.rider2,
                new_offers[0]
            ),
            200
        )

        self.assertEqual(
            self.accept_offer(
                self.rider1,
                old_offer
            ),
            409
        )


if __name__ == "__main__":

    unittest.main()