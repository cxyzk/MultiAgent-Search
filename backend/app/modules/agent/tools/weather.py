"""天气工具：地理编码 + 当前实况 / 逐日预报 / 历史天气（Open-Meteo，无需 key）。

数据源：
- 地理编码：geocoding-api.open-meteo.com
- 预报（今天起未来 16 天，以及最近 92 天）：api.open-meteo.com/v1/forecast
- 更早的历史（1940 年起）：archive-api.open-meteo.com/v1/archive

注意：Open-Meteo 地理编码对简体中文的国外城市名支持很差（"纽约" 搜不到，
"东京" 会命中中国江苏的同名小镇），所以国外城市要传英文名；这里对常见城市
保留了中文→英文别名兜底，同时 prompt 也要求模型主动转成英文。
"""
from datetime import date as Date, timedelta

import httpx

from app.core.tool_schema import tool_schema
from .schemas import WeatherArgs

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
REQUEST_TIMEOUT = 10.0

FORECAST_MAX_DAYS = 16          # 含今天在内最多 16 天（最远 today + 15）
FORECAST_PAST_DAYS = 92         # 预报接口最多往回看 92 天，再早走 archive
ARCHIVE_MIN_DATE = Date(1940, 1, 1)

CURRENT_VARS = "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m"
FORECAST_DAILY_VARS = (
    "weather_code,temperature_2m_max,temperature_2m_min,"
    "precipitation_probability_max,precipitation_sum,wind_speed_10m_max"
)
ARCHIVE_DAILY_VARS = "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max"

WEATHER_TOOL_SCHEMA = tool_schema(
    "get_weather",
    "查询城市天气：当前实况、今天/明天/昨天/指定日期、多日预报或历史天气。"
    "支持国内外城市；国外城市请传英文或当地语言名（如 New York、Tokyo）。",
    WeatherArgs,
)

# WMO 天气码 → 中文描述
_WMO_WEATHER = {
    0: "晴",
    1: "大部晴朗",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "雾凇",
    51: "小毛毛雨",
    53: "毛毛雨",
    55: "强毛毛雨",
    56: "冻毛毛雨",
    57: "强冻毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "强冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "米雪",
    80: "阵雨",
    81: "强阵雨",
    82: "暴雨",
    85: "阵雪",
    86: "强阵雪",
    95: "雷暴",
    96: "雷暴伴冰雹",
    99: "强雷暴伴冰雹",
}

_RELATIVE_DATES = {
    "today": 0, "今天": 0, "今日": 0, "tonight": 0, "今晚": 0,
    "tomorrow": 1, "明天": 1, "明日": 1,
    "yesterday": -1, "昨天": -1, "昨日": -1,
    "day after tomorrow": 2, "后天": 2, "後天": 2,
    "day before yesterday": -2, "前天": -2,
}

# Open-Meteo 地理编码对简体中文的国外城市名命中很差，常见城市给英文兜底
_CITY_ALIASES = {
    "纽约": "New York", "纽约市": "New York",
    "东京": "Tokyo", "东京都": "Tokyo",
    "伦敦": "London",
    "巴黎": "Paris",
    "悉尼": "Sydney",
    "墨尔本": "Melbourne",
    "洛杉矶": "Los Angeles",
    "旧金山": "San Francisco",
    "华盛顿": "Washington",
    "芝加哥": "Chicago",
    "波士顿": "Boston",
    "西雅图": "Seattle",
    "多伦多": "Toronto",
    "温哥华": "Vancouver",
    "首尔": "Seoul",
    "新加坡": "Singapore",
    "曼谷": "Bangkok",
    "吉隆坡": "Kuala Lumpur",
    "迪拜": "Dubai",
    "莫斯科": "Moscow",
    "柏林": "Berlin",
    "罗马": "Rome",
    "马德里": "Madrid",
    "巴塞罗那": "Barcelona",
    "阿姆斯特丹": "Amsterdam",
    "维也纳": "Vienna",
    "伊斯坦布尔": "Istanbul",
    "开罗": "Cairo",
    "孟买": "Mumbai",
    "新德里": "New Delhi",
    "雅加达": "Jakarta",
    "马尼拉": "Manila",
    "奥克兰": "Auckland",
    "里约热内卢": "Rio de Janeiro",
    "圣保罗": "Sao Paulo",
    "布宜诺斯艾利斯": "Buenos Aires",
    "墨西哥城": "Mexico City",
}

_WEEKDAYS = "一二三四五六日"


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _describe_weather(code: int | None) -> str:
    return _WMO_WEATHER.get(code, "未知天气")


def _resolve_start(value: str | None, today: Date) -> Date:
    """把 today/tomorrow/yesterday/YYYY-MM-DD 解析成具体日期。"""
    raw = str(value).strip() if value is not None else ""
    if not raw:
        return today
    offset = _RELATIVE_DATES.get(raw.lower())
    if offset is not None:
        return today + timedelta(days=offset)
    candidate = raw.split("T", 1)[0].split(" ", 1)[0].replace("/", "-")
    try:
        return Date.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError("日期格式无法识别，请使用 today / tomorrow / yesterday 或 YYYY-MM-DD") from exc


async def _geocode(client: httpx.AsyncClient, city: str) -> dict | None:
    """城市名 → 坐标。

    多取几条再按「居民点 + 人口」排序，避免同名小村镇排在前面；
    中文国外城市名先查别名表转成英文。
    """
    query = _CITY_ALIASES.get(city, city)
    language = "zh" if _has_cjk(query) else "en"
    names = [query]
    if query.endswith("市") and len(query) > 1:
        names.append(query[:-1])

    results: list[dict] = []
    for name in names:
        resp = await client.get(
            GEO_URL,
            params={"name": name, "count": 10, "language": language, "format": "json"},
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []
        if results:
            break
    if not results:
        return None

    loc = max(
        results,
        key=lambda item: (
            1 if str(item.get("feature_code") or "").startswith("PPL") else 0,
            item.get("population") or 0,
        ),
    )
    return {
        "name": loc.get("name"),
        "admin1": loc.get("admin1"),
        "country": loc.get("country"),
        "timezone": loc.get("timezone"),
        "latitude": loc.get("latitude"),
        "longitude": loc.get("longitude"),
    }


def _value(series: dict, key: str, index: int):
    values = series.get(key)
    if not values or index >= len(values):
        return None
    return values[index]


def _format_days(daily: dict) -> list[dict]:
    days: list[dict] = []
    for index, day in enumerate(daily.get("time") or []):
        try:
            weekday = "周" + _WEEKDAYS[Date.fromisoformat(day).weekday()]
        except ValueError:
            weekday = ""
        code = _value(daily, "weather_code", index)
        item: dict = {
            "date": day,
            "weekday": weekday,
            "weather": _describe_weather(code),
        }
        if code is not None:
            item["weather_code"] = code
        for key, label in (
            ("temperature_2m_max", "temperature_max_c"),
            ("temperature_2m_min", "temperature_min_c"),
            ("precipitation_probability_max", "precipitation_probability_pct"),
            ("precipitation_sum", "precipitation_mm"),
            ("wind_speed_10m_max", "wind_max_kmh"),
        ):
            value = _value(daily, key, index)
            if value is not None:
                item[label] = value
        days.append(item)
    return days


def _format_current(current: dict) -> dict:
    code = current.get("weather_code")
    item: dict = {
        "time": current.get("time"),
        "weather": _describe_weather(code),
    }
    if code is not None:
        item["weather_code"] = code
    for key, label in (
        ("temperature_2m", "temperature_c"),
        ("apparent_temperature", "feels_like_c"),
        ("relative_humidity_2m", "humidity_pct"),
        ("wind_speed_10m", "wind_speed_kmh"),
    ):
        value = current.get(key)
        if value is not None:
            item[label] = value
    return item


def _response_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    if isinstance(payload, dict) and payload.get("reason"):
        return str(payload["reason"])
    return f"HTTP {response.status_code}"


async def _fetch_forecast(client: httpx.AsyncClient, location: dict,
                          start: Date, end: Date, *, include_current: bool
                          ) -> tuple[list[dict], dict | None]:
    params: dict = {
        "latitude": location["latitude"],
        "longitude": location["longitude"],
        "timezone": "auto",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": FORECAST_DAILY_VARS,
    }
    if include_current:
        params["current"] = CURRENT_VARS
    resp = await client.get(FORECAST_URL, params=params)
    resp.raise_for_status()
    data = resp.json()
    current = _format_current(data["current"]) if include_current and data.get("current") else None
    return _format_days(data.get("daily") or {}), current


async def _fetch_archive(client: httpx.AsyncClient, location: dict,
                         start: Date, end: Date) -> list[dict]:
    resp = await client.get(
        ARCHIVE_URL,
        params={
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "timezone": "auto",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "daily": ARCHIVE_DAILY_VARS,
        },
    )
    resp.raise_for_status()
    return _format_days(resp.json().get("daily") or {})


async def get_weather(city: str, date: str = "today", days: int = 1) -> dict:
    """查询城市天气（当前实况 / 指定日期 / 多日预报 / 历史）。"""
    city = (city or "").strip()
    if not city:
        return {"error": "city 不能为空"}
    try:
        days = int(days)
    except (TypeError, ValueError):
        return {"city": city, "error": "days 必须是整数"}
    if not 1 <= days <= FORECAST_MAX_DAYS:
        return {"city": city, "error": f"days 必须在 1 到 {FORECAST_MAX_DAYS} 之间"}

    today = Date.today()
    try:
        start = _resolve_start(date, today)
    except ValueError as exc:
        return {"city": city, "error": str(exc)}
    end = start + timedelta(days=days - 1)

    if end < ARCHIVE_MIN_DATE:
        return {"city": city, "error": "历史天气数据从 1940 年开始"}

    forecast_min = today - timedelta(days=FORECAST_PAST_DAYS)
    forecast_max = today + timedelta(days=FORECAST_MAX_DAYS - 1)
    note = ""
    if start > forecast_max:
        return {
            "city": city,
            "error": f"天气预报最多只能查到 {forecast_max.isoformat()}（今天起 {FORECAST_MAX_DAYS} 天内）",
        }
    if end > forecast_max:
        end = forecast_max
        note = f"预报仅支持到 {forecast_max.isoformat()}，已返回可查询的日期范围"

    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            location = await _geocode(client, city)
            if location is None:
                return {
                    "city": city,
                    "error": f"找不到城市：{city}",
                    "hint": "国外城市请改用英文或当地语言名重试，例如 New York、Tokyo、London",
                }

            all_days: list[dict] = []
            current: dict | None = None
            sources: list[str] = []

            # 更早的日期走 archive；与 forecast 的边界可能跨区间，拆成两段查
            if start < forecast_min:
                archive_end = min(end, forecast_min - timedelta(days=1))
                all_days.extend(await _fetch_archive(client, location, start, archive_end))
                sources.append("archive")

            middle_start = max(start, forecast_min)
            if middle_start <= end:
                forecast_days, forecast_current = await _fetch_forecast(
                    client, location, middle_start, end,
                    include_current=middle_start <= today <= end,
                )
                all_days.extend(forecast_days)
                if forecast_current is not None:
                    current = forecast_current
                sources.append("forecast")

        result: dict = {"location": location}
        if current is not None:
            result["current"] = current
        result["days"] = all_days
        result["source"] = "+".join(sources)
        if note:
            result["note"] = note
        return result
    except httpx.HTTPStatusError as exc:
        return {"city": city, "error": f"天气服务返回错误：{_response_error(exc.response)}"}
    except httpx.RequestError as exc:
        return {"city": city, "error": f"请求天气服务失败：{exc}"}
