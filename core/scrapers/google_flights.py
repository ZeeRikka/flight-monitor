"""
Google Flights 采集器 - fast-flights v2.2
优化版：极致效率、强化货币解析、低功耗专属
所有价格最终转换为 CNY 返回
"""
import asyncio
import os
import re
from datetime import datetime, timedelta
from typing import Optional
from concurrent.futures import ThreadPoolExecutor
from loguru import logger

from fast_flights import FlightData, Passengers, get_flights
from .base import BaseScraper
from core.currency import to_cny

AIRPORT_GROUPS = {
    "SHA": ["SHA", "PVG"],
    "BKK": ["BKK", "DMK"],
}

# 降低线程数以适配 J4205，避免 CPU/网络 IO 拥堵
_executor = ThreadPoolExecutor(max_workers=2)

def parse_price(price_str: str) -> tuple[float, str]:
    """强化的价格解析，支持更多 Google Flights 返回的本地货币"""
    s = str(price_str).strip().replace(",", "")
    
    # 支持泰国铢等常见非 ASCII 空格字符
    if "THB" in s.upper():
        s = s.upper().replace("THB", "").strip()
        nums = re.findall(r"[\d.]+", s)
        if nums:
            return float(nums[0]), "THB"
            
    if s.startswith("HK$"):
        return float(s[3:]), "HKD"
    elif s.startswith("¥") or s.startswith("CNY"):
        return float(re.sub(r"[¥CNY]", "", s)), "CNY"
    elif s.startswith("$"):
        return float(s[1:]), "USD"
    else:
        # Fallback，默认当作本地货币如HKD/THB，提取数字
        nums = re.findall(r"[\d.]+", s)
        if nums:
            # 如果没有明显符号，假设默认抓到的是 HKD (通常取决于代理IP或请求头)
            return float(nums[0]), "HKD"
            
    raise ValueError(f"无法解析价格: {price_str}")

def parse_time(time_str: str) -> Optional[str]:
    if not time_str:
        return None
    # 转换为 24 小时制
    m = re.search(r"(\d{1,2}):(\d{2})\s*(AM|PM|am|pm)", time_str)
    if m:
        hours = int(m.group(1))
        minutes = int(m.group(2))
        ampm = m.group(3).upper()
        if ampm == "PM" and hours < 12:
            hours += 12
        elif ampm == "AM" and hours == 12:
            hours = 0
        return f"{hours:02d}:{minutes:02d}"
    
    # 如果已经是 24h 制或者没带 AM/PM，直接提取 HH:MM
    m2 = re.search(r"(\d{1,2}:\d{2})", time_str)
    return m2.group(1) if m2 else time_str

def parse_duration(dur_str: str) -> Optional[int]:
    if not dur_str:
        return None
    dur_str = str(dur_str).lower()
    h, m = 0, 0
    h_match = re.search(r"(\d+)\s*hr", dur_str)
    m_match = re.search(r"(\d+)\s*min", dur_str)
    if h_match:
        h = int(h_match.group(1))
    if m_match:
        m = int(m_match.group(1))
    if not h_match and not m_match:
        return None
    return h * 60 + m


class GoogleFlightsScraper(BaseScraper):
    def __init__(self):
        super().__init__()
        self.platform_name = "google_flights"
        os.environ["HTTP_PROXY"] = self.proxy_http
        os.environ["HTTPS_PROXY"] = self.proxy_https

    def _fetch_flights_sync(
        self,
        origin: str,
        dest: str,
        date: str,
        trip_type: str = "oneway",
        return_date: Optional[str] = None,
    ) -> list[dict]:
        results = []
        try:
            passengers = Passengers(adults=1)
            if trip_type == "roundtrip" and return_date:
                flight_data = [
                    FlightData(date=date, from_airport=origin, to_airport=dest),
                    FlightData(date=return_date, from_airport=dest, to_airport=origin),
                ]
                trip_str = "round-trip"
            else:
                flight_data = [
                    FlightData(date=date, from_airport=origin, to_airport=dest),
                ]
                trip_str = "one-way"

            # 使用 fast-flights 高效提取
            result = get_flights(
                flight_data=flight_data,
                trip=trip_str,
                passengers=passengers,
                seat="economy",
                fetch_mode="common",
            )

            if not result or not result.flights:
                return results

            for flight in result.flights:
                try:
                    price_raw, currency_raw = parse_price(flight.price)
                    if price_raw <= 0:
                        continue

                    stops = getattr(flight, "stops", 0)
                    if not isinstance(stops, int):
                        stops = 0 if str(stops) in ("0", "nonstop") else 1

                    results.append({
                        "platform": "google_flights",
                        "price_raw": price_raw,        
                        "currency_raw": currency_raw,   
                        "price": price_raw,             
                        "currency": currency_raw,
                        "airline": getattr(flight, "name", None) or None,
                        "flight_number": None,  # fast-flights 无航班号
                        "departure_date": date,
                        "departure_time": parse_time(getattr(flight, "departure", "")),
                        "arrival_time": parse_time(getattr(flight, "arrival", "")),
                        "duration_minutes": parse_duration(getattr(flight, "duration", "")),
                        "is_direct": stops == 0,
                        "stops": stops,
                        "origin": origin,
                        "dest": dest,
                    })
                except Exception as e:
                    logger.debug(f"[google_flights] 解析航班出错: {e} - 数据: {flight}")

        except Exception as e:
            logger.error(f"[google_flights] {origin}→{dest} {date} 失败: {e}")

        return results

    def _convert_to_cny(self, flights: list[dict]) -> list[dict]:
        """将所有非 CNY 价格统一折算并更新字典"""
        for f in flights:
            if f["currency"] != "CNY":
                try:
                    # 获取当前实时或缓存汇率转换
                    cny_price = to_cny.convert_to_cny(f["price_raw"], f["currency_raw"])
                    # 减少日志噪音
                    # logger.debug(f"[currency] {f['currency_raw']}{f['price_raw']} → CNY{cny_price:.0f} ({f['airline']})")
                    f["price"] = round(cny_price, 2)
                    f["currency"] = "CNY"
                except Exception as e:
                    logger.warning(f"[currency] 转换失败，回退原价: {e}")
                    f["price"] = f["price_raw"]
        return flights

    async def scrape_route(
        self,
        origin: str,
        dest: str,
        date: str,
        trip_type: str = "oneway",
        return_date: Optional[str] = None,
    ) -> list[dict]:
        origins = AIRPORT_GROUPS.get(origin, [origin])
        dests = AIRPORT_GROUPS.get(dest, [dest])
        all_results = []

        # 确保启动前初始化一次汇率
        await to_cny.initialize()

        for o in origins:
            for d in dests:
                await self.random_delay()
                try:
                    loop = asyncio.get_event_loop()
                    results = await loop.run_in_executor(
                        _executor,
                        lambda o=o, d=d: self._fetch_flights_sync(o, d, date, trip_type, return_date)
                    )
                    # 统一转换为 CNY
                    results = self._convert_to_cny(results)
                    all_results.extend(results)
                    if results:
                        logger.info(
                            f"[google_flights] {o}→{d} {date}: 获取 {len(results)} 条"
                            + f"，最低 CNY{min(r['price'] for r in results):.0f}"
                        )
                    else:
                        logger.warning(f"[google_flights] {o}→{d} {date}: 未找到航班数据")
                except Exception as e:
                    logger.error(f"[google_flights] {o}→{d} {date} 执行异常: {e}")

        all_results.sort(key=lambda x: x["price"])
        return all_results

    async def scrape_flexible(
        self,
        origin: str,
        dest: str,
        days: int = 60,
        trip_type: str = "oneway",
        return_days: int = 7,
    ) -> list[dict]:
        today = datetime.now().date()
        all_results = []
        logger.info(f"[google_flights] 开始弹性查询 {origin}→{dest} 未来{days}天")

        for i in range(1, days + 1):
            target_date = today + timedelta(days=i)
            date_str = target_date.strftime("%Y-%m-%d")
            return_date_str = None
            if trip_type == "roundtrip":
                return_date_str = (target_date + timedelta(days=return_days)).strftime("%Y-%m-%d")
            try:
                day_results = await self.scrape_route(origin, dest, date_str, trip_type, return_date_str)
                if day_results:
                    all_results.append(min(day_results, key=lambda x: x["price"]))
            except Exception as e:
                logger.warning(f"[google_flights] {date_str} 弹性查询失败，跳过: {e}")

        logger.info(f"[google_flights] 弹性查询完成 {origin}→{dest}: 获取 {len(all_results)} 天数据")
        return all_results
