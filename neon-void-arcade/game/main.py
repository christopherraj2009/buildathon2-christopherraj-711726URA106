"""Pygame arcade game: Neon Void Dodger with Flask live sync."""

from __future__ import annotations

import argparse
import math
import os
import random
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pygame
import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.config import DEFAULT_API_URL, DEFAULT_CONFIG, THEMES, sanitize_config

SCREEN_WIDTH = 900
SCREEN_HEIGHT = 620
HUD_TOP = 54


class ArcadeApiClient:
    """Non-blocking HTTP client communicating with the Flask game server."""

    def __init__(self, base_url: str = DEFAULT_API_URL, enabled: bool = True) -> None:
        self.base_url = base_url.rstrip("/")
        self.enabled = enabled
        self.online = False
        self.high_score = 0
        self.last_status = "offline" if not enabled else "connecting..."
        self._lock = threading.Lock()

    def fetch_initial_state(self) -> dict[str, Any]:
        """Synchronously fetch config and top score with a short timeout."""
        cfg = dict(DEFAULT_CONFIG)
        if not self.enabled:
            return cfg
        try:
            resp = requests.get(f"{self.base_url}/api/config", timeout=1.2)
            if resp.ok:
                cfg = sanitize_config(resp.json())
                self.online = True
                self.last_status = "online"
            top = requests.get(f"{self.base_url}/api/scores?limit=1", timeout=1.2)
            if top.ok and isinstance(top.json(), list) and top.json():
                self.high_score = int(top.json()[0].get("score", 0))
        except requests.RequestException:
            self.online = False
            self.last_status = "offline (local mode)"
        return cfg

    def push_telemetry_async(self, payload: dict[str, Any]) -> None:
        if not self.enabled:
            return

        def _worker() -> None:
            try:
                resp = requests.post(
                    f"{self.base_url}/api/telemetry", json=payload, timeout=0.8
                )
                with self._lock:
                    self.online = resp.ok
                    self.last_status = "online" if resp.ok else f"http {resp.status_code}"
            except requests.RequestException:
                with self._lock:
                    self.online = False
                    self.last_status = "offline (local mode)"

        threading.Thread(target=_worker, daemon=True).start()

    def submit_score_async(self, payload: dict[str, Any]) -> None:
        if not self.enabled:
            return

        def _worker() -> None:
            try:
                resp = requests.post(
                    f"{self.base_url}/api/scores", json=payload, timeout=1.5
                )
                with self._lock:
                    self.online = resp.ok
                    self.last_status = "score saved!" if resp.ok else f"http {resp.status_code}"
            except requests.RequestException:
                with self._lock:
                    self.online = False
                    self.last_status = "offline (score not synced)"

        threading.Thread(target=_worker, daemon=True).start()


@dataclass
class Particle:
    x: float
    y: float
    vx: float
    vy: float
    life: float
    max_life: float
    color: tuple[int, int, int]
    radius: float


@dataclass
class FloatingText:
    x: float
    y: float
    text: str
    color: tuple[int, int, int]
    life: float = 0.9


@dataclass
class Orb:
    x: float
    y: float
    radius: float = 11.0
    pulse: float = 0.0
    kind: str = "energy"  # "energy", "shield", "slow", "magnet"


@dataclass
class Enemy:
    x: float
    y: float
    vx: float
    vy: float
    radius: float
    kind: str = "drifter"  # "drifter", "seeker", "meteor"
    angle: float = 0.0
    spin: float = 0.0


@dataclass
class Star:
    x: float
    y: float
    speed: float
    size: int
    brightness: int


@dataclass
class GameState:
    player_x: float = SCREEN_WIDTH / 2
    player_y: float = SCREEN_HEIGHT - 90
    player_radius: float = 15.0
    score: int = 0
    orbs_collected: int = 0
    level: int = 1
    combo: int = 1
    combo_timer: float = 0.0
    lives: int = 3
    has_shield: bool = False
    slow_timer: float = 0.0
    magnet_timer: float = 0.0
    invuln_timer: float = 0.0
    dash_timer: float = 0.0
    dash_cooldown: float = 0.0
    dash_dir: tuple[float, float] = (0.0, -1.0)
    elapsed: float = 0.0
    paused: bool = False
    game_over: bool = False
    score_submitted: bool = False
    orbs: list[Orb] = field(default_factory=list)
    enemies: list[Enemy] = field(default_factory=list)
    particles: list[Particle] = field(default_factory=list)
    popups: list[FloatingText] = field(default_factory=list)
    trail: list[tuple[float, float, float]] = field(default_factory=list)


class NeonVoidGame:
    """Core Pygame arcade engine for Neon Void Dodger."""

    def __init__(
        self,
        api_url: str = DEFAULT_API_URL,
        enable_api: bool = True,
        headless: bool = False,
        rng_seed: int | None = None,
    ) -> None:
        if headless:
            os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
            os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

        pygame.init()
        self.screen = pygame.display.set_mode((SCREEN_WIDTH, SCREEN_HEIGHT))
        pygame.display.set_caption("Neon Void Dodger | Pygame + Flask + Streamlit")
        self.clock = pygame.time.Clock()
        self.rng = random.Random(rng_seed)

        self.font_sm = pygame.font.SysFont("consolas", 16)
        self.font_md = pygame.font.SysFont("consolas", 22, bold=True)
        self.font_lg = pygame.font.SysFont("consolas", 42, bold=True)

        self.api = ArcadeApiClient(base_url=api_url, enabled=enable_api)
        self.config = self.api.fetch_initial_state()
        self.stars = [
            Star(
                x=self.rng.uniform(0, SCREEN_WIDTH),
                y=self.rng.uniform(HUD_TOP, SCREEN_HEIGHT),
                speed=self.rng.uniform(25.0, 120.0),
                size=self.rng.choice([1, 1, 2]),
                brightness=self.rng.randint(90, 220),
            )
            for _ in range(70)
        ]

        self.state = GameState()
        self.enemy_spawn_accum = 0.0
        self.powerup_spawn_accum = 0.0
        self.telemetry_accum = 0.0
        self.reset_run(refresh_config=False)

    @property
    def theme(self) -> dict[str, tuple[int, int, int]]:
        return THEMES.get(self.config["theme"], THEMES["cyber_cyan"])

    def reset_run(self, refresh_config: bool = True) -> None:
        if refresh_config:
            self.config = self.api.fetch_initial_state()

        self.state = GameState(
            lives=int(self.config["starting_lives"]),
            invuln_timer=1.0,
        )
        self.enemy_spawn_accum = 0.0
        self.powerup_spawn_accum = 0.0
        self.telemetry_accum = 0.0
        for _ in range(3):
            self.spawn_orb("energy")
        self._push_telemetry("playing")

    def spawn_orb(self, kind: str = "energy") -> Orb:
        orb = Orb(
            x=self.rng.uniform(42, SCREEN_WIDTH - 42),
            y=self.rng.uniform(HUD_TOP + 36, SCREEN_HEIGHT - 46),
            radius=11.0 if kind == "energy" else 14.0,
            pulse=self.rng.uniform(0, math.tau),
            kind=kind,
        )
        self.state.orbs.append(orb)
        return orb

    def spawn_enemy(self) -> Enemy:
        level_scale = 1.0 + (self.state.level - 1) * 0.14
        roll = self.rng.random()
        if self.state.level >= 2 and roll < 0.25:
            kind = "seeker"
            radius = 15.0
            vx = self.rng.uniform(-60, 60)
            vy = self.rng.uniform(130, 180) * level_scale
        elif roll < 0.45:
            kind = "meteor"
            radius = self.rng.uniform(22.0, 28.0)
            vx = self.rng.choice([-1, 1]) * self.rng.uniform(40, 110)
            vy = self.rng.uniform(110, 175) * level_scale
        else:
            kind = "drifter"
            radius = self.rng.uniform(14.0, 19.0)
            vx = self.rng.uniform(-95, 95)
            vy = self.rng.uniform(165, 255) * level_scale

        enemy = Enemy(
            x=self.rng.uniform(35, SCREEN_WIDTH - 35),
            y=HUD_TOP - 25,
            vx=vx,
            vy=vy,
            radius=radius,
            kind=kind,
            spin=self.rng.uniform(-3.5, 3.5),
        )
        self.state.enemies.append(enemy)
        return enemy

    def _emit_particles(
        self, x: float, y: float, color: tuple[int, int, int], count: int = 14, speed: float = 180.0
    ) -> None:
        for _ in range(count):
            ang = self.rng.uniform(0, math.tau)
            mag = self.rng.uniform(speed * 0.25, speed)
            life = self.rng.uniform(0.25, 0.6)
            self.state.particles.append(
                Particle(
                    x=x,
                    y=y,
                    vx=math.cos(ang) * mag,
                    vy=math.sin(ang) * mag,
                    life=life,
                    max_life=life,
                    color=color,
                    radius=self.rng.uniform(2.0, 4.5),
                )
            )

    def _push_telemetry(self, status: str) -> None:
        self.api.push_telemetry_async(
            {
                "status": status,
                "player_name": self.config["player_name"],
                "score": self.state.score,
                "lives": self.state.lives,
                "level": self.state.level,
                "combo": self.state.combo,
                "orbs": self.state.orbs_collected,
            }
        )

    def trigger_dash(self, move_x: float, move_y: float) -> bool:
        if self.state.dash_cooldown > 0 or self.state.paused or self.state.game_over:
            return False
        dx, dy = move_x, move_y
        if dx == 0 and dy == 0:
            dx, dy = 0.0, -1.0
        length = math.hypot(dx, dy)
        self.state.dash_dir = (dx / length, dy / length)
        self.state.dash_timer = 0.18
        self.state.dash_cooldown = 1.8
        self.state.invuln_timer = max(self.state.invuln_timer, 0.24)
        self._emit_particles(
            self.state.player_x, self.state.player_y, self.theme["player"], count=12, speed=150.0
        )
        return True

    def step(self, dt: float, move_x: float = 0.0, move_y: float = 0.0) -> None:
        """Advance the simulation by dt seconds."""
        dt = min(dt, 0.05)

        for star in self.stars:
            star.y += star.speed * dt
            if star.y > SCREEN_HEIGHT:
                star.y = HUD_TOP
                star.x = self.rng.uniform(0, SCREEN_WIDTH)

        if self.state.paused or self.state.game_over:
            return

        st = self.state
        st.elapsed += dt
        st.invuln_timer = max(0.0, st.invuln_timer - dt)
        st.dash_cooldown = max(0.0, st.dash_cooldown - dt)
        st.slow_timer = max(0.0, st.slow_timer - dt)
        st.magnet_timer = max(0.0, st.magnet_timer - dt)

        if st.combo > 1:
            st.combo_timer -= dt
            if st.combo_timer <= 0:
                st.combo = 1

        # Player movement
        base_speed = float(self.config["player_speed"])
        if st.dash_timer > 0:
            st.dash_timer -= dt
            vx = st.dash_dir[0] * base_speed * 2.7
            vy = st.dash_dir[1] * base_speed * 2.7
            st.trail.append((st.player_x, st.player_y, 0.22))
        else:
            mag = math.hypot(move_x, move_y)
            if mag > 0:
                vx = (move_x / mag) * base_speed
                vy = (move_y / mag) * base_speed
            else:
                vx, vy = 0.0, 0.0

        st.player_x = max(24.0, min(SCREEN_WIDTH - 24.0, st.player_x + vx * dt))
        st.player_y = max(HUD_TOP + 24.0, min(SCREEN_HEIGHT - 24.0, st.player_y + vy * dt))

        st.trail = [(tx, ty, tl - dt) for tx, ty, tl in st.trail if tl - dt > 0]

        # Survival score trickle + level curve
        new_level = 1 + st.score // 800
        if new_level > st.level:
            st.level = new_level
            st.popups.append(
                FloatingText(st.player_x, st.player_y - 28, f"LEVEL {st.level}!", self.theme["orb"])
            )

        # Spawning enemies
        spawn_interval = max(
            0.24,
            (0.95 / float(self.config["enemy_spawn_rate"])) * (0.91 ** (st.level - 1)),
        )
        self.enemy_spawn_accum += dt
        while self.enemy_spawn_accum >= spawn_interval:
            self.enemy_spawn_accum -= spawn_interval
            self.spawn_enemy()

        # Spawning occasional power-ups
        self.powerup_spawn_accum += dt
        if self.powerup_spawn_accum >= 11.0:
            self.powerup_spawn_accum = 0.0
            if len([o for o in st.orbs if o.kind != "energy"]) < 2:
                self.spawn_orb(self.rng.choice(["shield", "slow", "magnet"]))

        # Orbs update & pickup
        remaining_orbs: list[Orb] = []
        for orb in st.orbs:
            orb.pulse += dt * 4.5
            if orb.kind == "energy" and st.magnet_timer > 0:
                dx = st.player_x - orb.x
                dy = st.player_y - orb.y
                dist = math.hypot(dx, dy)
                if 1.0 < dist < 240.0:
                    orb.x += (dx / dist) * 260.0 * dt
                    orb.y += (dy / dist) * 260.0 * dt

            if math.hypot(st.player_x - orb.x, st.player_y - orb.y) <= st.player_radius + orb.radius:
                if orb.kind == "energy":
                    gained = 100 * st.combo
                    st.score += gained
                    st.orbs_collected += 1
                    st.combo = min(8, st.combo + 1)
                    st.combo_timer = 3.8
                    st.popups.append(
                        FloatingText(orb.x, orb.y - 10, f"+{gained}", self.theme["orb"])
                    )
                    self._emit_particles(orb.x, orb.y, self.theme["orb"], count=14)
                elif orb.kind == "shield":
                    st.has_shield = True
                    st.popups.append(FloatingText(orb.x, orb.y - 10, "SHIELD!", self.theme["shield"]))
                    self._emit_particles(orb.x, orb.y, self.theme["shield"], count=16)
                elif orb.kind == "slow":
                    st.slow_timer = 5.5
                    st.popups.append(FloatingText(orb.x, orb.y - 10, "SLOW-MO!", self.theme["player"]))
                    self._emit_particles(orb.x, orb.y, self.theme["player"], count=16)
                elif orb.kind == "magnet":
                    st.magnet_timer = 6.5
                    st.popups.append(FloatingText(orb.x, orb.y - 10, "MAGNET!", (200, 140, 255)))
                    self._emit_particles(orb.x, orb.y, (200, 140, 255), count=16)
            else:
                remaining_orbs.append(orb)
        st.orbs = remaining_orbs

        while len([o for o in st.orbs if o.kind == "energy"]) < 3:
            self.spawn_orb("energy")

        # Enemies update & collision
        slow_factor = 0.45 if st.slow_timer > 0 else 1.0
        remaining_enemies: list[Enemy] = []
        for enemy in st.enemies:
            if enemy.kind == "seeker":
                dx = st.player_x - enemy.x
                dy = st.player_y - enemy.y
                dist = max(1.0, math.hypot(dx, dy))
                enemy.vx += (dx / dist) * 190.0 * dt * slow_factor
                enemy.vx = max(-180.0, min(180.0, enemy.vx))

            enemy.x += enemy.vx * dt * slow_factor
            enemy.y += enemy.vy * dt * slow_factor
            enemy.angle += enemy.spin * dt * slow_factor

            if enemy.x < enemy.radius or enemy.x > SCREEN_WIDTH - enemy.radius:
                enemy.vx *= -1
                enemy.x = max(enemy.radius, min(SCREEN_WIDTH - enemy.radius, enemy.x))

            hit = (
                math.hypot(st.player_x - enemy.x, st.player_y - enemy.y)
                <= st.player_radius + enemy.radius - 3.0
            )
            if hit:
                if st.invuln_timer > 0:
                    remaining_enemies.append(enemy)
                    continue
                if st.has_shield:
                    st.has_shield = False
                    st.invuln_timer = 0.9
                    st.popups.append(
                        FloatingText(st.player_x, st.player_y - 20, "SHIELD SAVED!", self.theme["shield"])
                    )
                    self._emit_particles(enemy.x, enemy.y, self.theme["shield"], count=20)
                    continue

                st.lives -= 1
                st.combo = 1
                st.invuln_timer = 1.4
                self._emit_particles(st.player_x, st.player_y, self.theme["enemy"], count=24, speed=230.0)
                if st.lives <= 0:
                    st.lives = 0
                    st.game_over = True
                    self._finish_run()
                continue

            if enemy.y <= SCREEN_HEIGHT + 40:
                remaining_enemies.append(enemy)
            else:
                st.score += 10
        st.enemies = remaining_enemies

        # Particles & popups
        st.particles = [
            Particle(
                p.x + p.vx * dt,
                p.y + p.vy * dt,
                p.vx * 0.96,
                p.vy * 0.96,
                p.life - dt,
                p.max_life,
                p.color,
                p.radius,
            )
            for p in st.particles
            if p.life - dt > 0
        ]
        st.popups = [
            FloatingText(ft.x, ft.y - 36 * dt, ft.text, ft.color, ft.life - dt)
            for ft in st.popups
            if ft.life - dt > 0
        ]

        # Periodic live telemetry sync
        self.telemetry_accum += dt
        if self.telemetry_accum >= 0.5:
            self.telemetry_accum = 0.0
            self._push_telemetry("playing")

    def _finish_run(self) -> None:
        if self.state.score_submitted:
            return
        self.state.score_submitted = True
        if self.state.score > self.api.high_score:
            self.api.high_score = self.state.score
        self._push_telemetry("game_over")
        self.api.submit_score_async(
            {
                "player_name": self.config["player_name"],
                "score": self.state.score,
                "level_reached": self.state.level,
                "orbs_collected": self.state.orbs_collected,
                "duration_sec": round(self.state.elapsed, 2),
                "difficulty": self.config["difficulty"],
                "source": "pygame",
            }
        )

    def draw(self) -> None:
        t = self.theme
        self.screen.fill(t["bg"])

        # Subtle background grid
        for gx in range(0, SCREEN_WIDTH, 45):
            pygame.draw.line(self.screen, t["grid"], (gx, HUD_TOP), (gx, SCREEN_HEIGHT), 1)
        for gy in range(HUD_TOP, SCREEN_HEIGHT, 45):
            pygame.draw.line(self.screen, t["grid"], (0, gy), (SCREEN_WIDTH, gy), 1)

        # Starfield
        for star in self.stars:
            c = (star.brightness, star.brightness, min(255, star.brightness + 25))
            pygame.draw.circle(self.screen, c, (int(star.x), int(star.y)), star.size)

        st = self.state

        # Dash afterimages
        for tx, ty, tl in st.trail:
            alpha_scale = max(0.2, tl / 0.22)
            col = tuple(int(c * alpha_scale) for c in t["player_glow"])
            pygame.draw.circle(self.screen, col, (int(tx), int(ty)), 10, 2)

        # Orbs & Powerups
        for orb in st.orbs:
            pulse_r = orb.radius + math.sin(orb.pulse) * 2.5
            if orb.kind == "energy":
                pygame.draw.circle(self.screen, t["orb"], (int(orb.x), int(orb.y)), int(pulse_r))
                pygame.draw.circle(self.screen, (255, 255, 255), (int(orb.x), int(orb.y)), 4)
            else:
                color = (
                    t["shield"]
                    if orb.kind == "shield"
                    else t["player"]
                    if orb.kind == "slow"
                    else (200, 140, 255)
                )
                label = "S" if orb.kind == "shield" else "T" if orb.kind == "slow" else "M"
                pygame.draw.circle(self.screen, color, (int(orb.x), int(orb.y)), int(pulse_r), 3)
                txt = self.font_sm.render(label, True, color)
                self.screen.blit(txt, txt.get_rect(center=(int(orb.x), int(orb.y))))

        # Enemies
        for enemy in st.enemies:
            color = t["seeker"] if enemy.kind == "seeker" else t["enemy"]
            pts = []
            sides = 4 if enemy.kind == "drifter" else 3 if enemy.kind == "seeker" else 6
            for i in range(sides):
                ang = enemy.angle + (i * math.tau / sides)
                pts.append(
                    (
                        enemy.x + math.cos(ang) * enemy.radius,
                        enemy.y + math.sin(ang) * enemy.radius,
                    )
                )
            pygame.draw.polygon(self.screen, color, pts)
            pygame.draw.polygon(self.screen, (255, 230, 230), pts, 2)

        # Player ship
        blink_hide = st.invuln_timer > 0 and int(st.invuln_timer * 14) % 2 == 0 and st.dash_timer <= 0
        if not blink_hide and not st.game_over:
            px, py = st.player_x, st.player_y
            ship_pts = [(px, py - 18), (px - 14, py + 13), (px, py + 7), (px + 14, py + 13)]
            pygame.draw.polygon(self.screen, t["player"], ship_pts)
            pygame.draw.polygon(self.screen, (255, 255, 255), ship_pts, 2)
            if st.has_shield:
                pygame.draw.circle(self.screen, t["shield"], (int(px), int(py)), 24, 2)

        # Particles
        for p in st.particles:
            ratio = max(0.1, p.life / p.max_life)
            col = tuple(int(c * ratio) for c in p.color)
            pygame.draw.circle(self.screen, col, (int(p.x), int(p.y)), max(1, int(p.radius * ratio)))

        # Popups
        for ft in st.popups:
            surf = self.font_sm.render(ft.text, True, ft.color)
            self.screen.blit(surf, surf.get_rect(center=(int(ft.x), int(ft.y))))

        # Top HUD bar
        pygame.draw.rect(self.screen, (8, 10, 20), (0, 0, SCREEN_WIDTH, HUD_TOP))
        pygame.draw.line(self.screen, t["player_glow"], (0, HUD_TOP), (SCREEN_WIDTH, HUD_TOP), 2)

        hud_left = self.font_md.render(
            f"SCORE {st.score:,}   LVL {st.level}   x{st.combo}", True, t["text"]
        )
        self.screen.blit(hud_left, (16, 15))

        best = max(self.api.high_score, st.score)
        hud_mid = self.font_sm.render(
            f"PILOT: {self.config['player_name']} | BEST: {best:,} | LIVES: {'♥' * st.lives}",
            True,
            t["orb"],
        )
        self.screen.blit(hud_mid, (370, 18))

        dash_txt = "DASH READY" if st.dash_cooldown <= 0 else f"DASH {st.dash_cooldown:.1f}s"
        dash_col = t["shield"] if st.dash_cooldown <= 0 else (150, 160, 180)
        self.screen.blit(self.font_sm.render(dash_txt, True, dash_col), (775, 18))

        # Bottom mini status
        active_mods = []
        if st.has_shield:
            active_mods.append("SHIELD")
        if st.slow_timer > 0:
            active_mods.append(f"SLOW {st.slow_timer:.1f}s")
        if st.magnet_timer > 0:
            active_mods.append(f"MAGNET {st.magnet_timer:.1f}s")
        mod_str = " | ".join(active_mods) if active_mods else "Move: WASD/Arrows | Dash: Space | Pause: P | Restart: R"
        self.screen.blit(self.font_sm.render(mod_str, True, (170, 190, 215)), (14, SCREEN_HEIGHT - 24))

        api_col = (90, 240, 150) if self.api.online else (235, 160, 90)
        api_surf = self.font_sm.render(f"API: {self.api.last_status}", True, api_col)
        self.screen.blit(api_surf, (SCREEN_WIDTH - api_surf.get_width() - 14, SCREEN_HEIGHT - 24))

        # Overlays
        if st.paused or st.game_over:
            overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
            overlay.fill((5, 8, 16, 175))
            self.screen.blit(overlay, (0, 0))

            if st.game_over:
                title = self.font_lg.render("GAME OVER", True, t["enemy"])
                sub = self.font_md.render(
                    f"Score: {st.score:,}  |  Orbs: {st.orbs_collected}  |  Level: {st.level}",
                    True,
                    t["text"],
                )
                hint = self.font_sm.render(
                    "Press R to Restart (syncs latest Streamlit config) or ESC to Quit",
                    True,
                    t["orb"],
                )
            else:
                title = self.font_lg.render("PAUSED", True, t["player"])
                sub = self.font_md.render("Press P to Resume or R to Restart", True, t["text"])
                hint = self.font_sm.render("Configure difficulty & theme in the Streamlit Dashboard", True, t["orb"])

            self.screen.blit(title, title.get_rect(center=(SCREEN_WIDTH // 2, SCREEN_HEIGHT // 2 - 42)))
            self.screen.blit(sub, sub.get_rect(center=(SCREEN_WIDTH // 2, SCREEN_HEIGHT // 2 + 8)))
            self.screen.blit(hint, hint.get_rect(center=(SCREEN_WIDTH // 2, SCREEN_HEIGHT // 2 + 48)))

        pygame.display.flip()

    def run(self) -> None:
        running = True
        try:
            while running:
                dt = self.clock.tick(60) / 1000.0
                keys = pygame.key.get_pressed()
                move_x = (1 if keys[pygame.K_RIGHT] or keys[pygame.K_d] else 0) - (
                    1 if keys[pygame.K_LEFT] or keys[pygame.K_a] else 0
                )
                move_y = (1 if keys[pygame.K_DOWN] or keys[pygame.K_s] else 0) - (
                    1 if keys[pygame.K_UP] or keys[pygame.K_w] else 0
                )

                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        running = False
                    elif event.type == pygame.KEYDOWN:
                        if event.key == pygame.K_ESCAPE:
                            running = False
                        elif event.key == pygame.K_p and not self.state.game_over:
                            self.state.paused = not self.state.paused
                            self._push_telemetry("paused" if self.state.paused else "playing")
                        elif event.key == pygame.K_r:
                            self.reset_run(refresh_config=True)
                        elif event.key in (pygame.K_SPACE, pygame.K_LSHIFT, pygame.K_RSHIFT):
                            self.trigger_dash(move_x, move_y)

                self.step(dt, move_x=move_x, move_y=move_y)
                self.draw()
        finally:
            self._push_telemetry("idle")
            time.sleep(0.05)
            pygame.quit()


def main() -> None:
    parser = argparse.ArgumentParser(description="Neon Void Dodger (Pygame)")
    parser.add_argument(
        "--api-url",
        default=os.environ.get("ARCADE_API_URL", DEFAULT_API_URL),
        help="Flask API base URL",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Run without contacting the Flask API",
    )
    args = parser.parse_args()
    game = NeonVoidGame(api_url=args.api_url, enable_api=not args.offline)
    game.run()


if __name__ == "__main__":
    main()
