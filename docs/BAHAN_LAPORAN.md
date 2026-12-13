# Bahan Laporan Project Based 2

> **DRAF — wajib ditulis ulang oleh tim** sebelum dimasukkan ke laporan akhir (Bagian A & B).
> Jangan menyalin mentah; sesuaikan bahasa, analisis, dan tambahkan hasil demo/screenshot aktual kelompok.

---

## 1. Perbandingan Elemen Ethereum (EVM) vs Mock-up Proyek Ini

| Elemen | Ethereum / EVM | Implementasi Mock-up Proyek Ini |
|---|---|---|
| **Account & Alamat** | EOA (secp256k1 ECDSA) + Contract Account; alamat 20 byte dari Keccak-256 public key | Wallet RSA-2048 (`cryptography`, RSA-PSS SHA-256); alamat `"0x"` + 40 hex pertama SHA-256 public key PEM |
| **Nonce Transaksi** | Account nonce berurutan (0, 1, 2, …) per alamat EOA untuk anti-replay & urutan eksekusi | `nonce` integer per alamat pengirim (`terkonfirmasi + pending = berikutnya`); divalidasi di pool, penerimaan block, dan validasi rantai |
| **Transaksi** | Transfer ETH, contract creation, contract call (RLP-encoded, ditandatangani ECDSA) | JSON kanonik v2 dengan 2 tipe saja: `DEPLOY_CONTRACT` dan `CALL_CONTRACT`, ditandatangani RSA-PSS (termasuk field `nonce`) |
| **Deploy & Alamat Contract** | Alamat deterministik dari `keccak256(rlp([sender, nonce]))` | Alamat deterministik `"0x" + sha256(f"{pengirim}:{nonce_tx}")[:40]` |
| **Storage / World State** | Merkle Patricia Trie persisten per akun & slot storage | Dict Python `{"nonce": {...}, "contracts": {...}}` hasil replay deterministik `contract.replay(chain)` |
| **Eksekusi Contract** | Bytecode EVM di setiap full node, deterministik | Fungsi Python murni & deterministik (`contract.py`: `KontrakLaporan`), tanpa `time.now()`, tanpa random, tanpa I/O |
| **Gas / Biaya Transaksi** | Gas limit & gas price untuk membatasi komputasi dan memberi insentif validator | **Tidak ada gas fee** (fokus pembelajaran alur pencatatan, integritas, dan aturan domain) |
| **Konsensus** | Proof of Stake (dulunya Ethash PoW) dengan insentif & difficulty adjustment | Proof of Work sederhana (`SHA-256(header + ":" + nonce)` diawali `difficulty` nol), longest-chain rule, tanpa reward, tanpa difficulty adjustment |
| **Indeks / Query Web** | Indexer eksternal (mis. The Graph / off-chain DB) | Indexer satu arah `chain -> SQLite` (`webapp/indexer.py`) yang dapat dikosongkan dan dibangun ulang penuh dari chain |

---

## 2. Daftar Hasil Uji Ketahanan & Integritas (Aktual Dijalankan)

Seluruh pengujian dijalankan dengan `python -m unittest discover -s tests -v` (34 unit & integrasi test, **semua LULUS**):

1. **Integritas Signature & Nonce Transaksi (`test_pb1_dasar.py`, `test_nonce.py`, `uji_replay.py`)**:
   - Mengubah isi atau `nonce` transaksi setelah ditandatangani ditolak dengan alasan `"signature tidak valid"`.
   - Mengirim ulang transaksi lama yang sudah tercatat di chain (`nonce=0`) ditolak dengan HTTP 400: `"nonce 0 sudah dipakai di chain (replay ditolak); nonce berikutnya = 2"`.
   - Transaksi dengan nonce bentrok pending ditolak (`"nonce 0 bentrok dengan transaksi pending; nonce berikutnya = 1"`).
   - Transaksi dengan nonce melompat (`dikirim=9, seharusnya=4`) ditolak (`"nonce 9 melompat; nonce berikutnya = 4"`).
   - Block dengan urutan nonce transaksi tidak konsisten ditolak di `tambah_block` (kode `invalid`) dan terdeteksi di `validasi_rantai`.
2. **Ketahanan PoW & Penolakan Block Palsu (`test_pow.py`, `serang_tanpa_pow.py` — CP12)**:
   - Block dengan hash cocok isi namun tidak memenuhi prefix difficulty ditolak socket dengan `REJECT [invalid]: proof of work tidak valid`.
   - Block dengan hash diklaim ber-prefix nol namun tidak cocok isi ditolak dengan `REJECT [invalid]: hash block tidak cocok dengan isinya`.
   - Block dengan `previous_hash` salah ditolak dengan `REJECT [prev_mismatch]: previous hash tidak cocok dengan ujung rantai`.
   - Block dengan `difficulty` berbeda dari jaringan ditolak; `maks_nonce` kecil memicu pembaruan timestamp otomatis dan tetap menghasilkan block sah.
3. **Penegakan Aturan Smart Contract (`test_contract.py`, `uji_pelanggaran.py` — CP7)**:
   - Seluruh aturan R1–R8 diuji skenario lolos dan gagal.
   - Pengiriman transaksi pelanggar langsung ke HTTP node (bypass web Flask) semuanya ditolak HTTP 400 (`DITOLAK CONTRACT: ...`) tanpa menambah tinggi rantai (tetap 9 → 9 pada gladi).
   - Block manual ber-PoW valid yang disisipi transaksi pelanggar contract tetap ditolak `tambah_block`.
4. **Manipulasi Data, Persistensi & Sinkronisasi (`test_storage.py`, `test_p2p.py`, `test_node_integrasi.py` — CP8, CP9, CP11)**:
   - Manipulasi `/debug/tamper` pada block `#1` terdeteksi oleh `/validate` (`valid=False, index_rusak=1`), lalu pulih melalui `POST /resolve` dari peer sehat.
   - Node kedua yang dimatikan saat node pertama menambang 2 block berhasil memuat rantai dari disk saat menyala kembali dan menyusul otomatis melalui handshake `HELLO` + `GET_CHAIN`.
   - Peer dengan hash genesis berbeda ditolak pada handshake `HELLO`.
5. **Indeks SQLite & Replay (`test_indexer.py`, `gladi_checkpoint.py` — CP10)**:
   - Mengosongkan SQLite lalu menjalankan `rebuild_dari_chain()` menghasilkan `checksum_tampilan()` yang identik (pada gladi: `71ecbe2f21416012...`).
   - Upaya rebuild saat chain tidak valid (pasca-tamper) ditolak dengan melaporkan `index_rusak=1` dan isi DB tidak diubah.
6. **Gladi Otomatis (`tools/gladi_checkpoint.py`)**:
   - Hasil akhir: **13/13 LULUS** (CP1–CP12 + uji NONCE).

---

## 3. Keterbatasan yang Sengaja Diterima

1. **Private key wallet demo disimpan di server web** (`webapp/keys/`) tanpa passphrase untuk kemudahan demonstrasi pergantian peran; pada sistem produksi penandatanganan harus dilakukan di sisi klien.
2. **Pustaka pihak ketiga `cryptography`** dipertahankan untuk tanda tangan RSA-PSS (lanjutan PB1 karena pustaka standar Python tidak menyediakan RSA).
3. **Komunikasi HTTP dan TCP socket tanpa enkripsi TLS atau autentikasi peer** (hanya untuk jaringan demo lokal).
4. **Timestamp block tidak divalidasi ketat** terhadap jam jaringan; **difficulty bersifat tetap** (tidak ada difficulty adjustment otomatis) dan tidak ada reward penambang.
5. **Indexer melakukan rebuild penuh** setiap kali hash ujung berubah — sederhana dan tahan reorganisasi rantai, namun tidak optimal untuk rantai sangat panjang.
6. **Pool transaksi tidak dipersistensi** ke disk (hanya di memori node).
7. **Aplikasi web membaca satu contract aktif** per jaringan (`CONTRACT_ADDRESS` atau `KontrakLaporan` pertama).
