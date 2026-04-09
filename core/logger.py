import sys
import os
from loguru import logger

_logger_initialized = False

def setup_logger():
    global _logger_initialized
    if _logger_initialized:
        return
    _logger_initialized = True

    # 移除默认的 sys.stderr 处理器
    logger.remove()
    
    # 确保日志目录存在 (使用绝对路径)
    LOG_DIR = os.path.join(os.path.dirname(__file__), '..', 'logs')
    os.makedirs(LOG_DIR, exist_ok=True)
    
    # 日志格式：包含 时间戳、级别、函数名、行号，外加模块名方便定位
    log_format = "{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} | {message}"
    
    # 添加控制台输出（保留 stderr 输出，方便 docker logs / journalctl 查看）
    logger.add(
        sys.stderr,
        format=log_format,
        level="INFO"
    )
    
    # 添加文件输出并配置严格的轮转策略（符合 J4205 环境限制）
    logger.add(
        os.path.join(LOG_DIR, "app.log"),
        rotation="50 MB",        # 单文件上限 50MB
        retention=3,             # 保留文件数：3个
        encoding="utf-8",        # 编码：utf-8
        format=log_format,
        level="INFO",
        enqueue=True             # 开启异步队列，防止多进程或高并发写日志导致 I/O 阻塞
    )
