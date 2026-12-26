# 🍅 Tomato Live

A backend system for real-time food delivery tracking,
asynchronous order dispatch and concurrency-safe rider
assignment.

Built with FastAPI, SQLite, R*Tree spatial indexing,
JWT authentication, Docker and Server-Sent Events.

## Live Deployment

| Resource | Link |
|---|---|
| Live API | [Open API](https://tomato-live-production-c140777c.up.railway.app/) |
| Swagger Documentation | [Swagger UI](https://tomato-live-production-c140777c.up.railway.app/docs) |
| Health Check | [Health](https://tomato-live-production-c140777c.up.railway.app/health) |
| OpenAPI Schema | [OpenAPI](https://tomato-live-production-c140777c.up.railway.app/openapi.json) |

## Features

- JWT authentication and role-based authorization
- Idempotent order creation
- Order lifecycle management
- Signed payment webhooks
- Asynchronous dispatch worker
- Geospatial rider matching
- Rider capacity enforcement
- Automatic offer expiration and reassignment
- Real-time SSE tracking
- Dynamic delivery ETA
- AI-assisted order support
- Operational delay classification
- Support API rate limiting
- Integration testing and load simulation

## Technology Stack

| Component | Technology |
|---|---|
| Language | Python 3.12 |
| Backend | FastAPI |
| Database | SQLite |
| Spatial Index | R*Tree |
| Authentication | PyJWT |
| Validation | Pydantic |
| Payment Security | HMAC-SHA256 |
| Real-time Tracking | Server-Sent Events |
| AI Classification | Multinomial Naive Bayes |
| Testing | unittest and HTTPX |
| Containerization | Docker |
| Deployment | Railway |
| CI | GitHub Actions |

## Architecture

```mermaid
flowchart TD
    A[Customer] --> B[FastAPI]
    C[Restaurant] --> B
    D[Rider] --> B
    E[Payment Provider] --> B
    B --> F[(SQLite)]
    F --> G[Persistent Dispatch Queue]
    G --> H[Background Worker]
    H --> I[Nearest Rider Selection]
    I --> F
    B --> J[SSE Tracking]
    J --> A
    B --> K[AI Support]
```

The API server and dispatch worker execute as separate
processes sharing a persistent database.

Dispatch is performed asynchronously after an order
becomes READY.

## Performance Benchmark

Recorded results from the included synthetic load test.

| Metric | Result |
|---|---:|
| Total riders | 100 |
| Orders created | 300 |
| Orders assigned | 300 |
| Orders delivered | 300 |
| Duplicate assignments | 0 |
| Capacity violations | 0 |
| Maximum rider load | 2 |
| Location updates | 1,031 |
| Total API requests | 4,635 |
| Execution time | 85.52 seconds |
| Throughput | 3.51 orders/second |
| P95 API latency | 1,896.87 ms |
| P95 assignment time | 35.08 seconds |

[View benchmark report](./benchmark_300.json)

The simulator uses accelerated deliveries and synthetic
GPS updates. Results are specific to the benchmark
environment and implementation version.

## Local Installation

```bash
git clone https://github.com/MahirKumar-coder/tomato-live.git

cd tomato-live

python -m venv .venv
```

Windows:

```powershell
.\.venv\Scripts\Activate.ps1
```

Linux and macOS:

```bash
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

## Environment Variables

Create a .env file.

```env
JWT_SECRET=YOUR_RANDOM_SECRET
WEBHOOK_SECRET=whsec_aiopen_r2_test
ENABLE_EVAL=1
DB_PATH=tomato.db
```

Generate a random JWT secret:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## Start Application

Start both the API server and background worker:

```bash
python start.py
```

Alternatively, run them separately.

Terminal 1:

```bash
python -m uvicorn main:app --reload
```

Terminal 2:

```bash
python dispatch.py
```

Swagger documentation is available at:

http://127.0.0.1:8000/docs

## Docker Setup

```bash
docker compose up --build -d
```

Check running services:

```bash
docker compose ps
```

View logs:

```bash
docker compose logs -f
```

## Authentication

Protected endpoints require a JWT bearer token.

```http
Authorization: Bearer YOUR_JWT_TOKEN
```

Create evaluation actors using the following endpoint.

### POST /api/eval/actors

```json
{
  "riders": 2,
  "restaurants": 1,
  "customers": 2,
  "near": {
    "lat": 25.61,
    "lng": 85.14
  },
  "rider_capacity": 2
}
```

The response contains actor IDs and authentication tokens.

Use the Swagger Authorize button to authenticate.

An administrator token can be generated from a trusted
server terminal using the deployment's JWT secret.

```bash
python -c "from core import admin_token; print(admin_token())"
```

Administrator tokens expire after 15 minutes.

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | /health | Health check |
| POST | /api/eval/actors | Create evaluation actors |
| POST | /api/orders | Create order |
| GET | /api/orders/{id} | Retrieve order |
| POST | /api/orders/{id}/status | Update order status |
| POST | /api/riders/{id}/location | Update rider location |
| GET | /api/riders/{id}/offers | Retrieve offers |
| POST | /api/riders/{id}/offers/{offerId}/accept | Accept offer |
| GET | /api/orders/{id}/track | Live tracking |
| POST | /api/payments/webhook | Payment verification |
| POST | /api/support/ask | AI-assisted support |
| GET | /api/ops/delays | Delay classification |

## Order Creation

### POST /api/orders

```http
Authorization: Bearer CUSTOMER_TOKEN
Idempotency-Key: order-001
```

```json
{
  "restaurant_id": 3,
  "total": 25000,
  "dropoff": {
    "lat": 25.635,
    "lng": 85.14
  }
}
```

Amounts are represented in paise.

Repeated requests with the same customer, idempotency
key and request payload return the existing order.

Reusing a key with a different payload returns HTTP 409.

## Order State Machine

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED: Paid and accepted
    ACCEPTED --> READY
    READY --> PICKED_UP: Rider assigned
    PICKED_UP --> DELIVERED
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
    READY --> CANCELLED
    DELIVERED --> [*]
    CANCELLED --> [*]
```

Payment confirmation is required before restaurant
acceptance.

### Cancellation Rules

| Role | Allowed states |
|---|---|
| Customer | PLACED |
| Restaurant | PLACED, ACCEPTED |
| Admin | PLACED, ACCEPTED, READY |
| Rider | None |

## Dispatch Algorithm

1. Restaurant marks the order READY.
2. A persistent dispatch job is created.
3. The background worker processes the job.
4. R*Tree identifies nearby riders.
5. Haversine distance ranks eligible candidates.
6. Offline and capacity-constrained riders are excluded.
7. A time-limited offer is issued.
8. Successful acceptance atomically assigns the rider.
9. Expired offers trigger reassignment.

| Parameter | Value |
|---|---|
| Dispatch radius | 5 km |
| Offer validity | 30 seconds |
| Offline threshold | 60 seconds |
| GPS update interval | 5 seconds |
| Retry interval | 1 second |

## Concurrency Handling

The application uses:

- BEGIN IMMEDIATE transactions
- Conditional order assignment updates
- Rider capacity validation
- Pending offer reservations
- Customer-scoped idempotency constraints
- Transactional payment processing

The assignment transaction verifies that the order
is READY and has no assigned rider.

Late acceptance requests return HTTP 409.

Dispatch jobs remain persisted during worker restarts.

## Payment Webhook

### POST /api/payments/webhook

```json
{
  "id": "evt_001",
  "type": "payment.succeeded",
  "data": {
    "order_id": 1,
    "amount": 25000
  }
}
```

Signature header:

```http
X-Signature: t=<timestamp>,v1=<hex_signature>
```

Signatures use HMAC-SHA256 over the timestamp,
a period and the exact raw request body.

Evaluation secret:

```text
whsec_aiopen_r2_test
```

Validation includes:

- Signature verification
- Five-minute timestamp tolerance
- Payment amount verification
- Duplicate event rejection
- Replay protection

See demo.py for a working signing example.

## Real-Time Tracking

### GET /api/orders/{id}/track

```bash
curl -N \
-H "Authorization: Bearer CUSTOMER_TOKEN" \
https://tomato-live-production-c140777c.up.railway.app/api/orders/1/track
```

The SSE stream provides:

- Order status
- Rider coordinates
- Rider availability
- Dynamic delivery ETA
- Terminal delivery events

The stream checks for updated snapshots every
750 milliseconds and sends periodic keepalives.

## ETA Calculation

The ETA calculation considers rider location,
restaurant coordinates and customer dropoff coordinates.

Configuration:

- Average rider speed of 22 km/h
- Road distance multiplier of 1.25
- Two-minute pickup buffer

Stale GPS locations return an unavailable ETA.

## AI-Assisted Support

### POST /api/support/ask

```json
{
  "order_id": 1,
  "question": "Where is my order?"
}
```

Supported questions include:

- Where is my order?
- Why is my order late?
- When will my order arrive?
- Track my delivery.

A local Naive Bayes classifier determines user intent.

The support service invokes tracking and delay
classification functions to obtain authorized order data.

Responses are constructed from retrieved facts using
deterministic templates.

## Delay Classification

- AWAITING_PAYMENT
- RESTAURANT_PENDING
- LONG_PREPARATION
- DISPATCH_PENDING
- PICKUP_PENDING
- STALE_GPS
- LONG_TRANSIT
- NO_CONFIRMED_DELAY
- CLOSED

## Rate Limiting

The support endpoint allows 30 requests per user
per minute within a single API process.

Excess requests return HTTP 429.

## Integration Testing

Run all tests:

```bash
python -m unittest discover -v
```

Individual test suites:

```bash
python -m unittest -v test_dispatch

python -m unittest -v test_live

python -m unittest -v test_payments
```

Test coverage includes:

- Concurrent order creation
- JWT authorization
- Admin access control
- Parallel offer acceptance
- Capacity enforcement
- Offline rider exclusion
- Offer expiration
- Payment replay protection
- Dynamic ETA
- SSE terminal events
- Support rate limiting

## Load Simulation

Run with 200 orders and 100 riders:

```bash
python simulate.py
```

Run with 300 orders and 100 riders:

```bash
python simulate.py 300
```

Use a fresh database for each benchmark.

Validate database consistency:

```bash
python audit.py 300
```

## Demonstrations

Order creation and payment:

```bash
python demo.py
```

Live tracking:

```bash
python live_demo.py
```

## Error Response Format

```json
{
  "error": {
    "code": 409,
    "message": "Offer expired"
  }
}
```

## Deployment

The application is deployed on Railway using Docker.

The API and dispatch worker run as separate supervised
processes within a single service.

The deployment configuration uses a persistent volume
mounted at /data.

## Limitations and Future Improvements

- SQLite serializes write transactions.
- ETA calculation does not use live traffic information.
- SSE tracking uses snapshot polling.
- Rate limiting is maintained in process memory.
- The intent classifier uses a small training dataset.
- The mock checkout accepts client-provided totals.

Potential improvements include PostgreSQL, Redis GEO,
event-driven tracking, distributed rate limiting,
route-aware batching and surge-aware assignment.

## Author

Mahir Kumar

B.Tech Computer Science and Engineering

Amity University Patna

GitHub: https://github.com/MahirKumar-coder

## Feature Implementation Status

| Requirement | Status |
|---|---|
| M1 - JWT Authentication and Roles | Implemented |
| M2 - Order State Machine | Implemented |
| M3 - Rider Location Management | Implemented |
| M4 - Asynchronous Dispatch | Implemented |
| M5 - Live Tracking and ETA | Implemented |
| M6 - Payment Webhooks | Implemented |
| M7 - AI Support | Implemented using local ML |
| G1 - Integration Tests | Implemented |
| G2 - Moving Rider Simulator | Implemented |
| Bonus - Support Rate Limiting | Implemented |
| Bonus - Route-aware Batching | Not implemented |
| Bonus - Surge-aware Assignment | Not implemented |

## AI Usage Log

| Tool | Usage |
|---|---|
| ChatGPT | Architecture planning and implementation guidance |
| ChatGPT | Code generation for API, dispatch, tracking and authentication |
| ChatGPT | Integration testing, debugging and benchmark guidance |
| ChatGPT | Docker configuration and Railway deployment guidance |
| ChatGPT | README and architecture documentation |

AI assistance was used throughout development,
including generating substantial portions of the code.
I integrated the components, configured the deployment
and ran project benchmarks.

## Architecture Documentation

See [ARCHITECTURE.md](./ARCHITECTURE.md) for system design,
data models, concurrency handling and engineering trade-offs.