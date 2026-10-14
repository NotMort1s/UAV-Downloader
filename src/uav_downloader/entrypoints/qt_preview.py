"""Separate executable for evaluating the Qt migration without replacing Browser."""
import multiprocessing
import sys

if __name__ == '__main__':
    multiprocessing.freeze_support()


def main():
    from uav_downloader.core.bootstrap import install_runtime_guards
    install_runtime_guards()
    from uav_downloader.core.paths import product_data_dir
    from uav_downloader.apps.qt_tasks import main as run
    args = sys.argv[1:]
    if not any(value == '--queue' or value.startswith('--queue=') for value in args):
        args = ['--queue', str(product_data_dir() / 'qt-preview' / 'queue.csv'), *args]
    return run(args)


if __name__ == '__main__':
    raise SystemExit(main())
