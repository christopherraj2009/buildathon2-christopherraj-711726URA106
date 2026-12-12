"""Automated tests for Flask API, Pygame engine, and shared config."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app import create_app
from game.main import Enemy, NeonVoidGame, Orb
from shared.config import sanitize_config


class TestSharedConfig(unittest.TestCase):
    def test_sanitize_clamps_and_validates(self) -> None:
        cfg = sanitize_config(
            {
                "player_name": "   ",
                "difficulty": "unknown",
                "theme": "solar_flare",
                "player_speed": 9999,
                "enemy_spawn_rate": 0.1,
                "starting_lives": 42,
            }
        )
        self.assertEqual(cfg["player_name"], "Pilot-01")
        self.assertEqual(cfg["difficulty"], "arcade")
        self.assertEqual(cfg["theme"], "solar_flare")
        self.assertEqual(cfg["player_speed"], 600.0)
        self.assertEqual(cfg["enemy_spawn_rate"], 0.4)
        self.assertEqual(cfg["starting_lives"], 9)


class TestFlaskBackend(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_arcade.db"
        self.app = create_app(db_path=self.db_path)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_health_and_config_roundtrip(self) -> None:
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json()["status"], "ok")

        updated = self.client.post(
            "/api/config",
            json={
                "player_name": "Ace-99",
                "difficulty": "hyper",
                "theme": "matrix_emerald",
                "player_speed": 450,
            },
        )
        self.assertEqual(updated.status_code, 200)
        data = updated.get_json()
        self.assertEqual(data["player_name"], "Ace-99")
        self.assertEqual(data["difficulty"], "hyper")
        self.assertEqual(data["theme"], "matrix_emerald")
        self.assertEqual(data["player_speed"], 450.0)

        fetched = self.client.get("/api/config").get_json()
        self.assertEqual(fetched["player_name"], "Ace-99")

    def test_scores_stats_and_telemetry(self) -> None:
        post_score = self.client.post(
            "/api/scores",
            json={
                "player_name": "Ace-99",
                "score": 1600,
                "level_reached": 3,
                "orbs_collected": 10,
                "duration_sec": 42.5,
                "difficulty": "arcade",
            },
        )
        self.assertEqual(post_score.status_code, 201)

        scores = self.client.get("/api/scores").get_json()
        self.assertEqual(len(scores), 1)
        self.assertEqual(scores[0]["score"], 1600)

        stats = self.client.get("/api/stats").get_json()
        self.assertEqual(stats["summary"]["total_games"], 1)
        self.assertEqual(stats["summary"]["top_score"], 1600)

        tel = self.client.post(
            "/api/telemetry",
            json={"status": "playing", "player_name": "Ace-99", "score": 500, "lives": 2},
        )
        self.assertEqual(tel.status_code, 200)
        self.assertEqual(self.client.get("/api/telemetry").get_json()["score"], 500)

        cleared = self.client.delete("/api/scores")
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(self.client.get("/api/scores").get_json(), [])


class TestPygameEngine(unittest.TestCase):
    def test_movement_orb_collection_and_game_over(self) -> None:
        game = NeonVoidGame(enable_api=False, headless=True, rng_seed=42)
        start_x = game.state.player_x
        game.step(0.05, move_x=1.0, move_y=0.0)
        self.assertGreater(game.state.player_x, start_x)

        # Place an energy orb directly on the player to verify pickup & combo
        game.state.orbs = [Orb(x=game.state.player_x, y=game.state.player_y, kind="energy")]
        game.step(0.016)
        self.assertEqual(game.state.score, 100)
        self.assertEqual(game.state.orbs_collected, 1)
        self.assertEqual(game.state.combo, 2)

        # Place an enemy on the player with 1 life left and no invulnerability -> game over
        game.state.invuln_timer = 0.0
        game.state.has_shield = False
        game.state.lives = 1
        game.state.enemies = [
            Enemy(
                x=game.state.player_x,
                y=game.state.player_y,
                vx=0.0,
                vy=0.0,
                radius=15.0,
            )
        ]
        game.step(0.016)
        self.assertTrue(game.state.game_over)
        self.assertEqual(game.state.lives, 0)

        # Render frame cleanly in headless mode
        game.draw()


if __name__ == "__main__":
    unittest.main()
