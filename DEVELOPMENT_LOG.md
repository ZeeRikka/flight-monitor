# 机票价格监控系统 (Flight Monitor) 开发进度日志

## 📅 最后更新日期: 2026-04-10
## 🏗️ 核心架构与技术栈
... (保持不变)

---

## ✅ 已完成功能
1. **基础架构重构**:
...
6. **携程反爬攻坚 (v2.5)**:
    - 实现了 `core/proxy_switcher.py`: 对接 Mihomo (Clash) 管理 API，实现基于地区的自动节点切换，包含套餐提示节点过滤。
    - `CtripScraper` 升级: 引入了 `launch_persistent_context` 持久化 Profile 机制，支持免验证长期登录。
    - 完善了带节点切换的自动重试机制 (P0 级可靠性优化)。

7. **航线调整与Web优化 (v2.6)**:
    - **航线配置**: 停用上海(SHA)始发航线，新增揭阳(SWA)和香港(HKG)出发至 BKK/CNX 的航线。
    - **Web端体验**: 优化 `web/app.py` 趋势接口 `/api/trend/{origin}/{dest}`，通过时区无感知(UTC naive)过滤将全量历史查询收紧为近 30 天，提升查询与渲染效率。

8. **Bot 交互与守护进程优化 (2026-04-10)**:
    - **键盘状态驻留**: 修复因 `reply_markup` 未随部分终端状态下发导致的主菜单键盘消失问题，目前在查询完成、错误或超时等所有分支已强制挂载 `MENU_KEYBOARD`。
    - 修复因 `telegram.error.TimedOut`（网络连接池耗尽）导致 `getUpdates` 轮询死锁的假死问题。
    - 清理了冗余的服务文件 (`flight-bot.service`)，防止多进程抢占 Token 冲突。
    - 为 `flight-monitor-bot.service` 增加 `RuntimeMaxSec=86400` 强制定时重启机制，确保 Telegram Bot 每天刷新一次资源池。
9. **Bot 航线自助管理 (2026-04-10)**:
    - 数据库底层扩展了 `list_active_routes`、`add_route`、`deactivate_route` 异步支持。
    - Telegram Bot 新增三组航线管理内建快捷菜单："📋 我的航线"、"➕ 添加航线"、"🗑 删除航线"。
    - 完善了独立的 `ADD_ORIGIN` / `ADD_DEST` 添加流程控制和基于 `InlineKeyboardMarkup` 的内联防误触删除 交互。
    - （已知问题记录）：当前通过 Bot 交互写入数据库的 origin_name 和 dest_name 是用户输入的原始文本字面量（如 XMN）。

---

## ⚙️ 当前运行状态
- **后台服务**:
    - `flight-monitor.service`: 运行中
    - `flight-monitor-bot.service`: 运行中
- **策略调整**:
    - **[临时决策] 暂停携程采集**: 由于携程针对海外 IP/IDC IP 采取了极其严苛的封控策略（包括持久化状态下的强制验证），为保证系统资源不被浪费，暂时将 Ctrip 采集逻辑下线，专注于 `Google Flights` 稳定运行。
    - **备份状态**: 完整的携程自动化攻坚逻辑已备份至 `backups/ctrip_logic_20260312/`。

---

## ⚠️ 已知技术债与待办 (Next Steps)
... (其他不变)
4. **[长期任务] 携程验证码破解**: 研究无头浏览器下的滑块验证码自动处理方案，或寻找更稳定的住宅 IP 资源。


---

## 📂 项目关键文件索引
- `config.yml`: 全局配置中心
- `core/pipeline.py`: 核心数据处理流
- `core/scheduler.py`: 任务定时逻辑
- `core/database.py`: 数据库模型与 WAL 配置
- `deploy/*.service`: Systemd 生产部署配置
