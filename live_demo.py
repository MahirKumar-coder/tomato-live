import time
import json
import threading

import httpx

from uuid import uuid4

from demo import (
    URL,
    auth,
    setup,
    place,
    signed,
    status
)


def watch_order(oid, customer):

    with httpx.Client(
        base_url=URL,
        timeout=None,
        trust_env=False
    ) as client:

        with client.stream(

            "GET",

            f"/api/orders/{oid}/track",

            headers=auth(customer)

        ) as response:

            response.raise_for_status()

            for line in response.iter_lines():

                if line.startswith("data: "):

                    data = json.loads(
                        line[6:]
                    )

                    print(
                        "\nLIVE UPDATE"
                    )

                    print(
                        "Status:",
                        data["status"]
                    )

                    print(
                        "Location:",
                        data["location"]
                    )

                    print(
                        "ETA:",
                        data["eta_minutes"],
                        "minutes"
                    )

                    print("-" * 40)


def run_demo():

    with httpx.Client(

        base_url=URL,

        timeout=15,

        trust_env=False

    ) as client:

        actors = setup(
            client,
            n=1,
            cap=2
        )

        customer = actors["customers"][0]

        restaurant = actors["restaurants"][0]

        rider = actors["riders"][0]

        order = place(
            client,
            actors,
            str(uuid4())
        )

        oid = order["id"]

        print("Order created:", oid)

        client.post(

            "/api/payments/webhook",

            **signed(
                oid,
                order["total"]
            )

        ).raise_for_status()

        for state in [
            "ACCEPTED",
            "READY"
        ]:

            status(
                client,
                oid,
                restaurant,
                state
            ).raise_for_status()

        watcher = threading.Thread(

            target=watch_order,

            args=(
                oid,
                customer
            ),

            daemon=True
        )

        watcher.start()

        rid = rider["id"]

        offer = None

        for _ in range(30):

            offers = client.get(

                f"/api/riders/{rid}/offers",

                headers=auth(rider)

            ).json()["offers"]

            for item in offers:

                if item["order_id"] == oid:

                    offer = item

                    break

            if offer:

                break

            time.sleep(0.5)

        if not offer:

            raise RuntimeError(
                "Offer not received. Check worker and use a fresh database."
            )

        fid = offer["offer_id"]

        client.post(

            f"/api/riders/{rid}/offers/{fid}/accept",

            headers=auth(rider)

        ).raise_for_status()

        print("Rider assigned")

        time.sleep(3)

        status(

            client,

            oid,

            rider,

            "PICKED_UP"

        ).raise_for_status()

        positions = [

            25.612,

            25.617,

            25.622,

            25.627,

            25.632,

            25.635
        ]

        for lat in positions:

            client.post(

                f"/api/riders/{rid}/location",

                headers=auth(rider),

                json={

                    "lat": lat,

                    "lng": 85.14
                }

            ).raise_for_status()

            time.sleep(5)

        status(

            client,

            oid,

            rider,

            "DELIVERED"

        ).raise_for_status()

        watcher.join(timeout=10)

        print("\nLive demo completed")


if __name__ == "__main__":

    run_demo()