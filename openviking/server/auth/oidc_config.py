# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""OIDC (OpenID Connect) authentication plugin configuration."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from openviking.server.auth.identity_mapping import IdentityMappingConfig


class OIDCConfig(BaseModel):
    """OIDC authentication plugin configuration."""

    # Basic OIDC configuration
    issuer: str = Field(description="OIDC issuer URL; tokens must carry exactly this iss value.")
    client_id: Optional[str] = Field(
        default=None,
        description="OIDC client ID; used as the expected audience when audience is unset.",
    )
    client_secret: Optional[str] = Field(
        default=None,
        description="[Deprecated] OIDC client secret. Ignored by token validation; kept so existing configs load.",
    )
    # Token validation
    audience: Optional[str] = Field(
        default=None,
        description="Expected token audience (aud); falls back to client_id.",
    )
    # JWKS configuration (auto-discovery from .well-known/openid-configuration if not set)
    jwks_uri: Optional[str] = Field(
        default=None,
        description="JWKS URL for signing keys; discovered from .well-known/openid-configuration when unset.",
    )
    # Token location
    token_location: Literal["header", "query"] = Field(
        default="header",
        description="Where the token is read: an HTTP header or the access_token query parameter.",
    )
    token_header_name: str = Field(
        default="Authorization",
        description="Header carrying the token when token_location is header.",
    )
    token_header_prefix: str = Field(
        default="Bearer ", description="Prefix stripped from the header value before validation."
    )
    # Identity mapping
    identity: IdentityMappingConfig = Field(default_factory=IdentityMappingConfig)

    @field_validator("issuer")
    @classmethod
    def validate_issuer(cls, v: str) -> str:
        """Validate issuer URL."""
        # Preserve the exact issuer for token validation. Discovery URL
        # construction handles any trailing slash separately.
        if not v.rstrip("/"):
            raise ValueError("issuer cannot be empty")
        return v
