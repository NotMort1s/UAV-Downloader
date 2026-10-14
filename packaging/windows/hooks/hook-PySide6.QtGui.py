"""Use the upstream Qt GUI dependencies without the unused virtual keyboard.

UAV uses Windows' native input method through the platform plugin; it does not
import the separate Qt Virtual Keyboard QML component.
"""
from pathlib import Path
from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
binaries = [entry for entry in binaries if 'virtualkeyboard' not in Path(entry[0]).name.lower()]
