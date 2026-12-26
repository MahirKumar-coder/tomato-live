# Tomato Live — System Architecture

## 1. Architecture Diagram

```mermaid
flowchart TD
    A[Customer] --> B[FastAPI]
    C[Restaurant] --> B
    D[Rider] --> B
    E[Payment Provider] --> B
    B --> F[(SQLite Database)]
    F --> G[Persistent Job Queue]
    G --> H[Dispatch Worker]
    H --> I[RTree Spatial Search]
    I --> F
    B --> J[SSE Gateway]
    J --> A
    B --> K[AI Support]
    K --> F
```

## 2. Components

| Component | Responsibility |
|---|---|
| core.py | Database, JWT and actor management |
| orders.py | Orders, payments and state transitions |
| dispatch.py | Rider matching and offer management |
| live.py | SSE tracking, ETA and AI support |
| start.py | API and worker process supervision |
| simulate.py | Concurrent workload simulation |
| audit.py | Database consistency verification |

## 3. Data Model

```mermaid
erDiagram
    ACTORS ||--o{ ORDERS : places
    ACTORS ||--o{ OFFERS : receives
    ACTORS ||--o| GEO : locates
    ORDERS ||--o{ OFFERS : generates
    ORDERS ||--o| JOBS : schedules
    ORDERS ||--o| PAYMENTS : receives

    ACTORS {
        int id PK
        string role
        string token_hash
        float lat
        float lng
        int capacity
        float seen
    }

    ORDERS {
        int id PK
        int customer_id FK
        int restaurant_id FK
        int rider_id FK
        int total
        string status
        int paid
        string idem
    }

    OFFERS {
        int id PK
        int order_id FK
        int rider_id FK
        string state
        float expires
    }

    JOBS {
        int order_id PK
        float due
    }

    PAYMENTS {
        string event PK
        int order_id FK
    }

    GEO {
        int id PK
        float minlat
        float maxlat
        float minlng
        float maxlng
    }
```

## 4. Dispatch Strategy

1. Restaurant marks an order READY.
2. A persistent job is inserted in the same transaction.
3. The background worker retrieves due jobs.
4. R*Tree filters riders within the search area.
5. Haversine distance ranks eligible riders.
6. A 30-second offer is generated.
7. Successful acceptance assigns the rider atomically.
8. Expired offers trigger reassignment.

## 5. Concurrency Control

SQLite BEGIN IMMEDIATE transactions serialize writes.

The system checks rider availability, outstanding
reservations and active deliveries before assignment.

Conditional updates ensure an order is assigned only
when its rider_id is NULL and its status is READY.

The dispatch queue persists across worker restarts.

## 6. Real-Time Tracking

Server-Sent Events deliver current order status,
rider coordinates and estimated delivery time.

Tracking snapshots are checked every 750 milliseconds.

Riders become offline after 60 seconds without updates.

## 7. AI Support

A Naive Bayes classifier determines customer intent.

The application invokes two backend tools:

- get_order_tracking_tool
- get_delay_reason_tool

Responses are generated from authorized database
records and deterministic templates.

## 8. Architecture Trade-offs

| Decision | Benefit | Limitation |
|---|---|---|
| SQLite | Simple transactional deployment | Single writer |
| R*Tree | Efficient spatial filtering | Local database dependency |
| SSE | Simple server-to-client streaming | Unidirectional communication |
| Database queue | Persistent jobs | Polling overhead |
| Local ML | No external API dependency | Limited language understanding |
| In-memory limiter | Low latency | Per-process enforcement |

## 9. Performance Testing

| Metric | Recorded Result |
|---|---:|
| Riders | 100 |
| Orders | 300 |
| Completed deliveries | 300 |
| Duplicate assignments | 0 |
| Capacity violations | 0 |
| Execution time | 85.52 seconds |

Results were obtained using a synthetic workload
with accelerated deliveries.

## 10. Future Scalability

- PostgreSQL row-level locking
- Redis GEO location management
- Event-driven tracking fan-out
- Distributed rate limiting
- Route-aware batching
- Traffic-aware ETA estimation