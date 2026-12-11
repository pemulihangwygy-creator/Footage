# Footage

Repositori untuk mengumpulkan dan mengolah footage. Branch kerja: `arena/8e6bf9b6-footage`.

## Bisa tidaknya agent mengakses Instagram

Jujur saja, hasil pengecekan di sesi ini:

| Jalur | Status |
| --- | --- |
| Konektor Instagram / GitHub di Arena | `unsupported` (tidak tersedia sebagai konektor) |
| `curl` langsung dari sandbox ke `instagram.com`, `graph.instagram.com`, `graph.facebook.com` | **Diblokir** jaringan sandbox (hanya `github.com`, `api.github.com`, `registry.npmjs.org`, `pypi.org`, dll. yang diizinkan) |
| `api.github.com` lewat `gh` / git | ✅ Jalan (login sebagai `pemulihangwygy-creator`) |
| Halaman publik `about.instagram.com`, `help.instagram.com`, dokumentasi Graph API | ✅ Bisa dibaca lewat tool web |
| Halaman `www.instagram.com/...` (profil/postingan, butuh login) | ❌ HTTP 400/404 |
| Pencarian web atas profil publik yang terindeks | ✅ Hanya metadata/snippet, bukan media |
| **Instagram Graph API resmi** | ✅ Bisa dipakai, tapi butuh token dari akun Anda |

Jadi: **tidak ada cara sakti** untuk login sebagai Anda, membuka akun privat orang lain, atau menembus pembatasan jaringan. Saya juga tidak akan mencoba scraping atau meminta kata sandi/token di chat.

Yang **bisa** saya lakukan: membangun *jembatan* agar konten resmi sampai ke workspace saya.

## Jembatan yang sudah dibuat

```
Akun IG profesional Anda
        │  OAuth (dilakukan Anda, di browser Meta)
        ▼
IG_ACCESS_TOKEN ──► GitHub Actions secret   ← token TIDAK pernah lewat chat/repo
                          │
      GitHub Actions runner (punya akses ke graph.instagram.com)
                          │  scripts/instagram_sync.py
                          ▼
        catalog/instagram.json  +  footage/*  +  artifact
                          │  git push ke branch ini
                          ▼
              `git pull` di sandbox ──► SAYA BISA BACA & OLAH
```

Saya tidak memanggil Graph API langsung; saya membaca hasil sinkronisasi yang sudah berada di repo. Secara praktis itu berarti saya bisa mengakses metadata dan file media Anda sendiri, dan mengerjakannya (edit, katalog, slides, dll.).

> **Temuan penting saat implementasi:** GitHub hanya mendaftarkan `workflow_dispatch` / `schedule` dari **branch default** (`gh workflow list` → `total_count: 0`, dispatch by filename → 404). Karena sesi ini bekerja di branch `arena/8e6bf9b6-footage` dan saya tidak boleh push ke branch lain, workflow ini memakai pemicu **`push` pada branch ini** dengan filter `paths: scripts/**`. Commit balasan bot hanya menyentuh `catalog/` dan `footage/`, jadi tidak memicu dirinya berulang. Setelah PR dari branch ini di-merge ke `main`, tombol manual dan jadwal harian juga aktif.

### Isi repo

| File | Fungsi |
| --- | --- |
| `scripts/instagram_sync.py` | Ambil daftar media via Graph API, unduh file, tulis katalog JSON. Standar library Python saja, tanpa `pip install`. |
| `scripts/refresh_token.py` | Perpanjang token jangka panjang (~60 hari), opsional langsung update GitHub secret. |
| `scripts/trigger_sync.py` | Picu sync dari sandbox: ubah penanda di `scripts/`, commit, push; `--check` melihat run terakhir. |
| `scripts/ingest_export.py` | Jalur **tanpa token**: olah ZIP *Download your information* jadi `footage/` + katalog, lengkap dengan caption & timestamp. |
| `.github/workflows/instagram-sync.yml` | Runner penghubung: push di branch ini + tombol manual + jadwal harian (setelah merge), commit hasil, unggah artifact. |
| `tests/test_instagram_sync.py` | Tes dengan server Graph API palsu, tanpa kredensial. |
| `catalog/instagram.json` | Katalog metadata (dibuat saat sync pertama; tidak berisi token / `media_url`). |
| `footage/` | File media hasil unduhan (di-ignore Git, di-commit oleh workflow bila diizinkan). |

## Cara mengaktifkan (3 langkah, semua di pihak Anda)

1. **Siapkan akses resmi.** Ubah akun Instagram menjadi *Professional* (Creator/Business), buat app di Meta for Developers dengan produk **Instagram API with Instagram Login**, lalu jalankan alur OAuth untuk mendapatkan *long-lived access token* dengan scope `instagram_business_basic`. Dokumentasi: <https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login>. Catatan: API ini hanya untuk akun profesional yang **memberi otorisasi ke app Anda** — bukan untuk membaca akun sembarangan. Bila Anda memakai varian *Instagram API with Facebook Login*, set juga `IG_API_BASE=https://graph.facebook.com` dan secret `IG_USER_ID` berisi ID akun Instagram profesional Anda.
2. **Simpan token sebagai secret**, bukan di chat: buka repo → **Settings → Secrets and variables → Actions → New repository secret**, nama `IG_ACCESS_TOKEN`. (Atau dari komputer Anda: `python scripts/refresh_token.py | gh secret set IG_ACCESS_TOKEN`.)
3. **Jalankan sync.** Cukup beri tahu saya setelah secret terpasang. Dari sandbox saya jalankan:
   ```bash
   python scripts/trigger_sync.py          # push penanda -> workflow jalan
   python scripts/trigger_sync.py --check # lihat status run
   git pull                               # tarik catalog/instagram.json + footage/
   ```
   Dari komputer Anda juga bisa: `python scripts/trigger_sync.py`, atau edit ringan file di `scripts/` lalu push. Selama secret belum ada, workflow tetap jalan tapi hanya menjalankan tes dan **melewati** sinkronisasi dengan pesan notice (tidak gagal/merah). Setelah branch ini di-merge ke `main`, tersedia pula:
   ```bash
   gh workflow run instagram-sync.yml --ref main -f limit=25 -f include_media=true
   ```

Token long-lived kedaluwarsa ~60 hari; perpanjang dengan:
```bash
IG_ACCESS_TOKEN=... python scripts/refresh_token.py --update-gh-secret
```

### Menjalankan & menguji secara lokal

```bash
python -m unittest discover -s tests -v          # tes, tanpa kredensial
IG_ACCESS_TOKEN=... python scripts/instagram_sync.py --dry-run --limit 10
IG_ACCESS_TOKEN=... python scripts/instagram_sync.py --limit 25
```

Opsi penting: `--metadata-only`, `--thumbnails-only` (video cukup thumbnail), `--max-file-mb`, `--max-total-mb`, `--out-dir`, `--catalog`.

## Jalur alternatif tanpa token (paling cepat, bisa dipakai detik ini)

Kalau Anda tidak mau mengurus app Meta:

- **Ekspor data resmi Instagram**: Settings → Accounts Center → *Your information and permissions* → *Download your information* → pilih format **JSON** → unggah ZIP-nya ke **Google Drive** (sudah terhubung) atau lampirkan ke workspace. Lalu:
  ```bash
  python scripts/ingest_export.py --zip export.zip --dry-run   # lihat isinya dulu
  python scripts/ingest_export.py --zip export.zip              # -> footage/ + catalog/instagram-export.json
  ```
  Skrip mengekstrak foto/video, menghitung SHA-256, mencocokkan caption/timestamp dari JSON ekspor, dan aman dijalankan ulang (file yang sudah ada tidak diproses ulang).
- **File yang sudah ada di Drive**: saya bisa membaca daftar dan metadata video di Drive Anda, lalu mengolah file yang Anda tunjuk.
- **Upload langsung**: taruh file video/foto di workspace atau repo ini, lalu sebut namanya.

## Status teruji (11 Desember 2026)

- `python -m unittest discover -s tests -v` → **10 tes lulus** (server Graph API palsu + ZIP ekspor sintetis), tanpa kredensial.
- Push ke branch ini memicu run `Sync Instagram footage` → **success**; tes jalan di runner, sinkronisasi dilewati dengan notice karena `IG_ACCESS_TOKEN` belum ada.
- `gh workflow list` masih kosong dan dispatch by filename menghasilkan 404 — sesuai aturan GitHub tentang branch default, bukan kesalahan konfigurasi.
- **Belum bisa diuji**: pemanggilan Graph API sungguhan, karena memerlukan token yang hanya Anda yang bisa membuatnya. Semua jalur kode sudah diuji dengan respons tiruan.

## Batasan & keamanan

- Tidak ada login otomatis, tidak ada scraping, tidak ada akses ke konten privat pihak lain, tidak ada upaya melewati allowlist jaringan.
- Token hanya boleh hidup di GitHub Actions secret / `.env` lokal yang sudah di-`.gitignore`. Skrip menyamarkan token di semua pesan error; katalog tidak menyimpan `access_token` maupun `media_url` (URL media Graph API bersifat sementara).
- File media dibatasi per file dan per run agar repo tidak membengkak; versi penuh juga tersedia sebagai Actions artifact (retensi 14 hari). Untuk arsip besar, simpan di Drive dan biarkan repo berisi metadata saja.
