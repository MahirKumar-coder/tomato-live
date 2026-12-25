from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
from typing import Annotated, Generator

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

load_dotenv()

app = FastAPI(title="Tomato Live")
DB_PATH = os.getenv("DB_PATH", str(Path(__file__).with_name("tomato.db")))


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
    path = Path(DB_PATH)
    if DB_PATH != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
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


def require(condition: object, status_code: int, detail: str) -> None:
    if not condition:
        raise HTTPException(status_code=status_code, detail=detail)


def current_user(
    authorization: str = Header(default="", alias="Authorization"),
) -> tuple[int, str]:
    scheme, separator, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not separator or not token.strip():
        raise HTTPException(
            status_code=401,
            detail="Bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_hash = hashlib.sha256(token.strip().encode()).hexdigest()
    with db() as connection:
        actor = connection.execute(
            "SELECT id, role FROM actors WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()

    if actor is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return actor["id"], actor["role"]


User = Annotated[tuple[int, str], Depends(current_user)]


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
    return {
        "id": cursor.lastrowid,
        "role": role,
        "token": token,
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