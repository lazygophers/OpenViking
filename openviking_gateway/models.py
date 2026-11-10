# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

ProtocolName = Literal["anthropic", "chat", "responses"]
KEY_PLACEHOLDER = "{api_key}"
# Largest integer JSON readers, Studio included, hold exactly.
JSON_INT_MAX = 2**53

# OpenViking MCP tools that change data; new profiles offer only the read-only ones.
WRITE_TOOLS = (
    "remember",
    "write",
    "edit",
    "add_resource",
    "add_skill",
    "forget",
    "set_acl",
    "cancel_watch",
)


def validation_detail(error: ValidationError) -> str:
    """Each problem with the field it concerns, without echoing submitted values."""
    return "; ".join(
        ".".join(map(str, item["loc"])) + ": " + item["msg"] if item["loc"] else item["msg"]
        for item in error.errors(include_input=False, include_context=False)
    )


class CaptureReset(BaseModel):
    session: str = Field(min_length=1, max_length=128)
    protocol: ProtocolName


class Policy(BaseModel):
    # Session roots keep a copy as JSON, so numbers must be finite and integers exact there.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str = Field(default="Default", description="Display name of the context profile.")
    recall: bool = Field(default=True, description="Search memory for each new user message.")
    profile: bool = Field(
        default=True,
        description="Provide the user profile when a conversation starts, independently of recall.",
    )
    profile_max_tokens: int = Field(
        default=4000,
        ge=0,
        le=32000,
        description="Separate token budget for the profile and catalogs; 0 leaves them out.",
    )
    capture: bool = Field(default=True, description="Save finished turns to OpenViking.")
    context_types: list[str] = Field(
        default_factory=lambda: ["memory", "resource", "skill"],
        description="What recall searches: memory, resource, skill.",
    )
    quotas: dict[str, Annotated[int, Field(ge=0, le=JSON_INT_MAX)]] = Field(
        default_factory=dict,
        description="Maximum entries per category; only categories above 0 are searched.",
    )
    max_tokens: int = Field(
        default=1600, ge=64, le=32000, description="Maximum tokens added to one message."
    )
    session_max_tokens: int = Field(
        default=30000,
        ge=0,
        le=JSON_INT_MAX,
        description="Maximum tokens added within one context window; resets after compaction. 0 turns recall off.",
    )
    score_threshold: float = Field(
        default=0.35, ge=0, le=1, description="Lowest relevance score accepted."
    )
    recall_timeout: float = Field(
        default=2,
        gt=0,
        le=30,
        description="Seconds a search may take before the message goes on without memory.",
    )
    query_max_chars: int = Field(
        default=8000,
        ge=3,
        le=32000,
        description="Characters of the message used as the search query.",
    )
    # Start each turn's reply with a summary of what OpenViking injected; the model never sees it.
    show_recall: bool = Field(
        default=False,
        description="Start the reply with a summary of what OpenViking added, or why recall failed; the model never sees it.",
    )
    commit_tokens: int = Field(
        default=20000,
        ge=1,
        le=JSON_INT_MAX,
        description="Tokens waiting in the session that trigger a commit.",
    )
    keep_recent_messages: int = Field(
        default=10, ge=0, le=1000, description="Messages left in the session after a commit."
    )
    idle_seconds: float = Field(
        default=600,
        ge=1,
        description="Quiet time in seconds before the last turn is saved and the session committed.",
    )
    compaction: bool = Field(
        default=True,
        description="Replace the earlier part of a conversation with a summary near the context window limit.",
    )
    compaction_threshold: float = Field(
        default=0.9,
        ge=0.5,
        le=0.98,
        description="Share of the context window that triggers compaction.",
    )
    summary_max_tokens: int = Field(
        default=8000, ge=1000, le=32000, description="Maximum tokens in one summary."
    )
    # Fallback when the upstream lists no window for the model; 1M is assumed when unset.
    context_window: int | None = Field(
        default=None,
        ge=1024,
        le=JSON_INT_MAX,
        description="Context window used when the upstream does not list the model; 1M is assumed when unset.",
    )
    gateway_tools: bool = Field(
        default=True,
        description="Offer OpenViking tools for Chat Completions, full-history Responses and Anthropic Messages.",
    )
    # MCP tool names; tools the server adds later stay enabled.
    disabled_tools: list[str] = Field(
        default_factory=lambda: list(WRITE_TOOLS),
        description="MCP tools new conversations do not get; tools added later stay enabled.",
    )
    # None means no limit, as in an agent harness's own tool loop.
    tool_max_rounds: int | None = Field(
        default=None,
        ge=1,
        le=JSON_INT_MAX,
        description="Tool rounds after which further OpenViking calls are refused; empty means no limit.",
    )
    tool_timeout_seconds: float = Field(
        default=30,
        gt=0,
        le=120,
        description="Seconds after which a tool call returns an error to the model.",
    )
    tool_result_bytes: int = Field(
        default=65536,
        ge=1024,
        le=1048576,
        description="Tool results longer than this many bytes are cut off before the model sees them.",
    )
    tool_total_seconds: float | None = Field(
        default=None,
        gt=0,
        description="Seconds after which a request still using tools fails; empty means no limit.",
    )
    tool_total_tokens: int | None = Field(
        default=None,
        ge=1024,
        le=JSON_INT_MAX,
        description="Estimated tokens tool calls and results may add to one request before further calls are refused.",
    )
    show_tool_calls: bool = Field(
        default=True,
        description="Add a one-line notice to the reply for each OpenViking tool call.",
    )
    # Experimental: the model starts fresh context windows itself (needs gateway tools).
    agent_windows: bool = Field(
        default=False,
        description="Experimental: let the model start new context windows itself (needs gateway tools).",
    )
    window_soft_ratio: float = Field(
        default=0.7,
        ge=0.3,
        le=0.95,
        description="Share of the window at which the model is reminded to start a new window soon.",
    )
    window_hard_ratio: float = Field(
        default=0.85,
        ge=0.4,
        le=0.97,
        description="Share of the window at which the model is told to start a new window now.",
    )
    # Clients may override the other fields per conversation with X-OpenViking-Context.
    client_overrides: bool = Field(
        default=True,
        description="Let clients override the other fields per conversation with the X-OpenViking-Context header.",
    )

    @model_validator(mode="before")
    @classmethod
    def drop_storage_metadata(cls, value):
        """Accept a policy as the management store returns it.

        ``id`` and ``revision`` are storage metadata, not settings; saved
        policies and the copies frozen into session roots carry them.
        """
        if isinstance(value, dict):
            return {key: item for key, item in value.items() if key not in {"id", "revision"}}
        return value

    @model_validator(mode="after")
    def check_window_ratios(self):
        if self.window_soft_ratio >= self.window_hard_ratio:
            raise ValueError("window_soft_ratio must be below window_hard_ratio")
        return self


class Upstream(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    protocol: ProtocolName
    base_url: str
    append_endpoint_path: bool = True
    api_key: str = ""
    key_header: Literal["authorization", "api-key", "x-api-key"] = "authorization"
    auth_mode: Literal["managed", "passthrough"] = "managed"
    headers: dict[str, str] = Field(default_factory=dict)
    models: list[str] = Field(default_factory=list)
    aliases: dict[str, str] = Field(default_factory=dict)
    priority: int = 0
    enabled: bool = True
    vendor: Literal["generic", "anthropic", "openai", "deepseek", "ark", "byteplus"] = "generic"
    allow_gateway_tools: bool = True
    # Send back the reasoning a client dropped from replies the gateway relayed.
    # None follows the vendor: on for DeepSeek, Ark and BytePlus, off otherwise.
    replay_reasoning: bool | None = None
    coding_plan: bool = False
    allow_coding_plan: bool = False
    cache_min_tokens: int = Field(default=1024, ge=0)
    context_windows: dict[str, int] = Field(default_factory=dict)

    @field_validator("context_windows")
    @classmethod
    def validate_windows(cls, value: dict[str, int]) -> dict[str, int]:
        if any(size < 1024 for size in value.values()):
            raise ValueError("model context windows must be at least 1024 tokens")
        return value

    @field_validator("base_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or "#" in value
        ):
            raise ValueError("expected an HTTP(S) upstream URL without credentials or fragment")
        rest = value.replace(KEY_PLACEHOLDER, "")
        if "{" in rest or "}" in rest or "{" in parsed.netloc:
            raise ValueError("base_url may only use the {api_key} placeholder, outside the host")
        base, mark, query = value.partition("?")
        return base.rstrip("/") + mark + query

    @model_validator(mode="after")
    def validate_protocol_base(self):
        if (
            self.append_endpoint_path
            and self.protocol == "anthropic"
            and urlsplit(self.base_url).path.endswith("/v1")
        ):
            raise ValueError(
                "Anthropic base_url must not end in /v1; the gateway appends /v1/messages"
            )
        return self

    @field_validator("headers")
    @classmethod
    def validate_headers(cls, value: dict[str, str]) -> dict[str, str]:
        for key, item in value.items():
            if (
                "\r" in key + item
                or "\n" in key + item
                or key.lower() in {"host", "content-length", "transfer-encoding", "connection"}
            ):
                raise ValueError("invalid upstream header")
        return value


class UpstreamTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    model: str | None = Field(default=None, min_length=1, max_length=256)


class KeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    openviking_key: str = ""
    user_id: str | None = None
    policy_id: str
    upstream_ids: list[str] = Field(min_length=1)
    models: list[str] = Field(default_factory=list)
