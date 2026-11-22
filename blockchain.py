"""
blockchain.py - Inti blockchain Tahap 2 (domain: laporan masyarakat / layanan publik)

Dibangun from scratch: tanpa Ethereum, EVM, gas fee, atau pustaka blockchain pihak ketiga.
Pustaka standar Python + 'cryptography' (hanya untuk tanda tangan RSA, karena pustaka
standar Python tidak menyediakan RSA).
"""
import hashlib
import json
import os
import threading
import time
from datetime import datetime

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

TIPE_TRANSAKSI = {"LAPORAN_BARU", "UPDATE_STATUS", "TANGGAPAN_RESMI"}
MAKS_TX_PER_BLOCK = 5
PSS = padding.PSS(
    mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH
)


def canonical(obj):
    """Serialisasi JSON yang konsisten (urutan key tetap) -> bytes."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


# ----------------------------------------------------------------------
# IDENTITAS PENGIRIM (wallet) dan TRANSAKSI BERTANDA TANGAN
# ----------------------------------------------------------------------
def alamat_dari_public_key(public_pem):
    """Alamat pseudonim = 0x + 40 hex pertama dari SHA-256(public key)."""
    return "0x" + hashlib.sha256(public_pem.encode("utf-8")).hexdigest()[:40]


class Wallet:
    """Pasangan kunci RSA-2048 milik satu pengirim. Private key disimpan LOKAL."""

    def __init__(self, nama, folder="keys"):
        os.makedirs(folder, exist_ok=True)
        self.nama = nama
        self.path = os.path.join(folder, f"{nama}.pem")
        if os.path.exists(self.path):
            with open(self.path, "rb") as f:
                self.private_key = serialization.load_pem_private_key(
                    f.read(), password=None
                )
        else:
            self.private_key = rsa.generate_private_key(
                public_exponent=65537, key_size=2048
            )
            pem = self.private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
            with open(self.path, "wb") as f:
                f.write(pem)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        self.public_pem = (
            self.private_key.public_key()
            .public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode("utf-8")
        )
        self.alamat = alamat_dari_public_key(self.public_pem)

    def buat_transaksi(self, tipe, isi):
        """Buat transaksi lalu tandatangani dengan private key pengirim."""
        tx = {
            "tipe": tipe,
            "isi": isi,
            "pengirim": self.alamat,
            "public_key": self.public_pem,
            "timestamp": datetime.now().isoformat(),
        }
        tx["signature"] = self.private_key.sign(
            canonical(tx), PSS, hashes.SHA256()
        ).hex()
        return tx


def tx_id(tx):
    """ID transaksi = SHA-256 dari isi transaksi tanpa signature."""
    data = {k: v for k, v in tx.items() if k != "signature"}
    return hashlib.sha256(canonical(data)).hexdigest()


def verifikasi_transaksi(tx):
    """Kembalikan (ok, alasan). Dipakai node sebelum transaksi masuk pool."""
    wajib = ["tipe", "isi", "pengirim", "public_key", "timestamp", "signature"]
    if not isinstance(tx, dict) or any(k not in tx for k in wajib):
        return False, "field transaksi tidak lengkap"
    if tx["tipe"] not in TIPE_TRANSAKSI:
        return False, f"tipe transaksi tidak dikenal: {tx['tipe']}"
    if not str(tx["isi"]).strip():
        return False, "isi transaksi kosong"
    if alamat_dari_public_key(tx["public_key"]) != tx["pengirim"]:
        return False, "alamat pengirim tidak cocok dengan public key"
    try:
        pub = serialization.load_pem_public_key(tx["public_key"].encode("utf-8"))
        data = {k: v for k, v in tx.items() if k != "signature"}
        pub.verify(
            bytes.fromhex(tx["signature"]), canonical(data), PSS, hashes.SHA256()
        )
    except Exception:
        return False, "signature tidak valid (isi diubah setelah ditandatangani atau kunci tidak cocok)"
    return True, "signature valid"


# ----------------------------------------------------------------------
# BLOCK: index, timestamp, transaksi, previous_hash, nonce, hash
# ----------------------------------------------------------------------
def header_block(b):
    return canonical(
        {
            "index": b["index"],
            "timestamp": b["timestamp"],
            "transactions": b["transactions"],
            "previous_hash": b["previous_hash"],
        }
    )


def hitung_hash(b, nonce=None):
    """hash = SHA-256(header block + ':' + nonce)."""
    n = b["nonce"] if nonce is None else nonce
    return hashlib.sha256(header_block(b) + b":" + str(n).encode("utf-8")).hexdigest()


def buat_genesis():
    b = {
        "index": 0,
        "timestamp": "2026-01-01T00:00:00",
        "transactions": [],
        "previous_hash": "0",
        "nonce": 0,
    }
    b["hash"] = hitung_hash(b)
    return b


class Blockchain:
    def __init__(self, difficulty=5):
        self.difficulty = difficulty
        self.prefix = "0" * difficulty
        self.chain = [buat_genesis()]
        self.pool = []
        self.lock = threading.RLock()

    # ---- transaction pool ------------------------------------------------
    def tx_id_rantai(self, rantai=None):
        rantai = self.chain if rantai is None else rantai
        return {tx_id(t) for b in rantai for t in b["transactions"]}

    def tambah_transaksi(self, tx):
        """Verifikasi signature lalu masukkan ke pool. -> (ok, alasan, tx_id)"""
        ok, alasan = verifikasi_transaksi(tx)
        if not ok:
            return False, alasan, None
        tid = tx_id(tx)
        with self.lock:
            if tid in {tx_id(t) for t in self.pool}:
                return False, "transaksi sudah ada di pool", tid
            if tid in self.tx_id_rantai():
                return False, "transaksi sudah masuk rantai", tid
            self.pool.append(tx)
        return True, "diterima ke pool", tid

    # ---- pembentukan block + proof of work --------------------------------
    def siapkan_kandidat(self):
        with self.lock:
            if not self.pool:
                return None
            terakhir = self.chain[-1]
            return {
                "index": terakhir["index"] + 1,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "transactions": list(self.pool[:MAKS_TX_PER_BLOCK]),
                "previous_hash": terakhir["hash"],
            }

    def proof_of_work(self, kandidat):
        """Cari nonce sampai hash diawali self.prefix. -> (block, percobaan, detik)"""
        mulai = time.perf_counter()
        dasar = hashlib.sha256(header_block(kandidat) + b":")
        nonce = 0
        while True:
            h = dasar.copy()
            h.update(str(nonce).encode("utf-8"))
            hx = h.hexdigest()
            if hx.startswith(self.prefix):
                break
            nonce += 1
        blok = dict(kandidat)
        blok["nonce"] = nonce
        blok["hash"] = hx
        return blok, nonce + 1, time.perf_counter() - mulai

    # ---- penerimaan block -------------------------------------------------
    def tambah_block(self, blok):
        """Validasi block lalu tambahkan ke rantai. -> (ok, alasan, kode)
        kode: ok | ahead | stale | prev_mismatch | invalid"""
        wajib = ["index", "timestamp", "transactions", "previous_hash", "nonce", "hash"]
        if not isinstance(blok, dict) or any(k not in blok for k in wajib):
            return False, "struktur block tidak lengkap", "invalid"
        with self.lock:
            ujung = self.chain[-1]
            if blok["index"] > ujung["index"] + 1:
                return (
                    False,
                    f"node tertinggal (block #{blok['index']}, rantai lokal baru sampai #{ujung['index']})",
                    "ahead",
                )
            if blok["index"] <= ujung["index"]:
                return (
                    False,
                    f"block #{blok['index']} kedaluwarsa (rantai lokal sudah sampai #{ujung['index']})",
                    "stale",
                )
            if blok["previous_hash"] != ujung["hash"]:
                return False, "previous hash tidak cocok dengan ujung rantai", "prev_mismatch"
            if hitung_hash(blok) != blok["hash"]:
                return False, "hash block tidak cocok dengan isinya", "invalid"
            if not blok["hash"].startswith(self.prefix):
                return (
                    False,
                    f"proof of work tidak valid (hash tidak diawali '{self.prefix}')",
                    "invalid",
                )
            sudah = self.tx_id_rantai()
            for t in blok["transactions"]:
                ok, alasan = verifikasi_transaksi(t)
                if not ok:
                    return False, f"transaksi di dalam block tidak sah: {alasan}", "invalid"
                if tx_id(t) in sudah:
                    return False, "block memuat transaksi yang sudah ada di rantai", "invalid"
            self.chain.append(blok)
            masuk = {tx_id(t) for t in blok["transactions"]}
            self.pool = [t for t in self.pool if tx_id(t) not in masuk]
        return True, "block diterima ke rantai", "ok"

    # ---- validasi seluruh rantai -----------------------------------------
    def validasi_rantai(self, rantai):
        """Periksa hash, previous hash, proof of work, dan signature seluruh rantai.
        -> {valid, index_rusak, alasan, detail}"""
        if not rantai or rantai[0] != buat_genesis():
            return {"valid": False, "index_rusak": 0, "alasan": "block genesis tidak sesuai", "detail": ""}
        for i in range(1, len(rantai)):
            b, p = rantai[i], rantai[i - 1]
            try:
                dihitung = hitung_hash(b)
                if dihitung != b["hash"]:
                    return {
                        "valid": False,
                        "index_rusak": i,
                        "alasan": "hash block tidak cocok dengan isinya",
                        "detail": f"hash tersimpan={b['hash'][:16]}... hash dihitung={dihitung[:16]}...",
                    }
                if b["previous_hash"] != p["hash"]:
                    return {
                        "valid": False,
                        "index_rusak": i,
                        "alasan": "previous hash tidak cocok dengan hash block sebelumnya",
                        "detail": f"previous_hash={b['previous_hash'][:16]}... hash block #{i-1}={p['hash'][:16]}...",
                    }
                if not b["hash"].startswith(self.prefix):
                    return {
                        "valid": False,
                        "index_rusak": i,
                        "alasan": "proof of work tidak valid",
                        "detail": f"hash={b['hash'][:16]}... tidak diawali '{self.prefix}'",
                    }
                for t in b["transactions"]:
                    ok, alasan = verifikasi_transaksi(t)
                    if not ok:
                        return {
                            "valid": False,
                            "index_rusak": i,
                            "alasan": f"transaksi tidak sah: {alasan}",
                            "detail": "",
                        }
            except (KeyError, TypeError):
                return {"valid": False, "index_rusak": i, "alasan": "struktur block rusak", "detail": ""}
        return {"valid": True, "index_rusak": None, "alasan": "semua block konsisten", "detail": ""}

    # ---- longest-chain rule ----------------------------------------------
    def ganti_jika_lebih_baik(self, kandidat_rantai):
        """Ganti rantai lokal dengan rantai valid terpanjang milik peer.
        Bila rantai lokal sendiri rusak, rantai valid peer dipakai walau panjangnya sama."""
        with self.lock:
            milik_valid = self.validasi_rantai(self.chain)["valid"]
            batas = len(self.chain) if milik_valid else 0
            terbaik = None
            for r in kandidat_rantai:
                if not self.validasi_rantai(r)["valid"]:
                    continue
                if len(r) > batas and (terbaik is None or len(r) > len(terbaik)):
                    terbaik = r
            if terbaik is None:
                return {"diganti": False, "panjang": len(self.chain), "milik_valid": milik_valid}
            lama = self.chain
            hash_baru = {b["hash"] for b in terbaik}
            dibuang = [b for b in lama[1:] if b["hash"] not in hash_baru]
            self.chain = [dict(b) for b in terbaik]
            sudah = self.tx_id_rantai()
            self.pool = [t for t in self.pool if tx_id(t) not in sudah]
            kembali = 0
            ada_di_pool = {tx_id(t) for t in self.pool}
            for b in dibuang:
                for t in b["transactions"]:
                    tid = tx_id(t)
                    if tid not in sudah and tid not in ada_di_pool:
                        if verifikasi_transaksi(t)[0]:
                            self.pool.append(t)
                            ada_di_pool.add(tid)
                            kembali += 1
            return {
                "diganti": True,
                "panjang_lama": len(lama),
                "panjang_baru": len(self.chain),
                "dibuang": dibuang,
                "tx_dikembalikan": kembali,
                "milik_valid": milik_valid,
            }