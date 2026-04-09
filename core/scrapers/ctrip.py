"""
携程国际机票采集器 - Playwright + playwright-stealth v2
(包含持久化 Profile 加载、防封锁冷却机制、支持自动切换节点，专为 J4205 低功耗/低并发设计)
"""
import asyncio
import re
import random
from datetime import datetime, timedelta
from typing import Optional
from loguru import logger
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
from playwright_stealth import Stealth

from .base import BaseScraper
from core.browser_lock import BROWSER_LOCK
from core.proxy_switcher import switch_node

AIRPORT_GROUPS = {
    "SHA": ["SHA", "PVG"],
    "BKK": ["BKK", "DMK"],
}

CTRIP_URL = "https://flights.ctrip.com/international/search/oneway-{origin}-{dest}?depdate={date}&cabin=Y&adult=1&children=0&infant=0"
PROFILE_DIR = "/opt/ctrip-profile"

_stealth = Stealth()

async def page_text_only(el) -> str:
    """只取元素的直接文本节点"""
    text = await el.evaluate("el => Array.from(el.childNodes).filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim()")
    return text

class CtripScraper(BaseScraper):
    def __init__(self):
        super().__init__()
        self.platform_name = "ctrip"
        
        # 共享资源
        self._playwright = None
        self._browser = None  # 持久化模式下主要使用 context
        self._context = None
        
        # 防风控参数
        self._request_count = 0
        self._max_requests_before_cooling = 6  # 每查询约3天(6个子线路)强制冷却
        self._cooling_seconds = 60             # 基础冷却时长
        self._max_switch_attempts = 3          # 最大节点切换重试次数

    async def _init_browser(self):
        """初始化持久化浏览器上下文"""
        if not self._playwright:
            self._playwright = await async_playwright().start()
            
        if not self._context:
            # 使用 launch_persistent_context 实现免验证长期登录
            self._context = await self._playwright.chromium.launch_persistent_context(
                user_data_dir=PROFILE_DIR,
                headless=True,
                proxy={"server": self.proxy_http} if self.proxy_http else None,
                args=[
                    "--no-sandbox", 
                    "--disable-blink-features=AutomationControlled",
                    "--blink-settings=imagesEnabled=false",
                    "--disable-dev-shm-usage", # J4205 内存优化
                ],
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/126.0.0.0 Safari/537.36"
                ),
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                viewport={"width": 1366, "height": 768},
            )
            logger.info("[ctrip] 已加载持久化 Profile，无需注入 Cookie")

    async def _close_browser(self):
        """完全清理浏览器资源"""
        try:
            if self._context:
                await self._context.close()
                self._context = None
            # 持久化模式下无独立 browser 对象，重置变量
            self._browser = None
        except Exception as e:
            logger.debug(f"[ctrip] 关闭浏览器异常 (忽略): {e}")

    async def _cooling_down(self):
        """强制深度冷却"""
        sleep_secs = random.randint(self._cooling_seconds, self._cooling_seconds + 30)
        logger.warning(f"[ctrip] 达到阈值 ({self._max_requests_before_cooling}次)，触发深度冷却，休眠 {sleep_secs} 秒...")
        # 🔴 P1: 关闭持久化 Context 会触发状态写盘，self._context 设为 None
        await self._close_browser()
        try:
            await asyncio.sleep(sleep_secs)
        except asyncio.CancelledError:
            logger.info(f"[ctrip] 冷却期被中断 (CancelledError)，当前已完成请求数: {self._request_count}")
            raise
        finally:
            self._request_count = 0

    async def _is_banned(self, page) -> bool:
        """检测是否被封禁或出现验证码"""
        try:
            content = await page.content()
            ban_keywords = ["验证码", "滑动", "slider", "安全验证", "robot", "访问受限"]
            for kw in ban_keywords:
                if kw in content:
                    return True
            return False
        except Exception:
            return True

    async def _fetch_flights(self, origin: str, dest: str, date: str) -> list[dict]:
        self._request_count += 1
        if self._request_count >= self._max_requests_before_cooling:
            await self._cooling_down()
            
        url = CTRIP_URL.format(origin=origin.lower(), dest=dest.lower(), date=date)
        
        for attempt in range(self._max_switch_attempts):
            # 🔴 P0 修复：避免无谓的持久化 Profile 重载
            # 只有在 attempt > 0（即上一次尝试检测到封禁并切换了节点）或 context 为空时才重载
            if attempt > 0:
                logger.info(f"[ctrip] 重试第 {attempt} 次：由于节点已切换，正在重载持久化 Profile...")
                await self._close_browser()
                await self._init_browser()
            elif not self._context:
                # 涵盖了启动后第一次运行和冷却后的第一次运行
                await self._init_browser()
            
            try:
                page = await self._context.new_page()
                await _stealth.apply_stealth_async(page)
                
                logger.info(f"[ctrip] 打开页面: {origin}→{dest} {date} (第{self._request_count}次请求, 尝试{attempt+1}/{self._max_switch_attempts})")
                
                try:
                    await page.goto(url, timeout=30000, wait_until="domcontentloaded")
                    await self._close_popups(page)
                    
                    # 1. 检查页面内容是否被封
                    if await self._is_banned(page):
                        logger.warning(f"[ctrip] {origin}→{dest} {date} 检测到验证码/封锁页")
                        if attempt < self._max_switch_attempts - 1:
                            logger.info("[ctrip] 触发节点切换...")
                            await switch_node()
                            continue 
                        else:
                            return []

                    # 2. 等待航班列表出现
                    try:
                        await page.wait_for_selector(".flight-item", timeout=25000)
                    except PlaywrightTimeout:
                        await self._close_popups(page)
                        if await page.locator(".flight-item").count() > 0:
                            pass 
                        elif attempt < self._max_switch_attempts - 1:
                            logger.warning(f"[ctrip] {origin}→{dest} {date} 列表等待超时，尝试切换节点")
                            await switch_node()
                            continue
                        else:
                            await page.screenshot(path=f"/tmp/ctrip_timeout_{origin}_{dest}_{date}.png")
                            return []
                    
                    # 3. 成功获取并解析
                    await asyncio.sleep(2)
                    await self._close_popups(page)
                    results = await self._extract_flights(page, origin, dest, date)
                    await page.close()
                    return results

                except Exception as e:
                    logger.warning(f"[ctrip] {origin}→{dest} {date} 页面内部操作异常: {e}")
                    if attempt < self._max_switch_attempts - 1:
                        await switch_node()
                        continue
                    return []

            except asyncio.CancelledError:
                logger.info(f"[ctrip] {origin}→{dest} {date} 抓取被取消 (CancelledError)")
                raise
            except Exception as e:
                # 即使是 new_page() 级别失败也触发重载
                logger.error(f"[ctrip] {origin}→{dest} {date} 严重异常: {e}", exc_info=True)
                if attempt < self._max_switch_attempts - 1:
                    await switch_node()
                    continue
                return []
            finally:
                if 'page' in locals() and not page.is_closed():
                    await page.close()

        return []

    async def _close_popups(self, page):
        """处理各类干扰弹窗"""
        # 1. 处理普通关闭按钮
        for sel in [".mc-close-icon", ".modal-close", ".login-close", ".close-btn", "button.close"]:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=200):
                    await btn.click()
                    await asyncio.sleep(0.3)
            except Exception:
                pass
        
        # 2. 专门处理登录弹窗
        try:
            login_sel = ".login-dialog, .login-box, text=账号密码登录, text=扫码登录"
            if await page.locator(login_sel).first.is_visible(timeout=100):
                logger.info("[ctrip] 检测到登录弹窗，尝试按 Escape 键关闭")
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.5)
        except Exception:
            pass

    async def _extract_flights(self, page, origin: str, dest: str, date: str) -> list[dict]:
        results = []
        items = await page.query_selector_all(".flight-item")
        logger.debug(f"[ctrip] 找到 {len(items)} 条 .flight-item")

        for item in items:
            try:
                flight = await self._parse_flight_item(item, origin, dest, date, page)
                if flight:
                    results.append(flight)
            except Exception as e:
                logger.debug(f"[ctrip] 解析单条失败: {e}")

        return results

    async def _parse_flight_item(self, item, origin: str, dest: str, date: str, page) -> Optional[dict]:
        async def text(sel: str) -> str:
            el = await item.query_selector(sel)
            return (await el.inner_text()).strip() if el else ""

        # ── 价格 ──
        price_el = await item.query_selector(".flight-price .price span.price")
        if not price_el:
            return None
        price_html = await price_el.inner_text()
        nums = re.findall(r"[\d,]+", price_html)
        if not nums:
            return None
        price = float(nums[-1].replace(",", ""))
        if price <= 0:
            return None

        # ── 航司名 ──
        airline_el = await item.query_selector(".airline-name span")
        airline = (await airline_el.inner_text()).strip() if airline_el else None

        # ── 航班号 ──
        plane_no_el = await item.query_selector(".plane-No")
        flight_number = None
        if plane_no_el:
            raw = await plane_no_el.inner_text()
            m = re.match(r"([A-Z0-9]{2,})\s", raw.strip())
            flight_number = m.group(1) if m else raw.split()[0]

        # ── 时间 ──
        dep_time_el = await item.query_selector(".depart-box .time")
        dep_time = None
        if dep_time_el:
            dep_time = await page_text_only(dep_time_el)

        arr_time_el = await item.query_selector(".arrive-box .time")
        arr_time = None
        if arr_time_el:
            arr_time = await page_text_only(arr_time_el)

        # ── 飞行时长 ──
        duration_text = await text(".flight-consume")
        duration_minutes = None
        if duration_text:
            h_m = re.search(r"(\d+)\s*小时", duration_text)
            m_m = re.search(r"(\d+)\s*分", duration_text)
            h = int(h_m.group(1)) if h_m else 0
            m = int(m_m.group(1)) if m_m else 0
            duration_minutes = h * 60 + m if (h_m or m_m) else None

        # ── 经停 ──
        transfer_el = await item.query_selector("span[id^='transfer-text-']")
        stops = 0
        if transfer_el:
            transfer_text = (await transfer_el.inner_text()).strip()
            if transfer_text:
                nums_t = re.findall(r"\d+", transfer_text)
                stops = int(nums_t[0]) if nums_t else 1

        return {
            "platform": "ctrip",
            "price": price,
            "currency": "CNY",
            "airline": airline,
            "flight_number": flight_number,
            "departure_date": date,
            "departure_time": dep_time,
            "arrival_time": arr_time,
            "duration_minutes": duration_minutes,
            "is_direct": stops == 0,
            "stops": stops,
            "origin": origin,
            "dest": dest,
        }

    async def scrape_route(
        self,
        origin: str,
        dest: str,
        date: str,
        trip_type: str = "oneway",
        return_date: Optional[str] = None,
    ) -> list[dict]:
        async with BROWSER_LOCK:
            origins = AIRPORT_GROUPS.get(origin, [origin])
            dests = AIRPORT_GROUPS.get(dest, [dest])
            all_results = []

            for o in origins:
                for d in dests:
                    await self.random_delay()
                    try:
                        results = await self._fetch_flights(o, d, date)
                        all_results.extend(results)
                        if results:
                            best = min(results, key=lambda x: x["price"])
                            direct = [r for r in results if r["is_direct"]]
                            direct_str = f"直飞最低 CNY{min(r['price'] for r in direct):.0f}" if direct else "无直飞"
                            logger.info(f"[ctrip] {o}→{d} {date}: {len(results)} 条，最低 CNY{best['price']:.0f}，{direct_str}")
                    except Exception as e:
                        logger.error(f"[ctrip] {o}→{d} {date} 失败: {e}")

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
        logger.info(f"[ctrip] 开始弹性查询 {origin}→{dest} 未来{days}天")

        try:
            for i in range(1, days + 1):
                date_str = (today + timedelta(days=i)).strftime("%Y-%m-%d")
                try:
                    day_results = await self.scrape_route(origin, dest, date_str, trip_type)
                    if day_results:
                        all_results.append(min(day_results, key=lambda x: x["price"]))
                except Exception as e:
                    logger.warning(f"[ctrip] {date_str} 弹性查询失败，跳过: {e}")
        finally:
            # 清理 Playwright 实例
            await self._close_browser()
            if self._playwright:
                await self._playwright.stop()
                self._playwright = None

        logger.info(f"[ctrip] 弹性查询完成 {origin}→{dest}: {len(all_results)} 天有数据")
        return all_results
