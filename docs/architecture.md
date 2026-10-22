# Architecture and source layout

UAV Downloader uses a `src` layout so runtime packages, build
files, documentation, and tests have explicit boundaries.

```text
src/uav_downloader/
  apps/          UAV Browser/Watcher plus Tk-independent download workflow helpers
  cli/           UAV Downloader CLI and command-line argument handling
  core/          configuration, paths, migration, SSL, updater, crash logging
  entrypoints/   Windows and installed application entrypoints
  i18n/          application strings and site labels
  legacy/        supported fallback UI kept outside the primary applications
  sites/         shared crawler contract and per-site implementations
  subtitles/     recognition, translation, LLM, settings, and provenance
  ui/            shared theme and settings components
packaging/windows/
  PyInstaller specifications and Windows version resources
scripts/
  deterministic build and repository-maintenance automation
tools/
  manual development and screenshot utilities
tests/
  unit, integration, regression, packaging, and migration contracts
docs/
  user and contributor documentation plus visual assets
```

## Public entrypoints

- `uav-browser` → `uav_downloader.entrypoints.browse:main`
- `uav-watcher` → `uav_downloader.entrypoints.watch:main`
- `uav-downloader-cli` → `uav_downloader.cli.headless:main`

Both Windows entrypoints install shared runtime guards before importing GUI or
subtitle dependencies. This keeps SSL certificate setup, crash reporting, and
the frozen translation diagnostic consistent.

## Desktop rendering and command boundary

The Browser and Watcher entrypoints now launch the shared Qt Quick workspace
in `apps/qt_tasks.py`, with separate Browser and Watcher views in `ui/qt`.
PySide6 6.10.2 connects the Python controllers to Qt's native rendering runtime.
The Python site parsers, downloader and subtitle pipelines remain shared with
the headless CLI; the CLI does not import a GUI framework.

`core/task_service.py` serializes queue and preference commands in the
background. The GUI reads immutable task snapshots and publishes changes to a
virtualized list model. CSV persistence uses `core/queue_store.py` for ordered,
atomic background writes. `core/watcher_service.py` owns monitoring commands
and the existing worker; `core/watcher_store.py` stores configuration and seen
records in an explicit directory. Shutdown waits for command/save barriers,
and a failed save is surfaced for retry or an explicit discard.

Browser retains the migrated product download queue. Watcher uses its own
`.uav-watcher` state and a separate settings-command queue, and does not load
or save Browser's download queue. The old Tk implementations in `apps/browse.py`
and `apps/watch.py` remain for comparison and compatibility imports; they are
excluded from the new Windows GUI bundles.

The Windows specifications share `packaging/windows/qt_runtime.py` and a
restricted QML hook. CI verifies each executable's four-language startup,
configuration/queue loading, QML warnings and normal shutdown before uploading
artifacts. See the [UAV-001 migration and acceptance record](./known-issues/UAV-001-qt-evaluation.md)
for measurements and the remaining physical-display checks.

The thirteen v3.1.4 operation gaps identified in the
[functional parity audit](./functional-parity-2026-10-14.zh-CN.md) have been restored
in Qt, including the classic interface's file import and selection actions.
The [restoration record](./v3.1.4-feature-restoration-2026-10-14.zh-CN.md) describes
behavioral checks and their limits. The v3.2.1 business changes are now integrated
into the shared core, including local subtitle-only tasks, guarded slow-transfer
requeue, source parsing, storage-failure protection and all-version Watcher scans.
The [integration record](./v3.2.1-integration-2026-10-14.zh-CN.md) covers UAV-012 and
the preserved Qt lifecycle. Physical-display acceptance remains part of UAV-001.

## Site boundary

`uav_downloader.sites` owns the current registry and exposes canonical
`validate_url` and `create_site` functions. Misspelled v2 aliases remain only
as compatibility shims. Each supported site implementation shares the crawler
contract, quality preference, proxy settings, naming rules, and download
worker limits.

## Persistence boundary

New user data belongs under `UAV Downloader`; legacy locations are
read only as migration sources. Migration is copy-only, skips links, never
deletes old data, and never overwrites a file already present at the new
location.

The Browser keeps its backward-compatible CSV queue, with additive metadata
columns and tolerant migration for older files. `apps/downloads.py` owns the
Tk-independent import/export, filtering, storage preflight, error taxonomy,
schedule calculation, site/code identity, and ETA formatting. The GUI remains
responsible only for presentation and user confirmation. Queue rows have a
stable job ID for diagnostics and future migrations; duplicate URLs are merged
intentionally and reported to the user instead of silently disappearing.

## Release boundary

Windows release bytes are produced by pinned CI and then verified as the same
bytes through artifact download, release upload, checksums, and attestations.
Canonical v3 assets and legacy aliases are both generated from that one build.
