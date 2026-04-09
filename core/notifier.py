"""
Telegram 推送模块
"""
from datetime import datetime, timedelta, timezone
import zoneinfo
from loguru import logger
from sqlalchemy import select, and_
import httpx
import urllib.parse

from core.database import AsyncSessionLocal, PriceRecord, Route
from core.config import get_config

cfg = get_config()
TG_TOKEN = cfg["telegram"]["token"]
TG_CHAT_ID = str(cfg["telegram"]["chat_id"])
TG_API = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
PROXY = cfg.get("proxy", {}).get("http", "")

# 目的地分组配置
DEST_GROUPS = {
    "BKK": "🇹🇭 曼谷",
    "DMK": "🇹🇭 曼谷",
    "CNX": "🇹🇭 清迈",
}
GROUP_ORDER = ["🇹🇭 曼谷", "🇹🇭 清迈"]


async def send_telegram(text: str) -> bool:
    try:
        proxies = {"http://": PROXY, "https://": PROXY} if PROXY else {}
        async with httpx.AsyncClient(proxies=proxies, timeout=15) as client:
            # disable_web_page_preview=True 防止 Telegram 自动抓取网页生成冗长的预览图卡片
            resp = await client.post(TG_API, json={
                "chat_id": TG_CHAT_ID,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True 
            })
            if resp.status_code == 200:
                logger.info("[notifier] Telegram 消息发送成功")
                return True
            else:
                logger.error(f"[notifier] 发送失败: {resp.text}")
                return False
    except Exception as e:
        logger.error(f"[notifier] 异常: {e}")
        return False


def _generate_booking_link(platform: str, origin_code: str, dest_code: str, date: str) -> str:
    """生成跳转链接，根据来源不同分别跳转到携程或 Google Flights"""
    if platform == "google_flights":
        # Google Flights 搜索链接 (使用标准查询参数格式)
        return f"https://www.google.com/travel/flights?q=Flights%20to%20{dest_code}%20from%20{origin_code}%20on%20{date}%20oneway"
    else:
        # 默认携程海外/国内通用链接
        return f"https://flights.ctrip.com/online/list/oneway-{origin_code.lower()}-{dest_code.lower()}?depdate={date}&cabin=y"



_CFG = get_config()
_TZ = zoneinfo.ZoneInfo(_CFG.get("timezone", "Asia/Shanghai"))

def _get_now():
    return datetime.now(_TZ)

def _fmt_price_line(record, route, label: str) -> str:
    """格式化一行价格信息，包含起降时间和跳转链接"""
    if not record:
        return f"💰 全局最低：暂无数据" if "全局" in label else f"✈️ 直飞最低：暂无数据"
        
    flight = f" <code>{record.flight_number}</code>" if record.flight_number else ""
    airline = record.airline or "未知"
    
    # 来源标识
    platform = getattr(record, "platform", "ctrip")
    platform_name = "Google" if platform == "google_flights" else "携程"
    
    # 获取并格式化起降时间
    dep = record.departure_time or "??"
    arr = record.arrival_time or "??"
    time_str = f"，{dep}-{arr}" if (dep != "??" or arr != "??") else ""
    
    # 附带星期几 (修改为 - 连字符)
    try:
        dt = datetime.strptime(record.departure_date, "%Y-%m-%d")
        weekdays = ["一", "二", "三", "四", "五", "六", "日"]
        date_str = f"{record.departure_date}-周{weekdays[dt.weekday()]}"
    except Exception:
        date_str = record.departure_date

    # 包含购票链接
    link = _generate_booking_link(platform, route.origin_code, route.dest_code, record.departure_date)

    # 注入来源标注
    return (
        f"💰 全局最低：<a href='{link}'><b>¥{record.price:.0f}</b></a> ({platform_name})"
        f"（{airline}{flight}{time_str}，{date_str}）"
    ) if "全局" in label else (
        f"✈️ 直飞最低：<a href='{link}'><b>¥{record.price:.0f}</b></a> ({platform_name})"
        f"（{airline}{flight}{time_str}，{date_str}）"
    )


async def build_morning_report() -> str:
    now = _get_now()
    today = now.date()
    future_date = today + timedelta(days=60)
    
    from datetime import timezone as tz_utc
    today_utc_naive = (
        datetime(now.year, now.month, now.day, tzinfo=_TZ)
        .astimezone(tz_utc.utc)
        .replace(tzinfo=None)
    )

    lines = [
        f"🛫 <b>机票价格早报</b>",
        f"📅 {now.strftime('%Y-%m-%d %H:%M')}",
    ]

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Route).where(Route.is_active == True))
        routes = result.scalars().all()

        # 按目的地分组
        groups: dict[str, list] = {}
        for route in routes:
            group_name = DEST_GROUPS.get(route.dest_code, route.dest_name or route.dest_code)
            if group_name not in groups:
                groups[group_name] = []
            groups[group_name].append(route)

        # 按 GROUP_ORDER 排序
        ordered_keys = [
            *[k for k in GROUP_ORDER if k in groups],
            *[k for k in groups if k not in GROUP_ORDER],
        ]

        for group_name in ordered_keys:
            lines.append("")
            lines.append(f"<b>{'─' * 6} {group_name} {'─' * 6}</b>")

            for route in groups[group_name]:
                origin_name = route.origin_name or route.origin_code
                dest_name = route.dest_name or route.dest_code
                lines.append(f"\n📍 <b>{origin_name} → {dest_name}</b>")

                # 最低价
                r1 = await session.execute(
                    select(PriceRecord)
                    .where(and_(
                        PriceRecord.route_id == route.id,
                        PriceRecord.departure_date >= str(today),
                        PriceRecord.departure_date <= str(future_date),
                        PriceRecord.scraped_at >= today_utc_naive,
                    ))
                    .order_by(PriceRecord.price.asc()).limit(1)
                )
                best = r1.scalar_one_or_none()
                lines.append(_fmt_price_line(best, route, "💰 全局最低"))

                # 直飞最低
                r2 = await session.execute(
                    select(PriceRecord)
                    .where(and_(
                        PriceRecord.route_id == route.id,
                        PriceRecord.departure_date >= str(today),
                        PriceRecord.departure_date <= str(future_date),
                        PriceRecord.is_direct == True,
                        PriceRecord.scraped_at >= today_utc_naive,
                    ))
                    .order_by(PriceRecord.price.asc()).limit(1)
                )
                best_direct = r2.scalar_one_or_none()
                lines.append(_fmt_price_line(best_direct, route, "✈️ 直飞最低"))

    # 加入小尾巴说明
    lines.append("\n💡 <i>点击价格数字可直接跳转预订页</i>")
    return "\n".join(lines)
