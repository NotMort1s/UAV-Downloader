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
        for language in ('en', 'zh', 'zh-Hans', 'ja'):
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
                                       env={**os.environ, 'APPDATA': str(root)}, startupinfo=startup)
            try:
                exit_code = process.wait(timeout=30)
                report = json.loads(smoke.read_text(encoding='utf-8')) if smoke.exists() else {}
            except subprocess.TimeoutExpired:
                # This process tree belongs to this invocation only.
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
                process.wait(timeout=5)
                exit_code, report = -1, dict(errors=['Executable startup/close timed out'])
            case = dict(profile_language=language, exit_code=exit_code, smoke_report=report,
                        queue_saved=queue.is_file(), elapsed_seconds=round(time.monotonic() - started, 2))
            cases.append(case)
            print(json.dumps(case), flush=True)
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
               and case['smoke_report'].get('initial_tab') == {'all': 0, 'browser': 1, 'watcher': 3}[expected_workspace]
               for case in cases), 'Executable smoke failed; inspect report'
    if subtitle_case:
        diagnostic = subtitle_case['diagnostic']
        assert (subtitle_case['exit_code'] == 0 and diagnostic.get('frozen')
                and diagnostic.get('actual_engine') == 'whisper'
                and diagnostic.get('cue_count', 0) > 0 and diagnostic.get('timing_monotonic')), 'Frozen ASR failed; inspect report'


if __name__ == '__main__':
    main()
