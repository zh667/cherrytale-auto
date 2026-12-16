"""Where the program's files live, in one place.

Two kinds of files:

* **Program files** (read-only): the rule / catalog JSON in ``configs/``. From source they are in
  the repository; in the packaged build they sit next to the exe.
* **User data** (written while running): ``logs/``, ``local_captures/`` and the user's settings
  ``configs/user_settings.local.json``. They go into the *data folder*:

  - from source: the repository root (unchanged from before);
  - packaged: the folder of the exe, so unzipping is installing and deleting the folder removes
    everything; if that folder cannot be written (e.g. under Program Files) the data goes to
    ``%LOCALAPPDATA%\\CherryTaleAuto`` instead.

``CHERRYTALE_DATA_DIR`` overrides the data folder (tests, portable setups).

Standard library only: every layer may import this module.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_FOLDER_NAME = "CherryTaleAuto"
DATA_DIR_ENV = "CHERRYTALE_DATA_DIR"
SETTINGS_FILE_NAME = "user_settings.local.json"

_data_dir_cache: Path | None = None
_data_dir_is_fallback = False


def is_packaged() -> bool:
    """True when running from the packaged exe (PyInstaller sets ``sys.frozen``)."""
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    """The program folder: the exe's folder when packaged, the repository root from source."""
    if is_packaged():
        return Path(sys.executable).resolve().parent
    # .../src/cherrytale_auto/app_paths.py -> parents[2] is the repository root
    return Path(__file__).resolve().parents[2]


def configs_dir() -> Path:
    """Folder of the shipped rule and catalog JSON files."""
    shipped = install_dir() / "configs"
    if shipped.is_dir() or is_packaged():
        return shipped
    cwd = Path.cwd() / "configs"  # running from an unusual layout: try the working directory
    return cwd if cwd.is_dir() else shipped


def _local_appdata_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_FOLDER_NAME


def is_writable_dir(path: Path) -> bool:
    """Can we create files in ``path``? (Checked by really writing one: folder ACLs and
    'Program Files' virtualisation make permission bits unreliable on Windows.)

    Not ``tempfile``: on Windows it takes "access denied" for a name clash and retries 10 000
    names, which hung the packaged exe for minutes in a folder without write permission."""
    probe = path / f".write_test_{os.getpid()}"
    try:
        path.mkdir(parents=True, exist_ok=True)
        with open(probe, "wb") as fh:
            fh.write(b"ok")
        probe.unlink()
        return True
    except OSError:
        return False


def data_dir() -> Path:
    """Folder for logs, captures and the user's settings (created if missing)."""
    global _data_dir_cache, _data_dir_is_fallback
    if _data_dir_cache is not None:
        return _data_dir_cache
    override = os.environ.get(DATA_DIR_ENV, "").strip()
    if override:
        chosen, fallback = Path(override), False
    else:
        chosen, fallback = install_dir(), False
        if not is_writable_dir(chosen):
            chosen, fallback = _local_appdata_dir(), True
    chosen.mkdir(parents=True, exist_ok=True)
    _data_dir_cache, _data_dir_is_fallback = chosen, fallback
    return chosen


def data_dir_is_fallback() -> bool:
    """True when the program folder was not writable and data went to %LOCALAPPDATA%."""
    data_dir()
    return _data_dir_is_fallback


def logs_dir() -> Path:
    return data_dir() / "logs"


def captures_dir() -> Path:
    return data_dir() / "local_captures"


def user_settings_path() -> Path:
    return data_dir() / "configs" / SETTINGS_FILE_NAME


def advent_events_path() -> Path:
    """降临 期间活动 cards the last runs saw (shown on the 活动 page)."""
    return data_dir() / "configs" / "advent_events.local.json"


def reset_cache() -> None:
    """Forget the chosen data folder (tests change the environment between cases)."""
    global _data_dir_cache, _data_dir_is_fallback
    _data_dir_cache, _data_dir_is_fallback = None, False
