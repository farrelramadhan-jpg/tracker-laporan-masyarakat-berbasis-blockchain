# Blockchain Laporan Masyarakat (Project Based 2)

Aplikasi web CRUD pelayanan publik (**sistem laporan masyarakat**) berbasis Python/Flask yang memakai **blockchain buatan sendiri** sebagai lapisan pencatatan. Dibangun dari nol tanpa Ethereum, EVM, gas fee, atau pustaka blockchain pihak ketiga.

## Ringkasan Arsitektur & Fitur

- **Inti Blockchain (`blockchain.py`)**: Wallet RSA-2048 (`cryptography`), transaksi v2 (`DEPLOY_CONTRACT`, `CALL_CONTRACT`) bertanda tangan RSA-PSS + **Nonce Transaksi** (anti-replay & urutan ketat per alamat), Proof of Work dengan `difficulty` di header block, `MAKS_NONCE` + refresh timestamp, dan `cek_pow()`.
- **Smart Contract Mock-up (`contract.py`)**: Mesin eksekusi Python murni & deterministik (`KontrakLaporan`) yang menegakkan seluruh aturan bisnis (R1–R8) dan state machine status laporan.
- **Persistensi Chain (`storage.py`)**: Penyimpanan atomik ke `<DATA_DIR>/chain.json` (tulis `.tmp` lalu `os.replace`).
- **P2P TCP Socket (`p2p.py`)**: Komunikasi antar-node memakai `socket` + `threading` standar Python dengan framing 4-byte length-prefix + JSON (maks 10 MB), connection pool, heartbeat `PING/PONG`, dedup koneksi, dan reconnect otomatis.
- **HTTP API Node (`node.py`)**: API untuk web & alat bantu, termasuk fitur pengecekan `/ledger`, `/connections`, `/pool`, `/nonce/<alamat>`, `/blocks/<i>/pow`, `/rejections`, `/validate`, dan `/contracts/...`.
- **Web App Flask + SQLite (`webapp/`)**: Antarmuka CRUD, halaman Integritas (verifikasi chain, kosongkan DB, rebuild & checksum), dan halaman Jaringan. SQLite hanya read-model hasil sinkronisasi satu arah dari chain.

## Prasyarat

- Python **3.8 atau lebih baru** (kode kompatibel 3.8).
- Dependensi pihak ketiga (dipin di `requirements.txt`): `Flask==3.0.3` dan `cryptography==43.0.3`.
- Docker + Docker Compose (untuk mode kontainer & lintas laptop).

Instalasi lokal:

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

## Menjalankan Tanpa Docker (Mode Lokal)

Buka **3 terminal** dari root repositori:

**Terminal 1 — Node 1:**
```bash
python node.py --node-id node1 --http-port 5001 --p2p-port 6001 --peers 127.0.0.1:6002 --difficulty 4 --debug --data-dir data/node1
```

**Terminal 2 — Node 2:**
```bash
python node.py --node-id node2 --http-port 5002 --p2p-port 6002 --peers 127.0.0.1:6001 --difficulty 4 --debug --data-dir data/node2
```

**Terminal 3 — Seed data awal lalu jalankan Web Flask:**
```bash
python tools/seed_demo.py --node http://127.0.0.1:5001
```
Windows PowerShell:
```powershell
$env:NODE_URL="http://127.0.0.1:5001"
$env:NODE_URLS_PANTAU="http://127.0.0.1:5001,http://127.0.0.1:5002"
python -m webapp.app
```
Linux/macOS:
```bash
NODE_URL=http://127.0.0.1:5001 NODE_URLS_PANTAU=http://127.0.0.1:5001,http://127.0.0.1:5002 python -m webapp.app
```

Buka browser di `http://127.0.0.1:8000`.

## Menjalankan dengan Docker (Satu Laptop)

1. Salin `.env.example` menjadi `.env` (biarkan `IP_LAPTOP_LAIN=` kosong untuk mode satu laptop):
   ```bash
   cp .env.example .env
   ```
2. Jalankan 2 node + web:
   ```bash
   docker compose up --build
   ```
3. Di terminal lain, jalankan seed awal (idempoten):
   ```bash
   python tools/seed_demo.py --node http://127.0.0.1:5001
   ```
4. Buka browser di `http://127.0.0.1:8000`.
5. Simulasi node mati lalu menyusul (CP11):
   ```bash
   docker compose stop node2
   # buat 1 laporan di web (tercatat di node1)
   docker compose start node2
   # cek /jaringan atau curl http://127.0.0.1:5002/status -> node2 otomatis menyusul
   ```

## Menjalankan Lintas 2 Laptop (Total 4 Node)

1. Hubungkan kedua laptop ke **satu jaringan lokal yang sama** (hotspot HP disarankan; Wi-Fi kampus sering memblokir komunikasi antar-klien).
2. Buka port TCP **5001, 5002, 6001, 6002** pada firewall (Windows Defender Firewall — Inbound Rules) di kedua laptop.
3. Cek IP lokal masing-masing (mis. Laptop A = `192.168.1.10`, Laptop B = `192.168.1.11`).
4. Isi `.env` di **Laptop A**:
   ```env
   NODE1_ID=laptopA-node1
   NODE2_ID=laptopA-node2
   IP_LAPTOP_INI=192.168.1.10
   IP_LAPTOP_LAIN=192.168.1.11
   DIFFICULTY=4
   DEBUG=1
   NODE_URLS_PANTAU=http://node1:5001,http://node2:5002,http://192.168.1.11:5001,http://192.168.1.11:5002
   ```
5. Isi `.env` di **Laptop B** (`NODE_ID` wajib unik, `DIFFICULTY` wajib sama):
   ```env
   NODE1_ID=laptopB-node1
   NODE2_ID=laptopB-node2
   IP_LAPTOP_INI=192.168.1.11
   IP_LAPTOP_LAIN=192.168.1.10
   DIFFICULTY=4
   DEBUG=1
   NODE_URLS_PANTAU=http://node1:5001,http://node2:5002,http://192.168.1.10:5001,http://192.168.1.10:5002
   ```
6. Jalankan `docker compose up --build` di kedua laptop.
7. Uji konektivitas lintas mesin:
   ```bash
   curl http://192.168.1.11:5001/status
   curl http://127.0.0.1:5001/connections
   ```

## Pengujian & Alat Demo

- **Unit & integrasi test (`unittest`)**:
  ```bash
  python -m unittest discover -s tests -v
  ```
- **Alat demo CP12 (serangan block tanpa PoW via socket)**:
  ```bash
  python tools/serang_tanpa_pow.py --target 127.0.0.1:6002
  ```
- **Alat demo Nonce (replay & nonce melompat)**:
  ```bash
  python tools/uji_replay.py --node http://127.0.0.1:5001
  ```
- **Alat demo CP7 (pelanggaran aturan langsung ke HTTP node, bypass web)**:
  ```bash
  python tools/uji_pelanggaran.py --node http://127.0.0.1:5001
  ```
- **Gladi checkpoint otomatis CP1–CP12**:
  ```bash
  python tools/gladi_checkpoint.py --node1 http://127.0.0.1:5001 --node2 http://127.0.0.1:5002 --p2p2 127.0.0.1:6002
  ```

## Reset Data Demo

Untuk memulai dari genesis bersih sebelum demo:

```powershell
# Windows PowerShell
Remove-Item -Recurse -Force data, webapp\data -ErrorAction SilentlyContinue
```
```bash
# Linux/macOS
rm -rf data/ webapp/data/
```

> Folder `keys/`, `webapp/keys/`, `data/`, `webapp/data/`, `*.db`, `*.pem`, dan `.env` masuk `.gitignore` dan **tidak boleh di-commit**.

## Dokumentasi Lanjutan

- [docs/ARSITEKTUR.md](docs/ARSITEKTUR.md) — Diagram Mermaid & spesifikasi struktur data, contract, dan nonce.
- [docs/DEMO.md](docs/DEMO.md) — Naskah demo langkah demi langkah CP1–CP12 + masukan dosen.
- [docs/BAHAN_LAPORAN.md](docs/BAHAN_LAPORAN.md) — Draf bahan laporan (perbandingan EVM vs mock-up, hasil uji, keterbatasan).
- [docs/LOG_BANTUAN_AI.md](docs/LOG_BANTUAN_AI.md) — Catatan penggunaan bantuan AI.
