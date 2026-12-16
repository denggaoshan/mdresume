"""OpenAI 兼容的 /chat/completions 客户端（只用标准库）。

不依赖厂商特有的 JSON Schema / function calling：统一在提示词里要求 JSON，
再在本地做解析、校验和一次重试。
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from ..errors import MdResumeError
from .config import LLMConfig

Validator = Callable[[Any], Any]

# 网络抖动、分块响应中断、429/5xx 等情况最多尝试 3 次（首次 + 2 次重试）
HTTP_ATTEMPTS = 3


class LLMError(MdResumeError):
    """模型调用或解析失败。"""


def parse_json_response(raw: str) -> Any:
    """从模型回复里解析 JSON，容忍 markdown 代码块和前后说明文字。"""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("模型返回了空内容")
    text = raw.strip().lstrip("\ufeff")
    candidates = [text]
    candidates.extend(match.strip() for match in re.findall(r"```(?:json|JSON)?\s*(.*?)```", text, flags=re.S))
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
            return value
        except json.JSONDecodeError:
            continue
    raise ValueError("回复中找不到合法 JSON")


def _extract_content(payload: Any) -> str:
    if not isinstance(payload, dict):
        raise LLMError("模型接口返回格式异常：不是 JSON 对象")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        error = payload.get("error")
        if isinstance(error, dict) and error.get("message"):
            raise LLMError(f"模型接口返回错误：{error['message']}")
        raise LLMError("模型接口返回格式异常：缺少 choices")
    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "".join(parts)
    if isinstance(first.get("text"), str):
        return first["text"]
    raise LLMError("模型接口返回格式异常：缺少 message.content")


def _http_error_detail(exc: urllib.error.HTTPError) -> str:
    """尽量从 HTTP 错误响应中读出可读信息；读取失败时返回空串。"""
    try:
        raw_error = exc.read().decode("utf-8", errors="replace")
    except Exception:
        return ""
    try:
        parsed = json.loads(raw_error)
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict):
                return str(err.get("message") or "")
            if isinstance(err, str):
                return err
            return str(parsed.get("message") or "")
    except json.JSONDecodeError:
        return raw_error.strip().replace("\n", " ")[:200]
    return ""


class LLMClient:
    def __init__(self, config: LLMConfig, *, retry_delay: float = 1.5):
        self.config = config
        self.retry_delay = retry_delay

    def _pause_before_retry(self, attempt: int) -> None:
        delay = self.retry_delay * (attempt + 1)
        if delay > 0:
            time.sleep(delay)

    def chat(
        self,
        system: str,
        user: str,
        *,
        model: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> str:
        """发送 chat/completions 请求，返回助手文本。

        对分块响应中断（http.client.IncompleteRead）、连接重置、超时、HTTP 408/429/5xx
        以及响应体不是合法 JSON 等临时性问题自动重试（最多尝试 HTTP_ATTEMPTS 次）。
        """
        messages = [{"role": "system", "content": system}]
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user})
        body = {
            "model": model or self.config.model,
            "messages": messages,
            "stream": False,
        }
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            # 要求不压缩、短连接：减少代理/服务端分块传输导致的 IncompleteRead 等问题
            "Accept-Encoding": "identity",
            "Connection": "close",
            "User-Agent": "mdresume-tailor",
        }
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        url = self.config.endpoint()

        for attempt in range(HTTP_ATTEMPTS):
            request = urllib.request.Request(url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=self.config.timeout) as response:
                    raw_bytes = response.read()
            except urllib.error.HTTPError as exc:
                detail = _http_error_detail(exc)
                error = LLMError(f"模型接口返回 HTTP {exc.code}：{detail or exc.reason}")
                retryable = exc.code in (408, 425, 429) or 500 <= exc.code < 600
                if retryable and attempt + 1 < HTTP_ATTEMPTS:
                    self._pause_before_retry(attempt)
                    continue
                raise error from exc
            except http.client.IncompleteRead as exc:
                received = len(exc.partial or b"")
                error = LLMError(
                    f"模型接口响应中断（分块响应未完整结束，收到 {received} 字节）：{url}"
                )
                if attempt + 1 < HTTP_ATTEMPTS:
                    self._pause_before_retry(attempt)
                    continue
                raise error from exc
            except http.client.HTTPException as exc:
                # 包括 RemoteDisconnected / BadStatusLine / LineTooLong 等
                error = LLMError(f"模型接口响应异常（{type(exc).__name__}）：{exc}")
                if attempt + 1 < HTTP_ATTEMPTS:
                    self._pause_before_retry(attempt)
                    continue
                raise error from exc
            except urllib.error.URLError as exc:
                reason = exc.reason
                if isinstance(reason, (TimeoutError, socket.timeout)):
                    error = LLMError(f"模型接口请求超时（{self.config.timeout:g} 秒）：{url}")
                else:
                    error = LLMError(f"无法连接模型接口 {url}：{reason}")
                if attempt + 1 < HTTP_ATTEMPTS:
                    self._pause_before_retry(attempt)
                    continue
                raise error from exc
            except (TimeoutError, socket.timeout) as exc:
                error = LLMError(f"模型接口请求超时（{self.config.timeout:g} 秒）：{url}")
                if attempt + 1 < HTTP_ATTEMPTS:
                    self._pause_before_retry(attempt)
                    continue
                raise error from exc
            except OSError as exc:
                error = LLMError(f"调用模型接口失败：{exc}")
                if attempt + 1 < HTTP_ATTEMPTS:
                    self._pause_before_retry(attempt)
                    continue
                raise error from exc

            raw = raw_bytes.decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                snippet = raw.strip().replace("\n", " ")[:160] or "（空响应）"
                error = LLMError(f"模型接口返回的不是 JSON：{snippet}")
                if attempt + 1 < HTTP_ATTEMPTS:
                    self._pause_before_retry(attempt)
                    continue
                raise error from exc
            return _extract_content(payload)
        raise LLMError("调用模型接口失败")

    def chat_json(
        self,
        system: str,
        user: str,
        *,
        validator: Validator | None = None,
        purpose: str = "default",
        max_attempts: int = 2,
    ) -> Any:
        """要求模型输出 JSON，解析后用 validator 校验；解析/校验失败时带错误反馈重试一次。"""
        model = self.config.model_for(purpose)
        history: list[dict[str, str]] = []
        current_user = user
        last_problem = ""
        for attempt in range(max(1, max_attempts)):
            raw = self.chat(system, current_user, model=model, history=history)
            try:
                data = parse_json_response(raw)
                if validator is not None:
                    data = validator(data)
                return data
            except ValueError as exc:
                last_problem = str(exc)
                if attempt + 1 >= max_attempts:
                    break
                history = [
                    {"role": "user", "content": user},
                    {"role": "assistant", "content": raw[:6000]},
                    {
                        "role": "user",
                        "content": (
                            f"上一次输出不符合要求：{last_problem}。\n"
                            "请重新输出完整、合法的 JSON，不要输出解释文字或 markdown 代码块。"
                        ),
                    },
                ]
                current_user = "请重新输出符合要求的 JSON。"
        raise LLMError(f"模型返回内容不符合要求：{last_problem}")

    def probe(self) -> None:
        """发送一个最小请求验证配置是否可用。"""

        def _validate(data: Any) -> Any:
            if not isinstance(data, dict) or data.get("ok") is not True:
                raise ValueError('应输出 JSON：{"ok": true}')
            return data

        self.chat_json(
            "你是一个连接测试助手。只输出 JSON。",
            '请只输出 JSON：{"ok": true}',
            validator=_validate,
            max_attempts=1,
        )
