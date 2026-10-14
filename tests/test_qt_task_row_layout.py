"""Real QML regression: task states cannot change track geometry or actions."""
import os
from pathlib import Path
import subprocess
import sys
import pytest


def test_task_row_geometry_and_action_binding(tmp_path):
    pytest.importorskip('PySide6')
    root = Path(__file__).resolve().parents[1]
    environment = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', QT_SCALE_FACTOR='1')
    result = subprocess.run([sys.executable, str(root/'tools/manual/check_task_row_layout.py'), '--language','en', '--quick','--no-capture','--output',str(tmp_path/'layout.json')], cwd=root, env=environment, capture_output=True, text=True, timeout=18)
    assert result.returncode == 0, result.stdout + result.stderr
