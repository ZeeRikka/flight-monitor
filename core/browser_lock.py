import asyncio

BROWSER_LOCK = asyncio.Semaphore(1)
