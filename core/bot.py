import re
import asyncio
from datetime import datetime, timedelta
import zoneinfo
from loguru import logger
from core.logger import setup_logger
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ConversationHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes,
)

from core.config import get_config
from core.scrapers.google_flights import GoogleFlightsScraper
# from core.scrapers.ctrip import CtripScraper # Temporarily disabled
from core.airports import parse_city
from core.notifier import _fmt_price_line
from core.database import list_active_routes, add_route, deactivate_route

_CFG = get_config()
_TZ = zoneinfo.ZoneInfo(_CFG.get("timezone", "Asia/Shanghai"))

class DictObj:
    def __init__(self, d):
        for k, v in d.items():
            setattr(self, k, v)

class DummyRoute:
    def __init__(self, origin, dest):
        self.origin_code = origin
        self.dest_code = dest

# 状态机步骤
ASK_ORIGIN, ASK_DEST, ASK_DATE = range(3)

# 航线管理状态机（独立 range，避免与查询状态冲突）
ADD_ORIGIN, ADD_DEST = range(10, 12)

# 创建带有自定义键盘的菜单
MENU_KEYBOARD = ReplyKeyboardMarkup(
    [
        [KeyboardButton("✈️ 查询机票")],
        [KeyboardButton("📋 我的航线"), KeyboardButton("➕ 添加航线"), KeyboardButton("🗑 删除航线")],
    ],
    resize_keyboard=True,
    is_persistent=True,
    one_time_keyboard=False
)

def parse_user_date(input_str: str) -> str:
    """极其智能的日期解析器"""
    input_str = input_str.strip()
    now = datetime.now(_TZ)
    
    # 处理人类口语化输入
    if input_str in ["今天", "today"]:
        return now.strftime("%Y-%m-%d")
    if input_str in ["明天", "tmr", "tomorrow"]:
        return (now + timedelta(days=1)).strftime("%Y-%m-%d")
    if input_str in ["后天"]:
        return (now + timedelta(days=2)).strftime("%Y-%m-%d")
        
    # 尝试从字符串中提取所有数字
    nums = re.findall(r"\d+", input_str)
    try:
        if len(nums) == 3:
            year, month, day = int(nums[0]), int(nums[1]), int(nums[2])
            if year < 100:
                year += 2000
            return f"{year:04d}-{month:02d}-{day:02d}"
        elif len(nums) == 2:
            month, day = int(nums[0]), int(nums[1])
            target_date = datetime(now.year, month, day, tzinfo=_TZ)
            if target_date < now:
                return f"{now.year + 1:04d}-{month:02d}-{day:02d}"
            return f"{now.year:04d}-{month:02d}-{day:02d}"
        elif len(nums) == 1 and len(nums[0]) == 8:
            s = nums[0]
            return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
        else:
            return None
    except Exception as e:
        logger.warning(f"[Bot] 日期解析失败，输入: {input_str!r}, 原因: {e}")
        return None

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /start 命令，展示主菜单"""
    await update.message.reply_text(
        "👋 欢迎使用私人机票管家！\n\n您可以随时点击下方按钮，开始与我的智能对话查询。",
        reply_markup=MENU_KEYBOARD
    )
    return ConversationHandler.END

async def ask_origin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """步骤 1: 询问出发地"""
    # 也可以处理直接通过文本发送的“查询机票”等别名
    await update.message.reply_text(
        "好的，开始查询机票！🛫\n\n请告诉我您的<b>出发地</b>（可输入城市中文，如“厦门”，或机场代码如“XMN”）：",
        parse_mode="HTML"
    )
    return ASK_ORIGIN

async def receive_origin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """步骤 2: 接收出发地，询问目的地"""
    user_input = update.message.text
    code = parse_city(user_input)
    if not code:
        await update.message.reply_text("❌ 抱歉，我没认出这个城市。请输入类似“北京”、“厦门”或者机场三字代码（如 PEK）。")
        return ASK_ORIGIN
        
    context.user_data['origin'] = code
    await update.message.reply_text(
        f"✅ 出发地已记录：<b>{code}</b>\n\n接下来，请告诉我您的<b>目的地</b>（如“曼谷”、“BKK”）：",
        parse_mode="HTML"
    )
    return ASK_DEST

async def receive_dest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """步骤 3: 接收目的地，询问日期"""
    user_input = update.message.text
    code = parse_city(user_input)
    if not code:
        await update.message.reply_text("❌ 抱歉，我没认出这个目的地。请重新输入：")
        return ASK_DEST
        
    context.user_data['dest'] = code
    await update.message.reply_text(
        f"✅ 目的地已记录：<b>{code}</b>\n\n最后，请告诉我<b>出发日期</b>：\n（支持“明天”、“3月25日”、“2026-03-25”等任何格式）",
        parse_mode="HTML"
    )
    return ASK_DATE

async def receive_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """步骤 4: 接收日期，触发爬虫并返回结果"""
    user_input = update.message.text
    target_date_str = parse_user_date(user_input)
    
    if not target_date_str:
        await update.message.reply_text("❌ 抱歉，我没看懂这个日期。请换个格式重试，比如“2026-03-25”：")
        return ASK_DATE
        
    origin = context.user_data['origin']
    dest = context.user_data['dest']
    
    # 格式化展示范围
    dt_target = datetime.strptime(target_date_str, "%Y-%m-%d").replace(tzinfo=_TZ)
    dt_start = dt_target - timedelta(days=3)
    dt_end = dt_target + timedelta(days=3)
    
    await update.message.reply_text(
        f"⏳ <b>收到指令！</b>\n\n正在为您查询：<code>{origin}</code> ✈️ <code>{dest}</code>\n"
        f"搜索范围：<b>{dt_start.strftime('%m月%d日')}</b> 至 <b>{dt_end.strftime('%m月%d日')}</b> (前后3天)\n\n"
        f"请稍候 1~2 分钟 ☕️...",
        parse_mode="HTML"
    )
    
    # 将实际抓取丢到后台异步任务，以免阻塞机器人
    asyncio.create_task(_safe_crawler_task(update, origin, dest, dt_start, 7))
    
    return ConversationHandler.END

async def cancel_conversation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """取消查询"""
    await update.message.reply_text(
        "已取消当前查询。", 
        reply_markup=MENU_KEYBOARD
    )
    return ConversationHandler.END


async def _safe_crawler_task(update: Update, origin: str, dest: str, dt_start: datetime, days: int):
    try:
        await run_crawler_and_reply(update, origin, dest, dt_start, days)
    except Exception as e:
        logger.error(f"[Bot] 后台抓取任务崩溃: {e}", exc_info=True)
        await update.message.reply_text("❌ 抓取过程发生内部错误，请稍后重试。", reply_markup=MENU_KEYBOARD)

async def _do_crawl(update: Update, origin: str, dest: str, start_date: datetime, days: int):
    google_scraper = GoogleFlightsScraper()
    # Google 走 API，延迟设为红线最低值 1.0s
    google_scraper.delay_min = 1.0
    google_scraper.delay_max = 2.0
    
    # ctrip_scraper = CtripScraper() # Temporarily disabled

    all_days_best = []
    
    for i in range(days):
        cur_dt = start_date + timedelta(days=i)
        date_str = cur_dt.strftime("%Y-%m-%d")
        try:
            logger.info(f"[Bot] 正在抓取 {date_str} 的数据...")
            # 暂时禁用 Ctrip 抓取任务
            # google_task = asyncio.create_task(google_scraper.scrape_route(origin, dest, date_str))
            # ctrip_task = asyncio.create_task(ctrip_scraper.scrape_route(origin, dest, date_str))
            # google_res, ctrip_res = await asyncio.gather(google_task, ctrip_task, return_exceptions=True)
            
            # 改为仅抓取 Google Flights
            google_res = await google_scraper.scrape_route(origin, dest, date_str)
            ctrip_res = [] # 模拟空结果
            
            # 聚合当天的结果
            day_results = []
            
            if isinstance(google_res, list) and google_res:
                day_results.extend(google_res)
                
            if isinstance(ctrip_res, list) and ctrip_res:
                day_results.extend(ctrip_res)
                
            if day_results:
                best = min(day_results, key=lambda x: x["price"])
                all_days_best.append(DictObj(best))
            else:
                all_days_best.append(None)
                
        except asyncio.CancelledError:
            logger.warning(f"[Bot] 抓取任务被取消 (日期: {date_str})")
            raise  # 必须向上抛出，否则 wait_for 无法终止它
        except Exception as e:
            logger.exception(f"Bot 抓取 {date_str} 异常")
            all_days_best.append(None)
            
    # 分析结果
    valid_records = [r for r in all_days_best if r is not None]
    
    if not valid_records:
        await update.message.reply_text(
            f"❌ 抱歉，这 {days} 天未查询到 {origin} 到 {dest} 的可用航班（或触发了封控）。",
            reply_markup=MENU_KEYBOARD
        )
        return
        
    global_best = min(valid_records, key=lambda x: x.price)
    
    msg_lines = [
        f"🎯 <b>查询完成！双平台联搜最便宜的日期：</b>",
        f"📍 <code>{origin}</code> ✈️ <code>{dest}</code>",
        _fmt_price_line(global_best, DummyRoute(origin, dest), "💰 推荐底价").replace("💰 全局最低", "💰 推荐底价"),
        "",
        "📅 <b>前后三天综合最低价走势：</b>"
    ]
    
    weekdays = ["一", "二", "三", "四", "五", "六", "日"]
    for i in range(days):
        cur_dt = start_date + timedelta(days=i)
        wd = weekdays[cur_dt.weekday()]
        rec = all_days_best[i]
        if rec:
            star = " 🌟" if rec == global_best else ""
            p_name = "携程" if rec.platform == "ctrip" else "G"
            msg_lines.append(f"<code>{cur_dt.strftime('%m/%d')}(周{wd})</code>：¥{rec.price:.0f} ({p_name}){star}")
        else:
            msg_lines.append(f"<code>{cur_dt.strftime('%m/%d')}(周{wd})</code>：-- 暂无 --")
            
    final_msg = "\n".join(msg_lines)
    
    await update.message.reply_text(
        final_msg,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=MENU_KEYBOARD
    )

async def run_crawler_and_reply(update: Update, origin: str, dest: str, start_date: datetime, days: int):
    try:
        await asyncio.wait_for(
            _do_crawl(update, origin, dest, start_date, days),
            timeout=300
        )
    except asyncio.TimeoutError:
        await update.message.reply_text("⏳ 查询超时，请稍后重试。", reply_markup=MENU_KEYBOARD)



async def myroutes_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    routes = await list_active_routes()
    if not routes:
        await update.message.reply_text("当前没有监控中的航线，用 /addroute 添加", reply_markup=MENU_KEYBOARD)
        return
        
    lines = ["📍 当前监控中的航线："]
    for r in routes:
        lines.append(f"{r.id}. {r.origin_name}({r.origin_code}) → {r.dest_name}({r.dest_code})")
    lines.append("\n使用 /delroute 删除")
    
    await update.message.reply_text("\n".join(lines), reply_markup=MENU_KEYBOARD)

async def addroute_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("请输入出发地（如“厦门”或“XMN”）：")
    return ADD_ORIGIN

async def addroute_receive_origin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_input = update.message.text
    code = parse_city(user_input)
    if not code:
        await update.message.reply_text("❌ 解析失败，请输入出发地（如“厦门”或“XMN”）：")
        return ADD_ORIGIN
        
    context.user_data['add_origin'] = code
    context.user_data['add_origin_name'] = user_input.strip()
    
    await update.message.reply_text("请输入目的地：")
    return ADD_DEST

async def addroute_receive_dest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_input = update.message.text
    code = parse_city(user_input)
    if not code:
        await update.message.reply_text("❌ 解析失败，请输入目的地：")
        return ADD_DEST
        
    origin_code = context.user_data['add_origin']
    origin_name = context.user_data['add_origin_name']
    dest_code = code
    dest_name = user_input.strip()
    
    status, route = await add_route(origin_code, origin_name, dest_code, dest_name)
    
    if status == "created":
        msg = f"✅ 已添加航线：{origin_name}({origin_code}) → {dest_name}({dest_code})，将在下次定时采集时生效"
    elif status == "reactivated":
        msg = f"✅ 航线已重新激活：{origin_name}({origin_code}) → {dest_name}({dest_code})"
    else:
        msg = f"ℹ️ 该航线已在监控中：{route.origin_name}({route.origin_code}) → {route.dest_name}({route.dest_code})"
        
    await update.message.reply_text(msg, reply_markup=MENU_KEYBOARD)
    return ConversationHandler.END

async def delroute_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    routes = await list_active_routes()
    if not routes:
        await update.message.reply_text("当前没有可删除的航线", reply_markup=MENU_KEYBOARD)
        return
        
    keyboard = []
    for r in routes:
        btn = InlineKeyboardButton(f"{r.origin_code}→{r.dest_code}", callback_data=f"del_{r.id}")
        keyboard.append([btn])
        
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("请选择要删除的航线：", reply_markup=reply_markup)

async def delroute_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    data = query.data
    if data.startswith("del_"):
        route_id = int(data.split("_")[1])
        route = await deactivate_route(route_id)
        if not route:
            await query.edit_message_text("该航线不存在或已停用")
        else:
            await query.edit_message_text(f"✅ 已停用：{route.origin_code}→{route.dest_code}，历史数据保留")

def run_bot():
    """启动机器人监听"""
    setup_logger()
    cfg = get_config()
    token = cfg.get("telegram", {}).get("token")
    proxy = cfg.get("proxy", {}).get("http")
    
    if not token:
        logger.error("未在 config.yml 中找到 telegram token。")
        return
        
    logger.info("启动 Telegram 交互式机器人...")
    
    builder = (
        ApplicationBuilder()
        .token(token)
        .pool_timeout(30.0)
        .connection_pool_size(32)
        .connect_timeout(20.0)
        .read_timeout(30.0)
    )
    if proxy:
        builder = builder.proxy(proxy).get_updates_proxy(proxy)
        
    app = builder.build()
    
    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler('search', ask_origin),
            MessageHandler(filters.Regex(r'^✈️ 查询机票$'), ask_origin),
            MessageHandler(filters.Regex(r'^查询机票$'), ask_origin),
        ],
        states={
            ASK_ORIGIN: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_origin)],
            ASK_DEST: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_dest)],
            ASK_DATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_date)],
        },
        fallbacks=[CommandHandler('cancel', cancel_conversation)],
    )

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(conv_handler)
    
    # 航线管理命令
    app.add_handler(CommandHandler("myroutes", myroutes_command))
    app.add_handler(CommandHandler("delroute", delroute_command))
    app.add_handler(CallbackQueryHandler(delroute_callback, pattern=r"^del_\d+$"))

    # addroute 对话流程（独立 ConversationHandler）
    add_route_handler = ConversationHandler(
        entry_points=[
            CommandHandler("addroute", addroute_start),
            MessageHandler(filters.Regex(r"^➕ 添加航线$"), addroute_start),
        ],
        states={
            ADD_ORIGIN: [MessageHandler(filters.TEXT & ~filters.COMMAND, addroute_receive_origin)],
            ADD_DEST:   [MessageHandler(filters.TEXT & ~filters.COMMAND, addroute_receive_dest)],
        },
        fallbacks=[CommandHandler("cancel", cancel_conversation)],
    )
    app.add_handler(add_route_handler)
    
    app.add_handler(MessageHandler(filters.Regex(r"^📋 我的航线$"), myroutes_command))
    app.add_handler(MessageHandler(filters.Regex(r"^🗑 删除航线$"), delroute_command))
    app.run_polling()

if __name__ == "__main__":
    run_bot()
