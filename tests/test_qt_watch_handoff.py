"""The Watcher category proposal must reach the process that owns its state."""
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest


def test_existing_watcher_receives_exact_category_without_second_owner(tmp_path):
    pytest.importorskip('PySide6')
    state = tmp_path / 'watch-state'
    ready = tmp_path / 'owner-ready'
    receiver = """
import sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication, QTimer
from uav_downloader.ui.qt.watch_handoff import WatcherRecipient

app = QCoreApplication([])
receiver = WatcherRecipient(sys.argv[1])
assert receiver.take_ownership()
def received(site, target):
    print(site, target, flush=True)
    QTimer.singleShot(100, app.quit)
receiver.requested.connect(received)
Path(sys.argv[2]).touch()
QTimer.singleShot(8000, lambda: app.exit(8))
try:
    raise SystemExit(app.exec())
finally:
    receiver.close()
"""
    client = """
import sys
from PySide6.QtCore import QCoreApplication
from uav_downloader.ui.qt.watch_handoff import WatcherRecipient

app = QCoreApplication([])
recipient = WatcherRecipient(sys.argv[1])
assert not recipient.take_ownership()
assert not recipient.forward('Huangguo', 'invalid')
assert recipient.forward('Huangguo', 'category:ai-duanju')
"""
    source = Path(__file__).resolve().parents[1] / 'src'
    env = dict(os.environ, PYTHONPATH=str(source))
    with subprocess.Popen([sys.executable, '-c', receiver, str(state), str(ready)], env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        try:
            deadline = time.monotonic() + 6
            while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(.02)
            assert ready.exists(), process.stderr.read() if process.poll() is not None else 'Watcher did not listen'
            result = subprocess.run([sys.executable, '-c', client, str(state)], env=env,
                                    capture_output=True, text=True, timeout=6)
            assert result.returncode == 0, result.stderr
            stdout, stderr = process.communicate(timeout=6)
            assert process.returncode == 0, stderr
            assert stdout.strip() == 'Huangguo category:ai-duanju'
            assert not (state / 'config.json').exists()
        finally:
            if process.poll() is None:
                process.terminate()
