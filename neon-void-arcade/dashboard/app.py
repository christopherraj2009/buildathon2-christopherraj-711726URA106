"""Streamlit Command Center & Live Arcade Dashboard."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import requests
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.config import DEFAULT_API_URL, DEFAULT_CONFIG, DIFFICULTY_PRESETS, THEMES

API_URL = os.environ.get("ARCADE_API_URL", DEFAULT_API_URL).rstrip("/")

st.set_page_config(
    page_title="Neon Void Arcade | Command Center",
    page_icon="🕹️",
    layout="wide",
)


def api_get(path: str, params: dict[str, Any] | None = None) -> tuple[bool, Any]:
    try:
        resp = requests.get(f"{API_URL}{path}", params=params, timeout=1.5)
        if resp.ok:
            return True, resp.json()
        return False, {"error": f"HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        return False, {"error": str(exc)}


def api_post(path: str, payload: dict[str, Any]) -> tuple[bool, Any]:
    try:
        resp = requests.post(f"{API_URL}{path}", json=payload, timeout=2.0)
        if resp.ok:
            return True, resp.json()
        return False, {"error": f"HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        return False, {"error": str(exc)}


def api_delete(path: str) -> tuple[bool, Any]:
    try:
        resp = requests.delete(f"{API_URL}{path}", timeout=2.0)
        if resp.ok:
            return True, resp.json()
        return False, {"error": f"HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        return False, {"error": str(exc)}


def launch_pygame_window() -> str:
    proc = st.session_state.get("pygame_proc")
    if proc is not None and proc.poll() is None:
        return f"Pygame window is already running (PID {proc.pid})."
    game_script = ROOT_DIR / "game" / "main.py"
    proc = subprocess.Popen(
        [sys.executable, str(game_script), "--api-url", API_URL],
        cwd=str(ROOT_DIR),
    )
    st.session_state["pygame_proc"] = proc
    return f"Launched Neon Void Dodger (PID {proc.pid})."


st.title("🕹️ Neon Void Arcade — Command Center")
st.caption(
    "Unified Python game powered by **Pygame** (real-time engine), "
    "**Flask** (REST API & SQLite backend), and **Streamlit** (live HUD, config & analytics)."
)

# Sidebar status & quick controls
with st.sidebar:
    st.header("System Status")
    healthy, health_data = api_get("/api/health")
    if healthy:
        st.success(f"Flask API Online (`{API_URL}`)")
    else:
        st.error(f"Flask API Offline (`{API_URL}`)")
        st.info("Start the backend with:\n`python backend/app.py`\nor run everything with:\n`python run_all.py`")

    st.divider()
    st.subheader("Desktop Game Launcher")
    if st.button("🚀 Launch Pygame Window", use_container_width=True, type="primary"):
        msg = launch_pygame_window()
        st.toast(msg)
        st.info(msg)

    proc = st.session_state.get("pygame_proc")
    if proc is not None and proc.poll() is None:
        st.caption(f"Active Pygame PID: `{proc.pid}`")
    else:
        st.caption("Pygame window not active from this session.")

    st.divider()
    auto_refresh = st.toggle("Live Telemetry Auto-Refresh (1.5s)", value=False)
    if st.button("🔄 Refresh Now", use_container_width=True):
        st.rerun()

if not healthy:
    st.warning(
        "Waiting for Flask backend connection. Start `python backend/app.py` or `python run_all.py`, "
        "then click **Refresh Now** in the sidebar."
    )
    st.stop()

ok_cfg, current_cfg = api_get("/api/config")
if not ok_cfg:
    current_cfg = dict(DEFAULT_CONFIG)

ok_tel, telemetry = api_get("/api/telemetry")
ok_stats, stats = api_get("/api/stats")

tab_live, tab_config, tab_board = st.tabs(
    ["📡 Live Telemetry", "⚙️ Game Configuration", "🏆 Leaderboard & Analytics"]
)

with tab_live:
    st.subheader("Active Pygame Session Telemetry")
    if ok_tel:
        status_badge = telemetry.get("status", "idle").upper()
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("State", status_badge)
        c2.metric("Pilot", telemetry.get("player_name", "Pilot-01"))
        c3.metric("Live Score", f"{int(telemetry.get('score', 0)):,}")
        c4.metric("Level / Combo", f"L{telemetry.get('level', 1)} · x{telemetry.get('combo', 1)}")
        c5.metric("Lives", f"{'♥' * max(0, int(telemetry.get('lives', 0))) or '0'}")
        st.caption(
            f"Orbs collected: **{telemetry.get('orbs', 0)}** · "
            f"Last update: `{telemetry.get('updated_at', '-')}`"
        )
    else:
        st.info("Telemetry unavailable.")

    st.markdown(
        """
        **Controls in Pygame:**
        - **Move:** `WASD` or `Arrow Keys`
        - **Phase Dash (brief invulnerability):** `Space` or `Shift`
        - **Pause / Resume:** `P`
        - **Restart & Pull Latest Config:** `R`
        """
    )

with tab_config:
    st.subheader("Configure Next Run (Synced via Flask)")
    col_preset, col_form = st.columns([1, 2])

    with col_preset:
        st.markdown("**Quick Difficulty Presets**")
        for preset_name, preset_vals in DIFFICULTY_PRESETS.items():
            if st.button(
                f"Apply '{preset_name.title()}' Preset",
                key=f"preset_{preset_name}",
                use_container_width=True,
            ):
                payload = {
                    "difficulty": preset_name,
                    **preset_vals,
                }
                ok_save, _ = api_post("/api/config", payload)
                if ok_save:
                    st.success(f"Applied `{preset_name}` preset!")
                    st.rerun()

    with col_form:
        with st.form("config_form"):
            player_name = st.text_input(
                "Pilot Callsign",
                value=str(current_cfg.get("player_name", "Pilot-01")),
                max_chars=24,
            )
            difficulty = st.selectbox(
                "Difficulty Label",
                options=list(DIFFICULTY_PRESETS.keys()),
                index=list(DIFFICULTY_PRESETS.keys()).index(
                    current_cfg.get("difficulty", "arcade")
                    if current_cfg.get("difficulty") in DIFFICULTY_PRESETS
                    else "arcade"
                ),
            )
            theme = st.selectbox(
                "Visual Theme",
                options=list(THEMES.keys()),
                index=list(THEMES.keys()).index(
                    current_cfg.get("theme", "cyber_cyan")
                    if current_cfg.get("theme") in THEMES
                    else "cyber_cyan"
                ),
            )
            player_speed = st.slider(
                "Ship Speed (px/s)",
                min_value=200,
                max_value=600,
                value=int(float(current_cfg.get("player_speed", 380))),
                step=10,
            )
            enemy_spawn_rate = st.slider(
                "Enemy Spawn Multiplier",
                min_value=0.4,
                max_value=2.5,
                value=float(current_cfg.get("enemy_spawn_rate", 1.0)),
                step=0.05,
            )
            starting_lives = st.slider(
                "Starting Lives",
                min_value=1,
                max_value=9,
                value=int(current_cfg.get("starting_lives", 3)),
            )
            submitted = st.form_submit_button("💾 Save Configuration", type="primary")
            if submitted:
                ok_save, res = api_post(
                    "/api/config",
                    {
                        "player_name": player_name,
                        "difficulty": difficulty,
                        "theme": theme,
                        "player_speed": player_speed,
                        "enemy_spawn_rate": enemy_spawn_rate,
                        "starting_lives": starting_lives,
                    },
                )
                if ok_save:
                    st.success("Configuration saved! Press `R` in Pygame (or launch a new window) to apply.")
                else:
                    st.error(f"Failed to save config: {res}")

with tab_board:
    st.subheader("Arcade Statistics & High Scores")
    if ok_stats and isinstance(stats, dict):
        summary = stats.get("summary", {})
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Total Runs", int(summary.get("total_games", 0)))
        m2.metric("Top Score", f"{int(summary.get('top_score', 0)):,}")
        m3.metric("Average Score", f"{float(summary.get('avg_score', 0)):,.1f}")
        m4.metric("Total Orbs", int(summary.get("total_orbs", 0)))

    filter_diff = st.selectbox("Filter by Difficulty", ["all", "chill", "arcade", "hyper"])
    ok_scores, scores = api_get("/api/scores", params={"limit": 50, "difficulty": filter_diff})

    if ok_scores and scores:
        # Podium top 3
        top3 = scores[:3]
        medals = ["🥇", "🥈", "🥉"]
        cols = st.columns(len(top3))
        for idx, entry in enumerate(top3):
            cols[idx].info(
                f"{medals[idx]} **{entry['player_name']}**\n\n"
                f"Score: **{entry['score']:,}** · Lvl {entry['level_reached']} · {entry['difficulty']}"
            )

        st.dataframe(
            [
                {
                    "Rank": i + 1,
                    "Pilot": r["player_name"],
                    "Score": r["score"],
                    "Level": r["level_reached"],
                    "Orbs": r["orbs_collected"],
                    "Duration (s)": r["duration_sec"],
                    "Difficulty": r["difficulty"],
                    "Recorded At": r["created_at"][:19].replace("T", " "),
                }
                for i, r in enumerate(scores)
            ],
            use_container_width=True,
            hide_index=True,
        )

        if ok_stats and stats.get("recent"):
            ch1, ch2 = st.columns(2)
            with ch1:
                st.markdown("**Recent Score Progression**")
                recent_rows = stats["recent"]
                st.line_chart(recent_rows, x="id", y="score")
            with ch2:
                st.markdown("**Best Score by Difficulty**")
                by_diff = stats.get("by_difficulty", [])
                if by_diff:
                    st.bar_chart(by_diff, x="difficulty", y="best_score")
    else:
        st.info("No runs recorded yet. Launch Pygame and play a round to populate the leaderboard!")

    with st.expander("Admin / Test Controls"):
        c_test, c_clear = st.columns(2)
        with c_test:
            if st.button("➕ Add Demo Score Entry", use_container_width=True):
                api_post(
                    "/api/scores",
                    {
                        "player_name": current_cfg.get("player_name", "Pilot-01"),
                        "score": 1250,
                        "level_reached": 2,
                        "orbs_collected": 8,
                        "duration_sec": 34.5,
                        "difficulty": current_cfg.get("difficulty", "arcade"),
                        "source": "streamlit",
                    },
                )
                st.rerun()
        with c_clear:
            if st.button("🗑️ Clear All Leaderboard Scores", use_container_width=True):
                api_delete("/api/scores")
                st.rerun()

if auto_refresh:
    time.sleep(1.5)
    st.rerun()
