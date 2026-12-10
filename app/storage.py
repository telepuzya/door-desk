import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    idem_key TEXT,
    channel TEXT NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL,
    stage TEXT NOT NULL,
    result_json TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS leads_idem ON leads(owner, idem_key) WHERE idem_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS leads_owner_created ON leads(owner, created_at);
CREATE TABLE IF NOT EXISTS budget (
    day TEXT PRIMARY KEY,
    usd REAL NOT NULL
);
"""


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())


class Storage:
    def __init__(self, path: str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def ping(self) -> bool:
        try:
            with self._lock:
                self._conn.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False

    def create_lead(self, lead_id: str, owner: str, channel: str, text: str, idem_key: str | None) -> None:
        stamp = now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO leads (id, owner, idem_key, channel, text, status, stage, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 'queued', 'queued', ?, ?)",
                (lead_id, owner, idem_key, channel, text, stamp, stamp))
            self._conn.commit()

    def find_by_idem(self, owner: str, idem_key: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT id FROM leads WHERE owner = ? AND idem_key = ?", (owner, idem_key)).fetchone()
        return row["id"] if row else None

    def get_lead(self, lead_id: str, owner: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM leads WHERE id = ? AND owner = ?", (lead_id, owner)).fetchone()
        return self._row(row)

    def list_leads(self, owner: str, limit: int = 20) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM leads WHERE owner = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                                      (owner, limit)).fetchall()
        return [self._row(r) for r in rows]

    def update(self, lead_id: str, *, expect_status: tuple[str, ...] | None = None, **fields) -> bool:
        allowed = {"status", "stage", "result_json", "error_json"}
        sets = []
        values = []
        for key, value in fields.items():
            if key not in allowed:
                raise ValueError(key)
            sets.append(f"{key} = ?")
            values.append(value)
        sets.append("updated_at = ?")
        values.append(now_iso())
        sql = f"UPDATE leads SET {', '.join(sets)} WHERE id = ?"
        values.append(lead_id)
        if expect_status:
            sql += f" AND status IN ({','.join('?' * len(expect_status))})"
            values.extend(expect_status)
        with self._lock:
            cursor = self._conn.execute(sql, values)
            self._conn.commit()
            return cursor.rowcount > 0

    def fail_unfinished(self, error: dict) -> int:
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE leads SET status = 'failed', stage = 'interrupted', error_json = ?, updated_at = ? "
                "WHERE status IN ('queued', 'running')",
                (json.dumps(error, ensure_ascii=False), now_iso()))
            self._conn.commit()
            return cursor.rowcount

    def budget_get(self, day: str) -> float:
        with self._lock:
            row = self._conn.execute("SELECT usd FROM budget WHERE day = ?", (day,)).fetchone()
        return float(row["usd"]) if row else 0.0

    def budget_add(self, day: str, usd: float) -> float:
        with self._lock:
            self._conn.execute(
                "INSERT INTO budget (day, usd) VALUES (?, ?) ON CONFLICT(day) DO UPDATE SET usd = usd + excluded.usd",
                (day, usd))
            self._conn.commit()
            row = self._conn.execute("SELECT usd FROM budget WHERE day = ?", (day,)).fetchone()
        return float(row["usd"])

    @staticmethod
    def _row(row) -> dict | None:
        if row is None:
            return None
        data = dict(row)
        data["result"] = json.loads(data.pop("result_json")) if data.get("result_json") else None
        data["error"] = json.loads(data.pop("error_json")) if data.get("error_json") else None
        return data
