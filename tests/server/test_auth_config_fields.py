# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Behavior of LDAP/OIDC config fields that were previously documented as unread."""

from dataclasses import fields, replace
from types import SimpleNamespace

import pytest
from starlette.requests import Request

import openviking.server.auth.plugins.ldap as ldap_plugin
from openviking.parse.accessors.feishu_session import FeishuAccessContext, FeishuApiSession
from openviking.server.auth.identity_mapping import AccountMappingConfig
from openviking.server.auth.ldap_config import LDAPConfig
from openviking.server.auth.oidc_config import OIDCConfig
from openviking.server.config import ServerConfig
from openviking_cli.utils.config.parser_config import FeishuConfig

_LDAP_BASE = {
    "host": "ldap.example.com",
    "base_dn": "dc=example,dc=com",
    "user_dn_pattern": "uid=%s,ou=users,dc=example,dc=com",
}
_DIRECTORY_ENTRY = {
    "dn": [b"uid=alice,ou=users,dc=example,dc=com"],
    "uid": [b"alice"],
    "sAMAccountName": [b"alice.ad"],
    "mail": [b"alice@example.com"],
}


async def _resolve_ldap_user_id(monkeypatch, ldap_section: dict) -> str:
    monkeypatch.setattr(ldap_plugin, "LDAP_AVAILABLE", True)
    plugin = ldap_plugin.LDAPAuthPlugin()
    await plugin.initialize(None, None, SimpleNamespace(ldap=LDAPConfig(**ldap_section)))
    monkeypatch.setattr(plugin, "_authenticate_ldap", lambda username, password: _DIRECTORY_ENTRY)
    request = Request({"type": "http", "headers": [], "method": "GET", "path": "/"})
    identity = await plugin.resolve_identity(request, api_key="secret", x_openviking_user="alice")
    return identity.user_id


@pytest.mark.asyncio
async def test_ldap_user_id_uses_uid_when_username_attribute_unset(monkeypatch):
    assert await _resolve_ldap_user_id(monkeypatch, dict(_LDAP_BASE)) == "alice"


@pytest.mark.asyncio
async def test_ldap_username_attribute_sets_user_id_source(monkeypatch):
    section = {**_LDAP_BASE, "username_attribute": "sAMAccountName"}
    assert await _resolve_ldap_user_id(monkeypatch, section) == "alice.ad"


@pytest.mark.asyncio
async def test_ldap_username_attribute_applies_when_identity_omits_user_id(monkeypatch):
    section = {
        **_LDAP_BASE,
        "username_attribute": "sAMAccountName",
        "identity": {"account_id": {"source": "fixed", "value": "acme"}},
    }
    assert await _resolve_ldap_user_id(monkeypatch, section) == "alice.ad"


@pytest.mark.asyncio
async def test_ldap_explicit_identity_user_id_wins_over_username_attribute(monkeypatch):
    section = {
        **_LDAP_BASE,
        "username_attribute": "sAMAccountName",
        "identity": {"user_id": {"source": "attribute", "attribute": "mail"}},
    }
    assert await _resolve_ldap_user_id(monkeypatch, section) == "alice@example.com"


def test_legacy_auth_fields_still_load():
    config = ServerConfig.model_validate(
        {
            "oidc": {
                "issuer": "https://idp.example.com",
                "client_id": "ov",
                "client_secret": "legacy-secret",
                "identity": {"account_id": {"mode": "team", "source": "claim", "claim": "dept"}},
            },
            "ldap": {
                **_LDAP_BASE,
                "email_attribute": "userPrincipalName",
                "name_attribute": "displayName",
                "identity": {"account_id": {"mode": "organization"}},
            },
        }
    )
    assert config.oidc.client_secret == "legacy-secret"
    assert config.oidc.identity.account_id.mode == "team"
    assert config.ldap.email_attribute == "userPrincipalName"
    assert config.ldap.name_attribute == "displayName"


@pytest.mark.parametrize(
    "model, field",
    [
        (OIDCConfig, "client_secret"),
        (LDAPConfig, "email_attribute"),
        (LDAPConfig, "name_attribute"),
        (AccountMappingConfig, "mode"),
    ],
)
def test_unused_auth_fields_are_marked_deprecated(model, field):
    assert model.model_fields[field].description.startswith("[Deprecated]")


def test_feishu_request_timeout_reaches_lark_client():
    context = FeishuAccessContext(config=replace(FeishuConfig(), request_timeout=7.5))
    client = FeishuApiSession(context).client(use_user_token=True)
    assert client._config.timeout == 7.5


def test_feishu_request_timeout_description_is_current():
    (field,) = [f for f in fields(FeishuConfig) if f.name == "request_timeout"]
    assert "Not currently applied" not in field.metadata["description"]
