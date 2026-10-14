"""Shared queue guarantees required by independently rendered frontends."""
import os
import subprocess
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from uav_downloader.core.task_queue import DownloadManager


def test_queue_import_does_not_load_a_gui_toolkit(tmp_path):
    environment = dict(os.environ, APPDATA=str(tmp_path))
    environment['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'src')
    result = subprocess.run([sys.executable, '-c',
        'import sys; from uav_downloader.core.task_queue import DownloadManager; '
        'DownloadManager(); '
        'assert not any(n.startswith(("tkinter", "customtkinter", "PySide6")) for n in sys.modules)'],
        env=environment, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_display_snapshot_does_not_follow_worker_mutations():
    manager = DownloadManager()
    item = manager.add_item('https://example.test/item', state='未完成')
    item.error = 'temporary failure'
    snapshot = manager.snapshot_items()[0]
    manager._set_state(item.url, '下載中', progress=45)
    assert snapshot.state == '未完成' and snapshot.error == 'temporary failure'
    assert snapshot.action == 'retry'
    assert manager.snapshot_items()[0].progress == 45
    with pytest.raises(FrozenInstanceError):
        snapshot.progress = 100
