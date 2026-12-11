#!/usr/bin/env python3
"""Memicu sinkronisasi Instagram dari branch kerja ini.

GitHub tidak mendaftarkan workflow_dispatch dari branch selain default,
jadi pemicunya adalah `push` yang menyentuh scripts/**. Skrip ini mengubah
file penanda kecil lalu commit+push, yang akan menjalankan workflow.

Dijalankan oleh agent dari sandbox (cukup butuh akses api.github.com), atau
oleh Anda dari komputer sendiri setelah `gh auth login`.

  python scripts/trigger_sync.py           # commit + push penanda
  python scripts/trigger_sync.py --check  # hanya lihat status run terakhir
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

MARKER = Path(__file__).resolve().parent / ".sync-trigger"


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Picu sinkronisasi footage")
    parser.add_argument("--check", action="store_true", help="lihat run terakhir")
    args = parser.parse_args()

    if args.check:
        try:
            print(
                subprocess.run(
                    ["gh", "run", "list", "--workflow", "instagram-sync.yml", "--limit", "5"],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            print("Gagal membaca daftar run. Pastikan gh CLI terpasang & login.", file=sys.stderr)
            return 1
        return 0

    branch = git("branch", "--show-current")
    if not branch:
        print("Tidak bisa menentukan branch saat ini.", file=sys.stderr)
        return 1

    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    MARKER.write_text(f"triggered_at={stamp}\nbranch={branch}\n", encoding="utf-8")

    try:
        git("add", str(MARKER))
        subprocess.run(
            ["git", "commit", "-m", f"chore(footage): trigger sync {stamp}"],
            check=True,
            capture_output=True,
            text=True,
        )
        git("push", "origin", f"HEAD:{branch}")
    except subprocess.CalledProcessError as exc:
        print(f"Gagal commit/push: {(exc.stderr or '').strip()}", file=sys.stderr)
        return 1

    print(f"Penanda di-push ke {branch} ({stamp}). Workflow akan berjalan.")
    print("Cek:  python scripts/trigger_sync.py --check")
    print("Lalu: git pull  -> saya bisa membaca catalog/instagram.json dan footage/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
