"""可选的 AI 定制简历功能（JD 匹配、项目库、审计）。

核心渲染不依赖本子包；使用前请安装可选依赖：
    pip install "mdresume-pdf[tailor]"
"""

from .config import LLMConfig, load_llm_config, save_llm_config
from .pipeline import run_audit_from_dir, run_match, run_tailor

__all__ = [
    "LLMConfig",
    "load_llm_config",
    "save_llm_config",
    "run_match",
    "run_tailor",
    "run_audit_from_dir",
]
