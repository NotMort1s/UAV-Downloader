"""Offline parity audit of the saved Qt migration and two upstream baselines.

This reports differences; it does not declare complete parity from passing tests.
No site, update server, subtitle model, or user profile is accessed. The GUI
checks load the production QML and services, with an enqueue recorder instead
of media downloads. Baseline methods execute unchanged ASTs on small stand-ins.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]


def source(path):
    return path.read_text(encoding="utf-8-sig")


def functions(path, class_name):
    tree = ast.parse(source(path))
    owner = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    return {n.name: n for n in owner.body if isinstance(n, ast.FunctionDef)}


def method_comparison(original, current, class_name):
    before, after = functions(original, class_name), functions(current, class_name)
    return dict(
        original_count=len(before), current_count=len(after),
        missing=sorted(before.keys() - after.keys()), added=sorted(after.keys() - before.keys()),
        changed=sorted(name for name in before.keys() & after.keys()
                       if ast.dump(before[name]) != ast.dump(after[name])),
        unchanged=sorted(name for name in before.keys() & after.keys()
                         if ast.dump(before[name]) == ast.dump(after[name])),
    )


def git(folder, *args):
    return subprocess.check_output(["git", "-C", str(folder), *args], text=True).strip()


def inventory(original, upstream):
    records = []
    for path in sorted((original / "src/uav_downloader").rglob("*.py")):
        relative = path.relative_to(original)
        current, latest = ROOT / relative, upstream / relative
        records.append(dict(
            file=relative.as_posix(),
            original_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            current_sha256=hashlib.sha256(current.read_bytes()).hexdigest() if current.exists() else None,
            upstream_sha256=hashlib.sha256(latest.read_bytes()).hexdigest() if latest.exists() else None,
            # Normalize line endings, which are not a functional difference.
            same_as_original=current.exists() and source(path) == source(current),
            upstream_changed=latest.exists() and source(path) != source(latest),
        ))
    comparisons = {}
    for old, new, cls in [("apps/browse.py", "core/task_queue.py", "DownloadManager"),
                          ("apps/watch.py", "core/watcher.py", "SmallToolWorker")]:
        comparisons[cls] = method_comparison(original / "src/uav_downloader" / old,
                                             ROOT / "src/uav_downloader" / new, cls)
    original_names = {item["file"] for item in records}
    added = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / "src/uav_downloader").rglob("*.py")
                   if path.relative_to(ROOT).as_posix() not in original_names)
    gui_methods = {}
    for relative, cls in [("apps/browse.py", "ModernApp"), ("apps/watch.py", "SmallToolApp"),
                          ("legacy/gui.py", "MainWindow")]:
        gui_methods[cls] = sorted(functions(original / "src/uav_downloader" / relative, cls))
    return dict(source_files=records, added_source_files=added, original_gui_methods=gui_methods,
                extracted_classes=comparisons,
                original_commit=git(original, "rev-parse", "HEAD"),
                upstream_commit=git(upstream, "rev-parse", "HEAD"),
                tested_commit=git(ROOT, "rev-parse", "HEAD"))


def offline_checks(original, directory):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    import shiboken6
    from uav_downloader import sites
    from uav_downloader.apps.watch_categories import SITES, find_target
    from uav_downloader.core import paths
    real_selector = paths.select_portable_state_dir
    paths.select_portable_state_dir = lambda unused: directory / "portable"
    try:
        from uav_downloader.core import config, watcher
    finally:
        paths.select_portable_state_dir = real_selector
    from uav_downloader.core.task_queue import DownloadManager
    from uav_downloader.core.task_service import TaskService
    from uav_downloader.core.watcher_service import WatcherService
    from uav_downloader.core.watcher_store import WatcherStore
    from uav_downloader.core.update_service import UpdateService
    from uav_downloader.i18n.locales import T, set_lang
    from uav_downloader.ui.qt.task_controller import TaskController
    from uav_downloader.ui.qt.browse_controller import BrowseController, ThumbnailProvider
    from uav_downloader.ui.qt.settings_controller import SettingsController
    from uav_downloader.ui.qt.i18n_controller import I18nController
    from uav_downloader.ui.qt.watcher_controller import WatcherController
    from uav_downloader.ui.qt.update_controller import UpdateController

    config._save_prefs(dict(lang="zh-Hans", theme="dark"))
    set_lang("zh-Hans")
    QQuickStyle.setStyle("Basic")
    app = QGuiApplication([])
    checks = []

    def record(identifier, expected, observed, evidence):
        checks.append(dict(id=identifier, expected=expected, observed=observed,
                           matches=expected == observed, evidence=evidence))

    def wait(predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        raise TimeoutError("GUI audit did not reach its expected state")

    # Real configuration, storage, command thread, and Qt model; only worker
    # start is recorded, so an auto-start regression never contacts a site.
    class RecordedWorker(watcher.SmallToolWorker):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.monitor_starts = 0

        def start_monitoring(self):
            self.monitor_starts += 1
            return True

    watch_dir = directory / "watch"
    target = find_target("JableTV", next(iter(SITES["JableTV"]["groups"][0]["targets"]))["id"])
    cfg = WatcherStore(watch_dir).update_config(dict(
        output_folder=str(directory / "media"), baseline_date="2026-01-01",
        selected_targets=[dict(site="JableTV", id=target["id"], category=target["name"])],
    ))
    service = WatcherService(watch_dir, worker_factory=RecordedWorker)
    watch_controller = WatcherController(watch_dir, service=service)
    wait(lambda: not watch_controller.busy)
    until = time.monotonic() + 0.5
    while time.monotonic() < until:
        app.processEvents()
        time.sleep(0.01)
    old_init = functions(original / "src/uav_downloader/apps/watch.py", "SmallToolApp")["__init__"]
    baseline_has_callback = any(isinstance(n, ast.Attribute) and n.attr == "_auto_start_worker"
                                for n in ast.walk(old_init))
    assert baseline_has_callback and cfg["selected_targets"] and cfg["output_folder"]
    record("FP-001-watcher-autostart", 1, service.worker.monitor_starts,
           "Original startup schedules _auto_start_worker for this saved configuration; Qt loaded it.")
    watch_controller.close().result(3)
    watch_controller.abandon()

    manager = DownloadManager()
    enqueued = []
    manager.enqueue = lambda url, dest: enqueued.append((url, dest))
    tasks = TaskService(str(directory / "queue.csv"), manager=manager)
    controller = TaskController(str(directory / "queue.csv"), service=tasks)
    browser = BrowseController(controller, fetcher=lambda *args: dict(base="", categories=[], videos=[]))
    settings = SettingsController(tasks)
    inactive_watcher = WatcherController(directory / "disabled-watch", enabled=False)
    updates = UpdateController(service=UpdateService(checker=lambda: dict(version="3.1.4", assets={})))
    i18n = I18nController(settings)
    engine = QQmlApplicationEngine()
    errors = []
    engine.warnings.connect(lambda values: errors.extend(str(value) for value in values))
    engine.setInitialProperties(dict(workspaceMode="browser", needsLanguageChoice=False))
    objects = dict(controller=controller, tasks=controller.model, browser=browser, videos=browser.model,
                   settings=settings, watcher=inactive_watcher, watchTargets=inactive_watcher.targets,
                   i18n=i18n, updates=updates, initialDestination=str(directory / "media"))
    for key, value in objects.items():
        engine.rootContext().setContextProperty(key, value)
    engine.addImageProvider("thumbnails", ThumbnailProvider())
    engine.load(QUrl.fromLocalFile(str(ROOT / "src/uav_downloader/ui/qt/Tasks.qml")))
    assert engine.rootObjects(), "Production QML failed to load"
    window = engine.rootObjects()[0]
    wait(lambda: controller.ready and settings.cloudflare and not settings.busy)

    def visual_items(item):
        yield item
        for child in item.childItems():
            yield from visual_items(child)

    def click(label):
        for item in visual_items(window.contentItem()):
            if item.property("text") == label and hasattr(item, "clicked") and item.isVisible():
                item.clicked.emit()
                app.processEvents()
                return
        raise AssertionError("Audit button was not found: " + label)

    from PySide6.QtCore import QObject
    window.findChild(QObject, "workspaceTabs").setProperty("currentIndex", window.property("tasksTabIndex"))
    typed_url = "https://jable.tv/videos/test-001/"
    window.findChild(QObject, "urlInput").setProperty("text", typed_url)
    old_download_all = functions(original / "src/uav_downloader/apps/browse.py", "ModernApp")["_download_all"]
    old_namespace = dict(M3U8Sites=sites, T=T, threading=__import__("threading"))
    exec(compile(ast.fix_missing_locations(ast.Module(body=[old_download_all], type_ignores=[])),
                 "original-download-all", "exec"), old_namespace)
    original_enqueued = []
    stand_in = SimpleNamespace(
        _dl_url_var=SimpleNamespace(get=lambda: typed_url, set=lambda value: None),
        _dest_var=SimpleNamespace(get=lambda: str(directory / "media")),
        _dlmgr=SimpleNamespace(add_item=lambda *args, **kwargs: None,
                              enqueue=lambda *args: original_enqueued.append(args), get_items=lambda: []),
    )
    old_namespace["_download_all"](stand_in)
    assert len(original_enqueued) == 1
    click(T("download_all_btn"))
    tasks.submit("save").result(3)  # Ordered after the button's command.
    record("FP-002-download-all-input", 1, len(enqueued),
           "Clicked the production Download All button with a valid URL and an empty saved queue.")
    click(i18n.strings["qt_theme"])
    wait(lambda: not settings.busy)
    record("FP-003-theme-persistence", "system", config.get_theme(),
           "Production theme button persisted system mode; window.dark=" + str(window.property("dark")) + ".")

    unsupported = "https://example.test/unsupported"
    old_method = functions(original / "src/uav_downloader/apps/browse.py", "ModernApp")["_download_url"]
    exec(compile(ast.fix_missing_locations(ast.Module(body=[old_method], type_ignores=[])),
                 "original-download-url", "exec"), old_namespace)
    original_items = []
    stand_in._dl_url_var = SimpleNamespace(get=lambda: unsupported, set=lambda value: None)
    stand_in._dlmgr.add_item = lambda *args, **kwargs: original_items.append(args)
    stand_in._status_lbl = SimpleNamespace(configure=lambda **kwargs: None)
    stand_in._is_listing_url = lambda value: False
    old_namespace["_download_url"](stand_in)
    assert not original_items
    before_unsupported = len(manager.get_items())
    try:
        tasks.submit("enqueue", unsupported, str(directory / "media")).result(3)
    except ValueError:
        pass  # Correct rejection creates no queue row.
    record("FP-004-unsupported-input", 0, len(manager.get_items()) - before_unsupported,
           "Original and current Qt reject unsupported URLs before creating a queue row.")

    from uav_downloader.core.video_identity import normalize_version_preference
    record("NEW-all-version-mode", "all", normalize_version_preference("all"),
           "Runtime normalization; upstream 3.2.1 accepts all while the snapshot changes it to the default.")
    record("NEW-local-video-subtitles", True, hasattr(manager, "enqueue_local_subtitles"),
           "Actual DownloadManager instance capability.")
    record("NEW-slow-requeue", True, hasattr(config, "get_slow_requeue_kbps"),
           "Runtime configuration capability; upstream also requires a watchdog and restart protections.")
    record("WATCH-target-catalog", sum(len(g["targets"]) for site in SITES.values() for g in site["groups"]),
           inactive_watcher.model.rowCount(), "All four sites' target rows are present in the Qt model.")
    counts = {site: sum(row["site"] == site for row in inactive_watcher.model.rows) for site in SITES}
    record("WATCH-targets-by-site", dict(JableTV=129, MissAV=102, SupJav=10, Hanime1=272), counts,
           "Original documented catalog sizes; watch_categories.py is unchanged from the baseline.")
    record("QML-load-warnings", [], errors, "Loaded and exercised the production Browser QML.")

    controller.timer.stop()
    settings.abandon()
    browser.close()
    inactive_watcher.abandon()
    updates.close()
    tasks.close().result(3)
    tasks.abandon()
    window.close()
    shiboken6.delete(engine)
    app.processEvents()
    # Retain object wrappers until after the QML engine has been destroyed.
    assert objects
    return checks


def reference_checks(upstream, output_directory, scratch_root):
    """Run byte-identical upstream tests against this source, never its conftest.

    These are compatibility signals: an internal API/patch target change can
    fail a reference test without proving the corresponding user flow is lost.
    The report must also use the independent GUI/source evidence.
    """
    suites = ["test_local_subtitles", "test_slow_requeue", "test_supjav", "test_cf_override",
              "test_storage_failures", "test_watcher_scan_limits", "test_watcher_storage_safety"]
    results = []
    with tempfile.TemporaryDirectory(prefix="reference-", dir=scratch_root) as name:
        folder = Path(name)
        tests = folder / "reference-tests"
        tests.mkdir()
        for suite in suites:
            original = upstream / "tests" / (suite + ".py")
            copied = tests / original.name
            copied.write_bytes(original.read_bytes())
            profile = folder / suite
            (profile / "temp").mkdir(parents=True)
            env = os.environ.copy()
            env.update(APPDATA=str(profile / "profile"), LOCALAPPDATA=str(profile / "local"),
                       TEMP=str(profile / "temp"), TMP=str(profile / "temp"),
                       PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8")
            log, junit = output_directory / ("reference-" + suite + ".txt"), profile / "result.xml"
            guard = (
                "import os,pathlib,sys,pytest; import uav_downloader; "
                "from uav_downloader.core import paths; "
                "paths.select_portable_state_dir=lambda unused: pathlib.Path(os.environ['APPDATA'])/'portable'; "
                "print('TARGET:',uav_downloader.__file__,flush=True); "
                "assert pathlib.Path(uav_downloader.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[1]).resolve()); "
                "raise SystemExit(pytest.main(sys.argv[2:]))"
            )
            command = [sys.executable, "-c", guard, str(ROOT / "src"), "-c", str(ROOT / "pyproject.toml"),
                       str(copied), "--confcutdir", str(tests), "--import-mode=importlib", "-q", "--timeout=20",
                       "--tb=short", "--basetemp", str(profile / "tests"), "--junitxml", str(junit)]
            with log.open("w", encoding="utf-8") as stream:
                completed = subprocess.run(command, cwd=ROOT, env=env, stdout=stream,
                                           stderr=subprocess.STDOUT, timeout=120)
            counts = dict(tests=0, failures=0, errors=0, skipped=0)
            if junit.exists():
                for node in ET.parse(junit).getroot().findall("testsuite"):
                    for field in counts:
                        counts[field] += int(node.get(field, 0))
            results.append(dict(suite=suite, test_sha256=hashlib.sha256(copied.read_bytes()).hexdigest(),
                                target="saved Qt source", provenance_guard=True,
                                exit_code=completed.returncode, counts=counts, log=log.name))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-root", type=Path, required=True)
    parser.add_argument("--upstream-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reference-tests", action="store_true",
                        help="Run selected upstream 3.2.1 contracts with an import provenance guard")
    parser.add_argument("--baseline-only", action="store_true", help="Check v3.1.4 parity; defer v3.2.1 capabilities")
    parser.add_argument("--require-restored", action="store_true", help="Exit nonzero if any selected offline parity check fails")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "src"))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    scratch_root = ROOT / "build/parity-audit"
    scratch_root.mkdir(parents=True, exist_ok=True)
    # A new task-owned directory avoids the inaccessible shared pytest/temp
    # directories on this machine and never reads a user's existing settings.
    with tempfile.TemporaryDirectory(prefix="gui-", dir=scratch_root) as name:
        directory = Path(name)
        os.environ["APPDATA"] = str(directory / "profile")
        result = inventory(args.original_root, args.upstream_root)
        result["checks"] = offline_checks(args.original_root, directory)
        if args.baseline_only:
            result["checks"] = [item for item in result["checks"] if not item["id"].startswith("NEW-")]
        if args.reference_tests:
            result["upstream_reference_tests"] = reference_checks(args.upstream_root, args.output.parent, scratch_root)
        result["offline_checks_all_match"] = all(item["matches"] for item in result["checks"])
        result["complete_parity_certified"] = False  # Static and live/manual items also require acceptance.
        result["scope"] = "Offline source, AST and production-QML checks; no physical tearing or live-site claim."
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(dict(checks=len(result["checks"]),
                              mismatches=[item["id"] for item in result["checks"] if not item["matches"]]),
                         ensure_ascii=False))
    return int(args.require_restored and not result["offline_checks_all_match"])


if __name__ == "__main__":
    raise SystemExit(main())
