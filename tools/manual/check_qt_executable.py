"""Verify a Windows Qt executable using isolated language profiles and queues.

No network, media download, credential import or user-state modification.
The executable's --smoke-report mode loads the QML and stops after startup.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def owned_window_diagnostics(pid):
    """Read only windows belonging to this invocation and its descendants."""
    import ctypes
    from ctypes import wintypes
    class Entry(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD),
                    ('th32ProcessID', wintypes.DWORD), ('th32DefaultHeapID', ctypes.c_size_t),
                    ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                    ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', wintypes.LONG),
                    ('dwFlags', wintypes.DWORD), ('szExeFile', wintypes.WCHAR * 260)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    parents = {}
    if snapshot != ctypes.c_void_p(-1).value:
        try:
            entry = Entry(); entry.dwSize = ctypes.sizeof(entry)
            found = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
            while found:
                parents[entry.th32ProcessID] = entry.th32ParentProcessID
                found = kernel.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            kernel.CloseHandle(snapshot)
    owners = {pid}
    while True:
        expanded = owners | {child for child, parent in parents.items() if parent in owners}
        if expanded == owners: break
        owners = expanded
    user = ctypes.WinDLL('user32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.EnumChildWindows.argtypes = [wintypes.HWND, callback_type, wintypes.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    windows = []
    def read(hwnd):
        buffer = ctypes.create_unicode_buffer(12000)
        user.GetWindowTextW(hwnd, buffer, len(buffer))
        return buffer.value
    @callback_type
    def collect(hwnd, unused):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value in owners:
            children = []
            @callback_type
            def child_text(child, unused):
                value = read(child)
                if value and len(children) < 20: children.append(value)
                return True
            user.EnumChildWindows(hwnd, child_text, 0)
            windows.append(dict(title=read(hwnd), children=children))
        return len(windows) < 20
    user.EnumWindows(collect, 0)
    return windows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--subtitle-input', type=Path, help='Optional synthetic speech for the frozen ASR diagnostic')
    parser.add_argument('--subtitle-cache', type=Path, help='Isolated LOCALAPPDATA root containing verified ASR components')
    args = parser.parse_args()
    if bool(args.subtitle_input) != bool(args.subtitle_cache):
        parser.error('--subtitle-input and --subtitle-cache must be supplied together')
    exe = args.exe.resolve(strict=True)
    expected_workspace = 'watcher' if exe.stem == 'UAV_Watcher' else 'browser' if exe.stem == 'UAV_Browser' else 'all'
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
    from uav_downloader.metadata import PRODUCT_NAME

    cases = []
    subtitle_case = None
    with tempfile.TemporaryDirectory(prefix='uav-qt-exe-') as directory:
        for language in ('en', 'zh', 'zh-Hans', 'ja', 'th'):
            root = Path(directory) / language
            profile = root / PRODUCT_NAME
            profile.mkdir(parents=True)
            (profile / 'ui_prefs.json').write_text(json.dumps(dict(lang=language, theme='dark')), encoding='utf-8')
            queue, smoke = root / 'queue.csv', root / 'smoke.json'
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = 0
            started = time.monotonic()
            process = subprocess.Popen([str(exe), '--queue', str(queue), '--watch-state', str(root / 'watcher'),
                                       '--smoke-report', str(smoke)],
                                       env={**os.environ, 'APPDATA': str(root)}, startupinfo=startup,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            diagnostic_windows = []
            try:
                stdout, stderr = process.communicate(timeout=30)
                exit_code = process.returncode
                report = json.loads(smoke.read_text(encoding='utf-8')) if smoke.exists() else {}
            except subprocess.TimeoutExpired:
                diagnostic_windows = owned_window_diagnostics(process.pid)
                # This process tree belongs to this invocation only.
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
                stdout, stderr = process.communicate(timeout=5)
                exit_code, report = -1, dict(errors=['Executable startup/close timed out'])
            case = dict(profile_language=language, exit_code=exit_code, smoke_report=report,
                        queue_saved=queue.is_file(), elapsed_seconds=round(time.monotonic() - started, 2),
                        diagnostic_windows=diagnostic_windows,
                        stdout_tail=stdout.decode('utf-8', errors='replace')[-6000:],
                        stderr_tail=stderr.decode('utf-8', errors='replace')[-6000:])
            cases.append(case)
            print(json.dumps(case), flush=True)
            if exit_code != 0 or not report.get('ready') or report.get('errors') or not queue.is_file():
                break
        if args.subtitle_input:
            root = Path(directory) / 'asr'
            profile = root / PRODUCT_NAME
            profile.mkdir(parents=True)
            (profile / 'ui_prefs.json').write_text(json.dumps(dict(recognition_quality='fast')), encoding='utf-8')
            output = root / 'asr.json'
            env = {**os.environ, 'APPDATA': str(root), 'LOCALAPPDATA': str(args.subtitle_cache.resolve()),
                   'UAV_WHISPER_DIAGNOSTIC_INPUT': str(args.subtitle_input.resolve(strict=True)),
                   'UAV_WHISPER_DIAGNOSTIC_OUTPUT': str(output)}
            completed = subprocess.run([str(exe)], env=env, startupinfo=startup, timeout=120)
            diagnostic = json.loads(output.read_text(encoding='utf-8')) if output.exists() else {}
            subtitle_case = dict(exit_code=completed.returncode, diagnostic=diagnostic,
                                 scope='Actual frozen fast-profile ASR on synthetic speech; no GUI or transcript-quality measurement.')
            print(json.dumps(subtitle_case), flush=True)

    digest = hashlib.sha256()
    with exe.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    report = dict(artifact=exe.name, bytes=exe.stat().st_size, sha256=digest.hexdigest(), cases=cases,
                  subtitle=subtitle_case,
                  scope='Isolated profiles/queues; QML startup, configuration load, queue save and clean shutdown. No actual site/media downloads. Optional frozen ASR validation is reported separately.',
                  expected_workspace=expected_workspace,
                  release_status='Local validation build; not published. UAV-001 visual acceptance remains IN_PROGRESS.')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    assert all(case['exit_code'] == 0 and case['queue_saved'] and case['smoke_report'].get('ready')
               and not case['smoke_report'].get('errors')
               and case['smoke_report'].get('workspace') == expected_workspace
               and case['smoke_report'].get('language') == case['profile_language']
               and case['smoke_report'].get('initial_tab') == {'all': 0, 'browser': 0, 'watcher': 3}[expected_workspace]
               for case in cases), 'Executable smoke failed; inspect report'
    if subtitle_case:
        diagnostic = subtitle_case['diagnostic']
        assert (subtitle_case['exit_code'] == 0 and diagnostic.get('frozen')
                and diagnostic.get('actual_engine') == 'whisper'
                and diagnostic.get('cue_count', 0) > 0 and diagnostic.get('timing_monotonic')), 'Frozen ASR failed; inspect report'


if __name__ == '__main__':
    main()
