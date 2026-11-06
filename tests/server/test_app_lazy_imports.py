# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Regression tests: importing the server app must not eagerly import heavy SDKs.

litellm (~6s) and lark_oapi (~4s) dominate startup; they must load only on
first use of the corresponding feature.
"""

import subprocess
import sys

PROBE = (
    "import sys, openviking.server.app; "
    "print('litellm' in sys.modules, 'lark_oapi' in sys.modules)"
)


def test_app_import_does_not_eagerly_import_litellm_or_lark(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-c", PROBE],
        capture_output=True,
        text=True,
        cwd=tmp_path,  # avoid picking up another checkout via cwd
    )
    assert proc.returncode == 0, proc.stderr
    *_, litellm_loaded, lark_loaded = proc.stdout.split()
    assert litellm_loaded == "False", "litellm must not be imported at startup"
    assert lark_loaded == "False", "lark_oapi must not be imported at startup"
