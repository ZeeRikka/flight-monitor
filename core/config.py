import yaml
from functools import lru_cache

@lru_cache(maxsize=1)
def get_config() -> dict:
    with open("config.yml", "r", encoding="utf-8") as f:
        return yaml.safe_load(f)
