from datetime import datetime, timezone
from typing import Optional, AsyncGenerator, List, Tuple
from sqlalchemy import (
    Integer, String, Float, DateTime,
    Boolean, Text, ForeignKey, Index, UniqueConstraint, event, text, select, and_
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
import yaml
import os


def load_config():
    config_path = os.path.join(os.path.dirname(__file__), '..', 'config.yml')
    with open(config_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


config = load_config()
DB_PATH = config['database']['path']
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

DATABASE_URL = f"sqlite+aiosqlite:///{DB_PATH}"

engine = create_async_engine(DATABASE_URL, echo=False)

@event.listens_for(engine.sync_engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Route(Base):
    __tablename__ = "routes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    origin_code: Mapped[str] = mapped_column(String(10), nullable=False)
    origin_name: Mapped[str] = mapped_column(String(50), nullable=False)
    dest_code: Mapped[str] = mapped_column(String(10), nullable=False)
    dest_name: Mapped[str] = mapped_column(String(50), nullable=False)
    mode: Mapped[str] = mapped_column(String(20), default="flexible")
    fixed_date: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    trip_type: Mapped[str] = mapped_column(String(20), default="oneway")
    return_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    price_records: Mapped[list["PriceRecord"]] = relationship(
        back_populates="route", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint('origin_code', 'dest_code', 'mode', 'fixed_date', 'trip_type',
                         name='uq_route'),
    )

    def __repr__(self):
        return f"<Route {self.origin_code}→{self.dest_code} [{self.mode}]>"


class PriceRecord(Base):
    __tablename__ = "price_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    route_id: Mapped[int] = mapped_column(ForeignKey("routes.id"), nullable=False)
    platform: Mapped[str] = mapped_column(String(50), nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="CNY")
    flight_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    airline: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    departure_date: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    departure_time: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    arrival_time: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    duration_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_direct: Mapped[bool] = mapped_column(Boolean, default=True)
    stops: Mapped[int] = mapped_column(Integer, default=0)
    scraped_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    route: Mapped["Route"] = relationship(back_populates="price_records")

    __table_args__ = (
        Index("ix_price_route_platform_date", "route_id", "platform", "departure_date"),
        Index("ix_price_scraped_at", "scraped_at"),
        Index("ix_price_dedup", "route_id", "platform", "departure_date", "scraped_at"),
    )


class NotificationLog(Base):
    __tablename__ = "notification_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    notification_type: Mapped[str] = mapped_column(String(50))
    content: Mapped[str] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class ScrapeLog(Base):
    __tablename__ = "scrape_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(50))
    route_id: Mapped[Optional[int]] = mapped_column(ForeignKey("routes.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20))
    records_saved: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # 兼容已有数据库：确保新增索引在旧库中也存在
        await conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_price_dedup "
            "ON price_records(route_id, platform, departure_date, scraped_at)"
        ))


async def list_active_routes() -> List[Route]:
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Route).where(Route.is_active == True))
        return list(result.scalars().all())

async def add_route(origin_code: str, origin_name: str, dest_code: str, dest_name: str) -> Tuple[str, Route]:
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Route)
            .where(and_(
                Route.origin_code == origin_code.upper(),
                Route.dest_code == dest_code.upper(),
                Route.mode == 'flexible',
                Route.fixed_date.is_(None),
                Route.trip_type == 'oneway'
            ))
        )
        route = result.scalar_one_or_none()

        if route:
            if route.is_active:
                return ("already_active", route)
            else:
                route.is_active = True
                route.origin_name = origin_name
                route.dest_name = dest_name
                route.updated_at = datetime.now(timezone.utc)
                session.add(route)
                await session.commit()
                await session.refresh(route)
                return ("reactivated", route)
        else:
            new_route = Route(
                origin_code=origin_code.upper(),
                origin_name=origin_name,
                dest_code=dest_code.upper(),
                dest_name=dest_name,
                mode='flexible',
                trip_type='oneway',
                is_active=True
            )
            session.add(new_route)
            await session.commit()
            await session.refresh(new_route)
            return ("created", new_route)

async def deactivate_route(route_id: int) -> Optional[Route]:
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Route).where(Route.id == route_id))
        route = result.scalar_one_or_none()
        
        if not route or not route.is_active:
            return None
            
        route.is_active = False
        route.updated_at = datetime.now(timezone.utc)
        session.add(route)
        await session.commit()
        await session.refresh(route)
        return route
