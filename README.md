# runpod-tui

[![CI](https://github.com/nawa316/runpod-tui/actions/workflows/ci.yml/badge.svg)](https://github.com/nawa316/runpod-tui/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)

TUI kecil (Python + curses) untuk mengelola Runpod Pods langsung dari Termux
maupun desktop Linux/macOS. Tanpa dependensi pihak ketiga.

```bash
git clone https://github.com/nawa316/runpod-tui.git
cd runpod-tui
./runpod-tui
```

## Fitur

- Daftar pod: nama, status, spesifikasi (GPU/CPU), biaya $/jam, uptime
- Utilisasi live: CPU %, RAM %, GPU % (dan VRAM per GPU di panel detail)
- Aksi: **start** (resume), **pause** (stop, disk tetap), **restart**, **terminate** (permanen)
- Konfirmasi untuk pause/restart/terminate
- Auto-refresh (default 10 detik, bisa dimatikan / diubah)
- Saldo akun di header, total $/jam pod yang sedang running
- Panel detail: image, perintah SSH (proxy/direct), port mapping
- Banner error API (401/403/429/network)

## Pakai

```bash
runpod-tui            # jalankan
runpod-tui --setup    # ganti API key
runpod-tui --refresh 30
```

Pertama kali dijalankan, API key diminta (input tersembunyi) dan disimpan di
`~/.config/runpod-tui/config.json` dengan permission `600`.

Alternatif via environment:

```bash
export RUNPOD_API_KEY="rpa_..."
export RUNPOD_API_BASE="https://api.runpod.io/v2"   # opsional
```

Scope key yang dibutuhkan: `pods:read`, `pods:write`; tambahkan akses billing
read agar saldo muncul (kalau tidak, header menampilkan `?`).

## Tombol

| Tombol | Aksi |
| --- | --- |
| `j` / `k`, panah | pindah pod |
| `g` / `G` | ke atas / bawah |
| `s` | start (resume) |
| `p` | pause (stop, disk tetap) |
| `R` | restart |
| `x` | terminate (permanen, ada konfirmasi) |
| `r` | refresh sekarang |
| `a` | auto-refresh on/off |
| `q` | keluar |

## Catatan

- Pause memakai aksi `stop` Runpod: compute dilepas, volume/persistent disk tetap.
- Terminate = `DELETE` pod: tidak bisa dibatalkan, persistent storage host-local ikut hilang.
- Endpoint yang dipakai: `GET /v2/pods`, `GET /v2/pods/{id}` (metrics), `POST /v2/pods/{id}/action`, `GET /v2/billing/balance`.
- Metrics hanya tersedia untuk pod `RUNNING`; `GET /v2/pods` tidak mengembalikan runtime,
  jadi tiap pod running di-fetch satu per satu. Perbesar interval (`--refresh 30`) kalau
  kena rate limit (banner akan menampilkan HTTP 429).

## Tes

```bash
python3 tests/pty_test.py     # mock API + terminal palsu: stop/start/terminate
```

## Instalasi

Butuh Python 3.9+ dengan modul `curses` (Termux: `pkg install python`).
Tidak ada paket pip yang perlu dipasang.

```bash
git clone https://github.com/nawa316/runpod-tui.git
cd runpod-tui
./runpod-tui                 # langsung dari folder repo
# atau pasang sebagai perintah:
install -m 755 runpod-tui ~/.local/bin/runpod-tui
```

## Kontribusi

Lihat [CONTRIBUTING.md](CONTRIBUTING.md). Ringkasnya: stdlib only,
`python3 tests/pty_test.py` harus PASS, dan aksi destruktif wajib konfirmasi.

## Lisensi

MIT - lihat [LICENSE](LICENSE).
