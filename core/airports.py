import re

# 精选全球与国内数百个常用城市机场三字码映射表
CITY_TO_AIRPORT = {
    # == 华东 ==
    "上海": "SHA", "南京": "NKG", "杭州": "HGH", "宁波": "NGB", "温州": "WNZ", 
    "合肥": "HFE", "济南": "TNA", "青岛": "TAO", "厦门": "XMN", "福州": "FOC", 
    "泉州": "JJN", "晋江": "JJN", "武夷山": "WUS", "南昌": "KHN",
    # == 华北/东北 ==
    "北京": "BJS", "天津": "TSN", "石家庄": "SJW", "太原": "TYN", "呼和浩特": "HET",
    "沈阳": "SHE", "大连": "DLC", "长春": "CGQ", "哈尔滨": "HRB",
    # == 华南 ==
    "广州": "CAN", "深圳": "SZX", "珠海": "ZUH", "汕头": "SWA", "揭阳": "SWA",
    "南宁": "NNG", "桂林": "KWL", "海口": "HAK", "三亚": "SYX",
    # == 华中 ==
    "武汉": "WUH", "长沙": "CSX", "郑州": "CGO", "洛阳": "LYA",
    # == 西南/西北 ==
    "成都": "CTU", "重庆": "CKG", "贵阳": "KWE", "昆明": "KMG", "大理": "DLU",
    "丽江": "LJG", "西双版纳": "JHG", "拉萨": "LXA", "西安": "XIY", "兰州": "LHW",
    "银川": "INC", "乌鲁木齐": "URC",
    # == 港澳台 ==
    "香港": "HKG", "澳门": "MFM", "台北": "TPE", "高雄": "KHH",
    
    # == 东南亚 ==
    "曼谷": "BKK", "清迈": "CNX", "普吉": "HKT", "普吉岛": "HKT", "苏梅": "USM", 
    "苏梅岛": "USM", "甲米": "KBV", "芭提雅": "UTP", "新加坡": "SIN", "吉隆坡": "KUL",
    "亚庇": "BKI", "槟城": "PEN", "雅加达": "CGK", "巴厘岛": "DPS", "马尼拉": "MNL",
    "宿务": "CEB", "长滩岛": "MPH", "胡志明": "SGN", "河内": "HAN", "芽庄": "CXR",
    "岘港": "DAD", "金边": "PNH", "暹粒": "REP", "吴哥": "REP", "仰光": "RGN",
    
    # == 东亚 ==
    "东京": "TYO", "大阪": "KIX", "京都": "KIX", "名古屋": "NGO", "福冈": "FUK",
    "札幌": "CTS", "冲绳": "OKA", "首尔": "SEL", "济州岛": "CJU", "釜山": "PUS",
    
    # == 欧美澳及其他 ==
    "伦敦": "LON", "巴黎": "PAR", "法兰克福": "FRA", "罗马": "ROM", "米兰": "MIL",
    "马德里": "MAD", "巴塞罗那": "BCN", "阿姆斯特丹": "AMS", "莫斯科": "MOW",
    "纽约": "NYC", "洛杉矶": "LAX", "旧金山": "SFO", "西雅图": "SEA", "芝加哥": "CHI",
    "波士顿": "BOS", "华盛顿": "WAS", "温哥华": "YVR", "多伦多": "YTO",
    "悉尼": "SYD", "墨尔本": "MEL", "布里斯班": "BNE", "奥克兰": "AKL",
    "迪拜": "DXB", "阿布扎比": "AUH", "多哈": "DOH", "开罗": "CAI"
}

def parse_city(input_str: str) -> str:
    """将用户输入的城市名或代码转换为标准 IATA 三字代码"""
    s = input_str.strip().upper()
    if len(s) == 3 and s.isalpha():
        return s
    for cn_name, code in CITY_TO_AIRPORT.items():
        if cn_name in input_str:
            return code
    return None
