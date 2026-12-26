import os
import time
import unittest
import tempfile
import secrets

from fastapi.testclient import TestClient


os.environ["ENABLE_EVAL"] = "1"

os.environ["JWT_SECRET"] = secrets.token_hex(32)

os.environ["WEBHOOK_SECRET"] = "test-secret"

os.environ["DB_PATH"] = ":memory:"


import core
import live

from main import app

from dispatch import tick

from demo import (
    auth,
    setup,
    place,
    signed,
    status
)


class LiveTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        core.DB = os.path.join(
            self.temp.name,
            "live_test.db"
        )

        core.init()

        live._windows.clear()

        self.client = TestClient(app)

        self.addCleanup(self.client.close)

        self.actors = setup(
            self.client,
            n=1,
            cap=2
        )

        self.customer = (
            self.actors["customers"][0]
        )

        self.other_customer = (
            self.actors["customers"][1]
        )

        self.restaurant = (
            self.actors["restaurants"][0]
        )

        self.rider = (
            self.actors["riders"][0]
        )

        order = place(
            self.client,
            self.actors,
            "live-test"
        )

        self.oid = order["id"]

        self.client.post(
            "/api/payments/webhook",

            **signed(
                self.oid,
                order["total"]
            )

        ).raise_for_status()

        for state in [
            "ACCEPTED",
            "READY"
        ]:

            status(
                self.client,
                self.oid,
                self.restaurant,
                state
            ).raise_for_status()

        tick()

        rid = self.rider["id"]

        offers = self.client.get(
            f"/api/riders/{rid}/offers",

            headers=auth(self.rider)

        ).json()["offers"]

        fid = offers[0]["offer_id"]

        self.client.post(

            f"/api/riders/{rid}/offers/{fid}/accept",

            headers=auth(self.rider)

        ).raise_for_status()


    def ask(self, question):

        return self.client.post(

            "/api/support/ask",

            headers=auth(self.customer),

            json={

                "order_id": self.oid,

                "question": question
            }
        )


    def test_order_tracking(self):

        result = self.ask(
            "Where is my order?"
        )

        self.assertEqual(
            result.status_code,
            200
        )

        data = result.json()

        self.assertEqual(
            data["intent"],
            "where"
        )

        self.assertEqual(
            data["facts"]["status"],
            "READY"
        )

        self.assertGreater(
            data["facts"]["eta_minutes"],
            0
        )


    def test_delay_question(self):

        response = self.ask(
            "Why is my order late?"
        )

        self.assertEqual(
            response.status_code,
            200
        )

        data = response.json()

        self.assertEqual(
            data["intent"],
            "why"
        )

        self.assertEqual(
            data["delay_reason"],
            "NO_CONFIRMED_DELAY"
        )


    def test_dynamic_eta(self):

        status(
            self.client,
            self.oid,
            self.rider,
            "PICKED_UP"
        ).raise_for_status()

        before = self.ask(
            "Where is my order?"
        ).json()

        rid = self.rider["id"]

        self.client.post(

            f"/api/riders/{rid}/location",

            headers=auth(self.rider),

            json={

                "lat": 25.634,

                "lng": 85.14
            }

        ).raise_for_status()

        after = self.ask(
            "Where is my order?"
        ).json()

        self.assertLess(

            after["facts"]["eta_minutes"],

            before["facts"]["eta_minutes"]
        )


    def test_unauthorized_tracking(self):

        response = self.client.post(

            "/api/support/ask",

            headers=auth(
                self.other_customer
            ),

            json={

                "order_id": self.oid,

                "question": "Where is my order?"
            }
        )

        self.assertEqual(
            response.status_code,
            403
        )


    def test_stale_location(self):

        with core.db(True) as c:

            c.execute(

                """
                UPDATE actors
                SET seen = ?
                WHERE id = ?
                """,

                (
                    time.time() - 65,
                    self.rider["id"]
                )
            )

        response = self.ask(
            "Why is it late?"
        ).json()

        self.assertEqual(
            response["delay_reason"],
            "STALE_GPS"
        )

        self.assertIsNone(
            response["facts"]["eta_minutes"]
        )


    def test_rate_limit(self):

        for _ in range(30):

            response = self.ask(
                "Where is my order?"
            )

            self.assertEqual(
                response.status_code,
                200
            )

        response = self.ask(
            "Where is my order?"
        )

        self.assertEqual(
            response.status_code,
            429
        )


    def test_delivered_order(self):

        for state in [
            "PICKED_UP",
            "DELIVERED"
        ]:

            status(

                self.client,

                self.oid,

                self.rider,

                state

            ).raise_for_status()

        result = self.ask(
            "Where is my order?"
        ).json()

        self.assertEqual(
            result["facts"]["status"],
            "DELIVERED"
        )

        self.assertEqual(
            result["facts"]["eta_minutes"],
            0
        )


    def test_sse_terminal_event(self):

        for state in [
            "PICKED_UP",
            "DELIVERED"
        ]:

            status(
                self.client,
                self.oid,
                self.rider,
                state
            ).raise_for_status()

        response = self.client.get(

            f"/api/orders/{self.oid}/track",

            headers=auth(self.customer)
        )

        self.assertEqual(
            response.status_code,
            200
        )

        self.assertIn(
            "text/event-stream",
            response.headers["content-type"]
        )

        self.assertIn(
            "DELIVERED",
            response.text
        )


    def test_admin_delays(self):

        result = self.client.get(

            "/api/ops/delays",

            headers={

                "Authorization":
                "Bearer " + core.admin_token()
            }
        )

        self.assertEqual(
            result.status_code,
            200
        )

        self.assertEqual(
            result.json()["count"],
            1
        )


    def test_customer_cannot_access_ops(self):

        response = self.client.get(

            "/api/ops/delays",

            headers=auth(self.customer)
        )

        self.assertEqual(
            response.status_code,
            403
        )

        self.assertEqual(
            response.json()["error"]["code"],
            403
        )


    def test_invalid_jwt(self):

        response = self.client.get(

            "/api/ops/delays",

            headers={
                "Authorization": "Bearer invalid"
            }
        )

        self.assertEqual(
            response.status_code,
            401
        )

        self.assertEqual(
            response.json()["error"]["code"],
            401
        )


if __name__ == "__main__":

    unittest.main()