# Neon Void Arcade (Pygame + Flask + Streamlit)

A three-part Python arcade game combining:

1. **Flask (`backend/app.py`)** — REST API & SQLite database storing game configurations, live session telemetry, and high-score leaderboards.
2. **Pygame (`game/main.py`)** — *Neon Void Dodger*, a 60 FPS 2D arcade survival game with phase dash, combo multipliers, power-ups (Shield, Slow-Mo, Magnet), and live Flask sync.
3. **Streamlit (`dashboard/app.py`)** — Interactive Command Center to monitor live game telemetry, customize ship speed/difficulty/theme, inspect leaderboard charts, and launch Pygame directly.

## Quick Start

Run all three components together:

```powershell
python run_all.py
```

Or run each component individually in separate terminals:

```powershell
# 1. Flask API (http://127.0.0.1:5000)
python backend/app.py

# 2. Streamlit Dashboard (http://127.0.0.1:8501)
streamlit run dashboard/app.py

# 3. Pygame Window
python game/main.py
```

## Controls (Pygame)

- **Move:** `WASD` or `Arrow Keys`
- **Phase Dash (brief invulnerability):** `Space` or `Shift`
- **Pause / Resume:** `P`
- **Restart (and pull latest Streamlit config):** `R`
- **Quit:** `Esc`

## Running Tests

```powershell
python -m unittest discover -s tests -v
```
