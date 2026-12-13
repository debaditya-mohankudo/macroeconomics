"""
Connection helper for mcp_tool_log.db, which now holds only the
classifier_decisions calibration table (see schema/mcp_tool_log_schema.sql).

Generic per-call tool auditing is deliberately not done here: the claude-hooks
PostToolUse log already records every tool call.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from stock_tracker.utils import home

DEFAULT_TOOL_LOG_DB = home.data_path("mcp_tool_log.db")
TOOL_LOG_SCHEMA_PATH = Path(__file__).resolve().parent.parent.parent / "schema" / "mcp_tool_log_schema.sql"


def init_tool_log_db(db_path: str = DEFAULT_TOOL_LOG_DB) -> sqlite3.Connection:
    db_path = os.path.expanduser(db_path)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    db = sqlite3.connect(db_path)
    db.executescript(TOOL_LOG_SCHEMA_PATH.read_text())
    db.commit()
    return db
