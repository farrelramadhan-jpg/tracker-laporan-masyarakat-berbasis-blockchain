# Arsitektur Teknis — Blockchain Laporan Masyarakat (PB2)

Dokumen ini menjelaskan arsitektur sistem, protokol jaringan P2P socket, struktur data, smart contract mock-up, dan mekanisme nonce.

---

## 1. Diagram Arsitektur Sistem (Web – DB – Contract – Node – Socket)

```mermaid
flowchart LR
    Browser["Browser Pengguna"] -->|HTTP Form/HTML| Flask["Web App Flask (webapp/app.py)"]
    Flask -->|Baca daftar aktif/nonaktif| SQLite["SQLite Index (webapp/data/app.db)"]
    Flask -->|HTTP JSON API| Node1["Node 1 HTTP API (node.py)"]
    Indexer["Indexer Satu Arah (webapp/indexer.py)"] -->|GET /chain + validasi & replay| Node1
    Indexer -->|Tulis ulang read-model| SQLite
    Node1 --> Core1["Blockchain + Contract Engine (blockchain.py, contract.py)"]
    Core1 -->|Atomik .tmp -> replace| Disk1["chain.json (data/node1)"]
    Node1 <-->|TCP Socket P2P Framing 4B+JSON| Node2["Node 2 (node.py + p2p.py)"]
    Node2 --> Core2["Blockchain + Contract Engine"]
    Core2 -->|Atomik .tmp -> replace| Disk2["chain.json (data/node2)"]
```

**Prinsip sumber kebenaran:**
- `chain.json` (rantai block) adalah satu-satunya sumber kebenaran.
- SQLite (`webapp/data/app.db`) hanyalah indeks terkini hasil replay satu arah (`chain -> SQLite`). DB dapat dihapus kapan saja lalu dibangun ulang dari chain dengan checksum tampilan yang identik.
- Aturan bisnis hanya ditegakkan di `contract.py` yang berjalan di node.

---

## 2. Alur Operasi CRUD hingga Tercatat & Tervalidasi

```mermaid
sequenceDiagram
    participant U as Browser
    participant W as Web Flask
    participant N1 as Node 1
    participant C as Contract Engine
    participant N2 as Node 2 (Socket)
    participant DB as Indexer SQLite

    U->>W: Submit form (Create / Update / Status / Delete)
    W->>N1: GET /nonce/<alamat_aktif>
    N1-->>W: {terkonfirmasi, pending, berikutnya}
    W->>W: Buat & tandatangani transaksi RSA-PSS (nonce = berikutnya)
    W->>N1: POST /transactions/new
    N1->>N1: Verifikasi signature + cek Nonce Transaksi
    N1->>C: Dry-run terapkan_transaksi(state_pending, tx)
    alt Melanggar aturan domain
        C-->>N1: ContractError(alasan)
        N1-->>W: HTTP 400 DITOLAK CONTRACT: <alasan>
        W-->>U: Tampilkan flash penolakan (tanpa mining)
    else Lolos validasi
        N1->>N2: Socket TX (gosip transaksi)
        N1-->>W: HTTP 201 diterima ke pool
        W->>N1: POST /mine
        N1->>N1: Proof of Work (cari Nonce PoW sesuai difficulty)
        N1->>N1: Tambah block + terapkan state + simpan chain.json
        N1->>N2: Socket BLOCK (broadcast block baru)
        N2->>N2: Validasi PoW, nonce tx, replay contract + simpan chain.json
        N1-->>W: HTTP 200 {index, nonce PoW, hash}
        W->>DB: indexer.sinkron() -> validasi + replay -> tulis SQLite
        W-->>U: Flash "Tercatat di block #N (nonce PoW ..., nonce transaksi ...)"
    end
```

---

## 3. Urutan Pesan Protokol Socket P2P (`p2p.py`)

Framing: `4 byte big-endian unsigned int` panjang payload + payload JSON UTF-8 (maksimal 10 MB).

```mermaid
sequenceDiagram
    participant A as Node A (node_id kecil)
    participant B as Node B

    A->>B: TCP connect + HELLO(node_id, genesis_hash, difficulty, tinggi, hash_ujung)
    B->>A: HELLO(node_id, genesis_hash, difficulty, tinggi, hash_ujung)
    Note over A,B: Jika genesis_hash / difficulty beda -> kirim REJECT & tutup koneksi
    loop Setiap 5 detik (Heartbeat)
        A->>B: PING(tinggi, hash_ujung, waktu)
        B-->>A: PONG(tinggi, hash_ujung, waktu)
    end
    A->>B: TX(transaction)
    B-->>A: ACK(ref_tipe=TX, kode=ok) / REJECT
    A->>B: BLOCK(block)
    B-->>A: ACK(ref_tipe=BLOCK, kode=ok) / REJECT(kode=invalid/ahead/prev_mismatch)
    Note over B,A: Bila tinggi A > tinggi B saat HELLO atau kode ahead/prev_mismatch
    B->>A: GET_CHAIN()
    A-->>B: CHAIN(chain) [balasan_untuk = id_pesan GET_CHAIN]
```

---

## 4. State Machine Status Laporan (`KontrakLaporan`)

```mermaid
stateDiagram-v2
    [*] --> DILAPORKAN: buat_laporan (warga)
    DILAPORKAN --> DILAPORKAN: ubah_laporan (pelapor, aktif=True)
    DILAPORKAN --> NONAKTIF: hapus_laporan (pelapor, soft delete)
    DILAPORKAN --> DIVERIFIKASI: ubah_status (petugas)
    DILAPORKAN --> DITOLAK: ubah_status (petugas, catatan >= 5)
    DIVERIFIKASI --> DIPROSES: ubah_status (petugas)
    DIPROSES --> SELESAI: ubah_status (petugas, catatan >= 5)
    DITOLAK --> [*]
    SELESAI --> [*]
    NONAKTIF --> [*]
```

---

## 5. Struktur Data & Mekanisme Inti

### 5.1 Struktur Transaksi (v2)
Setiap transaksi memuat `tipe` (`DEPLOY_CONTRACT` atau `CALL_CONTRACT`), `isi` (dict), `pengirim` (`0x`+40 hex SHA-256 public key), `public_key` (PEM RSA-2048), `nonce` (integer `>= 0`), `timestamp`, dan `signature` (RSA-PSS SHA-256 atas JSON kanonik seluruh field kecuali `signature`).

### 5.2 Struktur Block & Proof of Work
```json
{
  "index": 1,
  "timestamp": "2026-12-20T10:00:05",
  "transactions": [],
  "previous_hash": "<64 hex>",
  "difficulty": 4,
  "nonce": 51234,
  "hash": "0000..."
}
```
- `header = canonical({index, timestamp, transactions, previous_hash, difficulty})`
- `hash = SHA-256(header + ":" + str(nonce))`
- Genesis deterministik (`index=0, timestamp="2026-01-01T00:00:00", previous_hash="0", nonce=0, difficulty=<jaringan>`).
- Batas `MAKS_NONCE = 2**32 - 1`. Jika habis, timestamp kandidat diperbarui dan pencarian diulang dari `nonce = 0`.

### 5.3 Mekanisme Nonce (Fokus Utama)
1. **Nonce Transaksi (`nonce_tx`)** — per alamat pengirim:
   - `terkonfirmasi`: jumlah transaksi pengirim di chain.
   - `pending`: jumlah transaksi pengirim di pool.
   - `berikutnya = terkonfirmasi + pending`.
   - Transaksi diterima hanya jika `tx.nonce == berikutnya`. Lebih kecil dari `terkonfirmasi` ditolak sebagai **replay**; di antara `terkonfirmasi` dan `berikutnya` ditolak sebagai **bentrok pending**; lebih besar ditolak sebagai **melompat**.
   - Ditegakkan di 3 titik: `tambah_transaksi` (pool), `tambah_block` (penerimaan block), dan `validasi_rantai` (validasi penuh).
2. **Nonce PoW (`nonce_pow`)** — per block:
   - Diuji lewat `cek_pow(block)` (menghitung ulang hash, mengecek prefix target `difficulty`, serta menampilkan pembanding `nonce - 1`).

### 5.4 Smart Contract (`KontrakLaporan`)
- Alamat contract deterministik: `"0x" + sha256(f"{pengirim}:{nonce_tx}")[:40]`.
- ID laporan deterministik: `"LAP-" + sha256(f"{pengirim}:{nonce_tx}")[:10].upper()`.
- Fungsi pengubah: `daftar_petugas` (R1), `buat_laporan` (R2), `ubah_laporan` (R3), `ubah_status` (R4), `hapus_laporan` (R5). Aturan R6 (ID tidak ada), R7 (laporan nonaktif), dan R8 (contract/fungsi tidak dikenal) berlaku di seluruh fungsi.
- Fungsi pembaca (`GET /contracts/<alamat>/baca`): `lihat_laporan`, `daftar_laporan`, `riwayat_laporan`, `info_contract`.
