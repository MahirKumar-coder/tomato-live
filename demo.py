from dotenv import load_dotenv

load_dotenv()
import os
import time
import json
import hashlib
import hmac
import uuid

import httpx


URL = os.getenv(
    "BASE_URL",
    "http://127.0.0.1:8000"
)

near = {
    "lat": 25.61,
    "lng": 85.14
}


def auth(actor):

    return {
        "Authorization":
        "Bearer " + actor["token"]
    }


def signed(oid, total, stamp=None):

    raw = json.dumps({
        "id": str(uuid.uuid4()),

        "type": "payment.succeeded",

        "data": {
            "order_id": oid,
            "amount": total
        }

    }).encode()

    timestamp = str(
        stamp or int(time.time())
    )

    secret = os.environ["WEBHOOK_SECRET"]

    signature = hmac.new(
        secret.encode(),
        timestamp.encode() + b"." + raw,
        hashlib.sha256
    ).hexdigest()

    return {
        "content": raw,

        "headers": {
            "X-Signature":
            f"t={timestamp},v1={signature}",

            "Content-Type":
            "application/json"
        }
    }


def setup(client, n=2, cap=1):

    response = client.post(
        "/api/eval/actors",

        json={
            "riders": n,
            "restaurants": 1,
            "customers": 2,
            "near": near,
            "rider_capacity": cap
        }
    )

    return response.raise_for_status().json()


def place(client, a, key):

    response = client.post(
        "/api/orders",

        headers={
            **auth(a["customers"][0]),
            "Idempotency-Key": key
        },

        json={
            "restaurant_id":
            a["restaurants"][0]["id"],

            "total": 25000,

            "dropoff": {
                "lat": 25.635,
                "lng": 85.14
            }
        }
    )

    return response.raise_for_status().json()


def status(client, oid, who, state):

    return client.post(
        f"/api/orders/{oid}/status",

        headers=auth(who),

        json={
            "status": state
        }
    )


if __name__ == "__main__":

    with httpx.Client(
        base_url=URL,
        timeout=15,
        trust_env=False
    ) as client:

        print("Creating actors...")

        actors = setup(client)

        print("Actors created successfully")

        print("Creating order...")

        order = place(
            client,
            actors,
            "lunch-001"
        )

        print("Order created:", order)

        oid = order["id"]

        print("Testing duplicate order...")

        duplicate = place(
            client,
            actors,
            "lunch-001"
        )

        assert duplicate["id"] == oid

        print("Idempotency test passed")

        restaurant = actors["restaurants"][0]

        print("Testing unpaid order acceptance...")

        unpaid = status(
            client,
            oid,
            restaurant,
            "ACCEPTED"
        )

        assert unpaid.status_code == 409

        print("Unpaid order correctly rejected")

        print("Processing payment...")

        payment = signed(
            oid,
            order["total"]
        )

        response = client.post(
            "/api/payments/webhook",
            **payment
        )

        response.raise_for_status()

        print("Payment successful")

        replay = client.post(
            "/api/payments/webhook",
            **payment
        )

        assert replay.status_code == 409

        print("Duplicate payment rejected")

        for state in [
            "ACCEPTED",
            "READY"
        ]:

            response = status(
                client,
                oid,
                restaurant,
                state
            )

            response.raise_for_status()

            print(
                "Order status:",
                response.json()["status"]
            )

        print("DAY 2 TESTS PASSED")