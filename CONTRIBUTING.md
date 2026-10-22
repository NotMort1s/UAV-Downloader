# Contributing to UAV Downloader

Thank you for improving the project. Bug reports that include a reproducible
URL and precise application version are especially valuable because supported
sites and CDNs can change independently of the application.

## Development setup

Use Python 3.12 or newer; release builds use Python 3.12.10. This matches the
minimum Python version supported by the pinned NumPy dependency.

```bash
git clone https://github.com/Alos21750/UAV-Downloader.git
cd UAV-Downloader
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest tests -q
```

Browser and Watcher now use PySide6 6.10.2 / Qt Quick; install the pinned
`requirements.txt` before starting either desktop entry point. The headless
CLI and Docker remain independent of Qt. The legacy Tk modules remain available
for comparison and regression tests.

On macOS or Linux, activate the virtual environment with
`source .venv/bin/activate`. Install Tk through the operating system if you
need to run the legacy comparison or its tests.

## Pull requests

For tracked repair work, start with the
[known issues and agent repair tasks](docs/known-issues/README.md).
Each task includes reproduction steps, dependencies, and acceptance criteria.
Update both the task and its index with actual validation results when working
on one of these issues; a written plan alone does not resolve an issue.

- Keep site-specific parsing in `src/uav_downloader/sites`.
- Put shared configuration, network, update, and migration behavior in `core`.
- Add regression tests for crawler changes and user-visible bug fixes.
- Preserve public CLI options, state migration, and v2 release aliases unless
  a documented major-version decision explicitly replaces them.
- Never commit API keys, cookies, proxy credentials, downloaded videos, model
  packs, or personally identifying logs.
- Run the full test suite before requesting review.

Windows executable releases are created only by the pinned GitHub Actions
workflow. Do not attach locally built executables to project releases.
