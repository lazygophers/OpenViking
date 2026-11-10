# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Watch ov.conf for external edits and run the hot-reload path.

Polling watcher: every ``interval`` seconds it hashes the file; on a change it
waits until the content is stable across a ``debounce`` window, so a partial
write or an atomic rename yields exactly one reload of the final content. The
revision-equality check inside ``reload_config_file`` de-duplicates the
Studio-save echo. The watcher never applies changes itself; ``on_change`` must
run ``reload_config_file`` under the restart lock (wired in ``server/app.py``).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path
from typing import Awaitable, Callable

logger = logging.getLogger(__name__)

# Poll every second; an editor's atomic replace lands within one interval.
INTERVAL = 1.0
# Wait until the content hash stops changing for this long before reloading.
DEBOUNCE = 0.5

# Polling instead of inotify/kqueue: no extra dependency, cross-platform.
# shortcut: ~1s latency for external edits; upgrade to watchfiles/watchdog if
# sub-second latency is ever needed.


def _hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        # Missing or unreadable: not a config change, retried next interval.
        return None


async def watch_config_file(
    on_change: Callable[[], Awaitable[None]],
    path: Path,
    *,
    interval: float = INTERVAL,
    debounce: float = DEBOUNCE,
) -> None:
    """Poll ``path`` until cancelled and call ``on_change`` once per stable change."""
    last = _hash(path)
    while True:
        await asyncio.sleep(interval)
        current = _hash(path)
        if current is None or current == last:
            continue
        # Debounce until the hash stops changing across one window, so a
        # partial write or atomic rename reloads the final content once.
        while True:
            await asyncio.sleep(debounce)
            stable = _hash(path)
            if stable is None:
                # File vanished mid-write (rename window or delete): skip this
                # round; `last` stays behind so a reappearance re-triggers.
                break
            if stable == current:
                break
            current = stable
        # `stable` is None after a vanish (break): last=None re-triggers on
        # reappearance; the revision check dedupes a same-content reload.
        last = stable
        try:
            await on_change()
        except asyncio.CancelledError:
            raise
        except Exception:
            # Invalid file: reload_config_file recorded the error in
            # hot_reload._state and the active config is unchanged; keep watching.
            logger.warning("ov.conf watcher reload failed", exc_info=True)
