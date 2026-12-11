#!/usr/bin/env python3
"""Sinkronisasi media dari Instagram Graph API ke repositori Footage.

Sumber data yang dipakai HANYA API resmi Instagram (Instagram API with
Instagram Login / Instagram API with Facebook Login), untuk akun profesional
yang memberikan otorisasi kepada token yang dipakai. Tidak ada scraping,
tidak ada bypass login, tidak ada akses ke konten privat pihak lain.

Kenapa skrip ini ada: sandbox agent tidak bisa membuka graph.instagram.com
secara langsung (jaringan dibatasi), sedangkan runner GitHub Actions bisa.
Skrip ini dijalankan di runner, lalu hasilnya (katalog JSON + opsional file
media) di-commit ke branch supaya agent bisa membacanya lewat `git pull`.

Variabel lingkungan:
  IG_ACCESS_TOKEN  token akses jangka panjang (WAJIB). Jangan pernah ditaruh
                   di source code, argumen CLI, atau chat.
  IG_API_BASE      default https://graph.instagram.com
                   (pakai https://graph.facebook.com untuk login via Facebook)
  IG_USER_ID       wajib bila IG_API_BASE=graph.facebook.com, karena endpoint
                   memakai /{ig-user-id}/media, bukan /me/media

Dependensi: Python 3.9+ standar library saja, tidak perlu pip install.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_BASE = "https://graph.instagram.com"
FIELDS = (
    "id,caption,media_type,media_url,thumbnail_url,permalink,timestamp,"
    "children{id,media_type,media_url,thumbnail_url}"
)
USER_AGENT = "FootageSync/1.0 (stdlib urllib)"

EXT_BY_CTYPE = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
}
ALLOWED_EXT = set(EXT_BY_CTYPE.values())


class SyncError(Exception):
    """Kesalahan yang aman ditampilkan ke pengguna (tanpa token)."""


def redact(text: object, token: str | None) -> str:
    """Buang token dari teks sebelum ditampilkan / disimpan di log."""
    result = str(text)
    if token:
        result = result.replace(token, "***")
    return re.sub(r"(access_token=)[^&\s\"']+", r"\1***", result)


def api_get(url: str, token: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise SyncError(
            f"HTTP {exc.code} dari Graph API: {redact(body, token)[:600]}"
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SyncError(
            f"Gagal terhubung ke Graph API: {redact(exc, token)[:300]}"
        ) from None
    except json.JSONDecodeError:
        raise SyncError("Balasan Graph API bukan JSON yang valid") from None


def media_endpoint(base: str) -> str:
    """Endpoint daftar media, menyesuaikan jenis login Instagram."""
    user_id = os.environ.get("IG_USER_ID", "").strip()
    if "graph.facebook.com" in base:
        if not user_id:
            raise SyncError(
                "Login via Facebook butuh IG_USER_ID (ID akun Instagram profesional)"
            )
        owner = urllib.parse.quote(user_id, safe="")
    else:
        owner = urllib.parse.quote(user_id, safe="") if user_id else "me"
    return f"{base.rstrip('/')}/{owner}/media"


def list_media(base: str, token: str, limit: int, max_pages: int) -> list[dict]:
    """Ambil daftar media milik akun pemilik token, dengan paginasi."""
    params = {
        "fields": FIELDS,
        "limit": min(limit, 100),
        "access_token": token,
    }
    url: str | None = f"{media_endpoint(base)}?{urllib.parse.urlencode(params)}"
    items: list[dict] = []
    pages = 0
    while url and len(items) < limit and pages < max_pages:
        data = api_get(url, token)
        if "error" in data:
            raise SyncError(f"Graph API error: {redact(data['error'], token)[:600]}")
        items.extend(data.get("data", []))
        url = (data.get("paging") or {}).get("next")
        pages += 1
    return items[:limit]


def sources_for(item: dict, thumbnails_only: bool) -> list[tuple[str, str]]:
    """Kembalikan pasangan (url, media_type) untuk satu postingan."""
    found: list[tuple[str, str]] = []
    children = (item.get("children") or {}).get("data") or []
    entries = children if children else [item]
    for entry in entries:
        kind = entry.get("media_type", item.get("media_type", "IMAGE"))
        primary = entry.get("media_url")
        thumb = entry.get("thumbnail_url")
        chosen = thumb if (thumbnails_only and thumb) else (primary or thumb)
        if chosen:
            found.append((chosen, kind))
    return found


def stem_for(item: dict, index: int) -> str:
    stamp = re.sub(r"[^0-9]", "", str(item.get("timestamp") or ""))[:14].ljust(14, "0")
    ident = re.sub(r"[^A-Za-z0-9_-]", "", str(item.get("id") or ""))[:24]
    return f"{stamp}_{ident}_{index:02d}"


def download(
    url: str,
    dest_dir: Path,
    stem: str,
    media_type: str,
    max_bytes: int,
    token: str,
) -> tuple[Path, int, str]:
    """Unduh satu media ke disk; kembalikan (path, ukuran, sha256)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = None
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
            declared = int(resp.headers.get("Content-Length") or 0)
            if declared and declared > max_bytes:
                raise SyncError(f"file terlalu besar ({declared} byte), dilewati")
            ext = EXT_BY_CTYPE.get(
                ctype, ".mp4" if media_type == "VIDEO" else ".jpg"
            )
            if ext not in ALLOWED_EXT:
                ext = ".jpg"
            tmp = dest_dir / f".{stem}{ext}.part"
            final = dest_dir / f"{stem}{ext}"
            digest = hashlib.sha256()
            total = 0
            with tmp.open("wb") as handle:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise SyncError(
                            f"file melebihi batas {max_bytes} byte, dilewati"
                        )
                    handle.write(chunk)
                    digest.update(chunk)
            tmp.replace(final)
            return final, total, digest.hexdigest()
    except SyncError:
        raise
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SyncError(f"gagal mengunduh media: {redact(exc, token)[:300]}") from None
    finally:
        if tmp and tmp.exists():
            tmp.unlink(missing_ok=True)


def load_catalog(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_catalog(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    tmp.replace(path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sinkronisasi media Instagram Graph API -> repo Footage"
    )
    parser.add_argument("--limit", type=int, default=25, help="jumlah postingan terbaru")
    parser.add_argument("--max-pages", type=int, default=10, help="batas halaman API")
    parser.add_argument("--max-file-mb", type=float, default=20.0, help="batas per file (MB)")
    parser.add_argument("--max-total-mb", type=float, default=80.0, help="batas total unduhan (MB)")
    parser.add_argument("--out-dir", default="footage", help="folder file media")
    parser.add_argument("--catalog", default="catalog/instagram.json", help="file katalog JSON")
    parser.add_argument("--metadata-only", action="store_true", help="jangan unduh media")
    parser.add_argument("--thumbnails-only", action="store_true", help="video: ambil thumbnail saja")
    parser.add_argument("--dry-run", action="store_true", help="tampilkan daftar, tanpa menulis file")
    return parser


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    base = os.environ.get("IG_API_BASE", DEFAULT_BASE).strip() or DEFAULT_BASE

    if not token:
        print(
            "IG_ACCESS_TOKEN belum disetel. Simpan token sebagai GitHub Actions "
            "secret (Settings > Secrets and variables > Actions), jangan di chat.",
            file=sys.stderr,
        )
        return 2

    try:
        items = list_media(base, token, args.limit, args.max_pages)
    except SyncError as exc:
        print(f"Gagal mengambil daftar media: {exc}", file=sys.stderr)
        return 1

    print(f"Ditemukan {len(items)} postingan dari akun yang berwenang.")
    if args.dry_run:
        for item in items:
            print(
                f"  - {item.get('timestamp', '?')} | {item.get('media_type', '?')} "
                f"| {item.get('id', '?')} | {item.get('permalink', '')}"
            )
        return 0

    catalog_path = Path(args.catalog)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    previous = {
        entry.get("id"): entry
        for entry in load_catalog(catalog_path).get("items", [])
        if entry.get("id")
    }

    max_bytes = int(args.max_file_mb * 1024 * 1024)
    max_total = int(args.max_total_mb * 1024 * 1024)
    total_bytes = 0
    downloaded = 0
    skipped = 0
    results: dict[str, dict] = {}

    for item in items:
        ident = str(item.get("id") or "")
        old = previous.get(ident)
        files = list((old or {}).get("files") or [])
        if files and all((Path(f["path"]).exists()) for f in files):
            skipped += 1
        elif not args.metadata_only and total_bytes < max_total:
            files = []
            for index, (url, kind) in enumerate(
                sources_for(item, args.thumbnails_only), start=1
            ):
                if total_bytes >= max_total:
                    break
                try:
                    path, size, sha = download(
                        url, out_dir, stem_for(item, index), kind, max_bytes, token
                    )
                except SyncError as exc:
                    print(f"  !lewati {ident}#{index}: {redact(exc, token)}", file=sys.stderr)
                    continue
                total_bytes += size
                downloaded += 1
                files.append(
                    {
                        "path": path.as_posix(),
                        "bytes": size,
                        "sha256": sha,
                        "media_type": kind,
                    }
                )
        results[ident] = {
            "id": ident,
            "media_type": item.get("media_type"),
            "caption": item.get("caption"),
            "permalink": item.get("permalink"),
            "timestamp": item.get("timestamp"),
            "files": files,
        }

    merged = dict(previous)
    merged.update(results)
    ordered = sorted(
        merged.values(), key=lambda entry: entry.get("timestamp") or "", reverse=True
    )
    payload = {
        "schema_version": 1,
        "synced_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Instagram Graph API (media milik akun yang mengotorisasi token)",
        "api_base": base,
        "item_count": len(ordered),
        "items": ordered,
    }
    save_catalog(catalog_path, payload)
    print(
        f"Selesai: {downloaded} file baru, {skipped} postingan sudah ada, "
        f"katalog {catalog_path} ({len(ordered)} entri)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(run())
