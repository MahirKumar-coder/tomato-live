import asyncio
import time
import sys
import uuid
import random
import math
import json

from collections import Counter
from pathlib import Path

import httpx

from demo import (
    URL,
    auth,
    signed,
    near
)


TOTAL_RIDERS = 100

TOTAL_CUSTOMERS = 100

TOTAL_RESTAURANTS = 5

RIDER_CAPACITY = 2

LOCATION_INTERVAL = 5

DELIVERY_TIME = 6

MAX_CONCURRENT_REQUESTS = 24

SIMULATION_TIMEOUT = 120

def percentile(values, percent):

    if not values:

        return 0

    ordered = sorted(values)

    index = math.ceil(
        len(ordered) * percent / 100
    ) - 1

    return round(
        ordered[max(0, index)],
        2
    )

class Simulator:

    def __init__(self, total_orders):

        self.total_orders = total_orders

        self.created = set()

        self.delivered = set()

        self.assignments = {}

        self.active_orders = Counter()

        self.peak_load = Counter()

        self.ready_times = {}

        self.assignment_times = []

        self.response_times = []

        self.status_codes = Counter()

        self.duplicate_assignments = 0

        self.capacity_violations = 0

        self.request_count = 0

        self.location_updates = 0

        self.started_at = None

        self.actors = None

        self.client = None

        self.semaphore = asyncio.Semaphore(
            MAX_CONCURRENT_REQUESTS
        )

    async def request(
            self,
            method,
            path,
            actor=None,
            data=None,
            **kwargs
    ):

        headers = kwargs.pop(
            "headers",
            {}
        )

        if actor:

            headers.update(
                auth(actor)
            )

        if data is not None:

            kwargs["json"] = data

        async with self.semaphore:

            start = time.perf_counter()

            response = await self.client.request(

                method,

                "/api/" + path,

                headers=headers,

                **kwargs
            )

            elapsed = (
                time.perf_counter() - start
            ) * 1000

            self.request_count += 1

            self.response_times.append(
                elapsed
            )

            self.status_codes[
                response.status_code
            ] += 1

            if response.is_error:

                print(
                    f"Request failed: {method} {path}"
                )

                print(
                    response.text
                )

            response.raise_for_status()

            return response.json()

    async def create_actors(self):

        print("\nCreating actors...")

        self.actors = await self.request(

            "POST",

            "eval/actors",

            data={

                "riders": TOTAL_RIDERS,

                "restaurants": TOTAL_RESTAURANTS,

                "customers": TOTAL_CUSTOMERS,

                "near": near,

                "rider_capacity": RIDER_CAPACITY
            }
        )

        print(
            "Riders:",
            len(self.actors["riders"])
        )

        print(
            "Restaurants:",
            len(self.actors["restaurants"])
        )

        print(
            "Customers:",
            len(self.actors["customers"])
        )

    async def move_rider(self, rider):

        rider_id = rider["id"]

        latitude = (

            near["lat"]

            + random.uniform(
                -0.01,
                0.01
            )
        )

        longitude = (

            near["lng"]

            + random.uniform(
                -0.01,
                0.01
            )
        )

        await self.request(

            "POST",

            f"riders/{rider_id}/location",

            actor=rider,

            data={

                "lat": latitude,

                "lng": longitude
            }
        )

        self.location_updates += 1


    async def location_loop(self, rider):

        while len(
            self.delivered
        ) < self.total_orders:

            await asyncio.sleep(
                LOCATION_INTERVAL
            )

            await self.move_rider(
                rider
            )

    async def create_order(self, index):

        customer = self.actors[
            "customers"
        ][

            index % TOTAL_CUSTOMERS
        ]

        restaurant = self.actors[
            "restaurants"
        ][

            index % TOTAL_RESTAURANTS
        ]

        order = await self.request(

            "POST",

            "orders",

            actor=customer,

            headers={

                "Idempotency-Key": str(
                    uuid.uuid4()
                )
            },

            data={

                "restaurant_id": restaurant["id"],

                "total": random.randint(
                    10000,
                    50000
                ),

                "dropoff": {

                    "lat": near["lat"] + 0.01,

                    "lng": near["lng"] + 0.01
                }
            }
        )

        oid = order["id"]

        if oid in self.created:

            raise RuntimeError(
                f"Duplicate order ID: {oid}"
            )

        self.created.add(oid)

        await self.request(

            "POST",

            "payments/webhook",

            **signed(
                oid,
                order["total"]
            )
        )

        await self.request(

            "POST",

            f"orders/{oid}/status",

            actor=restaurant,

            data={
                "status": "ACCEPTED"
            }
        )

        ready = await self.request(

            "POST",

            f"orders/{oid}/status",

            actor=restaurant,

            data={
                "status": "READY"
            }
        )

        self.ready_times[oid] = ready["changed"]

        if len(self.ready_times) % 50 == 0:

            print(
                f"Orders ready: "
                f"{len(self.ready_times)}"
            )

    async def accept_offer(
        self,
        rider,
        offer
    ):

        rider_id = rider["id"]

        oid = offer["order_id"]

        offer_id = offer["offer_id"]

        result = await self.request(

            "POST",

            (
                f"riders/{rider_id}"
                f"/offers/{offer_id}/accept"
            ),

            actor=rider
        )

        accepted_at = time.time()

        if oid not in self.created:

            raise RuntimeError(
                f"Unexpected existing order: {oid}"
            )

        if result["rider_id"] != rider_id:

            raise RuntimeError(
                "Assigned rider mismatch"
            )

        if result["id"] != oid:

            raise RuntimeError(
                "Assigned order mismatch"
            )

        if oid in self.assignments:

            self.duplicate_assignments += 1

            raise RuntimeError(
                f"Double assignment detected: {oid}"
            )

        self.assignments[oid] = rider_id

        self.active_orders[rider_id] += 1

        self.peak_load[rider_id] = max(

            self.peak_load[rider_id],

            self.active_orders[rider_id]
        )

        if (

            self.active_orders[rider_id]

            > rider["capacity"]
        ):

            self.capacity_violations += 1

            raise RuntimeError(
                f"Capacity exceeded: rider {rider_id}"
            )

        ready_at = self.ready_times.get(
            oid,
            result["changed"]
        )

        assignment_delay = max(
            0,
            accepted_at - ready_at
        )

        self.assignment_times.append(
            assignment_delay
        )

        await self.request(

            "POST",

            f"orders/{oid}/status",

            actor=rider,

            data={
                "status": "PICKED_UP"
            }
        )

        return oid

    async def rider_loop(self, rider):

        rider_id = rider["id"]

        active = {}

        while (

            len(self.delivered)

            < self.total_orders
        ):

            for oid, pickup_time in list(
                active.items()
            ):

                elapsed = (

                    time.monotonic()

                    - pickup_time
                )

                if elapsed >= DELIVERY_TIME:

                    await self.request(

                        "POST",

                        f"orders/{oid}/status",

                        actor=rider,

                        data={

                            "status": "DELIVERED"
                        }
                    )

                    self.delivered.add(oid)

                    self.active_orders[
                        rider_id
                    ] -= 1

                    del active[oid]

                    if len(self.delivered) % 25 == 0:

                        print(

                            f"Delivered: "

                            f"{len(self.delivered)}"

                            f"/{self.total_orders}"
                        )

            if len(active) < rider["capacity"]:

                response = await self.request(

                    "GET",

                    f"riders/{rider_id}/offers",

                    actor=rider
                )

                for offer in response["offers"]:

                    oid = await self.accept_offer(
                        rider,
                        offer
                    )

                    active[oid] = time.monotonic()

            await asyncio.sleep(1)

    def report(self, completed):

        elapsed = (

            time.monotonic()

            - self.started_at
        )

        throughput = (

            len(self.delivered)

            / max(elapsed, 0.001)
        )

        result = {

            "result": (
                "PASS" if completed else "FAIL"
            ),

            "total_orders": self.total_orders,

            "total_riders": TOTAL_RIDERS,

            "orders_created": len(
                self.created
            ),

            "orders_assigned": len(
                self.assignments
            ),

            "orders_delivered": len(
                self.delivered
            ),

            "duplicate_assignments": (
                self.duplicate_assignments
            ),

            "capacity_violations": (
                self.capacity_violations
            ),

            "maximum_rider_load": max(

                self.peak_load.values(),

                default=0
            ),

            "location_updates": (
                self.location_updates
            ),

            "total_api_requests": (
                self.request_count
            ),

            "http_status_codes": dict(
                self.status_codes
            ),

            "duration_seconds": round(
                elapsed,
                2
            ),

            "orders_per_second": round(
                throughput,
                2
            ),

            "p95_api_latency_ms": percentile(

                self.response_times,

                95
            ),

            "p95_assignment_seconds": percentile(

                self.assignment_times,

                95
            )
        }

        print("\n" + "=" * 45)

        print("TOMATO LIVE PERFORMANCE REPORT")

        print("=" * 45)

        for key, value in result.items():

            print(
                f"{key}: {value}"
            )

        print("=" * 45)

        Path(
            f"benchmark_{self.total_orders}.json"
        ).write_text(

            json.dumps(
                result,
                indent=4
            ),

            encoding="utf-8"
        )

    async def run(self):

        self.started_at = time.monotonic()

        completed = False

        tasks = []

        try:

            async with httpx.AsyncClient(

                base_url=URL,

                trust_env=False,

                timeout=30,

                limits=httpx.Limits(

                    max_connections=50,

                    max_keepalive_connections=30
                )

            ) as client:

                self.client = client

                await self.create_actors()

                riders = self.actors["riders"]

                print("\nInitializing rider locations...")

                await asyncio.gather(

                    *(

                        self.move_rider(rider)

                        for rider in riders
                    )
                )

                print("\nStarting simulation...")

                try:

                    for rider in riders:

                        tasks.append(

                            asyncio.create_task(

                                self.location_loop(rider)
                            )
                        )

                        tasks.append(

                            asyncio.create_task(

                                self.rider_loop(rider)
                            )
                        )

                    for index in range(
                        self.total_orders
                    ):

                        tasks.append(

                            asyncio.create_task(

                                self.create_order(index)
                            )
                        )

                    await asyncio.gather(
                        *tasks
                    )

                    if (
                        self.created

                        != self.delivered

                        or self.created

                        != set(self.assignments)

                        or len(self.delivered)

                        != self.total_orders
                    ):

                        raise RuntimeError(
                            "Order consistency check failed"
                        )

                    if any(
                        self.active_orders.values()
                    ):

                        raise RuntimeError(
                            "Active orders remain after delivery"
                        )

                    completed = True

                finally:

                    for task in tasks:

                        if not task.done():

                            task.cancel()

                    await asyncio.gather(

                        *tasks,

                        return_exceptions=True
                    )

        finally:

            self.report(completed)

async def main():

    total_orders = (

        int(sys.argv[1])

        if len(sys.argv) > 1

        else 200
    )

    if total_orders <= 0:

        raise ValueError(
            "Order count must be positive"
        )

    simulator = Simulator(
        total_orders
    )

    try:

        await asyncio.wait_for(

            simulator.run(),

            timeout=SIMULATION_TIMEOUT
        )

    except asyncio.TimeoutError:

        print(
            "\nFAILED: Simulation exceeded 120 seconds."
        )

        raise SystemExit(1)


if __name__ == "__main__":

    asyncio.run(main())