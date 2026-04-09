"""
APScheduler 调度器
"""
from loguru import logger
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from core.config import get_config

cfg = get_config()
scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")


async def job_scrape():
    logger.info("[scheduler] 触发全量采集")
    from core.pipeline import scrape_all_routes
    from core.notifier import send_telegram
    try:
        summary = await scrape_all_routes()
        total_routes = len(summary)
        success_ctrip = sum(len(v['ctrip']) for v in summary.values())
        success_google = sum(len(v['google']) for v in summary.values())
        await send_telegram(f"✅ <b>全量采集完成</b>\n处理航线: {total_routes}\n携程入库: {success_ctrip} 条\nGoogle入库: {success_google} 条")
    except Exception as e:
        logger.error(f"[scheduler] 采集任务异常: {e}")


async def job_morning_report():
    logger.info("[scheduler] 触发早报推送")
    from core.notifier import build_morning_report, send_telegram
    try:
        msg = await build_morning_report()
        if msg:
            await send_telegram(msg)
    except Exception as e:
        logger.error(f"[scheduler] 早报异常: {e}")


def setup_scheduler():
    scrape_hours = cfg.get("scheduler", {}).get("scrape_hours", [6, 12, 18, 0])
    hours_str = ",".join(str(h) for h in scrape_hours)
    scheduler.add_job(job_scrape, CronTrigger(hour=hours_str, minute=0),
                      id="scrape_all", name="全量采集", max_instances=1, coalesce=True)
    # 解析配置中的早报时间 (默认 10:00)
    report_time_str = cfg.get("telegram", {}).get("daily_report_time", "10:00")
    try:
        report_hour, report_minute = map(int, report_time_str.split(":"))
    except ValueError:
        report_hour, report_minute = 10, 0
        logger.warning(f"解析 daily_report_time 失败，使用默认时间 10:00")

    scheduler.add_job(job_morning_report, CronTrigger(hour=report_hour, minute=report_minute),
                      id="morning_report", name="早报推送", max_instances=1)
    logger.info(f"[scheduler] 采集任务: {hours_str}:00，早报: {report_hour:02d}:{report_minute:02d}")
    return scheduler
