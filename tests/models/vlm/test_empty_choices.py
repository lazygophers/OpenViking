# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Empty/None choices in OpenAI-compatible responses must raise retryable ModelError, not TypeError."""

import pytest

from openviking.models.model_error import ModelError, ModelErrorKind
from openviking.models.vlm.backends.openai_vlm import OpenAIVLM
from openviking.utils.model_retry import is_retryable_api_error


def _make_vlm() -> OpenAIVLM:
    return OpenAIVLM({"api_key": "sk-test", "api_base": "https://api.openai.com/v1"})


class TestEmptyChoices:
    def test_build_vlm_response_none_choices_raises_model_error(self):
        vlm = _make_vlm()
        response = type("R", (), {"choices": None})()
        with pytest.raises(ModelError) as exc:
            vlm._build_vlm_response(response, has_tools=True)
        assert exc.value.kind == ModelErrorKind.TRANSIENT_SERVICE_ERROR

    def test_build_vlm_response_empty_choices_raises_model_error(self):
        vlm = _make_vlm()
        response = type("R", (), {"choices": []})()
        with pytest.raises(ModelError) as exc:
            vlm._build_vlm_response(response, has_tools=False)
        assert exc.value.kind == ModelErrorKind.TRANSIENT_SERVICE_ERROR

    def test_extract_content_none_choices_raises_model_error(self):
        response = type("R", (), {"choices": None})()
        with pytest.raises(ModelError) as exc:
            vlm = _make_vlm()
            vlm._extract_content_from_response(response)
        assert exc.value.kind == ModelErrorKind.TRANSIENT_SERVICE_ERROR

    def test_error_is_retryable(self):
        err = ModelError(
            ModelErrorKind.TRANSIENT_SERVICE_ERROR,
            "model returned an empty response (no choices)",
        )
        assert is_retryable_api_error(err)

    def test_normal_response_still_parses(self):
        vlm = _make_vlm()
        msg = type("M", (), {"content": "hello", "tool_calls": None})()
        choice = type("C", (), {"message": msg, "finish_reason": "stop"})()
        response = type("R", (), {"choices": [choice]})()
        result = vlm._build_vlm_response(response, has_tools=True)
        assert result.content == "hello"
        assert result.finish_reason == "stop"
