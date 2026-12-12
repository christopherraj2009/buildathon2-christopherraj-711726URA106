"""Flask REST API & SQLite persistence server for Neon Void Arcade."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from flask import Flask, jsonify, request

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.config import DEFAULT_CONFIG, sanitize_config

DEFAULT_DB_PATH = ROOT_DIR / "data" / "arcade.db"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    """Create database tables and seed default config/telemetry if empty."""
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player_name TEXT NOT NULL,
                score INTEGER NOT NULL,
                level_reached INTEGER NOT NULL DEFAULT 1,
                orbs_collected INTEGER NOT NULL DEFAULT 0,
                duration_sec REAL NOT NULL DEFAULT 0.0,
                difficulty TEXT NOT NULL DEFAULT 'arcade',
                source TEXT NOT NULL DEFAULT 'pygame',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS kv_store (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        existing_cfg = conn.execute(
            "SELECT value FROM kv_store WHERE key = 'config'"
        ).fetchone()
        if not existing_cfg:
            conn.execute(
                "INSERT INTO kv_store (key, value, updated_at) VALUES (?, ?, ?)",
                ("config", json.dumps(DEFAULT_CONFIG), _utc_now()),
            )
        existing_tel = conn.execute(
            "SELECT value FROM kv_store WHERE key = 'telemetry'"
        ).fetchone()
        if not existing_tel:
            default_tel = {
                "status": "idle",
                "player_name": DEFAULT_CONFIG["player_name"],
                "score": 0,
                "lives": DEFAULT_CONFIG["starting_lives"],
                "level": 1,
                "combo": 1,
                "orbs": 0,
                "updated_at": _utc_now(),
            }
            conn.execute(
                "INSERT INTO kv_store (key, value, updated_at) VALUES (?, ?, ?)",
                ("telemetry", json.dumps(default_tel), _utc_now()),
            )
        conn.commit()


def create_app(db_path: str | Path | None = None) -> Flask:
    """Create and configure the Flask application."""
    resolved_db = Path(
        db_path or os.environ.get("ARCADE_DB_PATH") or DEFAULT_DB_PATH
    )
    init_db(resolved_db)

    app = Flask(__name__)
    app.config["DB_PATH"] = resolved_db

    def get_kv(key: str, fallback: dict[str, Any]) -> dict[str, Any]:
        with _connect(resolved_db) as conn:
            row = conn.execute(
                "SELECT value FROM kv_store WHERE key = ?", (key,)
            ).fetchone()
        if not row:
            return dict(fallback)
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return dict(fallback)

    def set_kv(key: str, value: dict[str, Any]) -> None:
        with _connect(resolved_db) as conn:
            conn.execute(
                """
                INSERT INTO kv_store (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), _utc_now()),
            )
            conn.commit()

    @app.get("/api/health")
    def health() -> Any:
        return jsonify({"status": "ok", "service": "neon-void-arcade-api", "time": _utc_now()})

    @app.get("/api/config")
    def get_config() -> Any:
        cfg = sanitize_config(get_kv("config", DEFAULT_CONFIG))
        return jsonify(cfg)

    @app.post("/api/config")
    def update_config() -> Any:
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"error": "JSON object required"}), 400
        current = get_kv("config", DEFAULT_CONFIG)
        updated = sanitize_config(payload, base=current)
        set_kv("config", updated)
        return jsonify(updated)

    @app.get("/api/scores")
    def list_scores() -> Any:
        limit = request.args.get("limit", default=25, type=int)
        limit = max(1, min(200, limit))
        difficulty = request.args.get("difficulty")

        query = "SELECT * FROM scores"
        params: list[Any] = []
        if difficulty and difficulty != "all":
            query += " WHERE difficulty = ?"
            params.append(difficulty)
        query += " ORDER BY score DESC, created_at DESC LIMIT ?"
        params.append(limit)

        with _connect(resolved_db) as conn:
            rows = conn.execute(query, params).fetchall()
        return jsonify([dict(r) for r in rows])

    @app.post("/api/scores")
    def submit_score() -> Any:
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"error": "JSON object required"}), 400

        player_name = str(payload.get("player_name", "Pilot-01")).strip()[:24] or "Pilot-01"
        try:
            score = max(0, int(payload.get("score", 0)))
            level_reached = max(1, int(payload.get("level_reached", 1)))
            orbs_collected = max(0, int(payload.get("orbs_collected", 0)))
            duration_sec = max(0.0, float(payload.get("duration_sec", 0.0)))
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid numeric score fields"}), 400

        difficulty = str(payload.get("difficulty", "arcade"))
        source = str(payload.get("source", "pygame"))[:16] or "pygame"
        created_at = _utc_now()

        with _connect(resolved_db) as conn:
            cur = conn.execute(
                """
                INSERT INTO scores (
                    player_name, score, level_reached, orbs_collected,
                    duration_sec, difficulty, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    player_name,
                    score,
                    level_reached,
                    orbs_collected,
                    round(duration_sec, 2),
                    difficulty,
                    source,
                    created_at,
                ),
            )
            conn.commit()
            row_id = cur.lastrowid
            saved = conn.execute(
                "SELECT * FROM scores WHERE id = ?", (row_id,)
            ).fetchone()

        return jsonify(dict(saved)), 201

    @app.delete("/api/scores")
    def clear_scores() -> Any:
        with _connect(resolved_db) as conn:
            conn.execute("DELETE FROM scores")
            conn.commit()
        return jsonify({"deleted": True})

    @app.get("/api/stats")
    def get_stats() -> Any:
        with _connect(resolved_db) as conn:
            agg = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_games,
                    COALESCE(MAX(score), 0) AS top_score,
                    COALESCE(ROUND(AVG(score), 1), 0) AS avg_score,
                    COALESCE(SUM(orbs_collected), 0) AS total_orbs,
                    COALESCE(MAX(level_reached), 1) AS max_level
                FROM scores
                """
            ).fetchone()
            by_diff = conn.execute(
                """
                SELECT difficulty, COUNT(*) AS games, MAX(score) AS best_score
                FROM scores
                GROUP BY difficulty
                """
            ).fetchall()
            recent = conn.execute(
                "SELECT id, player_name, score, level_reached, difficulty, created_at "
                "FROM scores ORDER BY id DESC LIMIT 20"
            ).fetchall()

        return jsonify(
            {
                "summary": dict(agg),
                "by_difficulty": [dict(r) for r in by_diff],
                "recent": [dict(r) for r in reversed(recent)],
            }
        )

    @app.get("/api/telemetry")
    def get_telemetry() -> Any:
        tel = get_kv(
            "telemetry",
            {
                "status": "idle",
                "player_name": DEFAULT_CONFIG["player_name"],
                "score": 0,
                "lives": 3,
                "level": 1,
                "combo": 1,
                "orbs": 0,
                "updated_at": _utc_now(),
            },
        )
        return jsonify(tel)

    @app.post("/api/telemetry")
    def update_telemetry() -> Any:
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"error": "JSON object required"}), 400
        tel = {
            "status": str(payload.get("status", "playing"))[:20],
            "player_name": str(payload.get("player_name", "Pilot-01"))[:24],
            "score": int(payload.get("score", 0)),
            "lives": int(payload.get("lives", 0)),
            "level": int(payload.get("level", 1)),
            "combo": int(payload.get("combo", 1)),
            "orbs": int(payload.get("orbs", 0)),
            "updated_at": _utc_now(),
        }
        set_kv("telemetry", tel)
        return jsonify(tel)

    return app


if __name__ == "__main__":
    port = int(os.environ.get("ARCADE_API_PORT", "5000"))
    flask_app = create_app()
    flask_app.run(host="127.0.0.1", port=port, debug=False)
