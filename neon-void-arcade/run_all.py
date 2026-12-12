"""Unified launcher for Flask API, Streamlit Dashboard, and Pygame Client."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT_DIR = Path(__file__).resolve().parent


def wait_for_api(url: str, timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            resp = requests.get(f"{url}/api/health", timeout=0.8)
            if resp.ok:
                return True
        except requests.RequestException:
            pass
        time.sleep(0.25)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Neon Void Arcade (Flask + Streamlit + Pygame)")
    parser.add_argument("--api-port", type=int, default=5000, help="Port for Flask API")
    parser.add_argument("--ui-port", type=int, default=8501, help="Port for Streamlit Dashboard")
    parser.add_argument("--no-game", action="store_true", help="Do not auto-launch the Pygame window")
    parser.add_argument("--no-browser", action="store_true", help="Run Streamlit in headless mode")
    args = parser.parse_args()

    api_url = f"http://127.0.0.1:{args.api_port}"
    env = os.environ.copy()
    env["ARCADE_API_PORT"] = str(args.api_port)
    env["ARCADE_API_URL"] = api_url

    procs: list[subprocess.Popen[bytes]] = []
    try:
        print(f"[1/3] Starting Flask API on {api_url} ...")
        flask_proc = subprocess.Popen(
            [sys.executable, str(ROOT_DIR / "backend" / "app.py")],
            cwd=str(ROOT_DIR),
            env=env,
        )
        procs.append(flask_proc)

        if not wait_for_api(api_url):
            print("Warning: Flask API did not respond in time; continuing anyway.")

        print(f"[2/3] Starting Streamlit Command Center on http://127.0.0.1:{args.ui_port} ...")
        st_cmd = [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(ROOT_DIR / "dashboard" / "app.py"),
            "--server.port",
            str(args.ui_port),
            "--browser.gatherUsageStats",
            "false",
        ]
        if args.no_browser:
            st_cmd.extend(["--server.headless", "true"])

        st_proc = subprocess.Popen(
            st_cmd, cwd=str(ROOT_DIR), env=env, stdin=subprocess.DEVNULL
        )
        procs.append(st_proc)

        if not args.no_game:
            print("[3/3] Launching Pygame Neon Void Dodger ...")
            game_proc = subprocess.Popen(
                [sys.executable, str(ROOT_DIR / "game" / "main.py"), "--api-url", api_url],
                cwd=str(ROOT_DIR),
                env=env,
            )
            procs.append(game_proc)

        print("All services running. Press Ctrl+C to stop.")
        while True:
            if flask_proc.poll() is not None or st_proc.poll() is not None:
                break
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nShutting down Neon Void Arcade...")
    finally:
        for proc in reversed(procs):
            if proc.poll() is None:
                proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()
