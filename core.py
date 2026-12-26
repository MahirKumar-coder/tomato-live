from contextlib import contextmanager
import hashlib
import math
import os
from pathlib import Path
import secrets
import sqlite3
import time
from typing import Annotated, Generator

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

load_dotenv()

app = FastAPI(title="Tomato Live")
DB = os.getenv("DB_PATH", str(Path(__file__).with_name("tomato.db")))


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Point(Body):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class ActorSetup(Body):
    riders: int = Field(ge=1, le=100)
    restaurants: int = Field(ge=1, le=100)
    customers: int = Field(ge=1, le=100)
    near: Point
    rider_capacity: int = Field(ge=1, le=100)


@contextmanager
def db(write: bool = False) -> Generator[sqlite3.Connection, None, None]:
    path = Path(DB)
    if DB != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        if write:
            connection.execute("BEGIN IMMEDIATE")
        yield connection
        if write:
            connection.commit()
    except Exception:
        if write:
            connection.rollback()
        raise
    finally:
        connection.close()


def init() -> None:
    schema_path = Path(__file__).with_name("schema.sql")
    schema = schema_path.read_text(encoding="utf-8")
    with db(write=True) as connection:
        connection.executescript(schema)

        actor_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(actors)")
        }
        if "seen" not in actor_columns:
            connection.execute(
                "ALTER TABLE actors ADD COLUMN seen REAL NOT NULL DEFAULT 0"
            )

        offer_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(offers)")
        }
        if "rider_id" not in offer_columns:
            connection.execute(
                "ALTER TABLE offers ADD COLUMN rider_id INTEGER REFERENCES actors(id)"
            )
        if "expires" not in offer_columns:
            connection.execute("ALTER TABLE offers ADD COLUMN expires REAL")

        connection.execute(
            """
            INSERT OR REPLACE INTO geo(id, minlat, maxlat, minlng, maxlng)
            SELECT id, lat, lat, lng, lng FROM actors
            """
        )


def require(condition: object, status_code: int, detail: str) -> None:
    if not condition:
        raise HTTPException(status_code=status_code, detail=detail)


import jwt

from fastapi.security import HTTPBearer
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as HTTPError


KEY = os.environ["JWT_SECRET"]


if len(KEY.encode()) < 32:

    raise RuntimeError(
        "Set a strong JWT_SECRET of at least 32 bytes"
    )


bearer = HTTPBearer(auto_error=False)


@app.exception_handler(HTTPError)
@app.exception_handler(RequestValidationError)
@app.exception_handler(Exception)
async def api_error(request, exc):

    code = 500

    message = "Internal server error"

    headers = None

    if isinstance(exc, HTTPError):

        code = exc.status_code

        message = exc.detail

        headers = exc.headers

    elif isinstance(exc, RequestValidationError):

        err = exc.errors()[0]

        code = 422

        message = (
            ".".join(map(str, err["loc"]))
            + " "
            + err["msg"]
        )

    return JSONResponse(

        {
            "error": {
                "code": code,
                "message": message
            }
        },

        status_code=code,

        headers=headers
    )


def issue_token(uid, role, nonce):

    now = int(time.time())

    return jwt.encode(

        {
            "sub": str(uid),

            "role": role,

            "jti": nonce,

            "iat": now,

            "exp": now + (
                900 if role == "admin"
                else 86400
            )
        },

        KEY,

        algorithm="HS256"
    )


def admin_token():

    return issue_token(

        0,

        "admin",

        secrets.token_urlsafe(32)
    )


def current_user(credentials=Depends(bearer)):

    denied = HTTPException(

        401,

        "Invalid or expired token",

        headers={
            "WWW-Authenticate": "Bearer"
        }
    )

    if not credentials:

        raise denied

    try:

        claims = jwt.decode(

            credentials.credentials,

            KEY,

            algorithms=["HS256"],

            options={

                "require": [

                    "sub",

                    "role",

                    "jti",

                    "iat",

                    "exp"
                ]
            }
        )

        uid = int(claims["sub"])

        role = claims["role"]

        digest = hashlib.sha256(

            claims["jti"].encode()

        ).hexdigest()

    except (

        jwt.InvalidTokenError,

        ValueError,

        TypeError,

        AttributeError

    ):

        raise denied

    if uid == 0 and role == "admin":

        return 0, "admin"

    if not 0 < uid < 2**63:

        raise denied

    with db() as c:

        actor = c.execute(

            """
            SELECT role

            FROM actors

            WHERE id = ?

            AND token_hash = ?
            """,

            (
                uid,
                digest
            )
        ).fetchone()

    if not actor or actor["role"] != role:

        raise denied

    return uid, role

User = Annotated[tuple[int, str], Depends(current_user)]


def ping(connection: sqlite3.Connection, actor_id: int, point: Point) -> None:
    now = time.time()
    updated = connection.execute(
        """
        UPDATE actors
        SET lat = ?, lng = ?, seen = ?
        WHERE id = ? AND role = 'rider'
        """,
        (point.lat, point.lng, now, actor_id),
    )
    require(updated.rowcount == 1, 404, "Rider not found")
    connection.execute(
        """
        INSERT OR REPLACE INTO geo(id, minlat, maxlat, minlng, maxlng)
        VALUES (?, ?, ?, ?, ?)
        """,
        (actor_id, point.lat, point.lat, point.lng, point.lng),
    )


def distance(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius_km = 6371.0088
    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    delta_lat = lat2_rad - lat1_rad
    delta_lng = math.radians(lng2 - lng1)

    haversine = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1_rad)
        * math.cos(lat2_rad)
        * math.sin(delta_lng / 2) ** 2
    )
    return 2 * earth_radius_km * math.asin(math.sqrt(haversine))


def _create_actor(
    connection: sqlite3.Connection,
    role: str,
    lat: float,
    lng: float,
    capacity: int,
) -> dict[str, object]:
    token = secrets.token_urlsafe(32)
    cursor = connection.execute(
        """
        INSERT INTO actors(role, token_hash, lat, lng, capacity)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            role,
            hashlib.sha256(token.encode()).hexdigest(),
            lat,
            lng,
            capacity,
        ),
    )
    if role == "rider":
        ping(
            connection,
            cursor.lastrowid,
            Point(lat=lat, lng=lng),
        )
    return {
    "id": cursor.lastrowid,

    "role": role,

    "token": issue_token(
        cursor.lastrowid,
        role,
        token
    ),

    "lat": lat,

    "lng": lng,

    "capacity": capacity,
}


@app.post("/api/eval/actors")
def create_eval_actors(body: ActorSetup) -> dict[str, list[dict[str, object]]]:
    if os.getenv("ENABLE_EVAL", "").lower() not in {"1", "true", "yes"}:
        raise HTTPException(status_code=404, detail="Not found")

    with db(write=True) as connection:
        actors = {
            "riders": [
                _create_actor(
                    connection,
                    "rider",
                    body.near.lat,
                    body.near.lng,
                    body.rider_capacity,
                )
                for _ in range(body.riders)
            ],
            "restaurants": [
                _create_actor(
                    connection,
                    "restaurant",
                    body.near.lat,
                    body.near.lng,
                    0,
                )
                for _ in range(body.restaurants)
            ],
            "customers": [
                _create_actor(
                    connection,
                    "customer",
                    body.near.lat,
                    body.near.lng,
                    0,
                )
                for _ in range(body.customers)
            ],
        }

    return actors