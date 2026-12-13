# 01 — CONTEXT TEKNIS PROJECT BASED 2

Mata kuliah Teknologi Blockchain F09252025 · S1 Teknik Informatika UNTAD · Sub-CPMK 6 · bobot 16% ·
kelompok 4–5 orang. Demo 12 checkpoint di Pertemuan 15.

---

## 1. Ringkasan tugas

Bangun **aplikasi web CRUD (Python/Flask)** yang memakai blockchain buatan sendiri sebagai
**lapisan pencatatan**. Yang dinilai: integrasi benar-benar bekerja saat demo, bukan banyaknya halaman.

Domain (lanjutan PB1): **Pelayanan publik — sistem laporan masyarakat** (jalan rusak, lampu jalan
padam, drainase tersumbat, sampah).

| Aktor | Peran | Identitas |
|---|---|---|
| Warga (`warga01`, `warga02`) | Membuat, mengubah, dan menarik (hapus) laporannya sendiri | Wallet RSA |
| Petugas dinas (`petugas_pu`) | Memverifikasi dan memperbarui status laporan | Wallet RSA, terdaftar di contract |
| Admin dinas (`admin`) | Men-deploy contract dan mendaftarkan petugas | Wallet RSA, deployer contract |

**Kenapa jejak tak bisa diubah penting:** status laporan publik sering disengketakan (laporan
"hilang", status diubah tanpa jejak, klaim sudah ditangani padahal belum). Dengan chain, setiap
perubahan bertanda tangan, berurutan (nonce), dan nilai lamanya tetap bisa ditelusuri.

## 2. Masukan dosen dari presentasi PB1 (WAJIB diakomodasi)

| # | Masukan | Penerjemahan teknis di proyek ini |
|---|---|---|
| M1 | Jalankan 2 node di masing-masing laptop memakai **Docker** | `Dockerfile` + `docker-compose.yml` berisi `node1`, `node2` (+ `web`). 2 laptop → total 4 node, saling terhubung lintas mesin (§9) |
| M2 | Gunakan **Socket** untuk komunikasi antar-node | Lapisan P2P baru di `p2p.py` memakai TCP `socket` stdlib, framing panjang-prefiks + JSON (§6). HTTP antar-node PB1 (`/blocks/receive`, relay `/transactions/new`, `/peers/register`) **dihapus**. HTTP tetap ada hanya sebagai API untuk web & alat bantu |
| M3 | **Fokus utama: mekanisme nonce** | (a) **Nonce transaksi** per alamat pengirim — anti-replay & urutan (§4.2), divalidasi di pool, block, dan validasi rantai. (b) **Pengembangan nonce PoW** — difficulty masuk header, batas nonce, log progres, verifikasi nonce per block (§4.3) |
| M4 | Fitur **cek ledger** | Endpoint `/ledger` + halaman "Jaringan": tinggi rantai, hash ujung, genesis, daftar block, dan perbandingan dengan peer (sinkron/tidak) |
| M5 | Fitur **cek connection pool** | Endpoint `/connections`: daftar koneksi socket aktif/terputus per peer, arah, latensi, jumlah pesan |
| M6 | Fitur **cek data pool** | Endpoint `/pool`: transaksi pending (pengirim, nonce, fungsi, umur) |
| M7 | "Pengecekan terkait lainnya" | `/nonce/<alamat>`, `/blocks/<i>/pow`, `/rejections` (riwayat penolakan tx/block), `/contracts/...` (state contract), `/validate` |

> **Catatan ambiguitas M3:** "mekanisme nonce" bisa berarti nonce PoW (sudah ada di PB1) atau nonce
> transaksi (belum ada). Proyek ini mengerjakan **keduanya**, dengan nonce transaksi sebagai fitur baru
> utama. Kelompok sebaiknya mengonfirmasi ke dosen; bila dosen hanya maksud salah satu, tetap aman.

## 3. Kondisi kode PB1 (titik awal)

Repo: `blockchain-laporan-masyarakat` (flat, 3 file Python).

| File | Isi | Status untuk PB2 |
|---|---|---|
| `blockchain.py` | `canonical()`, `Wallet` (RSA-2048, kunci di `keys/`), `alamat_dari_public_key` (`0x`+40 hex SHA-256 pubkey), `buat_transaksi`, `tx_id` (SHA-256 tanpa signature), `verifikasi_transaksi` (RSA-PSS), block `{index,timestamp,transactions,previous_hash,nonce,hash}`, `hitung_hash = SHA256(header_kanonik + ":" + nonce)`, `buat_genesis()` (timestamp tetap `2026-01-01T00:00:00`), `Blockchain` (pool, `MAKS_TX_PER_BLOCK=5`, `proof_of_work`, `tambah_block` dengan kode `ok/ahead/stale/prev_mismatch/invalid`, `validasi_rantai` → `{valid,index_rusak,alasan,detail}`, `ganti_jika_lebih_baik` longest-chain + kembalikan tx ke pool) | **Dipertahankan & diperluas** |
| `node.py` | `ThreadingHTTPServer`; antar-node lewat HTTP (`/transactions/new` relay, `/blocks/receive`, `/resolve` via `GET /chain` peer, `/peers/register`); `/debug/tamper`; log bertag `[CPn]` (penomoran PB1) | **HTTP API dipertahankan untuk web**, komunikasi antar-node **diganti socket** |
| `demo.py` | Skenario 11 checkpoint PB1 | Dipindah ke `legacy/demo_pb1.py`, tidak dipelihara |
| `README.md` | Dokumentasi PB1 | Ditulis ulang untuk PB2 |

**Kekurangan PB1 yang harus ditutup:** tidak ada web app, tidak ada SQLite, tidak ada smart contract,
tidak ada nonce transaksi (replay hanya dicegah lewat `tx_id`), **chain hanya di memori** (hilang
saat node mati — padahal replay & catch-up butuh persistensi), komunikasi antar-node HTTP, tidak ada Docker.

Tipe transaksi PB1 (`LAPORAN_BARU`, `UPDATE_STATUS`, `TANGGAPAN_RESMI`) **diganti** dengan
`DEPLOY_CONTRACT` dan `CALL_CONTRACT`, karena aturan bisnis wajib ditegakkan contract.

## 4. Spesifikasi inti blockchain

### 4.1 Transaksi (v2)

```json
{
  "tipe": "CALL_CONTRACT",
  "isi": {
    "alamat_contract": "0x<40 hex>",
    "fungsi": "buat_laporan",
    "args": {"judul": "...", "lokasi": "...", "kategori": "JALAN_RUSAK", "deskripsi": "..."}
  },
  "pengirim": "0x<40 hex>",
  "public_key": "-----BEGIN PUBLIC KEY-----...",
  "nonce": 3,
  "timestamp": "2026-12-20T10:00:00",
  "signature": "<hex RSA-PSS SHA-256>"
}
```

- `DEPLOY_CONTRACT`: `isi = {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "Dinas PU Kota Palu"}}`.
- `nonce` **ikut ditandatangani** (signature dihitung atas semua field kecuali `signature`, seperti PB1).
- `tx_id` tetap SHA-256 kanonik tanpa signature.
- `Wallet.buat_transaksi(tipe, isi, nonce)` — nonce **wajib** diberikan pemanggil (web mengambilnya
  dari `GET /nonce/<alamat>` → field `berikutnya`).
- `verifikasi_transaksi` menambah cek: `nonce` ada, bertipe `int` (bukan `bool`), `0 ≤ nonce`.

### 4.2 Nonce transaksi (FOKUS UTAMA)

Definisi per alamat `A`:
- `nonce_terkonfirmasi(A)` = jumlah transaksi dari `A` yang sudah ada di chain.
- `pending(A)` = jumlah transaksi dari `A` di pool.
- `berikutnya(A)` = `nonce_terkonfirmasi(A) + pending(A)`.

Aturan (urutan ketat, mirip account nonce Ethereum, tanpa gas):

| Kondisi `tx.nonce` | Hasil | Alasan (teks untuk log/UI) |
|---|---|---|
| `== berikutnya(A)` | diterima ke pool (jika lolos contract) | `nonce valid` |
| `< nonce_terkonfirmasi(A)` | **ditolak** | `nonce N sudah dipakai di chain (replay ditolak); nonce berikutnya = X` |
| `nonce_terkonfirmasi(A) ≤ n < berikutnya(A)` | **ditolak** | `nonce N bentrok dengan transaksi pending; nonce berikutnya = X` |
| `> berikutnya(A)` | **ditolak** (tidak ditahan) | `nonce N melompat; nonce berikutnya = X` |

Ditegakkan di **tiga tempat**:
1. **Masuk pool** (`tambah_transaksi`) — sebelum dry-run contract.
2. **Penerimaan block** (`tambah_block`) — transaksi tiap pengirim dalam block harus berurutan mulai
   dari `nonce_terkonfirmasi` menurut chain lokal; jika tidak → block `invalid`.
3. **Validasi rantai** (`validasi_rantai`) — replay dari genesis; nonce harus 0,1,2,… per pengirim.
   Pelanggaran → `{valid: False, index_rusak: i, alasan: "nonce transaksi tidak berurutan ..."}`.

Penambangan mengambil transaksi pool **sesuai urutan FIFO** (sudah otomatis berurutan per pengirim
karena aturan masuk pool). Setelah `resolve` mengganti rantai, setiap transaksi di pool divalidasi
ulang (nonce + contract); yang tidak lagi valid dibuang dengan log `[NONCE]`.

Penamaan untuk menghindari bingung: di kode pakai `nonce_tx` vs `nonce_pow` untuk variabel lokal;
di UI label **"Nonce Transaksi"** vs **"Nonce PoW"**.

### 4.3 Block & nonce PoW (pengembangan)

```json
{
  "index": 4,
  "timestamp": "2026-12-20T10:00:05",
  "transactions": [ ... ],
  "previous_hash": "<64 hex>",
  "difficulty": 4,
  "nonce": 51234,
  "hash": "0000..."
}
```

- **`difficulty` masuk header** yang di-hash: `header = canonical({index, timestamp, transactions, previous_hash, difficulty})`,
  `hash = SHA256(header + b":" + str(nonce))`. Block wajib `difficulty == difficulty jaringan`.
- **Genesis**: `{index:0, timestamp:"2026-01-01T00:00:00", transactions:[], previous_hash:"0", difficulty:<jaringan>, nonce:0}`.
  Genesis deterministik → node dengan konfigurasi sama punya hash genesis identik (dicetak saat start,
  dikirim di handshake; beda genesis = koneksi ditolak).
- `MAKS_NONCE = 2**32 - 1`. Jika nonce habis tanpa hasil, perbarui `timestamp` kandidat, catat log
  `[POW] nonce habis, timestamp diperbarui (putaran ke-k)`, ulangi dari 0. Parameter `maks_nonce` bisa
  dikecilkan di test untuk menguji jalur ini.
- Validasi nonce PoW: `int`, bukan `bool`, `0 ≤ nonce ≤ MAKS_NONCE`.
- Log progres tiap `LOG_POW_SETIAP` percobaan (default 100.000): `[POW] percobaan=..., nonce=..., laju=... H/s`.
  Hasil akhir: percobaan, nonce, waktu, laju hash, hash.
- `MAKS_TX_PER_BLOCK = 5` (tetap).
- Default difficulty demo: **4** (cepat dan stabil). Semua node wajib sama.

### 4.4 Persistensi chain

- `storage.py`: simpan chain ke `<DATA_DIR>/chain.json` secara atomik (tulis `.tmp` lalu `os.replace`)
  setiap block diterima atau rantai diganti.
- Saat start: muat file bila ada → validasi → jika tidak valid, **tetap dimuat** dan dicatat
  `[CP9] rantai tersimpan TIDAK VALID mulai block #i` (agar bisa diperbaiki lewat resolve).
  Jika file tidak ada → mulai dari genesis.
- Pool **tidak** dipersistensi (cukup memori).
- Data di Docker volume `./data/<node_id>/`.

### 4.5 World state

Node menyimpan `state` hasil replay chain: `{"nonce": {alamat: int}, "contracts": {alamat: {...}}}`.
- Block diterima → terapkan transaksi ke state.
- Rantai diganti (`resolve`) → hitung ulang state dari genesis.
- Dry-run masuk pool → salin state + terapkan transaksi pending berurutan → uji transaksi baru.
- Fungsi replay ini **satu kode yang sama** dipakai node, validasi rantai, dan indexer web (§8).

## 5. Smart contract mock-up (`contract.py`)

Mesin contract Python murni, deterministik (tanpa `time.now()`, tanpa random, tanpa I/O). Tanpa gas.

### 5.1 Deploy & alamat
- `alamat_contract = "0x" + sha256(f"{pengirim}:{nonce_tx}").hexdigest()[:40]` → bergantung pada nonce
  (mengaitkan nonce dengan deploy, seperti Ethereum). Dicetak di log `[CP6] CONTRACT DIDEPLOY alamat=...`.
- Deployer menjadi `admin` contract.
- Web memakai env `CONTRACT_ADDRESS` bila diisi; jika kosong, memakai `KontrakLaporan` pertama di `GET /contracts`.

### 5.2 Konteks eksekusi
`ctx = {pengirim, nonce_tx, timestamp_tx, tx_id, block_index}`; `block_index = None` saat dry-run.
Waktu yang dicatat contract = `timestamp_tx` (bertanda tangan).

### 5.3 State `KontrakLaporan`
```
{ "nama_instansi": str, "admin": alamat,
  "petugas": {alamat: {"nama": str, "block": int}},
  "laporan": {id: {id, judul, lokasi, kategori, deskripsi, status, pelapor, aktif,
                   dibuat_block, dibuat_waktu, diubah_block, diubah_waktu,
                   alasan_hapus, riwayat: [ {block_index, tx_id, fungsi, pengirim, waktu,
                                            perubahan: {field: [lama, baru]}} ]}} }
```
`id_laporan(pengirim, nonce_tx) = "LAP-" + sha256(f"{pengirim}:{nonce_tx}").hexdigest()[:10].upper()`
(web bisa menghitung ID sebelum mengirim).

### 5.4 Fungsi

| Jenis | Fungsi | Args | Siapa |
|---|---|---|---|
| Pengubah | `daftar_petugas` | `alamat, nama` | admin |
| Pengubah | `buat_laporan` | `judul, lokasi, kategori, deskripsi` | bukan admin & bukan petugas |
| Pengubah | `ubah_laporan` | `id_laporan` + minimal satu dari `judul, lokasi, kategori, deskripsi` | pelapor |
| Pengubah | `ubah_status` | `id_laporan, status_baru, catatan` | petugas terdaftar |
| Pengubah | `hapus_laporan` | `id_laporan, alasan` | pelapor |
| Pembaca | `lihat_laporan` | `id_laporan` | siapa saja |
| Pembaca | `daftar_laporan` | `termasuk_nonaktif` (bool, default false) | siapa saja |
| Pembaca | `riwayat_laporan` | `id_laporan` | siapa saja |
| Pembaca | `info_contract` | – | siapa saja |

Fungsi pembaca **tidak** lewat transaksi; dipanggil via `GET /contracts/<alamat>/baca`.
Fungsi pembaca yang dikirim sebagai transaksi, atau fungsi pengubah via endpoint baca → ditolak.

### 5.5 Aturan domain (ditegakkan contract, bukan controller)

| Kode | Aturan |
|---|---|
| R1 | Hanya admin boleh `daftar_petugas`; alamat format `0x`+40 hex; tidak boleh terdaftar dua kali |
| R2 | `buat_laporan`: judul 5–100 karakter, lokasi 3–150, deskripsi 10–1000, kategori ∈ {`JALAN_RUSAK`,`LAMPU_JALAN`,`DRAINASE`,`SAMPAH`,`LAINNYA`}; admin/petugas tidak boleh membuat laporan |
| R3 | `ubah_laporan`: hanya pelapor; laporan aktif; status `DILAPORKAN`; minimal satu field benar-benar berubah; validasi panjang sama dengan R2 |
| R4 | `ubah_status`: hanya petugas terdaftar; laporan aktif; transisi valid (tabel bawah); `catatan` ≥ 5 karakter wajib untuk `DITOLAK` dan `SELESAI` |
| R5 | `hapus_laporan`: hanya pelapor; laporan aktif; status `DILAPORKAN`; `alasan` ≥ 5 karakter. Hasil: `aktif=False` (soft delete) |
| R6 | ID laporan tidak ditemukan → tolak |
| R7 | Laporan nonaktif tidak bisa diubah apa pun |
| R8 | Fungsi tidak dikenal / nama contract tidak dikenal / alamat contract tidak ada → tolak |

Transisi status: `DILAPORKAN → DIVERIFIKASI | DITOLAK`, `DIVERIFIKASI → DIPROSES`, `DIPROSES → SELESAI`.
`SELESAI` dan `DITOLAK` final.

Pelanggaran → `ContractError(alasan)`. Node menolak transaksi **sebelum masuk pool** (tidak ada block),
respons HTTP 400 `{"diterima": false, "pesan": "DITOLAK CONTRACT: <alasan>"}`, log `[CP7]`.
Block berisi transaksi yang gagal saat dieksekusi ulang → block `invalid`.

Contoh pelanggaran untuk demo CP7: `warga02` mengubah laporan milik `warga01`; `warga01` memanggil
`ubah_status`; petugas melompat `DILAPORKAN → SELESAI`; `warga01` menghapus laporan berstatus `DIPROSES`.

## 6. Protokol P2P socket (`p2p.py`)

- TCP, `socket` + `threading`. Satu thread pembaca per koneksi, kunci kirim per koneksi.
- **Framing**: 4 byte panjang (big-endian, `struct.pack(">I", n)`) + payload JSON UTF-8. Maks 10 MB;
  melebihi → koneksi ditutup, dicatat.
- Bentuk pesan: `{"tipe": ..., "id_pesan": uuid4, "balasan_untuk": id|null, "data": {...}}`.

| Tipe | Data | Keterangan |
|---|---|---|
| `HELLO` | `node_id, versi, genesis_hash, difficulty, alamat_iklan, tinggi, hash_ujung` | Dikirim kedua sisi segera setelah terhubung. Genesis/difficulty beda → `REJECT` lalu tutup |
| `PING` / `PONG` | `tinggi, hash_ujung, waktu` | Tiap 5 detik; dipakai untuk latensi & info ledger peer |
| `TX` | `transaction` | Gosip transaksi; dedup dengan set `tx_id` yang sudah dilihat |
| `BLOCK` | `block` | Gosip block; dedup dengan set hash yang sudah dilihat |
| `GET_CHAIN` / `CHAIN` | `{}` / `chain` | Untuk resolve; dikorelasikan via `balasan_untuk`, timeout 10 detik |
| `ACK` / `REJECT` | `ref_tipe, kode, alasan` | Jawaban atas `TX`/`BLOCK`/`HELLO`. Kode block: `ok/ahead/stale/prev_mismatch/invalid` |

Perilaku:
- **Connection pool**: node mencoba terhubung ke semua `PEERS`; loop reconnect tiap 5 detik untuk peer
  terputus. Koneksi masuk diterima di `P2P_PORT`. Dedup per `node_id`: jika ada dua koneksi ke node
  yang sama, pertahankan yang **diinisiasi node dengan `node_id` lebih kecil** (leksikografis), tutup lainnya.
- Entri pool: `node_id, alamat, arah (masuk/keluar), status (TERHUBUNG/TERPUTUS/MENCOBA), terhubung_sejak,
  terakhir_terlihat, latensi_ms, pesan_masuk, pesan_keluar, tinggi_peer, hash_ujung_peer`.
  Tanpa `PONG` 15 detik → `TERPUTUS`.
- Terima `BLOCK` dengan kode `ahead`/`prev_mismatch` → kirim `GET_CHAIN` ke pengirim → resolve.
- Saat `HELLO` menunjukkan `tinggi` peer > tinggi lokal → otomatis `GET_CHAIN` + resolve
  (**ini mekanisme node yang sempat mati menyusul**, CP11).
- Gosip diteruskan ke semua peer terhubung kecuali asal pesan.
- `TX`/`BLOCK` yang sudah pernah dilihat, atau transaksi yang sudah masuk chain (wajar terjadi karena gosip
  datang setelah block), **diabaikan diam-diam**: tidak dibalas `REJECT`, tidak dicatat sebagai penolakan.
  Ini mencegah riwayat penolakan dipenuhi "replay" palsu saat demo.
- Setiap penolakan (tx atau block, dari web atau socket) dicatat ke daftar `penolakan` (maks 100 terakhir).

## 7. HTTP API node (untuk web & alat bantu)

Tetap `ThreadingHTTPServer` (tanpa Flask di node). Semua respons JSON.

| Method | Endpoint | Fungsi |
|---|---|---|
| GET | `/status` | node_id, http/p2p port, tinggi, pool, jumlah peer terhubung, difficulty, genesis_hash, debug |
| GET | `/chain` (`?dari=N` opsional) | Rantai block |
| GET | `/blocks/<i>` | Satu block |
| GET | `/blocks/<i>/pow` | Cek nonce PoW: hash dihitung ulang, target prefix, cocok?, hash dengan `nonce-1` sebagai pembanding |
| GET | `/ledger` | genesis_hash, tinggi, hash_ujung, ringkasan tiap block (index, hash pendek, prev pendek, nonce PoW, jumlah tx, waktu), dan per peer: tinggi & hash ujung terakhir diketahui + `sinkron: bool` |
| GET | `/connections` | Connection pool (§6) |
| GET | `/pool` | Data pool: tx_id, tipe, fungsi, pengirim, nonce, umur detik |
| GET | `/nonce/<alamat>` | `terkonfirmasi, pending, berikutnya` |
| GET | `/rejections` | Riwayat penolakan: waktu, objek (tx/block), sumber (web/peer), kode, alasan |
| GET | `/validate` | Hasil `validasi_rantai` + status per block |
| GET | `/contracts` | Daftar contract: alamat, nama, deployer, block deploy |
| GET | `/contracts/<alamat>/state` | State contract |
| GET | `/contracts/<alamat>/baca?fungsi=..&<args>` | Panggil fungsi pembaca. Arg dari query string bertipe string; `true`/`false` diubah ke bool |
| POST | `/transactions/new` | `{"transaction": {...}}` → verifikasi signature, nonce, dry-run contract, masuk pool, gosip |
| POST | `/mine` | Tambang block dari pool, broadcast via socket. Respons: index, nonce PoW, hash, percobaan, waktu, laju |
| POST | `/resolve` | Minta `GET_CHAIN` ke semua peer terhubung, longest-chain |
| POST | `/debug/tamper` | **Hanya `DEBUG=1`**: `{"index": i}` ubah field `args` transaksi pertama di block i tanpa hitung ulang hash (simpan juga ke file) |

## 8. Web app (Flask) + SQLite

### 8.1 Identitas
Wallet demo disimpan di `webapp/keys/` (gitignore): `admin`, `petugas_pu`, `warga01`, `warga02`.
Pengguna memilih identitas aktif dari dropdown di navbar (disimpan di session Flask). Server Flask
menandatangani transaksi atas nama identitas terpilih. (Keterbatasan prototipe: private key ada di
server web — tulis di laporan.)

### 8.2 Halaman

| Route | Isi | Sumber data |
|---|---|---|
| `/` | Ringkasan: node terhubung, tinggi rantai, pool, status validasi, alamat contract | HTTP node |
| `/laporan` | Daftar laporan **aktif**: ID, judul, status, pelapor, **block dibuat & block terakhir diubah** | SQLite |
| `/laporan/nonaktif` | Laporan yang di-soft-delete + alasan + block penghapusan | SQLite |
| `/laporan/baru` | Form create | → transaksi `buat_laporan` |
| `/laporan/<id>` | Detail + **riwayat perubahan dari chain**: nomor block, waktu, pengirim, fungsi, nilai lama → nilai baru | `riwayat_laporan` via node (bukan DB) |
| `/laporan/<id>/ubah` | Form update | → `ubah_laporan` |
| `/laporan/<id>/status` | Form status + catatan | → `ubah_status` |
| `/laporan/<id>/hapus` | Form alasan + konfirmasi | → `hapus_laporan` |
| `/contract` | Info contract, tombol deploy (jika belum ada), daftar petugas, form daftar petugas | HTTP node |
| `/integritas` | Tombol **Verifikasi Chain** (valid/tidak + index rusak + alasan, tabel status per block); tombol **Kosongkan DB**; tombol **Rebuild dari Chain**; tampilkan checksum tampilan sebelum/sesudah | HTTP node + indexer |
| `/jaringan` | **Cek ledger** (bandingkan semua node di `NODE_URLS_PANTAU`), **connection pool**, **data pool**, **cek nonce** (form alamat), **cek PoW block**, riwayat penolakan, tombol resolve | HTTP node |

Alur setiap operasi tulis (create/update/status/delete/deploy/daftar petugas):
1. Ambil `berikutnya` dari `GET /nonce/<alamat>`.
2. Buat & tanda tangani transaksi.
3. `POST /transactions/new`. Jika ditolak → flash pesan penolakan apa adanya, **berhenti** (tidak mining).
4. `POST /mine`. 5. Jalankan `indexer.sinkron()`. 6. Flash: "Tercatat di block #N (nonce PoW …, nonce transaksi …)".

### 8.3 Skema SQLite (`webapp/data/app.db`)
```sql
CREATE TABLE laporan (id TEXT PRIMARY KEY, judul TEXT, lokasi TEXT, kategori TEXT, deskripsi TEXT,
  status TEXT, pelapor TEXT, aktif INTEGER, alasan_hapus TEXT,
  dibuat_block INTEGER, dibuat_waktu TEXT, diubah_block INTEGER, diubah_waktu TEXT);
CREATE TABLE petugas (alamat TEXT PRIMARY KEY, nama TEXT, block INTEGER);
CREATE TABLE meta (kunci TEXT PRIMARY KEY, nilai TEXT);  -- tinggi_terindeks, hash_ujung_terindeks, alamat_contract
```
DB tidak menyimpan riwayat sebagai sumber; riwayat selalu ditelusuri dari chain.

### 8.4 Indexer (`webapp/indexer.py`)
- `rebuild_dari_chain()`: `GET /chain` → `validasi_rantai` lokal (pakai `blockchain.py` yang sama) →
  **jika tidak valid, tolak rebuild** dan tampilkan index rusak → replay seluruh chain dengan mesin
  contract yang sama → tulis ulang tabel dalam satu transaksi SQLite → simpan `meta`.
- `sinkron()`: jika `hash_ujung` node == `hash_ujung_terindeks` → tidak ada kerja; selain itu
  `rebuild_dari_chain()` (sederhana & tahan reorganisasi; tuliskan keterbatasan skalanya di laporan).
- `kosongkan_db()`: hapus semua baris tabel.
- `checksum_tampilan()`: SHA-256 dari baris `laporan` + `petugas` yang diurutkan → bukti CP10
  "tampilan kembali sama".

### 8.5 Konfigurasi web (env)
`NODE_URL` (node tujuan transaksi, mis. `http://node1:5001`), `NODE_URLS_PANTAU` (daftar dipisah koma
untuk cek ledger), `DB_PATH`, `KEYS_DIR`, `CONTRACT_ADDRESS` (opsional), `FLASK_SECRET`, `WEB_PORT` (8000).
Web mengimpor `blockchain.py` dan `contract.py` dari root repo (validasi & replay di indexer memakai kode yang
sama dengan node), jadi dijalankan dari root: `python -m webapp.app`.

## 9. Docker & jaringan lintas laptop

- `Dockerfile`: `python:3.11-slim`, `pip install -r requirements.txt`, salin kode, entry `python node.py`.
- `docker-compose.yml` per laptop: service `node1`, `node2`, `web` (web hanya wajib di laptop yang dipakai demo).
- Env node: `NODE_ID`, `HTTP_PORT`, `P2P_PORT`, `PEERS` (`host:port` dipisah koma), `ALAMAT_IKLAN`,
  `DIFFICULTY`, `DEBUG`, `DATA_DIR`. Padanan argumen CLI tetap tersedia agar node bisa jalan tanpa Docker.
- Port default: node1 HTTP 5001 / P2P 6001, node2 HTTP 5002 / P2P 6002, web 8000. Dipublikasikan ke host
  dengan nomor sama.
- `.env.example` per laptop:
  ```
  NODE1_ID=laptopA-node1
  NODE2_ID=laptopA-node2
  IP_LAPTOP_INI=192.168.1.10
  IP_LAPTOP_LAIN=192.168.1.11
  DIFFICULTY=4
  DEBUG=1
  ```
  `node1.PEERS = node2:6002,${IP_LAPTOP_LAIN}:6001,${IP_LAPTOP_LAIN}:6002`
  `node2.PEERS = node1:6001,${IP_LAPTOP_LAIN}:6001,${IP_LAPTOP_LAIN}:6002`
  Mode satu laptop: kosongkan `IP_LAPTOP_LAIN` → peer lintas laptop diabaikan.
- `NODE_ID` wajib unik di seluruh jaringan (laptop A dan B beda prefiks).
- Dokumentasikan: buka port 5001–5002 & 6001–6002 di firewall (Windows Defender), kedua laptop satu
  jaringan (hotspot HP disarankan, Wi-Fi kampus sering memblokir antar-klien).
- Node mati/hidup untuk CP11: `docker compose stop node2` / `docker compose start node2`; chain dimuat
  dari volume, lalu menyusul lewat `HELLO` + resolve.

## 10. Tag log (penomoran checkpoint PB2)

Format tetap: `[HH:MM:SS Node:<node_id>] [TAG] pesan`.

| Tag | Kapan |
|---|---|
| `[CP1]` | Node start, hash genesis, handshake `HELLO` diterima/ditolak (genesis beda) |
| `[CP2]` | Transaksi masuk pool, PoW mulai/progres/selesai, block diterima |
| `[CP6]` | Contract dideploy (alamat), fungsi contract dieksekusi di block (perubahan state) |
| `[CP7]` | Transaksi ditolak contract (alasan), tidak ada block |
| `[CP8]` / `[CP9]` | Validasi rantai valid / tidak valid + index rusak; manipulasi debug |
| `[CP11]` | Broadcast block via socket, block dari peer diterima, resolve/menyusul |
| `[CP12]` | Block ditolak (PoW tidak valid / prev hash salah / hash tidak cocok) + kode |
| `[NONCE]` | Penolakan/validasi nonce transaksi |
| `[POW]` | Progres nonce PoW, nonce habis |
| `[P2P]` | Koneksi terbuka/tertutup, reconnect, pesan rusak |
| `[POOL]` | Pool diperbarui setelah block/resolve |

## 11. Struktur repo target

```
blockchain-laporan-masyarakat/
├── blockchain.py         # inti (diperluas): transaksi+nonce, block+difficulty, PoW, validasi, longest-chain
├── contract.py           # BARU: mesin contract, KontrakLaporan, replay state
├── storage.py            # BARU: simpan/muat chain.json atomik
├── p2p.py                # BARU: lapisan socket, connection pool, protokol pesan
├── node.py               # diubah: HTTP API untuk web + integrasi p2p/state/storage
├── webapp/
│   ├── app.py            # Flask routes
│   ├── indexer.py        # chain → SQLite, rebuild, checksum
│   ├── db.py             # skema & koneksi sqlite3
│   ├── klien_node.py     # pembungkus HTTP ke node
│   ├── templates/        # base.html + halaman §8.2
│   └── static/style.css
├── tools/
│   ├── seed_demo.py          # buat wallet, deploy contract, daftar petugas, 2 laporan contoh
│   ├── serang_tanpa_pow.py   # konek socket sebagai peer palsu, kirim block tanpa PoW (CP12)
│   ├── uji_replay.py         # kirim ulang tx lama / nonce melompat (demo nonce)
│   └── uji_pelanggaran.py    # kirim tx pelanggar aturan langsung ke node, bypass web (bukti CP7)
├── tests/                # unittest
├── legacy/demo_pb1.py
├── docs/ (ai/, DEMO.md, ARSITEKTUR.md, LOG_BANTUAN_AI.md)
├── Dockerfile · docker-compose.yml · .env.example · requirements.txt · .gitignore · README.md
```

## 12. Pemetaan CRUD → blockchain

| Operasi | Alur | Bukti demo |
|---|---|---|
| CREATE | form → tx `buat_laporan` (nonce, signature) → pool → PoW → block → indexer | log `[CP2]`, daftar menampilkan block dibuat |
| READ | daftar dari SQLite; detail riwayat ditelusuri dari chain | nomor block tampil |
| UPDATE | tx `ubah_laporan`/`ubah_status` → block baru; nilai lama tetap di chain | riwayat: lama → baru + waktu + block |
| DELETE | tx `hapus_laporan` → block baru, `aktif=False` | hilang dari `/laporan`, muncul di `/laporan/nonaktif` + riwayat |

## 13. Keterbatasan yang sengaja diterima (tulis di laporan, jangan "diperbaiki")
Private key demo di server web; HTTP & socket tanpa enkripsi/autentikasi; timestamp tidak divalidasi;
difficulty tetap; indexer rebuild penuh tiap sinkron; pool tidak persisten; satu contract per jaringan
yang dipakai web.
