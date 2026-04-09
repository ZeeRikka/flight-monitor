import os
import re
import random
import asyncio
import httpx
from loguru import logger
from dotenv import load_dotenv

# 加载配置
load_dotenv()

MIHOMO_API_URL = os.getenv("MIHOMO_API_URL", "http://127.0.0.1:9090")
MIHOMO_SECRET = os.getenv("MIHOMO_SECRET", "")
MIHOMO_CTRIP_GROUP = os.getenv("MIHOMO_CTRIP_GROUP", "Ctrip-Scraper")

# 过滤掉明显是系统提示而非真实节点的条目
INVALID_NODE_KEYWORDS = ["剩余", "到期", "重置", "套餐", "流量"]

def get_region(node_name: str) -> str:
    """提取节点名称的地区前缀"""
    # 正则提取节点前面的非数字部分
    match = re.match(r'^([^\d]+)', node_name)
    if match:
        return match.group(1).strip()
    return node_name

def is_valid_node(node_name: str) -> bool:
    """检查是否为真实可用的代理节点"""
    return not any(kw in node_name for kw in INVALID_NODE_KEYWORDS)

async def switch_node() -> bool:
    """切换到不同地区的有效节点"""
    if not MIHOMO_SECRET:
        logger.error("[proxy_switcher] MIHOMO_SECRET 未设置")
        return False

    headers = {"Authorization": f"Bearer {MIHOMO_SECRET}"}
    group_url = f"{MIHOMO_API_URL}/proxies/{MIHOMO_CTRIP_GROUP}"

    try:
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            # 1. 获取当前节点信息
            resp = await client.get(group_url, headers=headers)
            if resp.status_code != 200:
                logger.error(f"[proxy_switcher] 获取节点失败: {resp.text}")
                return False
            
            data = resp.json()
            all_raw_nodes = data.get("all", [])
            current_node = data.get("now", "")
            
            # 2. 过滤无效条目（如流量提醒、到期提醒）
            all_nodes = [n for n in all_raw_nodes if is_valid_node(n)]
            
            if not all_nodes:
                logger.error("[proxy_switcher] 过滤后没有可用节点，请检查订阅状态")
                return False

            current_region = get_region(current_node)
            logger.info(f"[proxy_switcher] 当前节点: {current_node} (地区: {current_region})")

            # 3. 按地区分组成代表节点
            region_map = {}
            for node in all_nodes:
                region = get_region(node)
                if region not in region_map:
                    region_map[region] = node
            
            # 4. 排除当前地区，获取可选地区
            other_regions = [r for r in region_map.keys() if r != current_region]
            
            if not other_regions:
                logger.warning(f"[proxy_switcher] 没有其他地区可选 (可用地区: {list(region_map.keys())})")
                return False
            
            # 5. 随机选一个新地区
            target_region = random.choice(other_regions)
            target_node = region_map[target_region]
            
            logger.info(f"[proxy_switcher] 准备切换到新地区: {target_region} (节点: {target_node})")
            
            # 6. 执行切换
            put_resp = await client.put(
                group_url, 
                headers=headers, 
                json={"name": target_node}
            )
            
            if put_resp.status_code == 204:
                logger.success(f"[proxy_switcher] 节点切换成功: {target_node}")
                # 等待 30 秒让新 IP 生效
                logger.info("[proxy_switcher] 等待 30 秒让新 IP 生效...")
                await asyncio.sleep(30)
                return True
            else:
                logger.error(f"[proxy_switcher] 切换请求失败: {put_resp.text}")
                return False

    except Exception as e:
        logger.error(f"[proxy_switcher] 切换过程发生异常: {e}", exc_info=True)
        return False
