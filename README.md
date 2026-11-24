# Blockchain Laporan Masyarakat

Blockchain sederhana yang dibangun **dari nol** untuk domain **laporan masyarakat / layanan publik**. Warga mengirim laporan (misalnya jalan rusak atau lampu jalan padam), dinas terkait membalas dengan pembaruan status dan tanggapan resmi, dan semuanya dicatat di rantai block yang tidak bisa diubah diam-diam.

Proyek ini **tidak memakai** Ethereum, EVM, gas fee, atau pustaka blockchain pihak ketiga. Yang dipakai hanya pustaka standar Python, ditambah `cryptography` untuk tanda tangan RSA (pustaka standar Python tidak menyediakan RSA).

## Fitur

- **Identitas pengirim (wallet)**: pasangan kunci RSA-2048. Private key disimpan lokal di folder `keys/` dan tidak pernah dikirim ke node.
- **Alamat pseudonim**: `0x` + 40 karakter hex pertama dari SHA-256 public key.
- **Transaksi bertanda tangan**: setiap transaksi ditandatangani dengan RSA-PSS (SHA-256) dan diverifikasi node sebelum masuk pool.
- **Tiga tipe transaksi**: `LAPORAN_BARU`, `UPDATE_STATUS`, `TANGGAPAN_RESMI`.
- **Proof of Work**: hash block harus diawali sejumlah nol sesuai `difficulty` (default 5, yaitu `00000`).
- **Jaringan multi-node**: tiap node adalah HTTP server, mendukung broadcast transaksi dan block antar-node.
- **Konsensus longest-chain**: node yang tertinggal atau rantainya rusak otomatis menyalin rantai valid terpanjang milik peer (`resolve`). Transaksi dari block yang dibuang dikembalikan ke pool.
- **Validasi rantai penuh**: memeriksa hash, previous hash, proof of work, dan signature seluruh transaksi.
- **Demo 11 checkpoint** yang menunjukkan seluruh alur di atas, termasuk simulasi manipulasi data dan serangan block palsu.

## Struktur Proyek

```
.
├── blockchain.py   # Inti blockchain: Wallet, transaksi, block, PoW, validasi, longest-chain
├── node.py         # Node HTTP (ThreadingHTTPServer) untuk jaringan multi-node
├── demo.py         # Skenario demo 11 checkpoint (mode lokal atau mode jaringan)
├── .gitignore
└── keys/           # (dibuat otomatis) private key wallet, jangan di-commit
```

## Persyaratan

- Python 3.8 atau lebih baru
- Pustaka `cryptography`

## Instalasi

```bash
# (opsional) buat virtual environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install cryptography
```

## Menjalankan Demo

### Mode lokal (paling mudah)

Menyalakan 3 node (port 5001 sampai 5003) dalam satu proses, dengan semua log tampil di satu console:

```bash
python demo.py
```

Opsi tambahan:

```bash
python demo.py --difficulty 4    # PoW lebih ringan/cepat
```

Dengan difficulty default (5), seluruh demo selesai dalam beberapa detik. Kunci wallet `warga01`, `warga02`, dan `dinaspu` dibuat otomatis di folder `keys/` pada run pertama.

### Mode jaringan (lintas terminal atau laptop)

**1. Jalankan tiap node** di terminal terpisah. Contoh 3 node di satu laptop:

```bash
python node.py --port 5001 --peers http://127.0.0.1:5002,http://127.0.0.1:5003 --debug
python node.py --port 5002 --peers http://127.0.0.1:5001,http://127.0.0.1:5003 --debug
python node.py --port 5003 --peers http://127.0.0.1:5001,http://127.0.0.1:5002 --debug
```

Untuk **lintas laptop**, ganti `127.0.0.1` dengan IP masing-masing laptop dan tambahkan `--self-url` (alamat node ini yang dilihat peer):

```bash
python node.py --port 5001 \
  --peers http://192.168.1.11:5002,http://192.168.1.12:5003 \
  --self-url http://192.168.1.10:5001 --debug
```

> Semua node harus memakai nilai `--difficulty` yang **sama**, kalau tidak block akan saling ditolak. Pastikan juga firewall mengizinkan port yang dipakai.

**2. Jalankan demo** dari salah satu mesin dengan menunjuk ke ketiga node:

```bash
python demo.py --nodes http://IP-A:5001 http://IP-B:5002 http://IP-C:5003
```

Flag `--debug` pada node diperlukan agar endpoint `/debug/tamper` aktif (dipakai pada checkpoint 9).

## Opsi `node.py`

| Opsi | Keterangan | Default |
|---|---|---|
| `--port` | Port HTTP node (wajib) | - |
| `--host` | Alamat bind | `0.0.0.0` |
| `--peers` | Daftar URL peer, dipisah koma | kosong |
| `--self-url` | URL node ini yang dilihat peer | `http://127.0.0.1:<port>` |
| `--difficulty` | Jumlah nol di awal hash | `5` |
| `--debug` | Aktifkan endpoint manipulasi untuk demo | nonaktif |

## API Node

| Method | Endpoint | Fungsi |
|---|---|---|
| `GET` | `/status` | Port, panjang rantai, jumlah pool, daftar peer, difficulty |
| `GET` | `/chain` | Seluruh rantai block |
| `GET` | `/pool` | Transaksi yang masih menunggu (pending) |
| `GET` | `/validate` | Validasi seluruh rantai lokal |
| `GET` | `/resolve` | Sinkronisasi: ambil rantai valid terpanjang dari peer |
| `POST` | `/transactions/new` | Kirim transaksi bertanda tangan: `{"transaction": {...}, "relay": true}` |
| `POST` | `/mine` | Tambang block dari pool: `{"siarkan": true}` |
| `POST` | `/blocks/receive` | Terima block dari peer: `{"block": {...}, "sender": "<url>"}` |
| `POST` | `/peers/register` | Daftarkan peer: `{"peers": ["http://..."]}` |
| `POST` | `/debug/tamper` | Ubah isi transaksi di block tertentu (hanya dengan `--debug`): `{"index": 1}` |

Contoh cek node dengan `curl`:

```bash
curl http://127.0.0.1:5001/status
curl http://127.0.0.1:5001/validate
curl -X POST http://127.0.0.1:5001/mine -H "Content-Type: application/json" -d '{"siarkan": true}'
```

> Transaksi harus ditandatangani dengan private key pengirim, jadi sebaiknya dibuat lewat kode Python menggunakan `Wallet.buat_transaksi(...)`, bukan diketik manual di `curl`.

## Contoh Memakai sebagai Pustaka

```python
from blockchain import Wallet
from node import http_json

warga = Wallet("warga01")   # kunci dibuat di keys/warga01.pem bila belum ada
tx = warga.buat_transaksi("LAPORAN_BARU", "Jalan rusak di Jl. Maleo, lubang besar dekat pasar")

# kirim ke node yang sedang berjalan
status, resp = http_json("POST", "http://127.0.0.1:5001/transactions/new",
                         {"transaction": tx, "relay": True})
print(status, resp["pesan"])

# tambang block dari pool
print(http_json("POST", "http://127.0.0.1:5001/mine", {"siarkan": True}))
```

## Alur Demo (11 Checkpoint)

| CP | Yang didemonstrasikan |
|---|---|
| 1 | Pembuatan identitas pengirim (alamat, public key, lokasi private key) |
| 2 | Transaksi dibuat dan ditandatangani |
| 3 | Verifikasi signature: transaksi sah diterima, transaksi yang isinya dipalsukan ditolak |
| 4 | Pool bertambah dan transaksi diteruskan ke semua node |
| 5 | Block candidate dibentuk dari pool |
| 6 | Proof of Work: jumlah percobaan, nonce, waktu, dan hash |
| 7 | Block diterima ke rantai |
| 8 | Validasi rantai pada kondisi normal di semua node |
| 9 | Isi block lama dimanipulasi, validasi gagal, lalu node pulih lewat `resolve` |
| 10 | Broadcast antar-node, node tertinggal, dan sinkronisasi longest-chain |
| 11 | Penolakan block tidak sah (tanpa PoW valid, atau previous hash salah) |

Log node diberi tag `[CPn]` sesuai checkpoint, sehingga mudah dicocokkan dengan output demo.

## Struktur Data

**Transaksi**

```json
{
  "tipe": "LAPORAN_BARU",
  "isi": "Lampu jalan padam di Sektor 1",
  "pengirim": "0x<40 hex>",
  "public_key": "-----BEGIN PUBLIC KEY-----...",
  "timestamp": "2026-01-01T10:00:00",
  "signature": "<hex RSA-PSS>"
}
```

**Block**

```json
{
  "index": 1,
  "timestamp": "2026-01-01T10:00:05",
  "transactions": ["..."],
  "previous_hash": "<hash block sebelumnya>",
  "nonce": 123456,
  "hash": "00000..."
}
```

`hash = SHA-256(header_block + ":" + nonce)`, dengan header berisi `index`, `timestamp`, `transactions`, dan `previous_hash` dalam JSON kanonik (urutan key tetap). Ada paling banyak 5 transaksi per block.

## Keamanan dan Batasan

Proyek ini dibuat untuk **pembelajaran dan demonstrasi**, bukan untuk produksi.

- Private key disimpan tanpa passphrase di `keys/*.pem`. Folder ini sudah masuk `.gitignore`, jangan pernah di-commit.
- Endpoint `/debug/tamper` hanya untuk demo. Jangan jalankan node dengan `--debug` di jaringan yang tidak dipercaya.
- Node tidak memiliki autentikasi, enkripsi transport (HTTP biasa), maupun daftar peer tepercaya.
- Timestamp block tidak divalidasi, difficulty bersifat tetap, dan tidak ada reward atau insentif penambang.
- Data di setiap node hanya ada di memori. Rantai hilang saat node dimatikan.

## Lisensi

Belum ditentukan. Tambahkan file `LICENSE` bila repositori ini akan dipublikasikan.
