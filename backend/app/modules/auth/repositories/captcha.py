"""单进程验证码和请求限流缓存。"""
from collections import deque
from time import monotonic

from cachetools import TTLCache

TTL_SECONDS = 300
MAX_CAPTCHAS = 5000


class CaptchaRepository:
    def __init__(self):
        self.challenges: TTLCache = TTLCache(maxsize=MAX_CAPTCHAS, ttl=TTL_SECONDS)
        self.requests: TTLCache = TTLCache(maxsize=10000, ttl=60)

    def record_request(self, kind: str, host: str, maximum: int, window: int = 60) -> bool:
        at = monotonic()
        self.requests.expire()
        key = (kind, host)
        queue = self.requests.get(key)
        if queue is None:
            if len(self.requests) >= self.requests.maxsize:
                return False
            queue = deque()
        while queue and queue[0] <= at - window:
            queue.popleft()
        if len(queue) >= maximum:
            return False
        queue.append(at)
        self.requests[key] = queue
        return True

    def save(self, captcha_id: str, code_hash: str, previous: str | None = None) -> bool:
        self.challenges.expire()
        if previous:
            self.challenges.pop(previous, None)
        if len(self.challenges) >= MAX_CAPTCHAS:
            return False
        self.challenges[captcha_id] = code_hash
        return True

    def pop(self, captcha_id: str) -> str | None:
        return self.challenges.pop(captcha_id, None)


captcha_repository = CaptchaRepository()
