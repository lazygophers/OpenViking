# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""LDAP authentication plugin configuration."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, field_validator

from openviking.server.auth.identity_mapping import (
    IdentityMappingConfig,
    UserMappingConfig,
)


def _ldap_default_identity() -> IdentityMappingConfig:
    """LDAP-specific default identity mapping.

    LDAP entries carry directory attributes rather than JWT claims, so the
    generic ``IdentityMappingConfig`` defaults (``user_id <- claim:sub``)
    cannot work. The documented out-of-the-box contract is:

    * ``account_id`` -> fixed "default"
    * ``user_id``    -> LDAP attribute ``uid``

    Operators can override any field via the ``identity`` config block.
    """
    return IdentityMappingConfig(
        user_id=UserMappingConfig(
            source="attribute",
            claim=None,
            attribute="uid",
        ),
    )


class LDAPConfig(BaseModel):
    """LDAP authentication plugin configuration."""

    # LDAP server configuration
    host: str = Field(description="LDAP server hostname.")
    port: int = Field(
        default=389, description="LDAP server port (389 plain, usually 636 for LDAPS)."
    )
    use_ssl: bool = Field(default=False, description="Connect with LDAPS (TLS from the start).")
    use_starttls: bool = Field(
        default=False, description="Upgrade a plain connection with StartTLS."
    )
    # Bind credentials for searching users
    bind_dn: Optional[str] = Field(
        default=None, description="Service account DN used to search for users (search+bind flow)."
    )
    bind_password: Optional[str] = Field(
        default=None, description="Password of the bind_dn service account."
    )
    # User search configuration
    base_dn: str = Field(description="Base DN of the directory.")
    user_search_filter: str = Field(
        default="(uid=%s)", description="User search filter; %s is replaced by the login name."
    )
    user_search_base: Optional[str] = Field(
        default=None, description="DN under which users are searched; defaults to base_dn."
    )
    # Attribute mapping for user info
    username_attribute: str = Field(
        default="uid",
        description="LDAP attribute used as user_id when identity.user_id is not configured.",
    )
    email_attribute: str = Field(
        default="mail",
        description="[Deprecated] LDAP email attribute. Ignored; kept so existing configs load.",
    )
    name_attribute: str = Field(
        default="cn",
        description="[Deprecated] LDAP display-name attribute. Ignored; kept so existing configs load.",
    )
    # Direct bind pattern (alternative to search+bind)
    user_dn_pattern: Optional[str] = Field(
        default=None,
        description="User DN template for direct bind without a service account, e.g. uid=%s,ou=users,dc=example,dc=com.",
    )
    # Identity mapping (LDAP-specific defaults: user_id <- uid, role=user)
    identity: IdentityMappingConfig = Field(default_factory=_ldap_default_identity)

    def effective_identity(self) -> IdentityMappingConfig:
        """Identity mapping with username_attribute as the default user_id source.

        An explicitly configured ``identity.user_id`` takes precedence.
        """
        if "identity" in self.model_fields_set and "user_id" in self.identity.model_fields_set:
            return self.identity
        # LDAP attribute names are case-insensitive and the plugin lowercases entry keys.
        user_id = UserMappingConfig(
            source="attribute", claim=None, attribute=self.username_attribute.lower()
        )
        return self.identity.model_copy(update={"user_id": user_id})

    @field_validator("host")
    @classmethod
    def validate_host(cls, v: str) -> str:
        """Validate host."""
        v = v.strip()
        if not v:
            raise ValueError("host cannot be empty")
        return v

    @field_validator("base_dn")
    @classmethod
    def validate_base_dn(cls, v: str) -> str:
        """Validate base DN."""
        v = v.strip()
        if not v:
            raise ValueError("base_dn cannot be empty")
        return v
