# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Configuration schema and loader for ovcli.conf."""

from pathlib import Path
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field, ValidationError, model_validator

from .config_loader import resolve_config_path
from .config_utils import format_validation_error
from .consts import DEFAULT_OVCLI_CONF, OPENVIKING_CLI_CONFIG_ENV


class OVCLIUploadConfig(BaseModel):
    """Upload-related defaults in ovcli.conf."""

    mode: Optional[str] = Field(
        default=None,
        description="Upload mode selector; currently not read by the CLI or the server.",
    )
    ignore_dirs: Optional[str] = Field(
        default=None,
        description="Comma-separated directory names skipped when uploading a directory.",
    )
    include: Optional[str] = Field(
        default=None,
        description="Comma-separated glob patterns; only matching files are sent with add-resource requests.",
    )
    exclude: Optional[str] = Field(
        default=None,
        description="Comma-separated glob patterns; matching files are skipped during add-resource requests.",
    )

    model_config = {"extra": "forbid"}


class OVCLIConfig(BaseModel):
    """Client configuration loaded from ovcli.conf.

    The file's schema belongs to the Rust CLI (``crates/ov_cli/src/config.rs``),
    which writes it. Every field it can write is accepted here, including the
    ones this loader never reads, so one file serves both.
    """

    url: Optional[str] = Field(
        default=None,
        description="OpenViking server URL the CLI connects to (default http://127.0.0.1:1933).",
    )
    api_key: Optional[str] = Field(
        default=None,
        description="API key sent as the X-API-Key header to authenticate CLI requests.",
    )
    root_api_key: Optional[str] = Field(
        default=None,
        description="Server root API key; used as a fallback credential by chat/bot commands instead of api_key.",
    )
    account: Optional[str] = Field(
        default=None,
        description="OpenViking account identifier sent as the X-OpenViking-Account header.",
    )
    user: Optional[str] = Field(
        default=None,
        description="OpenViking user identifier sent as the X-OpenViking-User header.",
    )
    actor_peer_id: Optional[str] = Field(
        default=None,
        description="Peer identity sent as the X-OpenViking-Actor-Peer header to act on behalf of a peer.",
    )
    agent_id: Optional[str] = Field(
        default=None,
        description="Deprecated alias of actor_peer_id; used only when actor_peer_id is unset, and rejected when both are set.",
    )
    timeout: float = Field(
        default=60.0,
        description="Request timeout in seconds for CLI calls to the server.",
    )
    profile: bool = Field(
        default=False,
        description="Keep server-side profiling lines in command output.",
    )
    output: Optional[str] = Field(
        default=None,
        description="Default CLI output format (e.g. table).",
    )
    echo_command: Optional[bool] = Field(
        default=None,
        description="Whether the CLI echoes the executed command before running it (default true).",
    )
    show_progress: Optional[bool] = Field(
        default=None,
        description="Whether to show progress bars during long operations such as uploads (default false).",
    )
    verbose: Optional[bool] = Field(
        default=None,
        description="Whether to print extra detail in command output (default false).",
    )
    upload: Optional[OVCLIUploadConfig] = Field(
        default=None,
        description="Defaults applied to file/directory upload commands.",
    )
    extra_headers: Optional[Dict[str, str]] = Field(
        default=None,
        description="Extra HTTP headers (name to value) added to every CLI request.",
    )
    gateway_token: Optional[str] = Field(
        default=None,
        description="Token sent as the X-Gateway-Token header for gateway-authenticated requests.",
    )
    # Client-side harness plugin settings, owned by the memory plugins. Kept
    # opaque so a harness can add its own knobs without touching this schema.
    plugin: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Opaque key/value settings owned by client-side memory plugins; not read by the server.",
    )

    # Authentication mode: "api_key", "ldap", "oidc"
    auth_mode: Optional[str] = Field(
        default=None,
        description="Authentication mode: api_key, ldap, or oidc.",
    )
    # LDAP credentials
    ldap_username: Optional[str] = Field(
        default=None,
        description="LDAP username; used with auth_mode=ldap and sent as HTTP Basic auth.",
    )
    ldap_password: Optional[str] = Field(
        default=None,
        description="LDAP password; used with auth_mode=ldap and sent as HTTP Basic auth.",
    )
    # OIDC bearer token
    oidc_token: Optional[str] = Field(
        default=None,
        description="OIDC bearer token; used with auth_mode=oidc and sent as the Authorization: Bearer header.",
    )

    model_config = {"extra": "forbid"}

    @model_validator(mode="before")
    @classmethod
    def handle_extra_headers_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = dict(data)
            extra_header = data.pop("extra_header", None)
            if extra_header is not None and "extra_headers" not in data:
                data["extra_headers"] = extra_header
        return data

    @model_validator(mode="after")
    def reject_mixed_actor_and_agent_identity(self) -> "OVCLIConfig":
        if self.actor_peer_id is not None and self.agent_id is not None:
            raise ValueError("actor_peer_id cannot be used with agent_id")

        # auth_mode must be one of the supported types
        valid_auth_modes = {None, "api_key", "ldap", "oidc"}
        if self.auth_mode not in valid_auth_modes:
            raise ValueError(
                f"auth_mode must be one of: "
                f"{', '.join(str(m) for m in valid_auth_modes if m is not None)}"
            )

        # In ldap mode, username is required (user field may serve as an alias)
        if self.auth_mode == "ldap" and not self.ldap_username and not self.user:
            pass

        return self


def load_ovcli_config(config_path: Optional[str] = None) -> Optional[OVCLIConfig]:
    """Load ovcli.conf if present and validate it strictly."""
    path = resolve_config_path(config_path, OPENVIKING_CLI_CONFIG_ENV, DEFAULT_OVCLI_CONF)
    if path is None:
        return None

    try:
        from .config_loader import load_json_config

        data = load_json_config(Path(path))
        return OVCLIConfig.model_validate(data)
    except ValidationError as e:
        raise ValueError(
            f"Invalid CLI config in {path}:\n"
            f"{format_validation_error(root_model=OVCLIConfig, error=e, path_prefix='ovcli')}"
        ) from e
