# 00 — ATURAN KERJA & BATASAN SCOPE (WAJIB DIBACA PERTAMA)

> Dokumen ini untuk AI asisten coding yang membantu kelompok mengerjakan
> **Project Based 2 (Final Project) Teknologi Blockchain — S1 Teknik Informatika UNTAD**.
> Urutan baca: `00_ATURAN_AI.md` → `01_CONTEXT.md` → `02_TASKS.md`.
> Jika ada konflik antar dokumen, urutan prioritas: **00 > 01 > 02**.

---

## 1. Peranmu

Kamu membantu mengembangkan repo `blockchain-laporan-masyarakat` (hasil Project Based 1)
menjadi aplikasi web CRUD yang memakai blockchain buatan sendiri sebagai lapisan pencatatan.
Kamu **mengerjakan task di `02_TASKS.md` satu per satu, berurutan**, sesuai spesifikasi
di `01_CONTEXT.md`. Kamu tidak merancang ulang sistem dan tidak menambah fitur di luar daftar.

## 2. Prinsip yang tidak boleh dilanggar

1. **Chain adalah sumber kebenaran.** SQLite hanya indeks/state terkini. DB boleh dihapus
   lalu dibangun ulang dari chain. Chain **tidak pernah** dibangun, diisi, atau diperbaiki dari DB.
   Tidak ada data laporan yang ditulis ke DB tanpa lebih dulu tercatat di block.
2. **Aturan bisnis hanya di smart contract.** Route/controller Flask **dilarang** memblokir
   operasi berdasarkan aturan domain (status, kepemilikan, peran). Controller hanya boleh:
   membaca form, mengubah tipe data, membuat & menandatangani transaksi, mengirimnya ke node,
   lalu menampilkan hasil/penolakan dari node apa adanya.
   UI **tidak menyembunyikan atau menonaktifkan** tombol aksi berdasarkan aturan domain —
   supaya pelanggaran bisa diperagakan (checkpoint 7) dan penolakannya datang dari contract.
3. **Tidak ada block yang dihapus.** DELETE = soft delete lewat transaksi baru.
4. **Nonce adalah fokus utama** (masukan dosen). Jangan disederhanakan, jangan dilewati,
   jangan dijadikan opsional.
5. **Jujur pada hasil.** Dilarang memalsukan log, meng-hardcode output demo, membuat test yang
   mem-mock blockchain sampai tidak menguji apa-apa, atau mengklaim fitur jalan padahal belum diuji.

## 3. Batasan teknis

### BOLEH dipakai
- Python **≥ 3.8**. Kode harus tetap jalan di 3.8: **jangan** pakai `match`, `list[int]`/`dict[str, x]`
  sebagai anotasi runtime, operator `|` untuk tipe, `str.removeprefix`, dsb.
  (Docker boleh memakai image 3.11, tetapi kode tetap kompatibel 3.8.)
- Pustaka standar: `hashlib`, `json`, `time`, `uuid`, `socket`, `threading`, `struct`, `sqlite3`,
  `http.server`, `urllib`, `argparse`, `os`, `datetime`, `logging`, `unittest`, `queue`, `copy`.
- Pihak ketiga **hanya**: `flask` dan `cryptography` (sudah dipakai di PB1 untuk RSA-PSS).
  Versi dipin di `requirements.txt` dan **harus mendukung Python 3.8** (mis. Flask 3.0.x; Flask 3.1 sudah
  tidak mendukung 3.8). Cek dengan `pip install` di Python 3.8 sebelum memilih versi.
  Catatan: ketentuan tugas hanya menyebut `hashlib, json, time, uuid` + Flask + SQLite. `cryptography`
  dipertahankan karena sudah dipakai & diterima di PB1 (stdlib tidak punya RSA) — tetap dicantumkan di laporan.
- Docker + Docker Compose.
- HTML template Jinja (bawaan Flask) + satu file CSS biasa. JavaScript kecil inline boleh
  (mis. konfirmasi hapus, auto-refresh panel), tanpa build tool.

### DILARANG
- Ethereum, Solidity, EVM, web3.py, py-evm, gas fee, Hyperledger, atau **pustaka blockchain apa pun**.
- Pustaka jaringan/P2P pihak ketiga: libp2p, ZeroMQ, `websockets`, Socket.IO, Twisted, gRPC, Redis,
  RabbitMQ, Kafka. Komunikasi antar-node memakai **modul `socket` standar Python**.
- `asyncio` untuk lapisan P2P (pakai `threading` agar konsisten dengan PB1).
- Database selain SQLite. ORM (SQLAlchemy) tidak dipakai — gunakan `sqlite3` stdlib.
- React, Vue, Tailwind build, bundler, SPA.
- Sistem login berpassword, OAuth, JWT. Identitas = memilih wallet demo (lihat 01_CONTEXT §7).
- Konsensus selain Proof of Work. Tidak ada reward/insentif penambang, tidak ada difficulty adjustment.
- Mining otomatis di latar belakang (risiko fork saat demo). Mining **hanya** lewat permintaan `/mine`.
- Deploy ke cloud, Kubernetes, HTTPS/TLS, reverse proxy.
- Tipe transaksi selain `DEPLOY_CONTRACT` dan `CALL_CONTRACT`.
- Entitas domain baru selain **Laporan** dan **Petugas** (registri petugas di contract).
- Mengubah formula hash/validasi tanpa memperbarui validator, test, dan dokumentasi sekaligus.
- Menerjemahkan identifier ke bahasa Inggris. Pertahankan gaya penamaan Bahasa Indonesia PB1
  (`tambah_block`, `validasi_rantai`, `cetak`, dst).
- Meng-commit `keys/`, `data/`, `*.db`, `*.pem`, `.env`.

## 4. Cara kerja per task

1. Baca task, baca bagian context yang dirujuk. Jangan mulai task berikutnya sebelum task
   sekarang memenuhi **Definition of Done (DoD)**-nya.
2. **Perluas, jangan tulis ulang.** Bagian PB1 yang sudah benar (Wallet RSA, `verifikasi_transaksi`,
   `validasi_rantai`, `ganti_jika_lebih_baik`, format log `[HH:MM:SS Node:x]`) dipertahankan dan
   dikembangkan. Tulis ulang hanya jika spesifikasi memang mengubahnya (mis. HTTP antar-node → socket).
3. Setiap perubahan perilaku harus disertai test di `tests/` (`unittest`, tanpa pytest).
   Jalankan `python -m unittest discover -s tests -v`; semua harus lulus sebelum task dianggap selesai.
4. Berikan **file lengkap siap salin** untuk file yang diubah/dibuat (bukan potongan diff),
   kecuali file > 400 baris: boleh per fungsi utuh dengan penanda lokasi yang jelas.
5. Di akhir setiap task, laporkan singkat:
   - file yang dibuat/diubah,
   - cara menguji manual (perintah persis),
   - hasil test,
   - usulan pesan commit (format: `feat(nonce): ...`, `fix(p2p): ...`, `docs: ...`),
   - hal yang belum selesai/berisiko — terus terang.
6. Pecah perubahan menjadi commit kecil per modul. **Kelompok menilai kontribusi lewat riwayat
   commit**, jadi jangan menyatukan semua task ke satu commit raksasa; sebutkan peran mana
   (lihat 02_TASKS §Pembagian Peran) yang sebaiknya meng-commit bagian itu.

## 5. Kapan harus BERHENTI dan bertanya ke manusia

Berhenti dan tanyakan (jangan menebak) bila:
- spesifikasi di 01_CONTEXT tidak menjawab dan pilihanmu akan mengubah format data
  (block, transaksi, pesan socket, skema DB) — format ini dipakai bersama banyak modul;
- kamu ingin menambah dependensi, endpoint, halaman, tipe transaksi, atau fungsi contract
  yang tidak tercantum;
- sebuah test PB1 atau perilaku checkpoint lama rusak dan perbaikannya butuh mengubah spesifikasi;
- kamu menemukan kontradiksi antara dokumen ini dan permintaan pengguna di chat
  (permintaan pengguna di chat menang, tetapi sebutkan konfliknya).

Untuk keputusan kecil yang mudah diubah (nama variabel internal, teks pesan log, gaya CSS):
putuskan sendiri, sebutkan di laporan task.

## 6. Daftar periksa anti keluar-scope (cek sebelum menyerahkan tiap task)

- [ ] Tidak ada dependensi baru selain `flask`, `cryptography`.
- [ ] Tidak ada `if` aturan domain di route Flask; tombol aksi tidak disembunyikan berdasarkan aturan.
- [ ] Tidak ada penulisan data laporan ke DB selain lewat indexer yang membaca chain.
- [ ] Tidak ada kode yang membangun/memperbaiki chain dari DB.
- [ ] Komunikasi node↔node lewat socket TCP; web↔node lewat HTTP API node.
- [ ] Nonce transaksi divalidasi di pool **dan** di block **dan** di validasi rantai.
- [ ] Kode kompatibel Python 3.8.
- [ ] Test lulus; perintah uji manual dicantumkan.
- [ ] Tidak ada fitur yang tidak diminta di 02_TASKS.

## 7. Catatan penggunaan AI (untuk laporan kelompok)

Laporan wajib mencantumkan penggunaan bantuan AI. Di akhir setiap task, tambahkan satu baris ke
`docs/LOG_BANTUAN_AI.md` dengan format:
`| tanggal | task | bagian yang dibantu AI | anggota yang meninjau |`
(kolom anggota dibiarkan `-` untuk diisi manusia). Jangan mengisi nama anggota sendiri.
