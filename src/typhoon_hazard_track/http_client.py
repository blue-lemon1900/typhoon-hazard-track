"""供采集脚本共用的同步 HTTP 请求。"""

import logging

import httpx
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)
TIMEOUT = httpx.Timeout(20, connect=5)
RETRY_STATUS_CODES = {408, 429, 500, 502, 503, 504}


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRY_STATUS_CODES
    return isinstance(
        exc, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)
    )


@retry(
    retry=retry_if_exception(_is_retryable),
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=1, max=4),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
def _get(client: httpx.Client, url: str) -> httpx.Response:
    response = client.get(url, timeout=TIMEOUT, follow_redirects=True)
    return response.raise_for_status()


def get(url: str, *, client: httpx.Client | None = None) -> httpx.Response:
    """获取完整响应。批量采集时可传入同一个客户端复用连接，由调用方关闭。"""
    if client is not None:
        return _get(client, url)
    with httpx.Client() as session:
        return _get(session, url)
