CREATE TABLE IF NOT EXISTS actors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK (role IN ('rider', 'restaurant', 'customer')),
    token_hash TEXT NOT NULL UNIQUE,
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    capacity INTEGER NOT NULL DEFAULT 0 CHECK (capacity >= 0),
    seen REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES actors(id),
    restaurant_id INTEGER NOT NULL REFERENCES actors(id),
    rider_id INTEGER REFERENCES actors(id),
    total INTEGER NOT NULL CHECK (total > 0),
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'PLACED',
    paid INTEGER NOT NULL DEFAULT 0 CHECK (paid IN (0, 1)),
    created REAL NOT NULL,
    changed REAL NOT NULL,
    idem TEXT NOT NULL,
    payload TEXT NOT NULL,
    UNIQUE (customer_id, idem)
);

CREATE TABLE IF NOT EXISTS payments (
    event TEXT PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id)
);

CREATE TABLE IF NOT EXISTS jobs (
    order_id INTEGER PRIMARY KEY REFERENCES orders(id),
    due REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    rider_id INTEGER REFERENCES actors(id),
    state TEXT NOT NULL,
    expires REAL
);

CREATE VIRTUAL TABLE IF NOT EXISTS geo USING rtree(
    id,
    minlat,
    maxlat,
    minlng,
    maxlng
);