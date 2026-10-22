"""Exercise real OS ownership without GUI/download dependencies (also in WSL)."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'src'))
from uav_downloader.core.download_storage import DownloadStorage, ResourceBusyError, task_identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    (ROOT/'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ownership-os-', dir=ROOT/'build') as directory:
        destination = Path(directory)
        child_code = """from uav_downloader.core.download_storage import DownloadStorage,task_identity
import sys
s=DownloadStorage(sys.argv[1],task_identity('https://jable.tv/videos/a-001/','a-001','720'))
with s.session():
 s.bind_media({'playlist':'offline'})
 print('owned',flush=True)
 sys.stdin.readline()
"""
        process = subprocess.Popen([sys.executable,'-u','-c',child_code,directory],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
            env={**os.environ,'PYTHONPATH':str(ROOT/'src')},
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            assert process.stdout.readline().strip() == 'owned'
            rival = DownloadStorage(destination,task_identity('https://fs1.app/videos/a-001/','a-001','720'))
            try:
                with rival.session():
                    raise AssertionError('Competing process acquired the same cache')
            except ResourceBusyError:
                pass
            process.kill(); process.communicate(timeout=5)
            with rival.session():
                rival.bind_media({'playlist':'offline'})
                (rival.cache/'000000.mp4').write_bytes(b'controlled segment')
                rival.record_segment(0,'https://example.test/0.ts',b'controlled segment')
            assert rival.cleanup()
            assert not rival.cache.exists()
            assert list((destination/'.uav'/'l').glob('*.lock'))
        finally:
            if process.poll() is None:
                process.kill(); process.communicate(timeout=5)
    report = dict(passed=True, platform=sys.platform, python=sys.version.split()[0],
        checks=['actual process exclusion', 'OS releases ownership after process kill',
                'existing lock file can be reused', 'owned manifest/write/cleanup'],
        scope='OS locks and cache metadata only; no GUI, media, subtitles or full downloader runtime')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
