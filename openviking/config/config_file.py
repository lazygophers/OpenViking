"""Versioned, atomic edits to the actual startup configuration file."""

import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import copy
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from openviking_cli.utils.config.embedding_config import (
    EmbeddingCredential,
    EmbeddingModelConfig,
)
from openviking_cli.utils.config.open_viking_config import (
    OpenVikingConfig,
    OpenVikingConfigSingleton,
)
from openviking_cli.utils.config.rerank_config import RERANK_PROVIDERS
from openviking_cli.utils.config.storage_config import STORE_PROVIDERS
from openviking_cli.utils.config.vectordb_config import VECTORDB_BACKENDS
from openviking_cli.utils.config.vlm_config import VLMConfig, VLMCredential

FORM_MODEL_KINDS = ("vlm", "embedding")
# Reserve environment references for the verbatim file editor on every platform.
# Escaped dollars/percents must stay literal when startup expands the original text.
_FORM_REFERENCE = re.compile(r"\$|%[^%]+%|\\u002[45]", re.IGNORECASE)


def _form_readonly(content: str) -> bool:
    return bool(_FORM_REFERENCE.search(content))


# Secrets are write-only: responses carry MASK, and MASK or "" on write keeps the stored value.
MASK = "********"
_SECRET_KEY = re.compile(
    r"(^|_)(api_key|secret|secret_key|token|password|access_key|authorization|ak|sk)$", re.IGNORECASE
)
# Changing these needs an explicit confirmation in Studio.
DANGEROUS_FIELDS = (
    "server.port",
    "server.host",
    "server.root_api_key",
    "storage.workspace",
    "embedding.dense.dimension",
)
_EXTRA_SECTIONS = {"server", "bot", "parsers"}


def _stored_secrets(node, found: set) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if _SECRET_KEY.search(key) and isinstance(value, str) and value:
                found.add(value)
            _stored_secrets(value, found)
    elif isinstance(node, list):
        for item in node:
            _stored_secrets(item, found)


def _mask_view(value, stored: set):
    """Mask only values that already exist in the stored file; new values stay readable."""
    if isinstance(value, dict):
        return {
            key: MASK
            if _SECRET_KEY.search(key)
            and isinstance(item, str)
            and item in stored
            else _mask_view(item, stored)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_mask_view(item, stored) for item in value]
    return value


def _collect_secrets(node, key: str, found: list) -> None:
    """Stored string values for a secret key, in document order."""
    if isinstance(node, dict):
        value = node.get(key)
        if isinstance(value, str) and value:
            found.append(value)
        for child in node.values():
            _collect_secrets(child, key, found)
    elif isinstance(node, list):
        for child in node:
            _collect_secrets(child, key, found)


def _restore_sections(new: dict, old: dict | None) -> bool:
    """Restore secrets section by section so fallbacks stay inside their own section."""
    old = old if isinstance(old, dict) else {}
    changed = False
    for key in new:
        changed |= _restore(new[key], old.get(key), old.get(key), {})
    return changed


def _restore(new, old, root=None, pool=None) -> bool:
    """Replace MASK/empty secrets in ``new`` with the stored value; return whether anything changed."""
    changed = False
    if isinstance(new, dict):
        old = old if isinstance(old, dict) else {}
        for key in list(new):
            value = new[key]
            if _SECRET_KEY.search(key) and isinstance(value, str) and value in (MASK, ""):
                stored = old.get(key)
                if not isinstance(stored, str) or not stored:
                    # shortcut: without a path twin, consume this section's stored values in
                    # document order so reordered bindings keep their secrets; upgrade if a
                    # better matching rule is ever needed.
                    if key not in pool:
                        candidates: list = []
                        if isinstance(root, dict):
                            _collect_secrets(root, key, candidates)
                        pool[key] = candidates
                    if pool[key]:
                        stored = pool[key].pop(0)
                if isinstance(stored, str) and stored:
                    new[key] = stored
                    changed = True
                elif value == MASK:
                    # A masked secret with no stored twin at all is dropped so inheritance
                    # fills it; "" stays and clears the field.
                    del new[key]
                    changed = True
            else:
                changed |= _restore(value, old.get(key), root, pool)
    elif isinstance(new, list):
        old = old if isinstance(old, list) else []
        for index, item in enumerate(new):
            changed |= _restore(item, old[index] if index < len(old) else None, root, pool)
    return changed


def _try_parse(content: str) -> dict | None:
    try:
        return _parse(content)
    except ValueError:
        return None


def _dump(raw: dict) -> str:
    return json.dumps(raw, ensure_ascii=False, indent=2) + "\n"


def _mask_tree(new, old, root=None, pool=None) -> bool:
    """Mask draft values that match a stored secret so responses never echo them."""
    if pool is None:
        pool = {}
    changed = False
    if isinstance(new, dict):
        old = old if isinstance(old, dict) else {}
        for key, value in new.items():
            if (
                _SECRET_KEY.search(key)
                and isinstance(value, str)
                and value
                and value != MASK
                and not _FORM_REFERENCE.search(value)
            ):
                stored = old.get(key)
                if isinstance(stored, str) and stored == value:
                    new[key] = MASK
                    changed = True
                else:
                    if key not in pool:
                        candidates: list = []
                        if isinstance(root, dict):
                            _collect_secrets(root, key, candidates)
                        pool[key] = candidates
                    if value in pool[key]:
                        pool[key].remove(value)
                        new[key] = MASK
                        changed = True
            else:
                changed |= _mask_tree(value, old.get(key), root, pool)
    elif isinstance(new, list):
        old = old if isinstance(old, list) else []
        for index, item in enumerate(new):
            changed |= _mask_tree(item, old[index] if index < len(old) else None, root, pool)
    return changed


def _masked_text(content: str, current: dict | None) -> str:
    raw = _try_parse(content)
    if raw is None:
        return content
    masked = copy.deepcopy(raw)
    if not _mask_tree(masked, current):
        return content
    return _dump(masked)


def _masked_view(content: str, current: dict | None):
    config = _validate(content)
    stored: set = set()
    if isinstance(current, dict):
        _stored_secrets(current, stored)
    return _mask_view(_model_view(content, config), stored)


def _lookup(raw: dict | None, path: str):
    for key in path.split("."):
        raw = raw.get(key) if isinstance(raw, dict) else None
    return raw


def _changes(old: dict | None, new: dict | None) -> dict:
    if old is None or new is None:
        return {"changed_sections": [], "dangerous_changes": []}
    return {
        "changed_sections": sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k)),
        "dangerous_changes": [
            path for path in DANGEROUS_FIELDS if _lookup(old, path) != _lookup(new, path)
        ],
    }


def _mark_secrets(node) -> None:
    if isinstance(node, dict):
        for key, prop in (node.get("properties") or {}).items():
            # Switches such as forward_api_key match the name pattern but hold no secret.
            if (
                _SECRET_KEY.search(key)
                and isinstance(prop, dict)
                and "boolean"
                not in {prop.get("type"), *(b.get("type") for b in prop.get("anyOf", []))}
            ):
                prop["format"] = "password"
        for child in node.values():
            _mark_secrets(child)
    elif isinstance(node, list):
        for child in node:
            _mark_secrets(child)


# Fixed-value fields the Studio form renders as dropdowns. UI metadata on the JSON
# schema only: pydantic validators keep their own semantics. ``editable`` marks
# fields that stay free-form (the form shows a combobox with suggestions instead
# of a closed dropdown): custom dotted vectordb backends
# (vectordb_config.py validate_config) and free-form VLM provider names
# (vlm_config.py normalize; unknown names fail at probe/runtime, not at load).
# provider 'local' is only valid inside the query_planner section
# (vlm_config.py validate_config), so it is listed there alone.
def _schema_enums() -> dict:
    from openviking.models.vlm.registry import VALID_PROVIDERS

    return {
        ("TaskStoreConfig", "provider"): (list(STORE_PROVIDERS), False),
        ("WatchStoreConfig", "provider"): (list(STORE_PROVIDERS), False),
        ("RerankConfig", "provider"): (list(RERANK_PROVIDERS), False),
        ("EmbeddingCredential", "provider"): (list(EmbeddingModelConfig._VALID_PROVIDERS), False),
        ("EmbeddingModelConfig", "provider"): (list(EmbeddingModelConfig._VALID_PROVIDERS), False),
        ("VLMConfig", "provider"): (list(VALID_PROVIDERS), True),
        ("VLMCredential", "provider"): (list(VALID_PROVIDERS), True),
        ("QueryPlannerConfig", "provider"): (list(VALID_PROVIDERS) + ["local"], True),
        ("VectorDBBackendConfig", "backend"): (list(VECTORDB_BACKENDS), True),
    }


def _inject_enums(schema: dict) -> None:
    for (def_name, field), (values, editable) in _schema_enums().items():
        node = schema.get("$defs", {}).get(def_name, {}).get("properties", {}).get(field)
        if isinstance(node, dict):
            node["enum"] = values
            if editable:
                node["x-enum-editable"] = True


# Schema-only presentation of retired fields: ``x-deprecated`` flags existing
# properties, and legacy keys popped before validation
# (memory_config.py drop_deprecated_memory_fields) are added to the MemoryConfig
# schema so Studio can show what they meant. UI metadata only: the injected keys
# stay absent from the models, and loading keeps dropping them unchanged.
def _inject_deprecations(schema: dict) -> None:
    defs = schema.get("$defs", {})

    def flag(def_name: str, field: str) -> None:
        node = defs.get(def_name, {}).get("properties", {}).get(field)
        if isinstance(node, dict):
            node["x-deprecated"] = True

    properties = defs.get("MemoryConfig", {}).get("properties", {})
    legacy = {
        "agent_memory_enabled": (
            "Deprecated and ignored. Use session memory_policy.memory_types "
            "to control trajectory/experience extraction."
        ),
        "working_memory_enabled": (
            "Deprecated and ignored. Use session memory_policy.working_memory.enabled "
            "to control archive summaries."
        ),
    }
    for field, description in legacy.items():
        if field not in properties:
            properties[field] = {
                "type": "boolean",
                "description": description,
                "x-deprecated": True,
            }
    for def_name, field in (
        ("MemoryConfig", "version"),
        ("VLMConfig", "backend"),
        ("EmbeddingModelConfig", "backend"),
    ):
        flag(def_name, field)


@lru_cache(maxsize=1)
def config_schema() -> dict:
    """JSON schema of the whole ov.conf, including the server section."""
    from openviking.server.config import ServerConfig

    schema = OpenVikingConfig.model_json_schema()
    server = ServerConfig.model_json_schema(ref_template="#/$defs/server__{model}")
    schema["$defs"].update({f"server__{k}": v for k, v in server.pop("$defs", {}).items()})
    schema["properties"]["server"] = server
    _mark_secrets(schema)
    _inject_enums(schema)
    _inject_deprecations(schema)
    return schema


def _current_raw() -> dict | None:
    try:
        return _try_parse(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _provider_source(original: dict, provider: str | None) -> dict:
    return next(
        (
            config
            for name, config in (original.get("providers") or {}).items()
            if name.strip().lower() == (provider or "").strip().lower()
        ),
        {},
    )


def _binding_values(binding, parent, embedding: bool, original: dict, index: int) -> dict:
    values = (
        {
            key: value
            for key in EmbeddingCredential.model_fields
            if (value := getattr(binding, key, None) or getattr(parent, key, None)) is not None
        }
        if embedding
        else binding.model_dump(exclude_none=True)
    )
    explicit = original.get("credentials") or []
    source = explicit[index] if index < len(explicit) else {}
    if not embedding and "model" not in source and (explicit or index == 0):
        # A synthesized primary binding must keep inheriting the shared model.
        values.pop("model", None)
    return values


def _revision(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate(content: str, server_overrides: dict | None = None) -> OpenVikingConfig:
    try:
        from openviking.server.config import ServerConfig, validate_server_config

        expanded = json.loads(os.path.expandvars(content.lstrip("\ufeff")))
        server = expanded.get("server")
        server_config = ServerConfig.model_validate({} if server is None else server)
        # The CLI reapplies these arguments after loading ov.conf on every restart.
        if server_overrides:
            server_config = server_config.model_copy(update=server_overrides)
        validate_server_config(server_config)
        return OpenVikingConfig.from_dict(expanded)
    except (Exception, SystemExit) as exc:
        # Startup validators exit on failure; API validation must keep the server alive.
        # Validation errors may contain API keys from rejected input.
        raise ValueError("Invalid ov.conf configuration; check configuration fields") from exc


def _parse(content: str) -> dict:
    try:
        raw = json.loads(content.lstrip("\ufeff"))
        if not isinstance(raw, dict):
            raise ValueError()
        return raw
    except ValueError as exc:
        raise ValueError("ov.conf must contain a JSON object") from exc


def _read(path: Path, server_overrides: dict | None = None):
    data = path.read_bytes()
    try:
        content = data.decode("utf-8")
    except UnicodeError as exc:
        raise ValueError("ov.conf must contain UTF-8 JSON") from exc
    config = _validate(content, server_overrides)
    return data, content, config


def _path() -> Path:
    path = OpenVikingConfigSingleton.get_config_file()
    if path is None:
        raise ValueError("Server was initialized without a configuration file")
    return path


def _model_view(content: str, config: OpenVikingConfig) -> dict:
    if _form_readonly(content):
        # Never project expanded credentials into the form response.
        return {kind: {"config": {}} for kind in FORM_MODEL_KINDS}
    raw = _parse(content)
    models = {}
    for kind in FORM_MODEL_KINDS:
        model = getattr(config, kind)
        value = model.model_dump(exclude_none=True)
        original = raw.get(kind) or {}
        value = _merge(value, original)
        if kind == "vlm":
            # VLM normalization synthesizes provider maps from parent fields.
            # Return only the explicit map to preserve legacy form bindings.
            value["providers"] = original.get("providers") or {}
        sections = [(value, original, model)]
        if kind == "embedding":
            sections = [
                (value[mode], original.get(mode) or {}, getattr(model, mode))
                for mode in ("dense", "sparse", "hybrid")
                if getattr(model, mode) is not None
            ]
        for section, original_section, section_model in sections:
            bindings = section_model.credentials
            if kind == "embedding" and not bindings:
                bindings = [section_model]
            section["credentials"] = [
                _binding_values(
                    binding, section_model, kind == "embedding", original_section, index
                )
                for index, binding in enumerate(bindings)
            ]
            if kind == "embedding":
                for index, binding in enumerate(section["credentials"]):
                    if not binding.get("id"):
                        binding["id"] = f"credential-{index}"
        models[kind] = {"config": value}
    return models


def preview_config_file(
    content: str, settings: dict | None = None, server_overrides: dict | None = None
) -> dict:
    """Validate a draft and project its form fields without writing or publishing it."""
    current = _current_raw()
    raw = _try_parse(content)
    rewrite = raw is not None and _restore_sections(raw, current)
    if settings:
        if _form_readonly(content):
            raise ValueError("Configuration with environment references requires file editing")
        if raw is None:
            raise ValueError("ov.conf must contain a JSON object")
        _restore_sections(settings, current)
        _apply_model_changes(raw, settings)
        rewrite = True
    if rewrite:
        content = _dump(raw)
        if settings and _form_readonly(content):
            raise ValueError("Environment references must be entered through the file editor")
    config = _validate(content, server_overrides)
    return {
        "content": _masked_text(content, current),
        "models": _masked_view(content, current),
        "form_readonly": _form_readonly(content),
        **_changes(current, raw),
    }


def read_config_file(server_overrides: dict | None = None) -> dict:
    path = _path()
    data, content, _ = _read(path, server_overrides)
    current = _try_parse(content)
    return {
        "content": _masked_text(content, current),
        "models": _masked_view(content, current),
        "schema": config_schema(),
        "form_readonly": _form_readonly(content),
        "revision": _revision(data),
        "file_path": str(path),
        "writable": bool(path.stat().st_mode & 0o222)
        and os.access(path, os.W_OK)
        and os.access(path.parent, os.W_OK),
    }


def _merge(old: dict, changes: dict) -> dict:
    result = dict(old)
    for key, value in changes.items():
        result[key] = (
            _merge(result[key], value)
            if isinstance(value, dict)
            and isinstance(result.get(key), dict)
            and key not in {"extra_headers", "extra_body", "extra_request_body"}
            else value
        )
    return result


def _merge_credentials(old: dict, changes: dict, embedding: bool) -> dict:
    result = _merge(old, changes)
    if "credentials" not in changes:
        return result
    if not isinstance(changes["credentials"], list) or not all(
        isinstance(binding, dict) for binding in changes["credentials"]
    ):
        return result
    fields = set((EmbeddingCredential if embedding else VLMCredential).model_fields) - {
        "id",
        "model",
    }
    defaults = {}
    if not embedding:
        providers = result.get("providers") or {}
        provider = result.get("provider") or result.get("backend") or result.get("default_provider")
        if not provider and providers:
            legacy = VLMConfig.model_validate({**result, "credentials": []})
            _, provider = legacy.get_provider_config()
        defaults.update(_provider_source(result, provider))
        if provider:
            defaults["provider"] = provider
    defaults.update({key: value for key, value in result.items() if key in fields})
    if embedding and defaults.get("provider") is None and result.get("backend") is not None:
        defaults["provider"] = result["backend"]
    # Materialize inherited bindings before removing legacy fallbacks. Explicit
    # null/empty values must mean clearing, not re-inheriting obsolete secrets.
    defaults = {key: value for key, value in defaults.items() if key in fields}
    result["credentials"] = [_merge(defaults, binding) for binding in changes["credentials"]]
    for key in fields:
        result.pop(key, None)
    result.pop("backend", None)
    if not embedding:
        for key in ("providers", "default_provider", "backup"):
            result.pop(key, None)
    return result


def _merge_model(old: dict, changes: dict, kind: str) -> dict:
    if kind == "vlm":
        return _merge_credentials(old, changes, False)
    result = _merge(old, changes)
    if kind == "embedding":
        for mode in ("dense", "sparse", "hybrid"):
            if isinstance(changes.get(mode), dict):
                result[mode] = _merge_credentials(old.get(mode) or {}, changes[mode], True)
    return result


def _atomic_write(path: Path, data: bytes, mode: int) -> None:
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            if sys.platform == "win32":
                os.chmod(temporary, mode)
            else:
                os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        if sys.platform != "win32":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _apply_model_changes(raw: dict, settings: dict) -> None:
    if not settings or set(settings) - set(OpenVikingConfig.model_fields) - _EXTRA_SECTIONS:
        raise ValueError("Unknown configuration section")
    for kind, value in settings.items():
        if not isinstance(value, dict):
            # Top-level scalars (Studio form booleans/strings) replace the whole value.
            raw[kind] = value
            continue
        raw[kind] = (
            _merge_model(raw.get(kind) or {}, value, kind)
            if kind in FORM_MODEL_KINDS
            else _merge(raw.get(kind) or {}, value)
        )


@contextmanager
def _config_file_lock(path: Path):
    """Serialize Studio writes and restart recovery across processes."""
    lock_fd = os.open(path.with_name(f".{path.name}.studio.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(lock_fd, "r+b") as lock:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save_config_file(content: str, revision: str, server_overrides: dict | None = None) -> dict:
    """Save one ov.conf revision; ``hot_reload.reload_config_file`` applies it."""
    path = _path()
    with _config_file_lock(path):
        data, current, _ = _read(path, server_overrides)
        if not revision or revision != _revision(data):
            raise ValueError("ov.conf changed; reload before saving")
        mode = stat.S_IMODE(path.stat().st_mode)
        if not mode & 0o222 or not os.access(path, os.W_OK):
            raise ValueError("ov.conf is read-only")
        if content == _masked_text(current, _try_parse(current)):
            content = current
        elif (raw := _try_parse(content)) is not None and _restore_sections(
            raw, _try_parse(current)
        ):
            content = _dump(raw)
        _validate(content, server_overrides)
        if path.read_bytes() != data:
            raise ValueError("ov.conf changed; reload before saving")
        output = content.encode("utf-8")
        if output != data:
            _atomic_write(path.with_name(f"{path.name}.studio.bak"), data, 0o600)
            _atomic_write(path, output, mode)
    return {"revision": _revision(output)}
