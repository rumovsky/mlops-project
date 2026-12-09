from contextlib import asynccontextmanager
import os
from pathlib import Path
import random
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import psycopg
from pydantic import BaseModel, ConfigDict, Field

from app import store
from app.model import load_artifact

APP_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app):
    app.state.replay = load_artifact("replay.json")
    app.state.model_metrics = load_artifact("metrics.json")
    yield


app = FastAPI(title="Мониторинг оборудования", version="1.0.0", lifespan=lifespan,
              description="Приём измерений, асинхронный анализ риска сбоя и журнал результатов.")
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")


class Telemetry(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    air_temperature_k: Annotated[float, Field(ge=200, le=500)]
    process_temperature_k: Annotated[float, Field(ge=200, le=600)]
    rotational_speed_rpm: Annotated[float, Field(ge=0, le=20_000)]
    torque_nm: Annotated[float, Field(ge=0, le=1_000)]
    tool_wear_min: Annotated[float, Field(ge=0, le=5_000)]


class Measurement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,15}$")]
    features: Telemetry


class Accepted(BaseModel):
    id: UUID
    status: Literal["accepted"] = "accepted"


class Replay(BaseModel):
    count: Annotated[int, Field(ge=1, le=200)] = 100
    seed: Annotated[int, Field(ge=0, le=2**32-1)] = 42


class ActualOutcome(BaseModel):
    actual_failure: bool


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(APP_DIR / "templates" / "index.html")


@app.get("/health", tags=["Состояние"])
def health():
    try:
        with store.connect() as db:
            db.execute("SELECT 1 FROM equipment_metrics LIMIT 1")
    except psycopg.Error as error:
        raise HTTPException(503, "Хранилище временно недоступно") from error
    return {"status": "ok"}


@app.get("/api/model", tags=["Состояние"])
def model(request: Request):
    return {**request.app.state.model_metrics, "grafana_port": int(os.getenv("GRAFANA_PORT", "3300"))}


@app.post("/api/measurements", response_model=Accepted, status_code=202, tags=["Измерения"])
def submit(data: Measurement):
    (identifier,) = store.insert_measurements([data.model_dump()], "manual")
    return Accepted(id=identifier)


@app.get("/api/measurements/{identifier}", tags=["Измерения"])
def details(identifier: UUID):
    row = store.measurement(identifier)
    if row is None:
        raise HTTPException(404, "Измерение не найдено")
    return row


@app.patch("/api/measurements/{identifier}/outcome", tags=["Измерения"])
def mark_outcome(identifier: UUID, outcome: ActualOutcome):
    with store.connect() as db:
        result = db.execute(
            """UPDATE measurements SET actual_failure = %s
               WHERE id = %s AND source = 'manual' AND completed_at IS NOT NULL RETURNING id""",
            (outcome.actual_failure, identifier),
        ).fetchone()
    if result is None:
        raise HTTPException(409, "Факт можно указать для обработанного ручного измерения")
    return {"id": identifier, "actual_failure": outcome.actual_failure}


@app.post("/api/replay", status_code=202, tags=["Измерения"])
def replay(options: Replay, request: Request):
    rows = random.Random(options.seed).sample(request.app.state.replay, options.count)
    identifiers = store.insert_measurements(rows, "replay")
    return {"ids": identifiers, "accepted": len(identifiers)}


@app.get("/api/dashboard", tags=["Аналитика"])
def dashboard(
    minutes: Annotated[int, Query(ge=5, le=10_080)] = 60,
    source: Literal["all", "manual", "replay"] = "all",
    machine: Annotated[str, Query(max_length=16)] = "",
    outcome: Literal["all", "alert", "normal", "pending"] = "all",
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
):
    return store.dashboard(minutes, source, machine, outcome, limit)
