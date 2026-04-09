# ✈️ Flight Monitor — 机票价格监控机器人

基于 Telegram Bot 的机票价格自动监控系统，定时采集 Google Flights 数据，发现低价立即推送通知，并提供 Web UI 查看历史价格趋势。

---

## 🌟 功能特性

- **自动采集**：通过 APScheduler 定时触发，基于 Playwright 无头浏览器抓取 Google Flights 价格
- **Telegram 推送**：低价提醒 + 每日早报，直接推送到你的 Telegram
- **动态航线管理**：通过 Bot 直接添加、查看、删除监控航线，无需修改配置文件重启服务
- **灵活日期查询**：支持 `flexible_days` 参数，自动扫描未来 N 天所有日期的价格
- **Web UI**：内置 FastAPI + 简洁 HTML 仪表盘，可查看历史价格走势图
- **数据持久化**：SQLite + WAL 模式，轻量高效

---

## 🏗️ 技术栈

| 模块 | 技术 |
|------|------|
| Web 框架 | FastAPI + Uvicorn |
| 数据库 | SQLite (via SQLAlchemy + aiosqlite) |
| 定时任务 | APScheduler |
| 浏览器自动化 | Playwright + playwright-stealth |
| Telegram | python-telegram-bot v21 |
| 配置管理 | PyYAML + python-dotenv |
| 日志 | Loguru |

---

## 📂 项目结构

```
flight-monitor/
├── main.py                 # 主入口，FastAPI + APScheduler 共享事件循环
├── config.example.yml      # 配置模板（复制为 config.yml 后填写）
├── requirements.txt        # Python 依赖
├── core/
│   ├── bot.py              # Telegram Bot 交互逻辑
│   ├── scheduler.py        # 定时任务调度
│   ├── pipeline.py         # 采集→解析→存储核心流程
│   ├── database.py         # 数据库模型与操作
│   ├── notifier.py         # 通知推送逻辑
│   ├── config.py           # 配置读取
│   ├── logger.py           # 日志初始化
│   ├── currency.py         # 货币处理
│   ├── airports.py         # 机场信息
│   └── scrapers/
│       ├── base.py         # 采集器基类
│       └── google_flights.py  # Google Flights 采集实现
├── web/
│   ├── app.py              # FastAPI 路由定义
│   └── index.html          # Web UI 前端页面
├── deploy/
│   └── flight-monitor.service  # systemd 服务文件
└── DEVELOPMENT_LOG.md      # 开发迭代日志
```

---

## 🚀 快速部署（Ubuntu）

### 1. 克隆项目

```bash
git clone https://github.com/YOUR_USERNAME/flight-monitor.git
cd flight-monitor
```

### 2. 安装 Python 依赖

推荐使用虚拟环境：

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. 安装 Playwright 浏览器

```bash
playwright install chromium
playwright install-deps chromium
```

### 4. 配置

```bash
cp config.example.yml config.yml
```

然后编辑 `config.yml`，填写以下必填项：

| 字段 | 说明 | 获取方式 |
|------|------|---------|
| `telegram.token` | Bot Token | 向 Telegram [@BotFather](https://t.me/BotFather) 创建机器人获取 |
| `telegram.chat_id` | 你的 Chat ID | 向 [@userinfobot](https://t.me/userinfobot) 发消息获取 |
| `routes.origins` | 出发城市列表 | 填写 IATA 机场代码，如 `XMN`（厦门）|
| `routes.destinations` | 目的地列表 | 填写 IATA 机场代码，如 `BKK`（曼谷）|

> **提示**：如需携程采集功能，还需在 `.env` 文件中配置 `CTRIP_COOKIES`。

### 5. 初始化数据库

```bash
python init_db.py
```

### 6. 启动服务

**开发模式（前台运行）：**

```bash
python main.py
```

**生产模式（systemd 守护进程）：**

```bash
# 编辑服务文件中的路径，改为你的实际项目路径
sudo nano deploy/flight-monitor.service

# 安装服务
sudo cp deploy/flight-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable flight-monitor
sudo systemctl start flight-monitor

# 查看运行状态
sudo systemctl status flight-monitor
```

---

## 🤖 Telegram Bot 使用

启动后向 Bot 发送以下命令：

| 操作 | 说明 |
|------|------|
| `/start` | 显示主菜单 |
| ✈️ 查询机票 | 交互式选择出发地 → 目的地 → 查看最低价 |
| 📋 我的航线 | 查看当前所有监控中的航线 |
| ➕ 添加航线 | 交互式输入出发地和目的地，动态添加监控航线 |
| 🗑 删除航线 | 选择并停用指定航线的监控 |
| 每日早报 | 每天定时推送前一日采集到的低价航班汇总 |

---

## 🌐 Web UI

服务启动后，访问：

```
http://YOUR_SERVER_IP:38080
```

可查看各航线历史价格走势图（默认展示近 30 天数据）。

---

## ⚙️ 高级配置说明

### 采集频率

在 `config.yml` 的 `scheduler` 部分控制：

```yaml
scheduler:
  scrape_hours:
    - 6    # 每天早上 6 点触发一次采集
    - 18   # 可添加多个时间点
  request_delay_min: 3   # 请求间隔最小秒数（防反爬）
  request_delay_max: 8   # 请求间隔最大秒数
```

### 多机场支持

目的地机场可配置 `extra_codes`，系统会同时查询所有关联机场：

```yaml
destinations:
  - code: BKK
    extra_codes:
      - DMK        # 廊曼机场，同属曼谷
    name: 曼谷
```

---

## 📋 依赖要求

- Python 3.10+
- Chromium（通过 `playwright install chromium` 安装）
- 服务器需能访问 Google Flights（建议位于非中国大陆地区）

---

## 📄 License

MIT License
