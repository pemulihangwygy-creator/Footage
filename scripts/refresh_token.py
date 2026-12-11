#!/usr/bin/env python3
"""Perpanjang token akses Instagram jangka panjang (berlaku ~60 hari).

Dijalankan di komputer Anda sendiri (bukan di sandbox agent), karena
perlu akses jaringan ke Graph API dan/atau `gh` yang sudah login.

  IG_ACCESS_TOKEN=... python scripts/refresh_token.py --update-gh-secret
  # atau: python scripts/refresh_token.py | gh secret set IG_ACCESS_TOKEN

Token tidak pernah dicetak ke log bila --update-gh-secret dipakai.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request

from instagram_sync import DEFAULT_BASE, SyncError, api_get, redact

SECRET_NAME = "IG_ACCESS_TOKEN"


def refresh(base: str, token: str) -> dict:
    query = urllib.parse.urlencode(
        {"grant_type": "ig_refresh_token", "access_token": token}
    )
    url = f"{base.rstrip('/')}/refresh_access_token?{query}"
    return api_get(url, token)


def main() -> int:
    parser = argparse.ArgumentParser(description="Perpanjang token Instagram Graph API")
    parser.add_argument(
        "--update-gh-secret",
        action="store_true",
        help="langsung set GitHub Actions secret (butuh gh CLI sudah login)",
    )
    parser.add_argument("--repo", default=None, help="opsional: owner/repo untuk gh")
    args = parser.parse_args()

    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if not token:
        print("IG_ACCESS_TOKEN belum disetel.", file=sys.stderr)
        return 2
    base = os.environ.get("IG_API_BASE", DEFAULT_BASE)
    if "graph.facebook.com" in base:
        print(
            "Refresh otomatis hanya didukung untuk Instagram Login "
            "(graph.instagram.com). Untuk Facebook Login, ulangi alur OAuth "
            "untuk mendapatkan token jangka panjang yang baru.",
            file=sys.stderr,
        )
        return 2

    try:
        data = refresh(base, token)
    except SyncError as exc:
        print(f"Gagal memperpanjang token: {exc}", file=sys.stderr)
        return 1

    new_token = data.get("access_token")
    if not new_token:
        print(f"Respons tidak berisi token: {redact(data, token)}", file=sys.stderr)
        return 1

    if args.update_gh_secret:
        command = ["gh", "secret", "set", SECRET_NAME]
        if args.repo:
            command += ["--repo", args.repo]
        try:
            subprocess.run(command, input=new_token, text=True, check=True)
        except (subprocess.CalledProcessError, FileNotFoundError):
            print(
                "Gagal menyetel secret. Pastikan gh CLI terpasang & login, lalu jalankan "
                f"`python scripts/refresh_token.py | gh secret set {SECRET_NAME}`.",
                file=sys.stderr,
            )
            return 1
        print(
            f"Secret {SECRET_NAME} diperbarui. Berlaku ~{data.get('expires_in', '?')} "
            "detik lagi. Token tidak ditampilkan."
        )
    else:
        # Sengaja hanya mencetak token mentah agar bisa di-pipe ke `gh secret set`.
        sys.stdout.write(new_token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
