# Naskah Demo — Project Based 2 (12 Checkpoint + Masukan Dosen)

## Persiapan Sebelum Demo

1. Pastikan folder data bersih:
   ```powershell
   Remove-Item -Recurse -Force data, webapp\data -ErrorAction SilentlyContinue
   ```
2. Jalankan jaringan (pilih salah satu mode):
   - **Mode Docker (disarankan):**
     ```bash
     cp .env.example .env
     docker compose up --build
     ```
   - **Mode lokal tanpa Docker (2 terminal node + 1 terminal web):**
     ```bash
     python node.py --node-id node1 --http-port 5001 --p2p-port 6001 --peers 127.0.0.1:6002 --difficulty 4 --debug --data-dir data/node1
     python node.py --node-id node2 --http-port 5002 --p2p-port 6002 --peers 127.0.0.1:6001 --difficulty 4 --debug --data-dir data/node2
     ```
3. Jalankan seed awal (deploy contract, daftar `petugas_pu`, buat 2 laporan awal):
   ```bash
   python tools/seed_demo.py --node http://127.0.0.1:5001
   ```
   *(Catatan urutan: Create pada CP2 membutuhkan contract yang sudah terdeploy, sehingga deploy dilakukan saat persiapan/CP1 dengan alamat tercetak di log `[CP6]`. Saat CP6, tunjukkan alamat & block deploy lalu peragakan `ubah_status`.)*
4. Buka browser di `http://127.0.0.1:8000` berdampingan dengan terminal log `node1` dan `node2`.

---

## Urutan Demo (Langkah 1–14)

### 1. CP1 — Multi-node, Genesis Identik & Koneksi Socket
- **Aksi:** Tunjukkan log awal `node1` dan `node2`, lalu buka halaman `/jaringan`.
- **Yang harus terlihat:**
  - Log `[CP1]` pada kedua node menampilkan `genesis_hash` yang **identik** dan `Handshake HELLO diterima`.
  - Di `/jaringan`: tabel **Cek Ledger** menampilkan kedua node dengan status `SINKRON`, dan tabel **Connection Pool** menampilkan status `TERHUBUNG` beserta latensi `PING/PONG`.

### 2. CP2 — CREATE (Form → Pool → PoW → Block)
- **Aksi:** Pilih identitas `warga01` di dropdown navbar, buka `/laporan/baru`, isi laporan (mis. judul `"Drainase mampet di Jl. Sudirman"`, lokasi `"Jl. Sudirman RT 04"`, kategori `DRAINASE`, deskripsi min 10 karakter), klik **Kirim Transaksi & Tambang Block**.
- **Yang harus terlihat:**
  - Flash hijau di browser: `Tercatat di block #N (nonce PoW ..., nonce transaksi ...)`.
  - Log terminal node: `[CP2] TRANSAKSI DITERIMA`, `[POW] Selesai`, `[CP2] BLOCK #N DITERIMA`, dan `[CP11] BROADCAST block #N via socket`.

### 3. CP3 — READ + Nomor Block
- **Aksi:** Buka `/laporan`.
- **Yang harus terlihat:** Laporan yang baru dibuat muncul di daftar aktif dari SQLite dengan kolom **Block Dibuat / Diubah** (`#N / #N`).

### 4. CP4 — UPDATE + Riwayat Lama → Baru
- **Aksi:** Tetap sebagai `warga01`, klik **Ubah** pada laporan yang baru dibuat, ubah judulnya, simpan.
- **Yang harus terlihat:**
  - Redirect ke `/laporan/<id>` dengan flash block baru `#(N+1)`.
  - Tabel **Riwayat Perubahan (Ditelusuri Langsung dari Chain)** menampilkan baris `ubah_laporan`, nomor block, waktu, pengirim, serta perubahan `judul: <lama> -> <baru>`.

### 5. CP5 — DELETE (Soft Delete)
- **Aksi:** Tetap sebagai `warga01`, klik **Hapus (Soft Delete)** pada laporan tersebut, isi alasan (min 5 karakter), konfirmasi.
- **Yang harus terlihat:**
  - Laporan hilang dari `/laporan` (aktif).
  - Muncul di `/laporan/nonaktif` lengkap dengan alasan dan block penghapusan.
  - Klik **Riwayat**: seluruh riwayat (buat, ubah, hapus) tetap tersimpan utuh di chain.

### 6. CP6 — Smart Contract Dideploy & Dieksekusi
- **Aksi:**
  1. Buka `/contract` — tunjukkan alamat contract, block deploy `#1`, dan daftar petugas terdaftar (`petugas_pu`).
  2. Ganti identitas ke `petugas_pu`. Buka laporan aktif milik `warga01` di `/laporan`, klik **Status**, ubah ke `DIVERIFIKASI` dengan catatan `"Diverifikasi oleh tim PU"`, kirim.
- **Yang harus terlihat:**
  - Flash block baru dan log `[CP6] CONTRACT DIEKSEKUSI fungsi=ubah_status`.
  - Detail laporan menampilkan status `DIVERIFIKASI` dan riwayat bertambah.

### 7. CP7 — Pelanggaran Ditolak Contract Tanpa Block
- **Aksi (Browser):** Ganti identitas ke `warga02`. Klik **Ubah** pada laporan milik `warga01`, ubah judul lalu kirim.
- **Aksi (Cadangan bypass web):**
  ```bash
  python tools/uji_pelanggaran.py --node http://127.0.0.1:5001
  ```
- **Yang harus terlihat:**
  - Flash merah: `DITOLAK CONTRACT: hanya pelapor asli yang boleh mengubah laporan ini`.
  - Log `[CP7] TRANSAKSI DITOLAK`, **tinggi rantai tidak bertambah**, dan penolakan tercatat di `/jaringan` (Riwayat Penolakan).

### 8. CP8 — Verifikasi Chain Valid
- **Aksi:** Buka `/integritas`, klik **Verifikasi Chain**.
- **Yang harus terlihat:** Badge hijau `VALID — N block` dan seluruh baris tabel block berstatus `VALID`.

### 9. CP9 — Manipulasi Block Lama → Tidak Valid → Pulih via Resolve
- **Aksi:** Jalankan di terminal:
  ```bash
  curl -X POST http://127.0.0.1:5001/debug/tamper -H "Content-Type: application/json" -d '{"index": 1}'
  ```
  Lalu klik **Verifikasi Chain** di `/integritas`.
- **Yang harus terlihat:** Status berubah menjadi `TIDAK VALID — block pertama rusak #1: hash block tidak cocok dengan isinya` dan log `[CP9]`.
- **Pemulihan:** Buka `/jaringan`, klik **Jalankan Resolve**, lalu cek `/integritas` kembali → status kembali `VALID`.

### 10. CP10 — Kosongkan DB → Replay dari Chain → Checksum Sama
- **Aksi:** Di `/integritas`:
  1. Catat **Checksum Tampilan Saat Ini**.
  2. Klik **Kosongkan DB** → buka `/laporan` (daftar kosong).
  3. Kembali ke `/integritas`, klik **Rebuild dari Chain**.
- **Yang harus terlihat:** Badge `IDENTIK DENGAN SEBELUM DIKOSONGKAN` dan daftar `/laporan` kembali utuh sama persis.

### 11. CP11 — Broadcast Block & Node Mati Menyusul
- **Aksi:**
  ```bash
  docker compose stop node2
  ```
  Buat 1 laporan baru di web (tercatat di `node1`). Tunjukkan di `/jaringan` bahwa `node2` tampil `tidak terjangkau`. Lalu nyalakan lagi:
  ```bash
  docker compose start node2
  ```
- **Yang harus terlihat:** Log `node2` menampilkan muat chain dari file, handshake `HELLO`, lalu `[CP11] Peer ... lebih tinggi, mulai menyusul (resolve)` hingga `/jaringan` kembali `SINKRON`.

### 12. CP12 — Penolakan Block Tanpa PoW via Socket
- **Aksi:**
  ```bash
  python tools/serang_tanpa_pow.py --target 127.0.0.1:6002
  ```
- **Yang harus terlihat:** Ketiga serangan (tanpa PoW, hash palsu `0000...`, previous hash salah) dibalas `REJECT`, terminal `node2` mencetak `[CP12]`, dan tinggi rantai target tidak berubah.

### 13. Masukan Dosen — Fokus Nonce & Pemeriksaan Jaringan
- **Aksi:**
  ```bash
  python tools/uji_replay.py --node http://127.0.0.1:5001
  ```
  Lalu buka `/jaringan`, gunakan form **Cek Nonce Transaksi** (alamat `warga01`) dan **Cek Nonce PoW** (block `#1`).
- **Yang harus terlihat:** Transaksi replay dan nonce melompat ditolak dengan pesan tepat; form cek nonce menampilkan `terkonfirmasi/pending/berikutnya`; cek PoW menampilkan hash dihitung ulang + pembanding `nonce - 1`.

### 14. Bonus — Lintas 2 Laptop (4 Node)
- **Aksi:** Ulangi CP11 saat kedua laptop terhubung (4 node aktif di `/jaringan` & `/connections`).
