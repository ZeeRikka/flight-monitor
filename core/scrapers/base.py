"""
采集器基类 - 所有平台采集器继承此类
提供：代理配置、日志、随机延迟、重试机制
"""
import asyncio
import random
import time
from abc import ABC, abstractmethod
from typing import Optional
from loguru import logger
import yaml
import os


def load_config():
    config_path = os.path.join(os.path.dirname(__file__), '..', '..', 'config.yml')
    with open(config_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


class BaseScraper(ABC):
    def __init__(self):
        self.config = load_config()
        self.proxy_http = self.config['proxy']['http']
        self.proxy_https = self.config['proxy']['https']
        self.delay_min = self.config['scheduler']['request_delay_min']
        self.delay_max = self.config['scheduler']['request_delay_max']
        self.platform_name = "base"

    async def random_delay(self):
        """请求间随机延迟，模拟人类行为"""
        delay = random.uniform(self.delay_min, self.delay_max)
        logger.debug(f"[{self.platform_name}] 延迟 {delay:.1f}s")
        await asyncio.sleep(delay)

    async def retry(self, coro_func, *args, max_retries=3, **kwargs):
        """
        带退避重试的执行器
        第1次失败等5s，第2次等15s，第3次等30s
        """
        backoff = [5, 15, 30]
        for attempt in range(max_retries):
            try:
                return await coro_func(*args, **kwargs)
            except Exception as e:
                if attempt == max_retries - 1:
                    logger.error(f"[{self.platform_name}] 重试{max_retries}次后仍失败: {e}")
                    raise
                wait = backoff[attempt]
                logger.warning(f"[{self.platform_name}] 第{attempt+1}次失败，{wait}s后重试: {e}")
                await asyncio.sleep(wait)

    @abstractmethod
    async def scrape_route(self, origin: str, dest: str, date: str, trip_type: str = "oneway"):
        """采集单条航线单日价格，子类必须实现"""
        pass
