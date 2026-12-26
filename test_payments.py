import os
import time
import tempfile
import unittest
import secrets

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient


os.environ["ENABLE_EVAL"] = "1"

os.environ["JWT_SECRET"] = secrets.token_hex(32)

os.environ["WEBHOOK_SECRET"] = "test-secret"

os.environ["DB_PATH"] = ":memory:"


import core

from main import app

from demo import (
    auth,
    setup,
    signed,
    place,
    status
)


class PaymentTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(
            self.temp.cleanup
        )

        core.DB = os.path.join(

            self.temp.name,

            "payments_test.db"
        )

        core.init()

        self.client = TestClient(app)

        self.addCleanup(
            self.client.close
        )

        self.actors = setup(
            self.client
        )

        self.customer = (
            self.actors["customers"][0]
        )

        self.restaurant = (
            self.actors["restaurants"][0]
        )

        self.order = place(

            self.client,

            self.actors,

            "payment-test"
        )

        self.oid = self.order["id"]

        self.amount = self.order["total"]

        self.url = "/api/payments/webhook"


    def test_valid_payment(self):

        response = self.client.post(

            self.url,

            **signed(

                self.oid,

                self.amount
            )
        )

        self.assertEqual(
            response.status_code,
            200
        )

        order = self.client.get(

            f"/api/orders/{self.oid}",

            headers=auth(self.customer)

        ).json()

        self.assertEqual(
            order["paid"],
            1
        )


    def test_invalid_signature(self):

        payload = signed(
            self.oid,
            self.amount
        )

        payload["headers"]["X-Signature"] = (

            f"t={int(time.time())},v1="

            + "0" * 64
        )

        response = self.client.post(

            self.url,

            **payload
        )

        self.assertEqual(
            response.status_code,
            401
        )


    def test_modified_body(self):

        payload = signed(
            self.oid,
            self.amount
        )

        payload["content"] += b" "

        response = self.client.post(

            self.url,

            **payload
        )

        self.assertEqual(
            response.status_code,
            401
        )


    def test_expired_signature(self):

        payload = signed(

            self.oid,

            self.amount,

            stamp=int(time.time()) - 600
        )

        response = self.client.post(

            self.url,

            **payload
        )

        self.assertEqual(
            response.status_code,
            401
        )


    def test_missing_signature(self):

        response = self.client.post(

            self.url,

            json={

                "id": "evt_test",

                "type": "payment.succeeded",

                "data": {

                    "order_id": self.oid,

                    "amount": self.amount
                }
            }
        )

        self.assertEqual(
            response.status_code,
            401
        )


    def test_payment_replay(self):

        payload = signed(
            self.oid,
            self.amount
        )

        first = self.client.post(

            self.url,

            **payload
        )

        second = self.client.post(

            self.url,

            **payload
        )

        self.assertEqual(
            first.status_code,
            200
        )

        self.assertEqual(
            second.status_code,
            409
        )


    def test_wrong_amount(self):

        response = self.client.post(

            self.url,

            **signed(

                self.oid,

                self.amount + 100
            )
        )

        self.assertEqual(
            response.status_code,
            409
        )


    def test_unpaid_order_acceptance(self):

        response = status(

            self.client,

            self.oid,

            self.restaurant,

            "ACCEPTED"
        )

        self.assertEqual(
            response.status_code,
            409
        )


    def test_illegal_transition(self):

        self.client.post(

            self.url,

            **signed(
                self.oid,
                self.amount
            )

        ).raise_for_status()

        response = status(

            self.client,

            self.oid,

            self.restaurant,

            "READY"
        )

        self.assertEqual(
            response.status_code,
            409
        )


    def test_parallel_payments(self):

        payload = signed(
            self.oid,
            self.amount
        )

        def send_payment(_):

            response = self.client.post(

                self.url,

                **payload
            )

            return response.status_code

        with ThreadPoolExecutor(

            max_workers=10

        ) as pool:

            results = list(

                pool.map(

                    send_payment,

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

        with core.db() as c:

            count = c.execute(

                """
                SELECT COUNT(*)

                FROM payments

                WHERE order_id = ?
                """,

                (self.oid,)

            ).fetchone()[0]

        self.assertEqual(
            count,
            1
        )


    def test_parallel_order_creation(self):

        def create_order(_):

            order = place(

                self.client,

                self.actors,

                "parallel-idempotency"
            )

            return order["id"]

        with ThreadPoolExecutor(

            max_workers=10

        ) as pool:

            ids = list(

                pool.map(

                    create_order,

                    range(20)
                )
            )

        self.assertEqual(
            len(set(ids)),
            1
        )


    def test_idempotency_payload_conflict(self):

        response = self.client.post(

            "/api/orders",

            headers={

                **auth(self.customer),

                "Idempotency-Key": "payment-test"
            },

            json={

                "restaurant_id": self.restaurant["id"],

                "total": self.amount + 500,

                "dropoff": {

                    "lat": 25.635,

                    "lng": 85.14
                }
            }
        )

        self.assertEqual(
            response.status_code,
            409
        )


if __name__ == "__main__":

    unittest.main()