"""
FastAPI Web 后端
"""
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from sqlalchemy import select, func, and_
from datetime import datetime, timedelta, date, timezone
import os

from core.database import AsyncSessionLocal, PriceRecord, Route
from core.config import get_config

cfg = get_config()
app = FastAPI(title="机票价格监控")


@app.get("/api/overview")
async def get_overview():
    today = date.today()
    future = today + timedelta(days=60)
    rows = []

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Route).where(Route.is_active == True))
        routes = result.scalars().all()

        for route in routes:
            r1 = await session.execute(
                select(PriceRecord)
                .where(and_(
                    PriceRecord.route_id == route.id,
                    PriceRecord.departure_date >= str(today),
                    PriceRecord.departure_date <= str(future),
                ))
                .order_by(PriceRecord.price.asc()).limit(1)
            )
            best = r1.scalar_one_or_none()

            r2 = await session.execute(
                select(PriceRecord)
                .where(and_(
                    PriceRecord.route_id == route.id,
                    PriceRecord.departure_date >= str(today),
                    PriceRecord.departure_date <= str(future),
                    PriceRecord.is_direct == True,
                ))
                .order_by(PriceRecord.price.asc()).limit(1)
            )
            best_direct = r2.scalar_one_or_none()

            rows.append({
                "origin": route.origin_code,
                "dest": route.dest_code,
                "origin_name": route.origin_name or route.origin_code,
                "dest_name": route.dest_name or route.dest_code,
                "best_price": round(best.price) if best and best.price else None,
                "best_price_date": best.departure_date if best else None,
                "best_price_airline": best.airline if best else None,
                "best_price_flight": best.flight_number if best else None,
                "best_direct_price": round(best_direct.price) if best_direct and best_direct.price else None,
                "best_direct_date": best_direct.departure_date if best_direct else None,
                "best_direct_airline": best_direct.airline if best_direct else None,
                "best_direct_flight": best_direct.flight_number if best_direct else None,
            })

    return {"routes": rows, "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M")}


@app.get("/api/trend/{origin}/{dest}")
async def get_trend(origin: str, dest: str):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Route).where(and_(
                Route.origin_code == origin.upper(),
                Route.dest_code == dest.upper()
            ))
        )
        route = result.scalar_one_or_none()
        if not route:
            return {"error": "航线不存在"}

        cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).replace(tzinfo=None)
        result = await session.execute(
            select(
                func.date(PriceRecord.scraped_at).label("scrape_date"),
                PriceRecord.platform,
                func.min(PriceRecord.price).label("min_price"),
            )
            .where(and_(
                PriceRecord.route_id == route.id,
                PriceRecord.scraped_at >= cutoff,
            ))
            .group_by(func.date(PriceRecord.scraped_at), PriceRecord.platform)
            .order_by("scrape_date")
        )
        rows = result.all()

    data = {}
    for row in rows:
        p = row.platform
        if p not in data:
            data[p] = {"dates": [], "prices": []}
        data[p]["dates"].append(row.scrape_date)
        data[p]["prices"].append(round(row.min_price))

    return {
        "origin": origin.upper(),
        "dest": dest.upper(),
        "origin_name": route.origin_name,
        "dest_name": route.dest_name,
        "series": data,
    }


@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = os.path.join(os.path.dirname(__file__), "index.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return f.read()
