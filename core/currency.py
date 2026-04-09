import os
import aiohttp
from loguru import logger
from datetime import datetime, timedelta

CACHE_FILE = "/tmp/exchange_rates.json"
CACHE_EXPIRE = timedelta(hours=12)

class CurrencyConverter:
    def __init__(self):
        self.rates = {}
        self.last_update = None

    async def initialize(self):
        await self._fetch_rates()

    async def _fetch_rates(self):
        import json
        
        # 加载缓存
        if os.path.exists(CACHE_FILE):
            try:
                with open(CACHE_FILE, "r") as f:
                    data = json.load(f)
                    cache_time = datetime.fromisoformat(data["timestamp"])
                    if datetime.now() - cache_time < CACHE_EXPIRE:
                        self.rates = data["rates"]
                        self.last_update = cache_time
                        logger.debug("[currency] 已加载汇率缓存")
                        return
            except Exception:
                pass

        try:
            # 免费汇率API
            url = "https://open.er-api.com/v6/latest/CNY"
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=10) as response:
                    if response.status == 200:
                        data = await response.json()
                        self.rates = data.get("rates", {})
                        
                        # 把人民币转换反转 (因为API基准是CNY)
                        # API 返回的是: 1 CNY = 4.8 THB -> self.rates["THB"] = 4.8
                        # 我们需要的是: 1 THB = 0.2 CNY -> 1 / 4.8
                        
                        self.last_update = datetime.now()
                        
                        with open(CACHE_FILE, "w") as f:
                            json.dump({
                                "timestamp": self.last_update.isoformat(),
                                "rates": self.rates
                            }, f)
                            
                        logger.info(f"[currency] 汇率更新成功，共 {len(self.rates)} 种货币")
                    else:
                        logger.warning(f"[currency] 获取汇率失败, HTTP {response.status}")
        except Exception as e:
            logger.error(f"[currency] 获取汇率异常: {e}")

    def convert_to_cny(self, amount: float, currency: str) -> float:
        currency = currency.upper()
        if currency == "CNY":
            return amount
            
        if not self.rates:
            # Fallback 粗略硬编码应对启动失败
            fallback = {
                "USD": 7.2,
                "HKD": 0.92,
                "THB": 0.20,
                "EUR": 7.8,
                "JPY": 0.048,
            }
            rate = fallback.get(currency)
            if rate:
                return amount * rate
            return amount
            
        rate_from_cny = self.rates.get(currency)
        if rate_from_cny:
            # 1 CNY = rate_from_cny Currency -> 1 Currency = 1 / rate_from_cny CNY
            return amount * (1 / rate_from_cny)
        
        logger.warning(f"[currency] 未知货币 {currency}，返回原值")
        return amount

to_cny = CurrencyConverter()
