# Log Penggunaan Bantuan AI

| tanggal | task | bagian yang dibantu AI | anggota yang meninjau |
|---|---|---|---|
| 2026-12-11 | T0 | Persiapan struktur repo (`requirements.txt`, `.gitignore`, `legacy/demo_pb1.py`, `tests/test_pb1_dasar.py`, `docs/LOG_BANTUAN_AI.md`) | - |
| 2026-12-11 | T1 | Nonce transaksi v2, pengembangan PoW (`difficulty` di header, `MAKS_NONCE`, `cek_pow`), serta test `test_nonce.py` dan `test_pow.py` | - |
| 2026-12-11 | T2 | Persistensi chain atomik (`storage.py`) dan unit test (`tests/test_storage.py`) | - |
| 2026-12-11 | T3 | Smart contract `KontrakLaporan`, world state, replay deterministik (`contract.py`), integrasi ke `blockchain.py`, dan `tests/test_contract.py` | - |
| 2026-12-11 | T4 | Lapisan P2P TCP socket, framing, connection pool, heartbeat, dedup koneksi (`p2p.py`), dan `tests/test_p2p.py` | - |
| 2026-12-11 | T5 | Integrasi `node.py` (P2P socket, storage, contract, semua endpoint HTTP API §7, tag log §10) dan `tests/test_node_integrasi.py` | - |
| 2026-12-11 | T6 | Konfigurasi Docker (`Dockerfile`, `docker-compose.yml`, `.env.example`, `.dockerignore`) | - |
| 2026-12-11 | T7 | Web app Flask CRUD, identitas demo, template Jinja + CSS (`webapp/app.py`, `webapp/klien_node.py`, `webapp/templates/*`, `webapp/static/style.css`, `tools/seed_demo.py`) | - |
| 2026-12-11 | T8 | Indexer SQLite satu arah chain->DB, rebuild, checksum (`webapp/db.py`, `webapp/indexer.py`, `tests/test_indexer.py`) | - |
| 2026-12-11 | T9 | Halaman Integritas & Jaringan (`webapp/templates/integritas.html`, `webapp/templates/jaringan.html`, route `/integritas` & `/jaringan`) | - |
| 2026-12-11 | T10 | Alat bantu demo (`tools/serang_tanpa_pow.py`, `tools/uji_replay.py`, `tools/uji_pelanggaran.py`) | - |
| 2026-12-11 | T11 | Gladi otomatis CP1-CP12 (`tools/gladi_checkpoint.py`) dan test end-to-end (`tests/test_tools_dan_gladi.py`) | - |
| 2026-12-11 | T12 | Dokumentasi teknis (`README.md`, `docs/ARSITEKTUR.md`, `docs/DEMO.md`, `docs/BAHAN_LAPORAN.md`) | - |
