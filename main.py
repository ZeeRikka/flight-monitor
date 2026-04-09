"""
机票价格监控系统 - 主入口
FastAPI + APScheduler 共享同一事件循环
"""
import asyncio
import uvicorn
from loguru import logger
from core.logger import setup_logger
from core.scheduler import setup_scheduler
from core.config import get_config

cfg = get_config()


async def main():
    setup_logger()
    logger.info("🛫 机票价格监控系统启动")

    # 启动调度器
    scheduler = setup_scheduler()
    scheduler.start()

    # 启动 FastAPI
    port = cfg.get("web", {}).get("port", 38080)
    config = uvicorn.Config(
        "web.app:app",
        host="0.0.0.0",
        port=port,
        log_level="warning",
    )
    server = uvicorn.Server(config)
    logger.info(f"Web UI: http://0.0.0.0:{port}")

    try:
        await server.serve()
    finally:
        scheduler.shutdown()
        logger.info("系统已停止")


if __name__ == "__main__":
    asyncio.run(main())
