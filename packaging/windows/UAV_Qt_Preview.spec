# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, copy_metadata, collect_data_files

datas = []
binaries = []
hiddenimports = [
    'cloudscraper', 'Crypto.Cipher.AES', 'm3u8',
    'imageio_ffmpeg', 'imageio_ffmpeg.binaries',
    'curl_cffi', '_cffi_backend',
    'uav_downloader.core.crashlog', 'certifi', 'faulthandler',
    'uav_downloader.core.updater', 'uav_downloader.core.ssl',
    'uav_downloader.subtitles.engine', 'uav_downloader.subtitles.domain',
    'uav_downloader.subtitles.llm', 'uav_downloader.subtitles.settings',
    'ctranslate2', 'ctranslate2._ext',
    'numpy._core._exceptions',
    'sentencepiece', 'sentencepiece._sentencepiece', 'opencc',
    'socks', 'urllib3.contrib.socks',
]

# Keep download/subtitle runtime data; Qt hooks collect the native render runtime.
for pkg in [
        'yt_dlp', 'cloudscraper', 'certifi', 'curl_cffi',
        'imageio_ffmpeg', 'ctranslate2', 'sentencepiece', 'opencc']:
    tmp = collect_all(pkg)
    datas += tmp[0]; binaries += tmp[1]; hiddenimports += tmp[2]

# The Windows CTranslate2 wheel ships an optional cuDNN DLL even though this
# application is CPU-only.  ctranslate2 imports every package DLL on Windows,
# so remove that unused proprietary GPU runtime from both possible TOCs.
datas = [
    entry for entry in datas
    if Path(str(entry[0])).name.lower() != 'cudnn64_9.dll'
]
binaries = [
    entry for entry in binaries
    if Path(str(entry[0])).name.lower() != 'cudnn64_9.dll'
]
datas += copy_metadata('numpy')
datas += copy_metadata('PyYAML')

datas += [
    ('..\\..\\LICENSE', '.'),
    ('..\\..\\THIRD_PARTY_NOTICES.md', '.'),
    (
        '..\\..\\third_party_licenses\\FuguMT-CC-BY-SA-4.0-NOTICE.txt',
        'third_party_licenses',
    ),
    (
        '..\\..\\third_party_licenses\\Intel-Simplified-Software-License.txt',
        'third_party_licenses',
    ),
]


datas += collect_data_files('uav_downloader.ui.qt', includes=['*.qml'])

a = Analysis(
    ['..\\..\\src\\uav_downloader\\entrypoints\\qt_preview.py'],
    pathex=[str(Path(SPECPATH).parents[1] / 'src')],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'customtkinter'],
    noarchive=False,
    optimize=0,
)
# Qt's Windows wheel imports the OS ICU API with unversioned exports. A PATH
# entry for Poppler/Conda can fool dependency discovery into bundling a different
# ICU ABI (version-suffixed exports), causing QtCore to fail at startup. Resolve
# these system libraries from Windows, never from the build machine's PATH.
a.binaries = [
    (name, source, kind)
    for name, source, kind in a.binaries
    if Path(name).name.lower() not in {'icuuc.dll', 'icuin.dll', 'icudt.dll'}
]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='UAV_Qt_Preview',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # Do not allow a runner-local UPX installation to change the release
    # binary or increase the antivirus heuristic surface.
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=str(Path(SPECPATH) / 'UAV_Browser.version'),
)
