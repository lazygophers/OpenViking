# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Cluster-scope update consumers that re-apply startup-built clients in place.

Registered by the service (``openviking/service/core.py``) and fired by the
runtime config manager after an ``ov.conf`` reload. A consumer failure is
recorded on the event (name + error) and never rolls back consumers that
already switched — the same rule the runtime config mechanism applies.
"""

from __future__ import annotations

from typing import Any, Callable

from openviking.config.manager import ConfigChangeConsumer, ConfigChangeEvent


async def apply_log_config_change(event: ConfigChangeEvent) -> None:
    """Rebuild the shared log handler (output path, level, rotation) in place."""
    from openviking_cli.utils.logger import reconfigure_logging

    reconfigure_logging()


def rerank_config_consumer(
    get_viking_fs: Callable[[], Any],
) -> ConfigChangeConsumer:
    """Consumer that swaps VikingFS's startup-captured rerank config.

    ``get_viking_fs`` is lazy: VikingFS is built after the runtime config
    manager, and may be absent in offline flows.
    """

    async def apply_rerank_config_change(event: ConfigChangeEvent) -> None:
        fs = get_viking_fs()
        if fs is not None:
            fs.rerank_config = event.new_config.rerank

    return apply_rerank_config_change
