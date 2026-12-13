# 02 — DAFTAR TASK (kerjakan berurutan)

Setiap task punya: **Tujuan**, **File**, **Spesifikasi** (rujukan ke 01_CONTEXT), **DoD**
(Definition of Done — semua harus terpenuhi), dan **Di luar scope** (jangan dikerjakan di task itu).
Prioritas: **P0** = wajib demi checkpoint, **P1** = masukan dosen, **P2** = penunjang.

Perintah test standar: `python -m unittest discover -s tests -v`

---

## T0 — Persiapan repo (P0)

**Tujuan:** struktur siap tanpa mengubah perilaku.
**File:** `requirements.txt` (`flask`, `cryptography`, dipin), `.gitignore` (+`data/`, `*.db`, `webapp/keys/`,
`.env`), `legacy/demo_pb1.py` (pindahan `demo.py`), `tests/__init__.py`, `tests/test_pb1_dasar.py`,
`docs/LOG_BANTUAN_AI.md` (header tabel).
**DoD:**
- Test dasar lulus: genesis deterministik, PoW menghasilkan hash ber-prefix, `validasi_rantai` mendeteksi
  isi block yang diubah (index rusak benar), signature palsu ditolak.
- `legacy/demo_pb1.py` diberi komentar "tidak dipelihara untuk PB2".
**Di luar scope:** mengubah `blockchain.py`/`node.py`.

## T1 — Nonce transaksi + pengembangan nonce PoW (P1, FOKUS UTAMA)

**Tujuan:** 01_CONTEXT §4.1–4.3.
**File:** `blockchain.py`, `tests/test_nonce.py`, `tests/test_pow.py`.
**Spesifikasi:**
- Field `nonce` di transaksi (ikut ditandatangani), `Wallet.buat_transaksi(tipe, isi, nonce)`.
- `TIPE_TRANSAKSI = {"DEPLOY_CONTRACT", "CALL_CONTRACT"}`.
- `Blockchain.info_nonce(alamat) -> {terkonfirmasi, pending, berikutnya}`.
- Aturan nonce di `tambah_transaksi`, `tambah_block`, `validasi_rantai` dengan teks alasan persis tabel §4.2.
- Header block berisi `difficulty`; genesis berisi `difficulty`; `MAKS_NONCE`, refresh timestamp saat habis,
  callback/log progres tiap `LOG_POW_SETIAP`, laju hash dikembalikan.
- `cek_pow(block) -> {hash_dihitung, cocok, target, memenuhi_target, nonce, hash_nonce_minus_1}`.
- Setelah `ganti_jika_lebih_baik`, pool divalidasi ulang terhadap nonce (pool yang tidak valid dibuang).
- Untuk sementara, dry-run contract belum ada: siapkan **hook** `validator_tambahan(tx, state_pending)` yang
  default-nya selalu lolos (diisi di T3).
- Perbarui `tests/test_pb1_dasar.py` dari T0 agar memakai format transaksi v2 (dengan nonce); jangan hapus
  kasus ujinya.
**DoD (test wajib ada & lulus):**
- tx nonce 0 diterima; nonce 0 kedua dari pengirim sama ditolak (bentrok pending); setelah ditambang, kirim
  ulang tx lama → ditolak "replay"; nonce melompat ditolak; dua pengirim berbeda punya nonce independen.
- Mengubah `nonce` setelah ditandatangani → signature tidak valid.
- Block berisi nonce tidak berurutan ditolak `tambah_block` (kode `invalid`) dan `validasi_rantai` melaporkan index-nya.
- Block dengan `difficulty` berbeda dari jaringan ditolak.
- `maks_nonce` kecil memicu jalur refresh timestamp dan tetap menghasilkan block valid.
- `cek_pow` pada block valid → `memenuhi_target=True`; dengan nonce diubah → `cocok=False`.
**Di luar scope:** socket, contract, web.

## T2 — Persistensi chain (P0)

**Tujuan:** 01_CONTEXT §4.4.
**File:** `storage.py`, `tests/test_storage.py`.
**DoD:** simpan → muat → rantai identik & valid; file rusak/tidak valid tetap dimuat dan dilaporkan tidak
valid; penulisan atomik (file `.tmp` tidak tertinggal); file tidak ada → genesis.
**Di luar scope:** persistensi pool, DB.

## T3 — Smart contract & world state (P0)

**Tujuan:** 01_CONTEXT §4.5 dan §5 lengkap.
**File:** `contract.py`, perubahan kecil `blockchain.py` (isi hook `validator_tambahan`, terapkan state saat
block diterima, hitung ulang saat rantai diganti, replay di `validasi_rantai`), `tests/test_contract.py`.
**Spesifikasi:** registri contract `{"KontrakLaporan": KelasKontrak}`; dekorator/daftar `FUNGSI_PENGUBAH` &
`FUNGSI_PEMBACA`; `ContractError`; fungsi `terapkan_transaksi(state, tx, ctx) -> state_baru` (tidak
memodifikasi input) dan `replay(chain) -> state`; helper `alamat_contract()` & `id_laporan()`.
Saat menyusun kandidat block di `/mine`, transaksi kandidat dieksekusi ulang terhadap state terkini; yang gagal
dikeluarkan dari pool dengan log `[CP7]` (seharusnya tidak terjadi karena sudah di-dry-run saat masuk pool).
**DoD:**
- Setiap aturan R1–R8 punya minimal satu test penolakan dan satu test sukses.
- Transisi status penuh `DILAPORKAN→DIVERIFIKASI→DIPROSES→SELESAI` sukses; lompatan ditolak.
- `ubah_laporan` mencatat `perubahan: {field: [lama, baru]}` dan `block_index` di riwayat.
- `hapus_laporan` → `aktif=False`, laporan tetap ada di state & riwayat.
- Transaksi pelanggar ditolak di `tambah_transaksi` dengan pesan `DITOLAK CONTRACT: ...` dan **pool tidak berubah**.
- Block yang memuat transaksi pelanggar (disusun manual dengan PoW valid) ditolak `tambah_block`.
- `replay(chain)` dua kali → state identik (determinisme).
**Di luar scope:** fungsi contract tambahan, entitas lain, gas.

## T4 — Lapisan P2P socket + connection pool (P1)

**Tujuan:** 01_CONTEXT §6.
**File:** `p2p.py`, `tests/test_p2p.py`.
**Spesifikasi:** kelas `JaringanP2P(node_id, port, peers, alamat_iklan, penangan)` dengan thread listener,
thread koneksi keluar + reconnect, heartbeat, dedup koneksi, `siarkan(tipe, data, kecuali=None)`,
`minta(node_id, tipe, data, timeout) -> balasan`, `ringkasan_koneksi()`, `berhenti()` (menutup semua socket
& thread dengan bersih — dibutuhkan test). Log gagal reconnect dibatasi satu baris per 30 detik per peer. Fungsi framing
`kirim_pesan(sock, dict)` / `terima_pesan(sock) -> dict`. `p2p.py` **tidak** mengimpor `blockchain.py`
(logika blockchain lewat `penangan` callback dari node).
**DoD:**
- Test framing: pesan besar (>64 KB) utuh; payload > 10 MB ditolak; JSON rusak menutup koneksi tanpa
  menjatuhkan node.
- Test dua instance di localhost (port acak): HELLO sukses, PING/PONG mengisi latensi, `siarkan` diterima,
  `minta` GET_CHAIN berbalas, genesis beda → REJECT & koneksi ditutup.
- Matikan satu instance → status `TERPUTUS` ≤ 15 detik; nyalakan lagi → `TERHUBUNG` otomatis.
- Koneksi ganda ke node_id sama → tersisa satu.
**Di luar scope:** enkripsi, autentikasi peer, discovery otomatis (peer hanya dari konfigurasi).

## T5 — Node: integrasi + HTTP API + fitur cek (P0 + P1)

**Tujuan:** 01_CONTEXT §7 dan §10.
**File:** `node.py`, `tests/test_node_integrasi.py`.
**Spesifikasi:**
- Hapus endpoint HTTP antar-node PB1 (`/blocks/receive`, `/peers/register`, relay HTTP).
- Node memakai `storage` (muat saat start, simpan tiap perubahan), `p2p` (gosip TX/BLOCK, resolve via
  GET_CHAIN, menyusul saat HELLO lebih tinggi), state contract.
- Semua endpoint di tabel §7, termasuk `/ledger`, `/connections`, `/pool`, `/nonce/<alamat>`,
  `/blocks/<i>/pow`, `/rejections`, `/contracts...`.
- Konfigurasi dari argumen CLI **atau** env (§9). Log dengan tag §10, `[CP1]` mencetak hash genesis.
- `Node.berhenti()` menghentikan HTTP server + P2P (untuk test "node mati lalu hidup lagi").
- `/mine` dengan pool kosong → 400 `{"berhasil": false, "pesan": "pool kosong"}` (perilaku PB1 dipertahankan).
**DoD:**
- Test integrasi 2 node dalam satu proses (port acak): tx dikirim ke node A → muncul di pool B; mine di A →
  B menerima block (tinggi sama); `/ledger` keduanya `sinkron=True`; node B dimatikan, A menambang 2 block,
  B dinyalakan lagi dari file → menyusul otomatis; tx pelanggar contract → 400 tanpa block; `/debug/tamper`
  → `/validate` melaporkan index benar → `/resolve` memulihkan.
- Perintah manual tercantum di laporan task: menjalankan 2 node tanpa Docker + `curl` tiap endpoint GET.
**Di luar scope:** mining otomatis, autentikasi API, Flask di node.

## T6 — Docker (P1)

**Tujuan:** 01_CONTEXT §9.
**File:** `Dockerfile`, `docker-compose.yml`, `.env.example`, `.dockerignore`.
**DoD:**
- `docker compose up --build` di satu laptop: node1 & node2 saling `TERHUBUNG` (cek `/connections`), hash
  genesis identik di log.
- `docker compose stop node2` → tambang di node1 → `docker compose start node2` → node2 menyusul (chain dari volume).
- Petunjuk lintas laptop di README: isi `.env`, firewall, cek koneksi dengan `curl http://IP_LAIN:5001/status`.
- Mode satu laptop (tanpa `IP_LAPTOP_LAIN`) tidak menghasilkan error berulang selain log reconnect yang dibatasi
  (lihat T4).
- Service `web` menjalankan `python -m webapp.app` dari root repo dengan `NODE_URL=http://node1:5001`.
**Di luar scope:** Kubernetes, registry image, healthcheck rumit, TLS.

## T7 — Web app Flask: identitas & CRUD (P0)

**Tujuan:** 01_CONTEXT §8.1, §8.2 (halaman laporan & contract), alur tulis §8.2.
**File:** `webapp/app.py`, `webapp/klien_node.py`, `webapp/templates/*`, `webapp/static/style.css`,
`tools/seed_demo.py`.
**DoD:**
- Semua operasi CRUD + deploy + daftar petugas berjalan dari browser; setiap sukses menampilkan nomor block,
  nonce PoW, dan nonce transaksi.
- Penolakan contract tampil di UI dengan teks alasan dari node, dan tidak ada block baru (tinggi rantai sama).
- `grep` di `webapp/app.py` tidak menemukan pengecekan status/peran/kepemilikan laporan. Tombol aksi selalu tampil.
- Halaman detail menampilkan riwayat lama → baru + nomor block, diambil dari `riwayat_laporan` node.
- `tools/seed_demo.py --node http://127.0.0.1:5001` membuat wallet (jika belum ada), deploy contract, daftar
  `petugas_pu`, membuat 2 laporan contoh — idempoten (aman dijalankan ulang: lewati yang sudah ada).
**Di luar scope:** login berpassword, upload foto, peta, notifikasi, pagination, pencarian.

## T8 — Indexer SQLite & replay (P0)

**Tujuan:** 01_CONTEXT §8.3–8.4.
**File:** `webapp/db.py`, `webapp/indexer.py`, `tests/test_indexer.py`.
**DoD:**
- Setelah operasi web, tabel `laporan` sesuai state contract.
- `kosongkan_db()` lalu `rebuild_dari_chain()` → `checksum_tampilan()` sama dengan sebelum dikosongkan (test).
- Chain tidak valid → rebuild ditolak dengan index rusak; DB tidak diubah.
- Rantai berganti (resolve) → `sinkron()` membangun ulang tanpa sisa data lama.
- Tidak ada fungsi yang menulis ke chain/node dari isi DB.
**Di luar scope:** sinkron inkremental, cache, migrasi skema.

## T9 — Halaman Integritas & Jaringan (P0 + P1)

**Tujuan:** `/integritas` dan `/jaringan` sesuai §8.2.
**File:** `webapp/app.py`, `webapp/templates/integritas.html`, `webapp/templates/jaringan.html`.
**DoD:**
- `/integritas`: verifikasi menampilkan "VALID — N block" atau "TIDAK VALID — block pertama rusak #i: alasan";
  tabel status per block; tombol Kosongkan DB & Rebuild menampilkan checksum sebelum/sesudah.
- `/jaringan`: tabel ledger semua node di `NODE_URLS_PANTAU` (tinggi, hash ujung, sinkron), connection pool,
  data pool, form cek nonce, form cek PoW block, riwayat penolakan, tombol resolve. Node yang mati tampil
  "tidak terjangkau", halaman tidak error.
- Opsional: auto-refresh 5 detik dengan JS kecil (boleh dimatikan).
**Di luar scope:** grafik, websocket live, dashboard metrik.

## T10 — Alat bantu demo (P0)

**File:** `tools/serang_tanpa_pow.py`, `tools/uji_replay.py`, `tools/uji_pelanggaran.py`.
**DoD:**
- `serang_tanpa_pow.py --target HOST:P2P_PORT`: konek sebagai peer palsu (HELLO dengan genesis benar), kirim
  (a) block hash cocok tapi tidak memenuhi difficulty, (b) block hash diklaim `0000…` tapi tidak cocok isi,
  (c) prev hash salah. Cetak `REJECT` kode+alasan dari node; node mencatat `[CP12]`; tinggi rantai tidak berubah.
- `uji_replay.py --node URL`: kirim ulang transaksi yang sudah di chain dan transaksi nonce melompat; cetak penolakan.
- `uji_pelanggaran.py --node URL`: kirim transaksi pelanggar R3/R4/R5 **langsung** ke HTTP node (bukan lewat web);
  semua ditolak — bukti aturan tidak bisa ditembus.
**Di luar scope:** alat serangan lain (51%, DoS).

## T11 — Test end-to-end & gladi checkpoint (P2)

**File:** `tools/gladi_checkpoint.py`, `tests/` dilengkapi.
**DoD:** skrip menjalankan urutan CP1–CP12 terhadap node yang sudah berjalan (tanpa browser, lewat HTTP API +
alat T10) dan mencetak `LULUS/GAGAL` per checkpoint dengan alasan. Tidak menggantikan demo manual.
**Di luar scope:** Selenium/Playwright.

## T12 — Dokumentasi teknis (P2)

**File:** `README.md` (tulis ulang), `docs/DEMO.md`, `docs/ARSITEKTUR.md`.
**DoD:**
- README: prasyarat, menjalankan tanpa Docker, dengan Docker, lintas laptop, menjalankan web, test, reset data.
- `docs/ARSITEKTUR.md`: diagram Mermaid (1) arsitektur web–DB–contract–node–socket, (2) alur CRUD sampai
  tercatat & tervalidasi, (3) urutan pesan socket HELLO/TX/BLOCK/GET_CHAIN, (4) state machine status laporan;
  penjelasan struktur block, penambahan block, validasi chain, fungsi contract, mekanisme nonce.
- `docs/DEMO.md`: naskah demo berurutan (bagian bawah dokumen ini) dengan perintah persis dan apa yang harus
  terlihat di browser & terminal.
- Opsional `docs/BAHAN_LAPORAN.md` (ditandai **DRAF — wajib ditulis ulang oleh tim**): tabel perbandingan elemen
  EVM vs mock-up proyek ini (account/alamat, nonce, transaksi, deploy & alamat contract, storage/state, eksekusi,
  gas → tidak ada, konsensus), daftar hasil uji ketahanan integritas yang benar-benar dijalankan (dari output
  test/tools, bukan karangan), dan keterbatasan dari 01_CONTEXT §13. Bahan untuk Bagian A & B laporan.
**Di luar scope:** menulis laporan PDF, mengisi kontribusi anggota, membuat screenshot palsu, mengisi
deklarasi AI atas nama anggota.

---

## Matriks keterlacakan checkpoint

| CP | Yang diperagakan | Task | Bukti |
|---|---|---|---|
| 1 | ≥2 node, Genesis identik, web terhubung ke satu node | T2, T4, T5, T6, T7 | Log `[CP1]` hash genesis sama; `/jaringan` |
| 2 | Create → pool → PoW → block | T1, T3, T5, T7 | Log `[CP2]` + flash block # |
| 3 | Read + nomor block | T7, T8 | `/laporan` kolom block |
| 4 | Update → block baru, riwayat lama/baru/waktu | T3, T7 | `/laporan/<id>` riwayat |
| 5 | Delete → hilang dari aktif, jejak tetap | T3, T7, T8 | `/laporan/nonaktif` + riwayat |
| 6 | Contract dideploy (alamat tercetak) & dieksekusi | T3, T5, T7 | Log `[CP6]`, `/contract` |
| 7 | Pelanggaran ditolak contract + alasan, tanpa block | T3, T7, T10 | Flash alasan, log `[CP7]`, tinggi tetap |
| 8 | Verifikasi chain valid | T5, T9 | `/integritas` |
| 9 | Manipulasi block lama → tidak valid + index | T5, T9 | `/debug/tamper` → `/integritas` |
| 10 | Kosongkan DB → replay → sama | T8, T9 | checksum sebelum = sesudah |
| 11 | Block diterima node kedua; node mati menyusul | T4, T5, T6 | Log `[CP11]`, `/jaringan` ledger sinkron |
| 12 | Block tanpa PoW ditolak + status | T1, T4, T10 | Output `serang_tanpa_pow.py`, log `[CP12]` |
| Bonus | Lintas 2 laptop, CP11 diulang | T6 | 4 node di `/connections` |
| Dosen M1–M7 | Docker, socket, nonce, cek ledger/connection/data pool | T1, T4, T5, T6, T9, T10 | lihat 01_CONTEXT §2 |

## Naskah demo (bahan `docs/DEMO.md`)

Persiapan sebelum kuliah: hapus `data/` & `webapp/data/`, `docker compose up --build`, jalankan
`tools/seed_demo.py`, buka browser (`/`) dan terminal log node berdampingan.

> **Catatan urutan:** Create (CP2) butuh contract yang sudah dideploy, padahal CP6 baru di urutan ke-6.
> Solusi: deploy dilakukan saat persiapan/CP1 (alamat langsung tercetak di log). Saat CP6, tunjukkan
> block deploy + alamat, lalu peragakan satu pemanggilan fungsi yang mengubah state (mis. `daftar_petugas`
> atau `ubah_status`) dan tunjukkan block-nya.

1. CP1 — tunjukkan log kedua node: hash genesis sama, `HELLO` sukses; `/jaringan` menunjukkan koneksi.
2. CP2 — identitas `warga01`, buat laporan → log pool, `[POW]`, `[CP2]` block diterima.
3. CP3 — `/laporan` menampilkan laporan + block.
4. CP4 — `warga01` ubah judul → detail menunjukkan lama → baru, block, waktu.
5. CP5 — `warga01` hapus laporan kedua → pindah ke nonaktif, riwayat tetap.
6. CP6 — `/contract`: alamat & block deploy; `petugas_pu` ubah status → block baru, state berubah.
7. CP7 — `warga02` ubah laporan `warga01` → ditolak + alasan, tinggi rantai tetap. (Cadangan: `uji_pelanggaran.py`.)
8. CP8 — `/integritas` verifikasi → valid.
9. CP9 — `curl -X POST .../debug/tamper -d '{"index":1}'` → verifikasi → tidak valid #1; pulihkan dengan resolve.
10. CP10 — kosongkan DB → daftar kosong → rebuild → checksum sama.
11. CP11 — tunjukkan node2 menerima block; `docker compose stop node2`, buat 1 laporan, `start node2` → menyusul.
12. CP12 — `python tools/serang_tanpa_pow.py --target 127.0.0.1:6002` → REJECT + log `[CP12]`.
13. Nonce (masukan dosen) — `uji_replay.py` + `/jaringan` cek nonce + cek PoW block.
14. Bonus — ulangi CP11 dengan node di laptop kedua.

## Pembagian peran (usulan — diisi kelompok)

| Peran | Task utama | Anggota |
|---|---|---|
| R-A Inti blockchain & nonce | T1, T2 | … |
| R-B Jaringan socket & Docker | T4, T6 | … |
| R-C Smart contract | T3, T10 (uji_pelanggaran) | … |
| R-D Web Flask & indexer | T7, T8 | … |
| R-E Integritas, jaringan UI, test, dokumentasi | T5 (bersama R-B), T9, T11, T12 | … |

Setiap anggota meng-commit bagiannya sendiri dan harus bisa menjelaskannya saat demo.
