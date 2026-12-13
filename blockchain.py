"""
blockchain.py - Inti blockchain PB2 (domain: laporan masyarakat / layanan publik)

Dibangun from scratch: tanpa Ethereum, EVM, gas fee, atau pustaka blockchain pihak ketiga.
Pustaka standar Python + 'cryptography' (hanya untuk tanda tangan RSA-PSS).
Kompatibel Python >= 3.8.
"""
import copy
import hashlib
import json
import os
import threading
import time
from datetime import datetime, timedelta

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from contract import ContractError, replay, state_awal, terapkan_transaksi

TIPE_TRANSAKSI = {"DEPLOY_CONTRACT", "CALL_CONTRACT"}
MAKS_TX_PER_BLOCK = 5
MAKS_NONCE = 2 ** 32 - 1
LOG_POW_SETIAP = 100000
DEFAULT_DIFFICULTY = 4

PSS = padding.PSS(
    mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH
)


def canonical(obj):
    """Serialisasi JSON yang konsisten (urutan key tetap) -> bytes."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _adalah_int_valid(nilai):
    return isinstance(nilai, int) and not isinstance(nilai, bool)


# ----------------------------------------------------------------------
# IDENTITAS PENGIRIM (wallet) dan TRANSAKSI BERTANDA TANGAN (v2 + nonce)
# ----------------------------------------------------------------------
def alamat_dari_public_key(public_pem):
    """Alamat pseudonim = 0x + 40 hex pertama dari SHA-256(public key)."""
    return "0x" + hashlib.sha256(public_pem.encode("utf-8")).hexdigest()[:40]


class Wallet:
    """Pasangan kunci RSA-2048 milik satu pengirim. Private key disimpan LOKAL."""

    def __init__(self, nama, folder="keys"):
        os.makedirs(folder, exist_ok=True)
        self.nama = nama
        self.path = os.path.join(folder, "{}.pem".format(nama))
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

    def buat_transaksi(self, tipe, isi, nonce):
        """Buat transaksi v2 (dengan nonce wajib) lalu tandatangani dengan RSA-PSS."""
        tx = {
            "tipe": tipe,
            "isi": isi,
            "pengirim": self.alamat,
            "public_key": self.public_pem,
            "nonce": nonce,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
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
    wajib = ["tipe", "isi", "pengirim", "public_key", "nonce", "timestamp", "signature"]
    if not isinstance(tx, dict) or any(k not in tx for k in wajib):
        return False, "field transaksi tidak lengkap"
    if tx["tipe"] not in TIPE_TRANSAKSI:
        return False, "tipe transaksi tidak dikenal: {}".format(tx["tipe"])
    if not isinstance(tx["isi"], dict) or not tx["isi"]:
        return False, "isi transaksi harus berupa objek tidak kosong"
    if not _adalah_int_valid(tx["nonce"]) or tx["nonce"] < 0:
        return False, "nonce transaksi tidak valid (harus bilangan bulat >= 0)"
    if not isinstance(tx["public_key"], str) or not isinstance(tx["pengirim"], str):
        return False, "public_key atau pengirim tidak valid"
    if alamat_dari_public_key(tx["public_key"]) != tx["pengirim"]:
        return False, "alamat pengirim tidak cocok dengan public key"
    if not isinstance(tx["signature"], str):
        return False, "signature tidak valid"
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
# BLOCK: index, timestamp, transactions, previous_hash, difficulty, nonce, hash
# ----------------------------------------------------------------------
def header_block(b):
    return canonical(
        {
            "index": b["index"],
            "timestamp": b["timestamp"],
            "transactions": b["transactions"],
            "previous_hash": b["previous_hash"],
            "difficulty": b["difficulty"],
        }
    )


def hitung_hash(b, nonce=None):
    """hash = SHA-256(header block + ':' + nonce)."""
    n = b["nonce"] if nonce is None else nonce
    return hashlib.sha256(header_block(b) + b":" + str(n).encode("utf-8")).hexdigest()


def buat_genesis(difficulty=DEFAULT_DIFFICULTY):
    b = {
        "index": 0,
        "timestamp": "2026-01-01T00:00:00",
        "transactions": [],
        "previous_hash": "0",
        "difficulty": difficulty,
        "nonce": 0,
    }
    b["hash"] = hitung_hash(b)
    return b


def cek_pow(block):
    """Verifikasi nonce PoW untuk satu block.
    -> {hash_dihitung, cocok, target, memenuhi_target, nonce, hash_nonce_minus_1}"""
    difficulty = block.get("difficulty", 0)
    target = "0" * difficulty if _adalah_int_valid(difficulty) and difficulty >= 0 else ""
    nonce_pow = block.get("nonce")
    hash_dihitung = hitung_hash(block)
    cocok = hash_dihitung == block.get("hash")
    nonce_valid = _adalah_int_valid(nonce_pow) and 0 <= nonce_pow <= MAKS_NONCE
    memenuhi_target = bool(cocok and nonce_valid and hash_dihitung.startswith(target))
    if nonce_valid and nonce_pow > 0:
        hash_minus_1 = hitung_hash(block, nonce_pow - 1)
    else:
        hash_minus_1 = None
    return {
        "hash_dihitung": hash_dihitung,
        "cocok": cocok,
        "target": target,
        "memenuhi_target": memenuhi_target,
        "nonce": nonce_pow,
        "hash_nonce_minus_1": hash_minus_1,
    }


def _konteks_tx(tx, block_index):
    return {
        "pengirim": tx["pengirim"],
        "nonce_tx": tx["nonce"],
        "timestamp_tx": tx["timestamp"],
        "tx_id": tx_id(tx),
        "block_index": block_index,
    }


def _validator_contract(tx, state_pending):
    try:
        terapkan_transaksi(state_pending, tx, _konteks_tx(tx, None))
    except ContractError as e:
        return False, "DITOLAK CONTRACT: {}".format(e)
    return True, "ok"


class Blockchain:
    def __init__(self, difficulty=DEFAULT_DIFFICULTY, validator_tambahan=None):
        self.difficulty = difficulty
        self.prefix = "0" * difficulty
        self.chain = [buat_genesis(difficulty)]
        self.pool = []
        self.state = state_awal()
        self.validator_tambahan = validator_tambahan or _validator_contract
        self.lock = threading.RLock()

    # ---- nonce transaksi -------------------------------------------------
    def _hitung_nonce_rantai(self, rantai=None):
        rantai = self.chain if rantai is None else rantai
        hitung = {}
        for b in rantai[1:]:
            for t in b.get("transactions", []):
                pengirim = t.get("pengirim")
                if pengirim is not None:
                    hitung[pengirim] = hitung.get(pengirim, 0) + 1
        return hitung

    def info_nonce(self, alamat):
        """Kembalikan {terkonfirmasi, pending, berikutnya} untuk satu alamat."""
        with self.lock:
            terkonfirmasi = 0
            for b in self.chain[1:]:
                for t in b.get("transactions", []):
                    if t.get("pengirim") == alamat:
                        terkonfirmasi += 1
            pending = sum(1 for t in self.pool if t.get("pengirim") == alamat)
            return {
                "terkonfirmasi": terkonfirmasi,
                "pending": pending,
                "berikutnya": terkonfirmasi + pending,
            }

    def _cek_nonce_masuk_pool(self, alamat, nonce_tx):
        info = self.info_nonce(alamat)
        terkonfirmasi = info["terkonfirmasi"]
        berikutnya = info["berikutnya"]
        if nonce_tx == berikutnya:
            return True, "nonce valid"
        if nonce_tx < terkonfirmasi:
            return (
                False,
                "nonce {} sudah dipakai di chain (replay ditolak); nonce berikutnya = {}".format(
                    nonce_tx, berikutnya
                ),
            )
        if terkonfirmasi <= nonce_tx < berikutnya:
            return (
                False,
                "nonce {} bentrok dengan transaksi pending; nonce berikutnya = {}".format(
                    nonce_tx, berikutnya
                ),
            )
        return (
            False,
            "nonce {} melompat; nonce berikutnya = {}".format(nonce_tx, berikutnya),
        )

    # ---- state helper (terintegrasi dengan contract.py) ------------------
    def _bangun_state_pending(self):
        st = copy.deepcopy(self.state)
        for t in self.pool:
            try:
                st = terapkan_transaksi(st, t, _konteks_tx(t, None))
            except ContractError:
                pass
        return st

    def _terapkan_block_ke_state(self, blok):
        st = self.state
        idx = blok["index"]
        for t in blok.get("transactions", []):
            st = terapkan_transaksi(st, t, _konteks_tx(t, idx))
        self.state = st

    def _hitung_ulang_state(self):
        try:
            self.state = replay(self.chain)
        except Exception:
            self.state = {"nonce": self._hitung_nonce_rantai(self.chain), "contracts": {}}

    # ---- transaction pool ------------------------------------------------
    def tx_id_rantai(self, rantai=None):
        rantai = self.chain if rantai is None else rantai
        return {tx_id(t) for b in rantai for t in b.get("transactions", [])}

    def tambah_transaksi(self, tx):
        """Verifikasi signature, nonce, dan validator tambahan lalu masukkan ke pool.
        -> (ok, alasan, tx_id)"""
        ok, alasan = verifikasi_transaksi(tx)
        if not ok:
            return False, alasan, None
        tid = tx_id(tx)
        with self.lock:
            if tid in {tx_id(t) for t in self.pool}:
                return False, "transaksi sudah ada di pool", tid
            ok_nonce, alasan_nonce = self._cek_nonce_masuk_pool(tx["pengirim"], tx["nonce"])
            if not ok_nonce:
                return False, alasan_nonce, tid
            if tid in self.tx_id_rantai():
                return False, "transaksi sudah masuk rantai", tid
            state_pending = self._bangun_state_pending()
            ok_val, alasan_val = self.validator_tambahan(tx, state_pending)
            if not ok_val:
                return False, alasan_val, tid
            self.pool.append(tx)
        return True, "diterima ke pool", tid

    def _bersihkan_pool(self):
        """Validasi ulang seluruh pool terhadap chain & state terkini.
        Mengembalikan daftar (tx_id, alasan) transaksi yang dibuang."""
        kandidat_lama = list(self.pool)
        self.pool = []
        dibuang = []
        for t in kandidat_lama:
            ok, alasan, tid = self.tambah_transaksi(t)
            if not ok:
                dibuang.append((tid, alasan))
        return dibuang

    # ---- pembentukan block + proof of work --------------------------------
    def siapkan_kandidat(self, callback_tolak=None):
        with self.lock:
            if not self.pool:
                return None
            terakhir = self.chain[-1]
            idx_baru = terakhir["index"] + 1
            st = copy.deepcopy(self.state)
            dipilih = []
            pool_baru = []
            for t in self.pool:
                if len(dipilih) < MAKS_TX_PER_BLOCK:
                    try:
                        st = terapkan_transaksi(st, t, _konteks_tx(t, idx_baru))
                        dipilih.append(t)
                        pool_baru.append(t)
                    except ContractError as e:
                        if callback_tolak is not None:
                            callback_tolak(t, "DITOLAK CONTRACT: {}".format(e))
                else:
                    pool_baru.append(t)
            self.pool = pool_baru
            if not dipilih:
                return None
            return {
                "index": idx_baru,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "transactions": dipilih,
                "previous_hash": terakhir["hash"],
                "difficulty": self.difficulty,
            }

    def proof_of_work(
        self,
        kandidat,
        maks_nonce=MAKS_NONCE,
        log_setiap=LOG_POW_SETIAP,
        callback_log=None,
    ):
        """Cari nonce sampai hash diawali self.prefix.
        Jika nonce mencapai maks_nonce, timestamp diperbarui dan pencarian diulang.
        -> (block, percobaan, detik, laju_hash)"""
        mulai = time.perf_counter()
        k = dict(kandidat)
        if "difficulty" not in k:
            k["difficulty"] = self.difficulty
        total_percobaan = 0
        putaran = 0

        try:
            waktu_dasar = datetime.fromisoformat(k["timestamp"])
        except Exception:
            waktu_dasar = datetime.now()

        while True:
            dasar = hashlib.sha256(header_block(k) + b":")
            nonce_pow = 0
            while nonce_pow <= maks_nonce:
                h = dasar.copy()
                h.update(str(nonce_pow).encode("utf-8"))
                hx = h.hexdigest()
                total_percobaan += 1
                if hx.startswith(self.prefix):
                    detik = time.perf_counter() - mulai
                    laju = total_percobaan / max(detik, 1e-9)
                    blok = dict(k)
                    blok["nonce"] = nonce_pow
                    blok["hash"] = hx
                    return blok, total_percobaan, detik, laju
                if log_setiap and total_percobaan % log_setiap == 0 and callback_log is not None:
                    detik_sekarang = max(time.perf_counter() - mulai, 1e-9)
                    laju_sekarang = total_percobaan / detik_sekarang
                    callback_log(
                        "[POW] percobaan={:,}, nonce={}, laju={:,.0f} H/s".format(
                            total_percobaan, nonce_pow, laju_sekarang
                        )
                    )
                nonce_pow += 1

            putaran += 1
            kandidat_ts = datetime.now().isoformat(timespec="seconds")
            if kandidat_ts == k["timestamp"]:
                kandidat_ts = (waktu_dasar + timedelta(seconds=putaran)).isoformat(
                    timespec="seconds"
                )
            k["timestamp"] = kandidat_ts
            if callback_log is not None:
                callback_log(
                    "[POW] nonce habis, timestamp diperbarui (putaran ke-{})".format(putaran)
                )

    # ---- penerimaan block -------------------------------------------------
    def tambah_block(self, blok):
        """Validasi block lalu tambahkan ke rantai. -> (ok, alasan, kode)
        kode: ok | ahead | stale | prev_mismatch | invalid"""
        wajib = [
            "index",
            "timestamp",
            "transactions",
            "previous_hash",
            "difficulty",
            "nonce",
            "hash",
        ]
        if not isinstance(blok, dict) or any(k not in blok for k in wajib):
            return False, "struktur block tidak lengkap", "invalid"
        if not isinstance(blok["transactions"], list):
            return False, "field transactions harus berupa list", "invalid"
        with self.lock:
            ujung = self.chain[-1]
            if not _adalah_int_valid(blok["index"]):
                return False, "index block tidak valid", "invalid"
            if blok["index"] > ujung["index"] + 1:
                return (
                    False,
                    "node tertinggal (block #{}, rantai lokal baru sampai #{})".format(
                        blok["index"], ujung["index"]
                    ),
                    "ahead",
                )
            if blok["index"] <= ujung["index"]:
                return (
                    False,
                    "block #{} kedaluwarsa (rantai lokal sudah sampai #{})".format(
                        blok["index"], ujung["index"]
                    ),
                    "stale",
                )
            if blok["previous_hash"] != ujung["hash"]:
                return False, "previous hash tidak cocok dengan ujung rantai", "prev_mismatch"
            if blok["difficulty"] != self.difficulty:
                return (
                    False,
                    "difficulty block ({}) tidak sesuai difficulty jaringan ({})".format(
                        blok["difficulty"], self.difficulty
                    ),
                    "invalid",
                )
            nonce_pow = blok["nonce"]
            if not _adalah_int_valid(nonce_pow) or not (0 <= nonce_pow <= MAKS_NONCE):
                return False, "nonce PoW tidak valid", "invalid"
            if hitung_hash(blok) != blok["hash"]:
                return False, "hash block tidak cocok dengan isinya", "invalid"
            if not isinstance(blok["hash"], str) or not blok["hash"].startswith(self.prefix):
                return (
                    False,
                    "proof of work tidak valid (hash tidak diawali '{}')".format(self.prefix),
                    "invalid",
                )

            sudah = self.tx_id_rantai()
            terlihat_di_block = set()
            nonce_sementara = self._hitung_nonce_rantai(self.chain)

            for t in blok["transactions"]:
                ok, alasan = verifikasi_transaksi(t)
                if not ok:
                    return False, "transaksi di dalam block tidak sah: {}".format(alasan), "invalid"
                tid = tx_id(t)
                if tid in sudah or tid in terlihat_di_block:
                    return False, "block memuat transaksi duplikat atau sudah ada di rantai", "invalid"
                pengirim = t["pengirim"]
                diharapkan = nonce_sementara.get(pengirim, 0)
                if t["nonce"] != diharapkan:
                    return (
                        False,
                        "nonce transaksi tidak berurutan untuk {}: diharapkan {}, diterima {}".format(
                            pengirim, diharapkan, t["nonce"]
                        ),
                        "invalid",
                    )
                nonce_sementara[pengirim] = diharapkan + 1
                terlihat_di_block.add(tid)

            ok_exec, alasan_exec = self._validasi_eksekusi_block(blok)
            if not ok_exec:
                return False, alasan_exec, "invalid"

            self.chain.append(copy.deepcopy(blok))
            self._terapkan_block_ke_state(blok)
            masuk = {tx_id(t) for t in blok["transactions"]}
            self.pool = [t for t in self.pool if tx_id(t) not in masuk]
            self._bersihkan_pool()
        return True, "block diterima ke rantai", "ok"

    def _validasi_eksekusi_block(self, blok):
        """Eksekusi ulang seluruh transaksi di block terhadap state lokal."""
        st = copy.deepcopy(self.state)
        idx = blok["index"]
        for t in blok.get("transactions", []):
            try:
                st = terapkan_transaksi(st, t, _konteks_tx(t, idx))
            except ContractError as e:
                return False, "DITOLAK CONTRACT: {}".format(e)
        return True, "ok"

    # ---- validasi seluruh rantai -----------------------------------------
    def validasi_rantai(self, rantai):
        """Periksa genesis, hash, previous hash, difficulty, PoW, signature, dan nonce transaksi.
        -> {valid, index_rusak, alasan, detail}"""
        if not rantai or rantai[0] != buat_genesis(self.difficulty):
            return {
                "valid": False,
                "index_rusak": 0,
                "alasan": "block genesis tidak sesuai",
                "detail": "",
            }
        nonce_per_pengirim = {}
        sudah_tx = set()
        for i in range(1, len(rantai)):
            b, p = rantai[i], rantai[i - 1]
            try:
                if b["index"] != i:
                    return {
                        "valid": False,
                        "index_rusak": i,
                        "alasan": "index block tidak berurutan",
                        "detail": "diharapkan {}, ditemukan {}".format(i, b["index"]),
                    }
                if b["difficulty"] != self.difficulty:
                    return {
                        "valid": False,
                        "index_rusak": i,
                        "alasan": "difficulty block tidak sesuai jaringan",
                        "detail": "diharapkan {}, ditemukan {}".format(
                            self.difficulty, b["difficulty"]
                        ),
                    }
                nonce_pow = b["nonce"]
                if not _adalah_int_valid(nonce_pow) or not (0 <= nonce_pow <= MAKS_NONCE):
                    return {
                        "valid": False,
                        "index_rusak": i,
                        "alasan": "nonce PoW tidak valid",
                        "detail": "",
                    }
                dihitung = hitung_hash(b)
                if dihitung != b["hash"]:
                    return {
                        "valid": False,
                        "index_rusak": i,
                        "alasan": "hash block tidak cocok dengan isinya",
                        "detail": "hash tersimpan={}... hash dihitung={}...".format(
                            str(b["hash"])[:16], dihitung[:16]
                        ),
                    }
                if b["previous_hash"] != p["hash"]:
                    return {
                        "valid": False,
                        "index_rusak": i,
                        "alasan": "previous hash tidak cocok dengan hash block sebelumnya",
                        "detail": "previous_hash={}... hash block #{}={}...".format(
                            str(b["previous_hash"])[:16], i - 1, str(p["hash"])[:16]
                        ),
                    }
                if not b["hash"].startswith(self.prefix):
                    return {
                        "valid": False,
                        "index_rusak": i,
                        "alasan": "proof of work tidak valid",
                        "detail": "hash={}... tidak diawali '{}'".format(
                            b["hash"][:16], self.prefix
                        ),
                    }
                for t in b["transactions"]:
                    ok, alasan = verifikasi_transaksi(t)
                    if not ok:
                        return {
                            "valid": False,
                            "index_rusak": i,
                            "alasan": "transaksi tidak sah: {}".format(alasan),
                            "detail": "",
                        }
                    tid = tx_id(t)
                    if tid in sudah_tx:
                        return {
                            "valid": False,
                            "index_rusak": i,
                            "alasan": "transaksi duplikat di dalam rantai",
                            "detail": tid[:16],
                        }
                    pengirim = t["pengirim"]
                    diharapkan = nonce_per_pengirim.get(pengirim, 0)
                    if t["nonce"] != diharapkan:
                        return {
                            "valid": False,
                            "index_rusak": i,
                            "alasan": "nonce transaksi tidak berurutan untuk {}: diharapkan {}, diterima {}".format(
                                pengirim, diharapkan, t["nonce"]
                            ),
                            "detail": "",
                        }
                    nonce_per_pengirim[pengirim] = diharapkan + 1
                    sudah_tx.add(tid)
            except (KeyError, TypeError):
                return {
                    "valid": False,
                    "index_rusak": i,
                    "alasan": "struktur block rusak",
                    "detail": "",
                }

        ok_replay, idx_gagal, alasan_gagal = self._validasi_replay_rantai(rantai)
        if not ok_replay:
            return {
                "valid": False,
                "index_rusak": idx_gagal,
                "alasan": alasan_gagal,
                "detail": "",
            }

        return {
            "valid": True,
            "index_rusak": None,
            "alasan": "semua block konsisten",
            "detail": "",
        }

    def _validasi_replay_rantai(self, rantai):
        """Replay seluruh rantai melalui mesin contract untuk memastikan setiap tx sah."""
        st = state_awal()
        for i in range(1, len(rantai)):
            b = rantai[i]
            for t in b.get("transactions", []):
                try:
                    st = terapkan_transaksi(st, t, _konteks_tx(t, i))
                except ContractError as e:
                    return False, i, "DITOLAK CONTRACT: {}".format(e)
        return True, None, ""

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
                return {
                    "diganti": False,
                    "panjang": len(self.chain),
                    "milik_valid": milik_valid,
                }
            lama = self.chain
            hash_baru = {b["hash"] for b in terbaik}
            dibuang = [b for b in lama[1:] if b["hash"] not in hash_baru]
            self.chain = copy.deepcopy(terbaik)
            self._hitung_ulang_state()

            sudah = self.tx_id_rantai()
            calon_pool = [t for t in self.pool if tx_id(t) not in sudah]
            ada_di_calon = {tx_id(t) for t in calon_pool}
            kembali_kandidat = []
            for b in dibuang:
                for t in b.get("transactions", []):
                    tid = tx_id(t)
                    if tid not in sudah and tid not in ada_di_calon:
                        if verifikasi_transaksi(t)[0]:
                            calon_pool.append(t)
                            ada_di_calon.add(tid)
                            kembali_kandidat.append(tid)

            # Urutkan per nonce agar transaksi berurutan tidak gagal karena urutan pengembalian
            calon_pool.sort(key=lambda x: x["nonce"])
            self.pool = []
            pool_dibuang = []
            for t in calon_pool:
                ok, alasan, tid = self.tambah_transaksi(t)
                if not ok:
                    pool_dibuang.append((tid, alasan))

            pool_sekarang = {tx_id(t) for t in self.pool}
            kembali = sum(1 for tid in kembali_kandidat if tid in pool_sekarang)

            return {
                "diganti": True,
                "panjang_lama": len(lama),
                "panjang_baru": len(self.chain),
                "dibuang": dibuang,
                "tx_dikembalikan": kembali,
                "tx_pool_dibuang": pool_dibuang,
                "milik_valid": milik_valid,
            }
