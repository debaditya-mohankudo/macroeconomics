"""Where the tracker keeps its configs and data.

STOCK_TRACKER_HOME unset: configs in stock_tracker/configs, DBs in
~/project-companion/data. Set: everything the tracker writes, and its configs,
are under that directory (configs/, data/, backup/), and a config's own
`db_path` is mapped to data/<file name>.

The modules that use this read it at import time, so set it before the process
starts. Importing with it set creates the directories and, if there is no
config yet, copies example.json in.

CLI: python -m stock_tracker.utils.home  (prints the config directory)
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

REPO_CONFIG_DIR = Path(__file__).resolve().parent.parent / "configs"
DEFAULT_DATA_DIR = "~/project-companion/data"


def home() -> Path | None:
    value = os.environ.get("STOCK_TRACKER_HOME")
    return Path(value).expanduser().resolve() if value else None


def config_dir() -> Path:
    root = home()
    return root / "configs" if root else REPO_CONFIG_DIR


def data_path(name: str) -> str:
    """Path of a data file; unexpanded (`~/...`) when the variable is unset."""
    root = home()
    return str(root / "data" / name) if root else f"{DEFAULT_DATA_DIR}/{name}"


def db_path_for(config_db_path: str) -> str:
    """A stock config's `db_path`, moved under the home directory when one is set."""
    return data_path(Path(config_db_path).name) if home() else config_db_path


def init_home() -> None:
    root = home()
    if not root:
        return
    (root / "data").mkdir(parents=True, exist_ok=True)
    (root / "backup").mkdir(exist_ok=True)  # make_backup will not create it
    configs = config_dir()
    configs.mkdir(exist_ok=True)
    if not any(configs.glob("*.json")):
        shutil.copy(REPO_CONFIG_DIR / "example.json", configs / "example.json")


init_home()


if __name__ == "__main__":
    print(config_dir())
