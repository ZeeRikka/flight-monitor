"""
采集主流程：调度器调用此模块，负责采集→存库
"""
import asyncio
from datetime import datetime, timedelta, timezone
import zoneinfo
from loguru import logger
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import AsyncSessionLocal, PriceRecord, ScrapeLog, Route
from core.scrapers.google_flights import GoogleFlightsScraper
from core.scrapers.ctrip import CtripScraper
from core.config import get_config

cfg = get_config()


async def check_today_scraped(
    session: AsyncSession,
    route_id: int,
    platform: str,
    target_date: str,
    today_date: datetime.date
) -> bool:
    # 🔴 P0 修复：用范围查询代替 cast，让新增的 ix_price_dedup 索引直接命中
    today_start = datetime.combine(today_date, datetime.min.time()).replace(tzinfo=timezone.utc)
    today_end = today_start + timedelta(days=1)

    stmt = (
        select(func.count(PriceRecord.id))
        .where(PriceRecord.route_id == route_id)
        .where(PriceRecord.platform == platform)
        .where(PriceRecord.departure_date == target_date)
        .where(PriceRecord.scraped_at >= today_start)
        .where(PriceRecord.scraped_at < today_end)
    )
    result = await session.execute(stmt)
    return (result.scalar() or 0) > 0


async def save_records(session: AsyncSession, records: list[dict], route_id: int) -> int:
    count = 0
    for r in records:
        try:
            record = PriceRecord(
                route_id=route_id,
                platform=r["platform"],
                price=r["price"],
                currency=r.get("currency", "CNY"),
                airline=r.get("airline"),
                flight_number=r.get("flight_number"),
                departure_date=r.get("departure_date"),
                departure_time=r.get("departure_time"),
                arrival_time=r.get("arrival_time"),
                duration_minutes=r.get("duration_minutes"),
                is_direct=r.get("is_direct", False),
                stops=r.get("stops", 0),
                scraped_at=datetime.now(timezone.utc),
            )
            session.add(record)
            count += 1
        except Exception as e:
            # 🟡 P1 修复：记录更详细的错误与堆栈，避免静默吞没异常
            logger.warning(f"保存记录失败: {e}", exc_info=True)
    await session.commit()
    return count


async def scrape_all_routes() -> dict:
    summary = {}
    tz = zoneinfo.ZoneInfo(cfg.get('timezone', 'Asia/Shanghai'))
    start_time = datetime.now(tz)

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Route).where(Route.is_active == True))
        routes = result.scalars().all()

    logger.info(f"[pipeline] 开始全量采集，共 {len(routes)} 条航线")

    for route in routes:
        origin = route.origin_code
        dest = route.dest_code
        route_key = f"{origin}→{dest}"
        summary[route_key] = {"google": [], "ctrip": [], "errors": []}
        logger.info(f"[pipeline] 处理航线 {route_key} (id={route.id})")

        # 封装 Google Flights 抓取任务
        async def fetch_google():
            gf_scraper = GoogleFlightsScraper()  # 每条航线独立实例
            try:
                # 统一调整为 14 天
                days_to_scrape = 14 
                today = datetime.now(tz).date()
                
                # 🔴 P0 修复：先完成网络请求，不持有 session
                gf_results = await gf_scraper.scrape_flexible(
                    origin, dest,
                    days=days_to_scrape,
                    trip_type=route.trip_type or "oneway",
                    return_days=route.return_days or 7,
                )
                
                if gf_results:
                    # 网络请求结束后，再开 session 做过滤和存库
                    async with AsyncSessionLocal() as session:
                        # 🟡 P1 修复：在存库前按日期过滤，确保当天不写入重复记录
                        filtered_results = []
                        for r in gf_results:
                            dep_date = r.get("departure_date")
                            if not dep_date:
                                continue
                            if await check_today_scraped(session, route.id, "google_flights", dep_date, today):
                                continue
                            filtered_results.append(r)

                        if filtered_results:
                            saved = await save_records(session, filtered_results, route.id)
                            logger.info(f"[pipeline] {route_key} Google Flights 存库 {saved} 条 (拦截当天重复记录 {len(gf_results) - len(filtered_results)} 条)")
                            summary[route_key]["google"] = filtered_results
                        else:
                            logger.info(f"[pipeline] {route_key} Google Flights 返回 {len(gf_results)} 条，今天均已存在，跳过存库。")
            except asyncio.CancelledError:
                logger.info(f"[pipeline] {route_key} Google Flights 任务被取消")
                raise
            except Exception as e:
                # 🟡 P1 修复：补全详细堆栈
                logger.exception(f"[pipeline] {route_key} Google Flights 失败")
                summary[route_key]["errors"].append(f"Google: {e}")

        # 封装携程抓取任务
        async def fetch_ctrip():
            # 🟡 P1 修复：跨航线共享实例分离，在内部独立创建生命周期
            ct_scraper = CtripScraper()
            today = datetime.now(tz).date()
            # 🔴 P0 修复：Session 提到循环外，整条航线只开一次，避免连接池风暴
            async with AsyncSessionLocal() as session:
                try:
                    for i in range(1, 15):
                        date_str = (today + timedelta(days=i)).strftime("%Y-%m-%d")
                        
                        already_scraped = await check_today_scraped(
                            session, route.id, "ctrip", date_str, today
                        )
                        if already_scraped:
                            logger.debug(f"[pipeline] 跳过已抓取: {route_key} 携程 {date_str} 今天已有数据")
                            continue

                        try:
                            ct_results = await ct_scraper.scrape_route(
                                origin, dest, date_str,
                                trip_type=route.trip_type or "oneway",
                            )
                            if ct_results:
                                await save_records(session, ct_results, route.id)
                                summary[route_key]["ctrip"].extend(ct_results)
                        except asyncio.CancelledError:
                            logger.info(f"[pipeline] {route_key} 携程任务被取消 (日期: {date_str})")
                            raise
                        except Exception as e:
                            # 🟡 P1 修复：记录详细堆栈
                            logger.warning(f"[pipeline] {route_key} 携程 {date_str} 失败: {e}", exc_info=True)

                    if summary[route_key]["ctrip"]:
                        logger.info(f"[pipeline] {route_key} 携程新增抓取共 {len(summary[route_key]['ctrip'])} 条")
                finally:
                    # 无论正常结束还是被取消，强制清理残留的无头浏览器进程
                    await ct_scraper._close_browser()
                    if ct_scraper._playwright:
                        await ct_scraper._playwright.stop()
                        ct_scraper._playwright = None

        # 并行执行，暂时移除 fetch_ctrip() 以专注 Google Flights
        tasks = [fetch_google()]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        for i, r in enumerate(results):
            if isinstance(r, asyncio.CancelledError):
                task_name = "Google"
                logger.warning(f"[pipeline] 并行子任务 ({task_name}) 被取消，请确认资源已释放")
            elif isinstance(r, Exception):
                task_name = "Google"
                logger.error(f"[pipeline] 并行子任务 ({task_name}) 异常: {r}", exc_info=True)

    elapsed = (datetime.now(tz) - start_time).seconds // 60
    total = sum(len(v["google"]) + len(v["ctrip"]) for v in summary.values())
    logger.info(f"[pipeline] 全量采集完成，共 {total} 条，耗时约 {elapsed} 分钟")

    # 记录采集日志（使用正确字段名）
    async with AsyncSessionLocal() as session:
        error_dict = {k: v["errors"] for k, v in summary.items() if v.get("errors")}
        has_errors = bool(error_dict)
        
        log = ScrapeLog(
            platform="all",
            status="partial_error" if has_errors else "success",
            records_saved=total,
            error_message=str(error_dict) if has_errors else None,
            duration_seconds=int((datetime.now(tz) - start_time).total_seconds()),
            started_at=start_time,
        )
        session.add(log)
        await session.commit()

    return summary
