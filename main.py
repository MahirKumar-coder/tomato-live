from core import app, init

init()

import orders
import dispatch
import live


app.title = "Tomato Live API"

app.version = "1.0.0"

app.description = """
Tomato Live is a food delivery backend featuring
asynchronous order dispatch, geospatial rider
matching and real-time order tracking.

## Features

- JWT authentication and role-based authorization
- Idempotent order creation
- Payment webhook verification
- Asynchronous dispatch worker
- Capacity-aware rider assignment
- Real-time SSE tracking
- Dynamic ETA calculation
- AI-assisted order support
- Delay classification
- Rate limiting

## Authentication

Use POST /api/eval/actors to generate evaluation
accounts.

Copy the returned JWT token and click the
Authorize button above.

## Payment

Payments are verified using HMAC-SHA256 signatures.

## Tracking

GET /api/orders/{id}/track returns a Server-Sent
Events stream.
"""


@app.get("/", tags=["System"])
def root():

    return {

        "name": "Tomato Live",

        "version": "1.0.0",

        "status": "running",

        "documentation": "/docs",

        "openapi": "/openapi.json",

        "health": "/health"
    }

@app.get("/health", tags=["System"])
def health():

    return {
        "ok": True,
        "status": "healthy",
        "service": "Tomato Live API"
    }