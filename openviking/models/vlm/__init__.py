# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""VLM (Vision-Language Model) module"""

from .backends.codex_vlm import CodexVLM
from .backends.glm_vlm import GLMVLM
from .backends.kimi_vlm import KimiVLM
from .backends.openai_vlm import OpenAIVLM
from .backends.volcengine_vlm import VolcEngineVLM
from .base import (
    AllCredentialsFailedError,
    FailoverVLM,
    MultiCredentialVLM,
    VLMBase,
    VLMFactory,
)
from .registry import get_all_provider_names, is_valid_provider

__all__ = [
    "VLMBase",
    "VLMFactory",
    "FailoverVLM",
    "MultiCredentialVLM",
    "AllCredentialsFailedError",
    "OpenAIVLM",
    "CodexVLM",
    "KimiVLM",
    "GLMVLM",
    "VolcEngineVLM",
    "LiteLLMVLMProvider",
    "get_all_provider_names",
    "is_valid_provider",
]


def __getattr__(name):
    # litellm is expensive to import; defer until LiteLLMVLMProvider is used.
    if name == "LiteLLMVLMProvider":
        from .backends.litellm_vlm import LiteLLMVLMProvider

        return LiteLLMVLMProvider
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
