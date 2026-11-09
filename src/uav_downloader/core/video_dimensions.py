"""Read dimensions from the first video track of a published local file."""
import os
import re
import subprocess
import time


def read_video_dimensions(path, stop):
    from uav_downloader.sites.base import locate_ffmpeg, _no_window_kwargs

    stop.check()
    ffmpeg = locate_ffmpeg()
    stop.check()
    if not ffmpeg:
        return 0, 0

    # The bundled FFmpeg also works on installations without ffprobe.
    # Mapping V excludes attached cover art. Copying a packet needs no decoder.
    command = [
        ffmpeg, '-nostdin', '-hide_banner', '-v', 'info',
        '-protocol_whitelist', 'file', '-probesize', '5000000',
        '-i', os.path.abspath(path), '-map', '0:V:0', '-c:v', 'copy',
        '-frames:v', '1', '-f', 'null', '-',
    ]
    deadline = time.monotonic() + 4
    try:
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, **_no_window_kwargs()) as process:
            try:
                while time.monotonic() < deadline:
                    stop.check()
                    try:
                        _, diagnostic = process.communicate(timeout=0.1)
                    except subprocess.TimeoutExpired:
                        continue
                    if process.returncode != 0:
                        break
                    output = diagnostic.partition(b'Output #0')[2]
                    match = re.search(rb'(?m)^ *Stream #0:[^\r\n]*Video:[^\r\n]*?\b([1-9]\d{0,4})x([1-9]\d{0,4})\b', output)
                    if match:
                        return int(match[1]), int(match[2])
                    break
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
    except OSError:
        pass
    return 0, 0
