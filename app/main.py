import json
import logging
import os
import re
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Generator

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Date, ForeignKey, Numeric, String, Text, create_engine, func, select
from sqlalchemy.engine import URL
from sqlalchemy.exc import SQLAlchemyError
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

# Application logs are JSON records written to stdout. Request data, headers, query
# strings and exception messages are deliberately excluded to avoid secret leakage.
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(message)s", stream=sys.stdout)
ACCESS_LOGGER = logging.getLogger("fishing_firm.access")

METRICS_REGISTRY = CollectorRegistry(auto_describe=True)
HTTP_REQUESTS = Counter(
    "fishing_firm_http_requests_total",
    "HTTP requests served by the Fishing Firm API.",
    ["method", "operation", "status_code"],
    registry=METRICS_REGISTRY,
)
HTTP_ERRORS = Counter(
    "fishing_firm_http_errors_total",
    "HTTP requests that returned a 4xx or 5xx status.",
    ["method", "operation", "status_code"],
    registry=METRICS_REGISTRY,
)
HTTP_REQUEST_DURATION = Histogram(
    "fishing_firm_http_request_duration_seconds",
    "HTTP request duration in seconds.",
    ["method", "operation"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=METRICS_REGISTRY,
)
APP_READY = Gauge(
    "fishing_firm_app_ready",
    "Whether the API can execute a basic database query (1=ready, 0=not ready).",
    registry=METRICS_REGISTRY,
)
CATCHES_CREATED = Counter(
    "fishing_firm_catches_created_total",
    "Number of successfully created catch records.",
    registry=METRICS_REGISTRY,
)

REQUEST_ID_PATTERN = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"
)


def _request_id(request) -> str:
    """Accept only UUID-shaped correlation IDs; otherwise generate a safe ID."""
    supplied = request.headers.get("x-request-id", "")
    if REQUEST_ID_PATTERN.fullmatch(supplied):
        return supplied.lower()
    return str(uuid.uuid4())


def _operation_name(request) -> str:
    """Use the route template, never a raw URL that may contain IDs or secrets."""
    route = request.scope.get("route")
    route_path = getattr(route, "path", None)
    return route_path if isinstance(route_path, str) else "unmatched"


def _record_http_request(
    *,
    method: str,
    operation: str,
    status_code: int,
    duration: float,
    request_id: str,
    exception_type: str | None = None,
) -> None:
    if operation == "/metrics":
        # Do not count Prometheus scrapes as application traffic.
        return
    status_label = str(status_code)
    HTTP_REQUESTS.labels(method, operation, status_label).inc()
    if status_code >= 400:
        HTTP_ERRORS.labels(method, operation, status_label).inc()
    HTTP_REQUEST_DURATION.labels(method, operation).observe(duration)

    if status_code >= 500:
        level = logging.ERROR
    elif status_code >= 400:
        level = logging.WARNING
    else:
        level = logging.INFO
    record = {
        "timestamp": datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z"),
        "level": logging.getLevelName(level),
        "event_type": "http_request",
        "method": method,
        "operation": f"{method} {operation}",
        "path": operation,
        "status_code": status_code,
        "result": "success" if status_code < 400 else "error",
        "duration_ms": round(duration * 1000, 3),
        "request_id": request_id,
    }
    if exception_type:
        record["exception_type"] = exception_type
    ACCESS_LOGGER.log(level, json.dumps(record, ensure_ascii=False, separators=(",", ":")))


DATABASE_URL = os.getenv("DATABASE_URL") or os.getenv("TEST_DATABASE_URL")
if DATABASE_URL:
    database_url: str | URL = DATABASE_URL
elif "DB_PASSWORD" in os.environ:
    # URL.create safely handles password characters that need URL escaping.
    database_url = URL.create(
        "postgresql+psycopg",
        username=os.getenv("DB_USER", "fishing_app"),
        password=os.environ["DB_PASSWORD"],
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        database=os.getenv("DB_NAME", "fishing"),
    )
else:
    # Backwards-compatible default for non-container local development.
    database_url = "postgresql+psycopg://fishing:fishing@localhost:5432/fishing"

engine_options = {"pool_pre_ping": True}
database_driver = (
    database_url.drivername if isinstance(database_url, URL) else database_url.split(":", 1)[0]
)
if database_driver.startswith("postgresql"):
    # Keep readiness probes bounded when PostgreSQL is unreachable.
    engine_options["connect_args"] = {"connect_timeout": 3}
engine = create_engine(database_url, **engine_options)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


class Boat(Base):
    __tablename__ = "boats"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    registration_no: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    capacity_kg: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    trips: Mapped[list["Trip"]] = relationship(back_populates="boat")


class Crew(Base):
    __tablename__ = "crews"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    captain: Mapped[str] = mapped_column(String(100), nullable=False)
    trips: Mapped[list["Trip"]] = relationship(back_populates="crew")


class FishType(Base):
    __tablename__ = "fish_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    latin_name: Mapped[str | None] = mapped_column(String(120))
    catches: Mapped[list["Catch"]] = relationship(back_populates="fish_type")


class Trip(Base):
    __tablename__ = "trips"
    id: Mapped[int] = mapped_column(primary_key=True)
    boat_id: Mapped[int] = mapped_column(ForeignKey("boats.id"), nullable=False)
    crew_id: Mapped[int] = mapped_column(ForeignKey("crews.id"), nullable=False)
    departure_date: Mapped[date] = mapped_column(Date, nullable=False)
    return_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    boat: Mapped[Boat] = relationship(back_populates="trips")
    crew: Mapped[Crew] = relationship(back_populates="trips")
    catches: Mapped[list["Catch"]] = relationship(
        back_populates="trip", cascade="all, delete-orphan"
    )


class Catch(Base):
    __tablename__ = "catches"
    id: Mapped[int] = mapped_column(primary_key=True)
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    fish_type_id: Mapped[int] = mapped_column(ForeignKey("fish_types.id"), nullable=False)
    cans: Mapped[int] = mapped_column(nullable=False)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    trip: Mapped[Trip] = relationship(back_populates="catches")
    fish_type: Mapped[FishType] = relationship(back_populates="catches")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Схема БД создается администратором БД отдельно от запуска приложения.
    # Это позволяет использовать отдельного пользователя приложения с
    # минимально необходимыми правами без DDL-привилегий.
    yield


APP_VERSION = os.getenv("APP_VERSION", "0.0.0-dev")
APP_COMMIT = os.getenv("APP_COMMIT", "unknown")
app = FastAPI(title="Fishing Firm API", version=APP_VERSION, lifespan=lifespan)
INSTANCE_ID = os.getenv("INSTANCE_ID", os.getenv("HOSTNAME", "local"))


@app.middleware("http")
async def observe_http_request(request, call_next):
    """Attach a correlation ID, emit a safe JSON log, and collect request metrics."""
    request_id = _request_id(request)
    request.state.request_id = request_id
    started = time.perf_counter()
    method = request.method
    status_code = 500
    exception_type = None

    try:
        response = await call_next(request)
        status_code = response.status_code
    except Exception as exc:  # noqa: BLE001 - response is intentionally sanitized
        # Never log exception messages: database/driver errors can contain credentials.
        status_code = 500
        response = JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "request_id": request_id},
        )
        exception_type = type(exc).__name__

    duration = time.perf_counter() - started
    operation = _operation_name(request)
    _record_http_request(
        method=method,
        operation=operation,
        status_code=status_code,
        duration=duration,
        request_id=request_id,
        exception_type=exception_type,
    )
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Instance-ID"] = INSTANCE_ID
    return response


WEB_DIR = Path(__file__).resolve().parent.parent / "web"
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/", include_in_schema=False)
def web_interface():
    return FileResponse(WEB_DIR / "index.html")


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class BoatIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    registration_no: str = Field(min_length=2, max_length=50)
    capacity_kg: Decimal = Field(gt=0, le=100000)


class BoatOut(BoatIn):
    id: int


class CrewIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    captain: str = Field(min_length=2, max_length=100)


class CrewOut(CrewIn):
    id: int


class FishTypeIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    latin_name: str | None = Field(default=None, max_length=120)


class FishTypeOut(FishTypeIn):
    id: int


class TripIn(BaseModel):
    boat_id: int = Field(gt=0)
    crew_id: int = Field(gt=0)
    departure_date: date
    return_date: date | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.return_date and self.return_date < self.departure_date:
            raise ValueError("Дата возвращения не может быть раньше даты выхода в рейс")
        return self


class TripOut(TripIn):
    id: int


class CatchIn(BaseModel):
    trip_id: int = Field(gt=0)
    fish_type_id: int = Field(gt=0)
    cans: int = Field(gt=0)
    weight_kg: Decimal = Field(gt=0, le=100000)


class CatchOut(CatchIn):
    id: int


@app.get("/version")
def version():
    """Return the immutable release identity supplied by the deployment environment."""
    return {"version": APP_VERSION, "commit": APP_COMMIT}


@app.get("/metrics", include_in_schema=False)
def metrics():
    """Expose Prometheus metrics; readiness also verifies the database connection."""
    try:
        with engine.connect() as connection:
            connection.execute(select(1))
        APP_READY.set(1)
    except Exception:  # noqa: BLE001 - metric endpoint must remain available during DB outage
        APP_READY.set(0)
    return Response(content=generate_latest(METRICS_REGISTRY), media_type=CONTENT_TYPE_LATEST)


@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(select(1))
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database unavailable",
        )
    return {"status": "ok", "service": "fishing-firm-api"}


@app.get("/api/boats", response_model=list[BoatOut])
def list_boats(db: Session = Depends(get_db)):
    return list(db.scalars(select(Boat).order_by(Boat.id)))


@app.post("/api/boats", response_model=BoatOut, status_code=status.HTTP_201_CREATED)
def create_boat(payload: BoatIn, db: Session = Depends(get_db)):
    if db.scalar(select(Boat).where(Boat.registration_no == payload.registration_no)):
        raise HTTPException(409, "Катер с таким регистрационным номером уже существует")
    boat = Boat(**payload.model_dump())
    db.add(boat)
    db.commit()
    db.refresh(boat)
    return boat


@app.get("/api/crews", response_model=list[CrewOut])
def list_crews(db: Session = Depends(get_db)):
    return list(db.scalars(select(Crew).order_by(Crew.id)))


@app.post("/api/crews", response_model=CrewOut, status_code=status.HTTP_201_CREATED)
def create_crew(payload: CrewIn, db: Session = Depends(get_db)):
    crew = Crew(**payload.model_dump())
    db.add(crew)
    db.commit()
    db.refresh(crew)
    return crew


@app.get("/api/fish-types", response_model=list[FishTypeOut])
def list_fish_types(db: Session = Depends(get_db)):
    return list(db.scalars(select(FishType).order_by(FishType.id)))


@app.post("/api/fish-types", response_model=FishTypeOut, status_code=status.HTTP_201_CREATED)
def create_fish_type(payload: FishTypeIn, db: Session = Depends(get_db)):
    if db.scalar(select(FishType).where(FishType.name == payload.name)):
        raise HTTPException(409, "Такой сорт рыбы уже существует")
    fish = FishType(**payload.model_dump())
    db.add(fish)
    db.commit()
    db.refresh(fish)
    return fish


@app.get("/api/trips", response_model=list[TripOut])
def list_trips(db: Session = Depends(get_db)):
    return list(db.scalars(select(Trip).order_by(Trip.departure_date.desc(), Trip.id.desc())))


@app.post("/api/trips", response_model=TripOut, status_code=status.HTTP_201_CREATED)
def create_trip(payload: TripIn, db: Session = Depends(get_db)):
    if payload.return_date and payload.return_date < payload.departure_date:
        raise HTTPException(422, "Дата возвращения не может быть раньше даты выхода в рейс")
    if not db.get(Boat, payload.boat_id):
        raise HTTPException(404, "Катер не найден")
    if not db.get(Crew, payload.crew_id):
        raise HTTPException(404, "Команда не найдена")
    trip = Trip(**payload.model_dump())
    db.add(trip)
    db.commit()
    db.refresh(trip)
    return trip


@app.get("/api/catches", response_model=list[CatchOut])
def list_catches(db: Session = Depends(get_db)):
    return list(db.scalars(select(Catch).order_by(Catch.id)))


@app.post("/api/catches", response_model=CatchOut, status_code=status.HTTP_201_CREATED)
def create_catch(payload: CatchIn, db: Session = Depends(get_db)):
    trip = db.get(Trip, payload.trip_id)
    if not trip:
        raise HTTPException(404, "Рейс не найден")
    if not db.get(FishType, payload.fish_type_id):
        raise HTTPException(404, "Сорт рыбы не найден")
    current_weight = db.scalar(
        select(func.coalesce(func.sum(Catch.weight_kg), 0)).where(Catch.trip_id == payload.trip_id)
    )
    if Decimal(current_weight) + payload.weight_kg > trip.boat.capacity_kg:
        raise HTTPException(422, "Превышена грузоподъемность катера")
    item = Catch(**payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    CATCHES_CREATED.inc()
    return item


@app.get("/api/reports/catch-by-period")
def catch_report_by_period(
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    if date_from and date_to and date_to < date_from:
        raise HTTPException(422, "Дата окончания периода не может быть раньше даты начала")

    stmt = (
        select(
            func.count(func.distinct(Trip.id)).label("trip_count"),
            func.coalesce(func.sum(Catch.weight_kg), 0).label("total_weight_kg"),
            func.coalesce(func.sum(Catch.cans), 0).label("total_cans"),
        )
        .select_from(Trip)
        .outerjoin(Catch, Catch.trip_id == Trip.id)
    )
    if date_from:
        stmt = stmt.where(Trip.departure_date >= date_from)
    if date_to:
        stmt = stmt.where(Trip.departure_date <= date_to)

    row = db.execute(stmt).one()
    return {
        "trip_count": row.trip_count,
        "total_weight_kg": float(row.total_weight_kg),
        "total_cans": row.total_cans,
    }


@app.get("/api/reports/catch-by-trip")
def catch_report(db: Session = Depends(get_db)):
    rows = db.execute(
        select(
            Trip.id,
            Boat.name,
            func.coalesce(func.sum(Catch.weight_kg), 0).label("total_weight_kg"),
        )
        .join(Boat, Boat.id == Trip.boat_id)
        .outerjoin(Catch, Catch.trip_id == Trip.id)
        .group_by(Trip.id, Boat.name)
        .order_by(Trip.id)
    ).all()
    return [
        {"trip_id": trip_id, "boat": boat, "total_weight_kg": float(total_weight)}
        for trip_id, boat, total_weight in rows
    ]


@app.get("/api/reports/catch-by-fish-type")
def catch_report_by_fish_type(db: Session = Depends(get_db)):
    """Aggregate recorded catch weight and cans by fish type for business reporting."""
    rows = db.execute(
        select(
            FishType.id.label("fish_type_id"),
            FishType.name.label("fish_type"),
            func.count(func.distinct(Catch.trip_id)).label("trip_count"),
            func.coalesce(func.sum(Catch.weight_kg), 0).label("total_weight_kg"),
            func.coalesce(func.sum(Catch.cans), 0).label("total_cans"),
        )
        .select_from(FishType)
        .outerjoin(Catch, Catch.fish_type_id == FishType.id)
        .group_by(FishType.id, FishType.name)
        .order_by(FishType.name, FishType.id)
    ).all()
    return [
        {
            "fish_type_id": fish_type_id,
            "fish_type": fish_type,
            "trip_count": trip_count,
            "total_weight_kg": float(total_weight),
            "total_cans": total_cans,
        }
        for fish_type_id, fish_type, trip_count, total_weight, total_cans in rows
    ]
