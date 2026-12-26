import asyncio
import json
import math
import re
import time

from collections import Counter, deque
from threading import Lock

from fastapi import Request, Depends

from fastapi.responses import StreamingResponse

from starlette.concurrency import run_in_threadpool

from pydantic import Field

from core import (
    app,
    db,
    distance,
    Body,
    User,
    require
)

from orders import visible

AVERAGE_SPEED = 22

ROAD_FACTOR = 1.25

PICKUP_BUFFER = 2

OFFLINE_TIMEOUT = 60

STREAM_INTERVAL = 0.75

HEARTBEAT_INTERVAL = 15

RATE_LIMIT = 30

RATE_WINDOW = 60

def calculate_eta(
    order,
    restaurant,
    rider
):

    status = order["status"]

    if status == "DELIVERED":

        return 0

    if status == "CANCELLED":

        return None

    if rider is None:

        return None

    if time.time() - rider["seen"] >= OFFLINE_TIMEOUT:

        return None

    rider_position = (
        rider["lat"],
        rider["lng"]
    )

    customer_position = (
        order["lat"],
        order["lng"]
    )

    restaurant_position = (
        restaurant["lat"],
        restaurant["lng"]
    )

    if status == "READY":

        rider_to_restaurant = distance(
            *rider_position,
            *restaurant_position
        )

        restaurant_to_customer = distance(
            *restaurant_position,
            *customer_position
        )

        total_distance = (
            rider_to_restaurant
            + restaurant_to_customer
        )

        buffer = PICKUP_BUFFER

    elif status == "PICKED_UP":

        total_distance = distance(
            *rider_position,
            *customer_position
        )

        buffer = 0

    else:

        return None

    estimated_distance = (
        total_distance * ROAD_FACTOR
    )

    eta = math.ceil(
        (estimated_distance / AVERAGE_SPEED)
        * 60
    )

    return max(
        1,
        eta + buffer
    )

def track_order(oid, user):

    with db() as c:

        order = visible(
            c,
            oid,
            user
        )

        restaurant = c.execute(
            """
            SELECT lat, lng

            FROM actors

            WHERE id = ?
            """,
            (
                order["restaurant_id"],
            )
        ).fetchone()

        rider = c.execute(
            """
            SELECT lat, lng, seen

            FROM actors

            WHERE id = ?
            """,
            (
                order["rider_id"],
            )
        ).fetchone()

    location = None

    if (
        rider is not None

        and order["status"] not in (
            "DELIVERED",
            "CANCELLED"
        )
    ):

        location = {

            "lat": rider["lat"],

            "lng": rider["lng"],

            "seen": rider["seen"],

            "online": (
                time.time() - rider["seen"]
                < OFFLINE_TIMEOUT
            )
        }

    eta = calculate_eta(
        order,
        restaurant,
        rider
    )

    return {

        "order_id": oid,

        "status": order["status"],

        "paid": bool(order["paid"]),

        "rider_id": order["rider_id"],

        "location": location,

        "eta_minutes": eta,

        "changed": order["changed"]
    }

@app.get(
    "/api/orders/{id}/track",

    response_class=StreamingResponse,

    responses={
        200: {
            "content": {
                "text/event-stream": {}
            }
        }
    }
)
async def stream(
    id: int,
    user: User,
    request: Request
):

    initial = await run_in_threadpool(
        track_order,
        id,
        user
    )

    async def events():

        last = None

        current = initial

        heartbeat = time.monotonic()

        while not await request.is_disconnected():

            if current != last:

                yield (
                    "data: "
                    + json.dumps(current)
                    + "\n\n"
                )

                last = current

                heartbeat = time.monotonic()

            elif (
                time.monotonic() - heartbeat
                >= HEARTBEAT_INTERVAL
            ):

                yield ": keepalive\n\n"

                heartbeat = time.monotonic()

            if current["status"] in (
                "DELIVERED",
                "CANCELLED"
            ):

                break

            await asyncio.sleep(
                STREAM_INTERVAL
            )

            current = await run_in_threadpool(
                track_order,
                id,
                user
            )

    return StreamingResponse(

        events(),

        media_type="text/event-stream",

        headers={

            "Cache-Control": "no-cache",

            "X-Accel-Buffering": "no"
        }
    )

def classify_delay(facts):

    status = facts["status"]

    age = time.time() - facts["changed"]

    if status in (
        "DELIVERED",
        "CANCELLED"
    ):

        return "CLOSED"

    if not facts["paid"]:

        return "AWAITING_PAYMENT"

    if (
        facts["location"]

        and not facts["location"]["online"]
    ):

        return "STALE_GPS"

    if (
        status == "PLACED"
        and age > 300
    ):

        return "RESTAURANT_PENDING"

    if (
        status == "ACCEPTED"
        and age > 1200
    ):

        return "LONG_PREPARATION"

    if (
        status == "READY"
        and age > 120
    ):

        if facts["rider_id"]:

            return "PICKUP_PENDING"

        return "DISPATCH_PENDING"

    if (
        status == "PICKED_UP"
        and age > 1800
    ):

        return "LONG_TRANSIT"

    return "NO_CONFIRMED_DELAY"

DELAY_MESSAGES = {

    "CLOSED":
        "This order is already closed.",

    "AWAITING_PAYMENT":
        "Payment confirmation is pending.",

    "STALE_GPS":
        "The rider's latest location is unavailable.",

    "RESTAURANT_PENDING":
        "The restaurant has not accepted the order yet.",

    "LONG_PREPARATION":
        "The order has been in preparation for over 20 minutes.",

    "DISPATCH_PENDING":
        "A delivery rider has not been assigned yet.",

    "PICKUP_PENDING":
        "A rider is assigned, but pickup is still pending.",

    "LONG_TRANSIT":
        "The order has been in transit for over 30 minutes.",

    "NO_CONFIRMED_DELAY":
        "There is no confirmed delay in the available order data."
}

TRAIN = {

    "where": [

        "where is my order",

        "track my order",

        "where is my delivery rider",

        "show my order location",

        "what is my order status",

        "when will my order arrive",

        "what is the estimated arrival time",

        "track my delivery",

        "where is my food",

        "mera order kahan hai",

        "mera order kab aayega",

        "delivery kab hogi",

        "show rider location",

        "what is the eta"
    ],

    "why": [

        "why is it late",

        "why is my order late",

        "why is my delivery delayed",

        "what caused the delay",

        "why is my food taking so long",

        "why is rider not moving",

        "what is the reason for delay",

        "why has my order not arrived",

        "why is preparation taking so long",

        "mera order late kyun hai",

        "itna late kyu ho raha hai",

        "delivery delay kyu hai",

        "why is my order stuck",

        "explain the delay"
    ]
}

def words(text):

    return re.findall(
        r"[a-z]+",
        text.lower()
    )


counts = {

    label: Counter(
        words(
            " ".join(sentences)
        )
    )

    for label, sentences in TRAIN.items()
}


vocab = set().union(
    *counts.values()
)

def intent(question):

    tokens = [

        word

        for word in words(question)

        if word in vocab
    ]

    require(
        tokens,
        422,
        "Please ask about order tracking or delivery delays"
    )

    def score(label):

        frequency = counts[label]

        total = sum(
            frequency.values()
        )

        return sum(

            math.log(

                (frequency[word] + 1)

                /

                (total + len(vocab))
            )

            for word in tokens
        )

    return max(
        counts,
        key=score
    )

def get_order_tracking_tool(
    order_id,
    user
):

    return track_order(
        order_id,
        user
    )


def get_delay_reason_tool(facts):

    return classify_delay(facts)

def generate_answer(
    kind,
    facts,
    reason
):

    order_id = facts["order_id"]

    status = facts["status"]

    eta = facts["eta_minutes"]

    location = facts["location"]

    answer = (
        f"Your order #{order_id} "
        f"is currently {status}. "
    )

    if status == "DELIVERED":

        return (
            f"Your order #{order_id} "
            "has been delivered."
        )

    if status == "CANCELLED":

        return (
            f"Your order #{order_id} "
            "has been cancelled."
        )

    if kind == "why":

        answer += DELAY_MESSAGES[reason] + " "

    elif kind == "where":

        if location:

            if location["online"]:

                answer += (

                    "Your rider's latest location is "

                    f"{location['lat']}, "

                    f"{location['lng']}. "
                )

            else:

                answer += (
                    "The rider's location "
                    "is currently outdated. "
                )

        elif facts["rider_id"] is None:

            answer += (
                "A rider has not been assigned yet. "
            )

    if eta is not None:

        answer += (
            f"Estimated delivery time is "
            f"{eta} minutes."
        )

    else:

        answer += (
            "A reliable ETA is currently unavailable."
        )

    return answer.strip()

_windows = {}

_guard = Lock()


def support_limit(user: User):

    with _guard:

        now = time.monotonic()

        expired_keys = [

            key

            for key, requests in _windows.items()

            if requests

            and requests[-1] <= now - RATE_WINDOW
        ]

        for key in expired_keys:

            del _windows[key]

        requests = _windows.setdefault(
            user,
            deque()
        )

        while (

            requests

            and requests[0] <= now - RATE_WINDOW
        ):

            requests.popleft()

        require(
            len(requests) < RATE_LIMIT,
            429,
            "Too many requests. Please retry later."
        )

        requests.append(now)

class Ask(Body):

    order_id: int = Field(
        gt=0,
        lt=2**63
    )

    question: str = Field(
        min_length=1,
        max_length=500
    )

@app.post(
    "/api/support/ask",

    dependencies=[
        Depends(support_limit)
    ]
)
def ask(
    body: Ask,
    user: User
):

    kind = intent(
        body.question
    )

    facts = get_order_tracking_tool(
        body.order_id,
        user
    )

    reason = get_delay_reason_tool(
        facts
    )

    answer = generate_answer(
        kind,
        facts,
        reason
    )

    return {

        "answer": answer,

        "intent": kind,

        "delay_reason": reason,

        "facts": facts,

        "tools": [

            "get_order_tracking_tool",

            "get_delay_reason_tool"
        ]
    }

@app.get("/api/ops/delays")
def ops(
    user: User,
    after: int = 0
):

    require(
        user[1] == "admin",
        403,
        "Admin access required"
    )

    with db() as c:

        rows = c.execute(
            """
            SELECT id

            FROM orders

            WHERE id > ?

            AND status NOT IN (
                'DELIVERED',
                'CANCELLED'
            )

            ORDER BY id

            LIMIT 100
            """,
            (after,)
        ).fetchall()

    result = []

    for row in rows:

        facts = track_order(
            row["id"],
            user
        )

        reason = classify_delay(
            facts
        )

        result.append({

            "order_id": row["id"],

            "status": facts["status"],

            "reason": reason,

            "eta_minutes": facts["eta_minutes"]
        })

    return {

        "orders": result,

        "count": len(result)
    }