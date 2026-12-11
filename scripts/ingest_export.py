#!/usr/bin/env python3
"""Olah arsip "Download your information" dari Instagram (JALUR TANPA TOKEN).

Instagram menyediakan ekspor resmi berisi ZIP dengan foto/video dan metadata
JSON. Skrip ini mengekstrak media ke footage/, menulis katalog JSON, dan
mencocokkan caption/timestamp dari berkas JSON bila tersedia.

Cara mendapatkan ZIP: Instagram / Accounts Center -> Your information and
permissions -> Download your information -> format JSON -> unduh, lalu
letakkan di workspace atau unggah ke Google Drive yang terhubung.

  python scripts/ingest_export.py --zip export.zip
  python scripts/ingest_export.py --zip export.zip --dry-run

Tidak ada koneksi jaringan, tidak ada kredensial, standar library saja.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

MEDIA_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".mp4", ".mov"}
VIDEO_EXT = {".mp4", ".mov"}


def safe_stem(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(name).name)
    return stem[:120] or "media"


def read_captions(archive: zipfile.ZipFile) -> dict[str, dict]:
    """Kumpulkan caption/waktu dari JSON ekspor, dikunci path relatif media."""
    found: dict[str, dict] = {}
    for info in archive.infolist():
        if not info.filename.lower().endswith(".json") or info.is_dir():
            continue
        try:
            payload = json.loads(archive.read(info).decode("utf-8", "replace"))
        except (json.JSONDecodeError, OSError, RuntimeError):
            continue
        posts = payload if isinstance(payload, list) else [payload]
        for post in posts:
            if not isinstance(post, dict):
                continue
            media = post.get("media") or []
            for entry in media:
                if not isinstance(entry, dict):
                    continue
                uri = entry.get("uri") or entry.get("path")
                if not uri:
                    continue
                found[str(uri).lstrip("/")] = {
                    "caption": entry.get("title") or post.get("title"),
                    "timestamp": entry.get("creation_timestamp")
                    or post.get("creation_timestamp"),
                }
    return found


def ingest(
    zip_path: Path,
    out_dir: Path = Path("footage"),
    catalog_path: Path = Path("catalog/instagram-export.json"),
    max_file_mb: float = 50.0,
    dry_run: bool = False,
) -> dict:
    if not zip_path.is_file():
        raise ValueError(f"berkas ZIP tidak ditemukan: {zip_path}")

    max_bytes = int(max_file_mb * 1024 * 1024)
    previous: dict[str, dict] = {}
    if catalog_path.exists():
        try:
            previous = {
                item["source_path"]: item
                for item in json.loads(catalog_path.read_text(encoding="utf-8")).get(
                    "items", []
                )
            }
        except (json.JSONDecodeError, OSError, KeyError):
            previous = {}

    entries: dict[str, dict] = {}
    skipped = 0
    with zipfile.ZipFile(zip_path) as archive:
        captions = read_captions(archive)
        for info in archive.infolist():
            if info.is_dir() or info.filename.startswith("__MACOSX/"):
                continue
            ext = Path(info.filename).suffix.lower()
            if ext not in MEDIA_EXT:
                continue
            key = info.filename.lstrip("/")
            if info.file_size > max_bytes:
                print(f"  !lewati {key}: {info.file_size} byte (melebihi batas)", file=sys.stderr)
                skipped += 1
                continue
            old = previous.get(key)
            if old and Path(old["files"][0]["path"]).exists():
                entries[key] = old
                continue
            if dry_run:
                entries[key] = {"source_path": key, "files": []}
                continue

            raw = archive.read(info)
            digest = hashlib.sha256(raw).hexdigest()
            out_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{digest[:10]}_{safe_stem(info.filename)}"
            target = out_dir / filename
            target.write_bytes(raw)
            meta = captions.get(key, {})
            entries[key] = {
                "id": f"export:{digest[:16]}",
                "source_path": key,
                "caption": meta.get("caption"),
                "timestamp": meta.get("timestamp"),
                "media_type": "VIDEO" if ext in VIDEO_EXT else "IMAGE",
                "files": [
                    {
                        "path": target.as_posix(),
                        "bytes": len(raw),
                        "sha256": digest,
                        "media_type": "VIDEO" if ext in VIDEO_EXT else "IMAGE",
                    }
                ],
            }

    ordered = sorted(entries.values(), key=lambda item: item["source_path"])
    payload = {
        "schema_version": 1,
        "synced_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Instagram data export (Download your information) — offline, tanpa token",
        "zip": zip_path.name,
        "item_count": len(ordered),
        "items": ordered,
    }
    if not dry_run:
        catalog_path.parent.mkdir(parents=True, exist_ok=True)
        catalog_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return {"payload": payload, "skipped": skipped}


def main() -> int:
    parser = argparse.ArgumentParser(description="Olah ekspor data Instagram (offline)")
    parser.add_argument("--zip", required=True, type=Path, help="path berkas ZIP ekspor")
    parser.add_argument("--out-dir", type=Path, default=Path("footage"))
    parser.add_argument(
        "--catalog", type=Path, default=Path("catalog/instagram-export.json")
    )
    parser.add_argument("--max-file-mb", type=float, default=50.0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    try:
        result = ingest(
            args.zip, args.out_dir, args.catalog, args.max_file_mb, args.dry_run
        )
    except (ValueError, zipfile.BadZipFile) as exc:
        print(f"Gagal memproses ekspor: {exc}", file=sys.stderr)
        return 1

    payload = result["payload"]
    mode = " (dry-run, tidak ada file ditulis)" if args.dry_run else ""
    print(
        f"Selesai{mode}: {payload['item_count']} media, "
        f"{result['skipped']} dilewati, katalog {args.catalog}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
