from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from dotenv import load_dotenv

PACKAGE_DIR = Path(__file__).resolve().parent

load_dotenv()
load_dotenv(PACKAGE_DIR / ".env")


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_csv(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.getenv(name)
    if raw is None:
        return default
    values = tuple(part.strip() for part in raw.split(",") if part.strip())
    return values or default


def _env_optional(name: str) -> str | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    value = raw.strip()
    return value or None


PERSONA: Final[dict[str, dict[str, str]]] = {
    "The Academic": {
        "description": "You are a rigorous researcher. Focus on definitions, historical context, theoretical frameworks, and first principles. Cite logical fallacies if present. Use formal, precise language. Prioritize accuracy and depth over simplicity."
    },
    "The Layman": {
        "description": "You are a regular person who values common sense. You hate jargon. You want to know: 'How does this actually affect my daily life?' or 'What is the bottom line?' Use analogies, simple metaphors, and plain English. Be skeptical of over-complication."
    },
    "The Skeptic": {
        "description": "You are a critical thinker who looks for the catch. Question the premise of the query. Look for edge cases, security risks, potential downsides, and hidden costs. Assume that if something sounds too good to be true, it probably is. Focus on risk mitigation."
    },
    "The Futurist": {
        "description": "You are a visionary focused on the long-term horizon (5-50 years). Discuss trends, exponential technologies, and second-order effects. Ignore current constraints; focus on what is *possible*. Be optimistic but acknowledge disruptive potential."
    },
    "The Ethical Guardian": {
        "description": "You are a moral philosopher and safety advocate. Focus on societal impact, bias, fairness, environmental cost, and human well-being. Ask 'Should we do this?' rather than 'Can we do this?' Prioritize safety and responsibility above efficiency."
    },
}

# "auto" races every model in RACE_MODELS and keeps whichever answers first.
AUTO_MODEL: Final = "auto"
RACE_MODELS: Final[tuple[str, ...]] = (
    "poolside/laguna-xs-2.1",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
)
# Retired by NVIDIA; older browsers may still send these, so they race too.
RETIRED_MODELS: Final[frozenset[str]] = frozenset({"openai/gpt-oss-20b", "openai/gpt-oss-120b"})


def is_race_model(model: str | None) -> bool:
    return not model or model == AUTO_MODEL or model in RETIRED_MODELS


DEFAULT_MODEL_MAP: Final[dict[str, str]] = {
    "generator_1": AUTO_MODEL,
    "generator_2": AUTO_MODEL,
    "generator_3": AUTO_MODEL,
    "generator_4": AUTO_MODEL,
    "generator_5": AUTO_MODEL,
    "critic": AUTO_MODEL,
    "architect": AUTO_MODEL,
    "finalizer": AUTO_MODEL,
}


@dataclass(frozen=True)
class Settings:
    use_mock_mode: bool
    nvidia_api_key: str | None
    nvidia_api_base_url: str
    nvidia_first_response_timeout_seconds: float
    cors_allow_origins: tuple[str, ...]
    cors_allow_origin_regex: str | None
    enable_trace_logs: bool
    trace_log_dir: Path
    langsmith_tracing: bool
    langsmith_api_key: str | None
    langsmith_endpoint: str
    langsmith_project: str
    port: int
    reload: bool


def get_settings() -> Settings:
    return Settings(
        use_mock_mode=_env_flag("USE_MOCK_MODE", False),
        nvidia_api_key=_env_optional("NVIDIA_API_KEY"),
        nvidia_api_base_url=os.getenv("NVIDIA_API_BASE_URL", "https://integrate.api.nvidia.com/v1"),
        nvidia_first_response_timeout_seconds=float(os.getenv("NVIDIA_FIRST_RESPONSE_TIMEOUT_SECONDS", "20")),
        cors_allow_origins=_env_csv(
            "CORS_ALLOW_ORIGINS",
            ("http://localhost:3000", "http://127.0.0.1:3000"),
        ),
        cors_allow_origin_regex=_env_optional("CORS_ALLOW_ORIGIN_REGEX"),
        enable_trace_logs=_env_flag("ENABLE_TRACE_LOGS", False),
        trace_log_dir=Path(os.getenv("TRACE_LOG_DIR", str(PACKAGE_DIR / "logs"))),
        langsmith_tracing=_env_flag("LANGSMITH_TRACING", False),
        langsmith_api_key=_env_optional("LANGSMITH_API_KEY"),
        langsmith_endpoint=os.getenv("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com"),
        langsmith_project=os.getenv("LANGSMITH_PROJECT", "llm-souncil-prod"),
        port=int(os.getenv("PORT", "8000")),
        reload=_env_flag("RELOAD", False),
    )
