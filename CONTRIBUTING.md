# Kontribusi

Terima kasih sudah tertarik berkontribusi ke `runpod-tui`.

## Menjalankan lokal

```bash
git clone https://github.com/nawa316/runpod-tui.git
cd runpod-tui
./runpod-tui --help
```

Butuh Python 3.9+ dengan modul `curses`. Tidak ada dependensi pip.

Untuk mencoba tanpa memakai kredit Runpod, tes memakai mock API:

```bash
python3 tests/pty_test.py    # harus mencetak PASS
```

## Struktur

- `runpod_tui.py` — seluruh aplikasi (API client, config, TUI curses)
- `tests/mock_server.py` — tiruan REST API v2 Runpod untuk tes
- `tests/pty_test.py` — menjalankan TUI lewat pty, menguji stop/start/terminate
- `.github/workflows/ci.yml` — CI: compile + smoke test di beberapa versi Python

## Gaya kode

- Python stdlib saja; jangan menambah dependensi runtime tanpa diskusi di issue.
- Ikuti gaya yang ada: 4 spasi, nama `snake_case`, fungsi kecil dan jelas.
- Aksi destruktif (terminate) wajib meminta konfirmasi.
- Jangan pernah menulis API key/token ke log, pesan error, atau commit.

## Pull request

1. Buat branch dari `main` (`feat/...`, `fix/...`).
2. Pastikan `python3 tests/pty_test.py` lulus.
3. Jelaskan perubahan dan cara mengujinya di deskripsi PR.
4. Satu PR sebaiknya fokus pada satu hal.

## Melaporkan bug

Sertakan versi Python, OS/Termux, langkah reproduksi, dan output error
(API key sudah disensor). Untuk masalah API Runpod, cek juga
[dokumentasi resmi](https://docs.runpod.io/).
