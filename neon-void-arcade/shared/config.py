"""Shared configuration presets, themes, and validation utilities."""

from __future__ import annotations

from typing import Any

DEFAULT_API_URL = "http://127.0.0.1:5000"

DIFFICULTY_PRESETS: dict[str, dict[str, float]] = {
    "chill": {
        "player_speed": 340.0,
        "enemy_spawn_rate": 0.75,
        "starting_lives": 5,
    },
    "arcade": {
        "player_speed": 380.0,
        "enemy_spawn_rate": 1.0,
        "starting_lives": 3,
    },
    "hyper": {
        "player_speed": 430.0,
        "enemy_spawn_rate": 1.45,
        "starting_lives": 2,
    },
}

THEMES: dict[str, dict[str, tuple[int, int, int]]] = {
    "cyber_cyan": {
        "bg": (10, 14, 28),
        "grid": (22, 34, 60),
        "player": (0, 240, 255),
        "player_glow": (0, 140, 220),
        "orb": (255, 215, 0),
        "enemy": (255, 65, 108),
        "seeker": (255, 130, 46),
        "shield": (80, 255, 160),
        "text": (235, 245, 255),
    },
    "solar_flare": {
        "bg": (22, 10, 18),
        "grid": (48, 22, 36),
        "player": (255, 195, 0),
        "player_glow": (255, 105, 0),
        "orb": (90, 245, 255),
        "enemy": (255, 50, 90),
        "seeker": (210, 70, 255),
        "shield": (120, 255, 130),
        "text": (255, 240, 230),
    },
    "matrix_emerald": {
        "bg": (6, 18, 14),
        "grid": (16, 46, 34),
        "player": (50, 255, 140),
        "player_glow": (15, 180, 95),
        "orb": (245, 255, 90),
        "enemy": (255, 80, 80),
        "seeker": (255, 175, 50),
        "shield": (80, 220, 255),
        "text": (225, 255, 238),
    },
}

DEFAULT_CONFIG: dict[str, Any] = {
    "player_name": "Pilot-01",
    "difficulty": "arcade",
    "theme": "cyber_cyan",
    "player_speed": 380.0,
    "enemy_spawn_rate": 1.0,
    "starting_lives": 3,
}


def sanitize_config(payload: dict[str, Any], base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate and normalize game configuration fields."""
    current = dict(base or DEFAULT_CONFIG)

    if "player_name" in payload:
        name = str(payload["player_name"]).strip()[:24]
        current["player_name"] = name or "Pilot-01"

    if "difficulty" in payload and str(payload["difficulty"]) in DIFFICULTY_PRESETS:
        current["difficulty"] = str(payload["difficulty"])

    if "theme" in payload and str(payload["theme"]) in THEMES:
        current["theme"] = str(payload["theme"])

    if "player_speed" in payload:
        try:
            speed = float(payload["player_speed"])
            current["player_speed"] = max(200.0, min(600.0, speed))
        except (TypeError, ValueError):
            pass

    if "enemy_spawn_rate" in payload:
        try:
            rate = float(payload["enemy_spawn_rate"])
            current["enemy_spawn_rate"] = max(0.4, min(2.5, rate))
        except (TypeError, ValueError):
            pass

    if "starting_lives" in payload:
        try:
            lives = int(payload["starting_lives"])
            current["starting_lives"] = max(1, min(9, lives))
        except (TypeError, ValueError):
            pass

    return current
