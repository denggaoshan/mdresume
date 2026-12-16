"""模型配置：~/.config/mdresume/config.json + 环境变量覆盖。

只使用 OpenAI 兼容的 /chat/completions 接口，不绑定任何厂商。
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import MdResumeError

ENV_BASE_URL = "MDRESUME_LLM_BASE_URL"
ENV_API_KEY = "MDRESUME_LLM_API_KEY"
ENV_MODEL = "MDRESUME_LLM_MODEL"
ENV_FAST_MODEL = "MDRESUME_LLM_FAST_MODEL"
DEFAULT_BASE_URL = "https://api.openai.com/v1"


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    fast_model: str = ""
    timeout: float = 90.0

    def model_for(self, purpose: str = "default") -> str:
        if purpose == "fast" and self.fast_model:
            return self.fast_model
        return self.model

    def endpoint(self) -> str:
        return chat_completions_url(self.base_url)

    def public_dict(self) -> dict[str, str]:
        """可安全打印的配置（不包含完整 key）。"""
        return {
            "base_url": self.base_url,
            "model": self.model,
            "fast_model": self.fast_model,
            "api_key": mask_key(self.api_key),
        }


def chat_completions_url(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def config_dir() -> Path:
    env = os.environ.get("MDRESUME_CONFIG_DIR")
    if env:
        return Path(env).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg).expanduser() / "mdresume"
    return Path.home() / ".config" / "mdresume"


def config_path() -> Path:
    return config_dir() / "config.json"


def mask_key(key: str) -> str:
    if not key:
        return "（未设置）"
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:3]}…{key[-4:]}"


def read_saved_config() -> dict[str, Any]:
    path = config_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise MdResumeError(f"读取配置失败：{path}：{exc}") from exc
    except json.JSONDecodeError as exc:
        raise MdResumeError(f"配置文件不是合法 JSON：{path}：{exc}") from exc
    if not isinstance(data, dict):
        raise MdResumeError(f"配置文件格式错误：{path}")
    return data


def save_llm_config(base_url: str, api_key: str, model: str, fast_model: str = "") -> Path:
    """保存模型配置；文件权限设为 600（仅当前用户可读写）。"""
    base_url = base_url.strip().rstrip("/")
    if not base_url:
        raise MdResumeError("base_url 不能为空")
    if not model.strip():
        raise MdResumeError("model 不能为空")
    payload = {
        "base_url": base_url,
        "api_key": api_key.strip(),
        "model": model.strip(),
    }
    if fast_model.strip():
        payload["fast_model"] = fast_model.strip()
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".config.", suffix=".tmp", dir=str(path.parent))
    try:
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_name, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def delete_llm_config() -> bool:
    path = config_path()
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise MdResumeError(f"删除配置失败：{path}：{exc}") from exc


def load_llm_config(*, required: bool = True) -> LLMConfig | None:
    """合并已保存配置与环境变量；环境变量优先。"""
    saved = read_saved_config()
    base_url = (os.environ.get(ENV_BASE_URL) or str(saved.get("base_url", ""))).strip()
    api_key = (os.environ.get(ENV_API_KEY) or str(saved.get("api_key", ""))).strip()
    model = (os.environ.get(ENV_MODEL) or str(saved.get("model", ""))).strip()
    fast_model = (os.environ.get(ENV_FAST_MODEL) or str(saved.get("fast_model", ""))).strip()
    timeout_raw = str(saved.get("timeout", "")).strip()
    timeout = 90.0
    if timeout_raw:
        try:
            timeout = max(5.0, float(timeout_raw))
        except ValueError:
            timeout = 90.0
    if not base_url or not model:
        if required:
            raise MdResumeError("尚未配置模型 API。请先运行 mdresume connect（或设置 MDRESUME_LLM_BASE_URL / MDRESUME_LLM_API_KEY / MDRESUME_LLM_MODEL）")
        return None
    return LLMConfig(base_url=base_url, api_key=api_key, model=model, fast_model=fast_model, timeout=timeout)
