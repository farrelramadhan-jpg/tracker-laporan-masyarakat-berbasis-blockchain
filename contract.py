"""
contract.py - Mesin smart contract mock-up deterministik (KontrakLaporan) & replay state.

Tanpa gas, tanpa time.now(), tanpa random, tanpa I/O.
Kompatibel Python >= 3.8.
"""
import copy
import hashlib


KATEGORI_VALID = {"JALAN_RUSAK", "LAMPU_JALAN", "DRAINASE", "SAMPAH", "LAINNYA"}

TRANSISI_STATUS = {
    "DILAPORKAN": {"DIVERIFIKASI", "DITOLAK"},
    "DIVERIFIKASI": {"DIPROSES"},
    "DIPROSES": {"SELESAI"},
    "SELESAI": set(),
    "DITOLAK": set(),
}


class ContractError(Exception):
    """Error pelanggaran aturan domain atau eksekusi smart contract."""


def alamat_contract(pengirim, nonce_tx):
    """Alamat contract deterministik = 0x + 40 hex SHA-256(pengirim:nonce_tx)."""
    mentah = "{}:{}".format(pengirim, nonce_tx).encode("utf-8")
    return "0x" + hashlib.sha256(mentah).hexdigest()[:40]


def id_laporan(pengirim, nonce_tx):
    """ID laporan deterministik = LAP- + 10 hex kapital SHA-256(pengirim:nonce_tx)."""
    mentah = "{}:{}".format(pengirim, nonce_tx).encode("utf-8")
    return "LAP-" + hashlib.sha256(mentah).hexdigest()[:10].upper()


def validasi_format_alamat(alamat):
    if not isinstance(alamat, str) or len(alamat) != 42 or not alamat.startswith("0x"):
        return False
    hex_bagian = alamat[2:]
    return all(c in "0123456789abcdefABCDEF" for c in hex_bagian)


def state_awal():
    return {"nonce": {}, "contracts": {}}


def _validasi_field_laporan(field, nilai):
    if not isinstance(nilai, str):
        raise ContractError("{} harus berupa teks".format(field))
    teks = nilai.strip()
    if field == "judul":
        if not (5 <= len(teks) <= 100):
            raise ContractError("judul harus 5-100 karakter")
    elif field == "lokasi":
        if not (3 <= len(teks) <= 150):
            raise ContractError("lokasi harus 3-150 karakter")
    elif field == "deskripsi":
        if not (10 <= len(teks) <= 1000):
            raise ContractError("deskripsi harus 10-1000 karakter")
    elif field == "kategori":
        if teks not in KATEGORI_VALID:
            raise ContractError(
                "kategori tidak valid; pilih salah satu dari: {}".format(
                    ", ".join(sorted(KATEGORI_VALID))
                )
            )
    else:
        raise ContractError("field tidak dikenal: {}".format(field))
    return teks


class KontrakLaporan:
    """Smart contract domain laporan masyarakat (pelayanan publik)."""

    FUNGSI_PENGUBAH = {
        "daftar_petugas",
        "buat_laporan",
        "ubah_laporan",
        "ubah_status",
        "hapus_laporan",
    }
    FUNGSI_PEMBACA = {
        "lihat_laporan",
        "daftar_laporan",
        "riwayat_laporan",
        "info_contract",
    }

    @staticmethod
    def deploy(args, ctx):
        if not isinstance(args, dict):
            raise ContractError("args deploy harus berupa objek")
        nama_instansi = str(args.get("nama_instansi", "")).strip()
        if not nama_instansi:
            raise ContractError("nama_instansi wajib diisi saat deploy")
        return {
            "nama_instansi": nama_instansi,
            "admin": ctx["pengirim"],
            "petugas": {},
            "laporan": {},
        }

    # ---- fungsi pengubah -------------------------------------------------
    @staticmethod
    def daftar_petugas(state_c, args, ctx):
        # R1
        if ctx["pengirim"] != state_c["admin"]:
            raise ContractError("hanya admin contract yang boleh mendaftarkan petugas")
        alamat = args.get("alamat")
        if not validasi_format_alamat(alamat):
            raise ContractError("format alamat petugas tidak valid (harus 0x + 40 karakter hex)")
        nama = str(args.get("nama", "")).strip()
        if len(nama) < 2:
            raise ContractError("nama petugas minimal 2 karakter")
        if alamat in state_c["petugas"]:
            raise ContractError("petugas {} sudah terdaftar".format(alamat))
        state_c["petugas"][alamat] = {
            "nama": nama,
            "block": ctx["block_index"],
        }
        return {"alamat": alamat, "nama": nama}

    @staticmethod
    def buat_laporan(state_c, args, ctx):
        # R2
        pengirim = ctx["pengirim"]
        if pengirim == state_c["admin"] or pengirim in state_c["petugas"]:
            raise ContractError("admin dan petugas tidak diperbolehkan membuat laporan")
        judul = _validasi_field_laporan("judul", args.get("judul", ""))
        lokasi = _validasi_field_laporan("lokasi", args.get("lokasi", ""))
        kategori = _validasi_field_laporan("kategori", args.get("kategori", ""))
        deskripsi = _validasi_field_laporan("deskripsi", args.get("deskripsi", ""))

        lid = id_laporan(pengirim, ctx["nonce_tx"])
        if lid in state_c["laporan"]:
            raise ContractError("id laporan {} sudah ada".format(lid))

        state_c["laporan"][lid] = {
            "id": lid,
            "judul": judul,
            "lokasi": lokasi,
            "kategori": kategori,
            "deskripsi": deskripsi,
            "status": "DILAPORKAN",
            "pelapor": pengirim,
            "aktif": True,
            "dibuat_block": ctx["block_index"],
            "dibuat_waktu": ctx["timestamp_tx"],
            "diubah_block": ctx["block_index"],
            "diubah_waktu": ctx["timestamp_tx"],
            "alasan_hapus": None,
            "riwayat": [
                {
                    "block_index": ctx["block_index"],
                    "tx_id": ctx["tx_id"],
                    "fungsi": "buat_laporan",
                    "pengirim": pengirim,
                    "waktu": ctx["timestamp_tx"],
                    "perubahan": {
                        "status": [None, "DILAPORKAN"],
                        "judul": [None, judul],
                    },
                }
            ],
        }
        return {"id_laporan": lid}

    @staticmethod
    def ubah_laporan(state_c, args, ctx):
        # R6, R7, R3
        lid = args.get("id_laporan")
        if not lid or lid not in state_c["laporan"]:
            raise ContractError("laporan tidak ditemukan: {}".format(lid))
        lap = state_c["laporan"][lid]
        if not lap["aktif"]:
            raise ContractError("laporan sudah nonaktif dan tidak bisa diubah")
        if ctx["pengirim"] != lap["pelapor"]:
            raise ContractError("hanya pelapor asli yang boleh mengubah laporan ini")
        if lap["status"] != "DILAPORKAN":
            raise ContractError(
                "laporan tidak bisa diubah karena status sudah {}".format(lap["status"])
            )

        field_boleh = ("judul", "lokasi", "kategori", "deskripsi")
        perubahan = {}
        nilai_baru_valid = {}
        for f in field_boleh:
            if f in args and args[f] is not None:
                baru = _validasi_field_laporan(f, args[f])
                nilai_baru_valid[f] = baru
                if baru != lap[f]:
                    perubahan[f] = [lap[f], baru]

        if not perubahan:
            raise ContractError(
                "minimal satu field (judul, lokasi, kategori, deskripsi) harus benar-benar berubah"
            )

        for f, (_, baru) in perubahan.items():
            lap[f] = baru
        lap["diubah_block"] = ctx["block_index"]
        lap["diubah_waktu"] = ctx["timestamp_tx"]
        lap["riwayat"].append(
            {
                "block_index": ctx["block_index"],
                "tx_id": ctx["tx_id"],
                "fungsi": "ubah_laporan",
                "pengirim": ctx["pengirim"],
                "waktu": ctx["timestamp_tx"],
                "perubahan": perubahan,
            }
        )
        return {"id_laporan": lid, "perubahan": perubahan}

    @staticmethod
    def ubah_status(state_c, args, ctx):
        # R6, R7, R4
        lid = args.get("id_laporan")
        if not lid or lid not in state_c["laporan"]:
            raise ContractError("laporan tidak ditemukan: {}".format(lid))
        lap = state_c["laporan"][lid]
        if not lap["aktif"]:
            raise ContractError("laporan sudah nonaktif dan tidak bisa diubah")
        if ctx["pengirim"] not in state_c["petugas"]:
            raise ContractError("hanya petugas terdaftar yang boleh memperbarui status laporan")

        status_lama = lap["status"]
        status_baru = str(args.get("status_baru", "")).strip()
        if status_baru not in TRANSISI_STATUS.get(status_lama, set()):
            raise ContractError(
                "transisi status tidak valid: {} -> {}".format(status_lama, status_baru)
            )

        catatan = str(args.get("catatan", "")).strip()
        if status_baru in ("DITOLAK", "SELESAI") and len(catatan) < 5:
            raise ContractError(
                "catatan minimal 5 karakter wajib diisi untuk status {}".format(status_baru)
            )

        lap["status"] = status_baru
        lap["diubah_block"] = ctx["block_index"]
        lap["diubah_waktu"] = ctx["timestamp_tx"]
        perubahan = {"status": [status_lama, status_baru]}
        if catatan:
            perubahan["catatan"] = [None, catatan]
        lap["riwayat"].append(
            {
                "block_index": ctx["block_index"],
                "tx_id": ctx["tx_id"],
                "fungsi": "ubah_status",
                "pengirim": ctx["pengirim"],
                "waktu": ctx["timestamp_tx"],
                "perubahan": perubahan,
            }
        )
        return {"id_laporan": lid, "status": status_baru}

    @staticmethod
    def hapus_laporan(state_c, args, ctx):
        # R6, R7, R5
        lid = args.get("id_laporan")
        if not lid or lid not in state_c["laporan"]:
            raise ContractError("laporan tidak ditemukan: {}".format(lid))
        lap = state_c["laporan"][lid]
        if not lap["aktif"]:
            raise ContractError("laporan sudah nonaktif dan tidak bisa diubah")
        if ctx["pengirim"] != lap["pelapor"]:
            raise ContractError("hanya pelapor asli yang boleh menghapus laporan ini")
        if lap["status"] != "DILAPORKAN":
            raise ContractError(
                "laporan tidak bisa dihapus karena status sudah {}".format(lap["status"])
            )
        alasan = str(args.get("alasan", "")).strip()
        if len(alasan) < 5:
            raise ContractError("alasan penghapusan minimal 5 karakter")

        lap["aktif"] = False
        lap["alasan_hapus"] = alasan
        lap["diubah_block"] = ctx["block_index"]
        lap["diubah_waktu"] = ctx["timestamp_tx"]
        lap["riwayat"].append(
            {
                "block_index": ctx["block_index"],
                "tx_id": ctx["tx_id"],
                "fungsi": "hapus_laporan",
                "pengirim": ctx["pengirim"],
                "waktu": ctx["timestamp_tx"],
                "perubahan": {
                    "aktif": [True, False],
                    "alasan_hapus": [None, alasan],
                },
            }
        )
        return {"id_laporan": lid, "aktif": False}

    # ---- fungsi pembaca --------------------------------------------------
    @staticmethod
    def lihat_laporan(state_c, args, meta=None):
        lid = args.get("id_laporan")
        if not lid or lid not in state_c["laporan"]:
            raise ContractError("laporan tidak ditemukan: {}".format(lid))
        return copy.deepcopy(state_c["laporan"][lid])

    @staticmethod
    def daftar_laporan(state_c, args, meta=None):
        termasuk_nonaktif = bool(args.get("termasuk_nonaktif", False))
        hasil = []
        for lap in state_c["laporan"].values():
            if termasuk_nonaktif or lap["aktif"]:
                hasil.append(copy.deepcopy(lap))
        hasil.sort(key=lambda x: (x["dibuat_block"] if x["dibuat_block"] is not None else -1, x["id"]))
        return hasil

    @staticmethod
    def riwayat_laporan(state_c, args, meta=None):
        lid = args.get("id_laporan")
        if not lid or lid not in state_c["laporan"]:
            raise ContractError("laporan tidak ditemukan: {}".format(lid))
        return copy.deepcopy(state_c["laporan"][lid]["riwayat"])

    @staticmethod
    def info_contract(state_c, args, meta=None):
        meta = meta or {}
        laporan_semua = state_c["laporan"].values()
        aktif_n = sum(1 for l in laporan_semua if l["aktif"])
        return {
            "alamat": meta.get("alamat"),
            "nama_contract": meta.get("nama", "KontrakLaporan"),
            "nama_instansi": state_c["nama_instansi"],
            "admin": state_c["admin"],
            "deployer": meta.get("deployer"),
            "block_deploy": meta.get("block_deploy"),
            "petugas": copy.deepcopy(state_c["petugas"]),
            "jumlah_petugas": len(state_c["petugas"]),
            "jumlah_laporan": len(state_c["laporan"]),
            "jumlah_laporan_aktif": aktif_n,
        }


REGISTRI_CONTRACT = {
    "KontrakLaporan": KontrakLaporan,
}


def terapkan_transaksi(state, tx, ctx):
    """Terapkan satu transaksi ke salinan world state secara deterministik.
    Tidak memodifikasi dict `state` masukan. Mengembalikan state_baru."""
    state_baru = copy.deepcopy(state)
    tipe = tx.get("tipe")
    isi = tx.get("isi")
    if not isinstance(isi, dict):
        raise ContractError("isi transaksi harus berupa objek")

    if tipe == "DEPLOY_CONTRACT":
        nama = isi.get("nama_contract")
        if nama not in REGISTRI_CONTRACT:
            raise ContractError("nama contract tidak dikenal: {}".format(nama))
        args = isi.get("args", {})
        if not isinstance(args, dict):
            raise ContractError("args deploy harus berupa objek")
        alamat = alamat_contract(tx["pengirim"], tx["nonce"])
        if alamat in state_baru["contracts"]:
            raise ContractError("contract pada alamat {} sudah ada".format(alamat))
        kelas = REGISTRI_CONTRACT[nama]
        state_c = kelas.deploy(args, ctx)
        state_baru["contracts"][alamat] = {
            "alamat": alamat,
            "nama": nama,
            "deployer": tx["pengirim"],
            "block_deploy": ctx["block_index"],
            "state": state_c,
        }
    elif tipe == "CALL_CONTRACT":
        alamat = isi.get("alamat_contract")
        if not alamat or alamat not in state_baru["contracts"]:
            raise ContractError("alamat contract tidak ditemukan: {}".format(alamat))
        entri = state_baru["contracts"][alamat]
        kelas = REGISTRI_CONTRACT.get(entri["nama"])
        if kelas is None:
            raise ContractError("nama contract tidak dikenal: {}".format(entri["nama"]))
        fungsi = isi.get("fungsi")
        if fungsi in kelas.FUNGSI_PEMBACA:
            raise ContractError(
                "fungsi pembaca '{}' tidak boleh dikirim sebagai transaksi".format(fungsi)
            )
        if fungsi not in kelas.FUNGSI_PENGUBAH:
            raise ContractError("fungsi contract tidak dikenal: {}".format(fungsi))
        args = isi.get("args", {})
        if not isinstance(args, dict):
            raise ContractError("args fungsi harus berupa objek")
        getattr(kelas, fungsi)(entri["state"], args, ctx)
    else:
        raise ContractError("tipe transaksi tidak dikenal: {}".format(tipe))

    pengirim = tx["pengirim"]
    state_baru["nonce"][pengirim] = tx["nonce"] + 1
    return state_baru


def panggil_baca(state, alamat_c, fungsi, args=None):
    """Panggil fungsi pembaca pada contract tanpa transaksi."""
    args = args or {}
    if not alamat_c or alamat_c not in state["contracts"]:
        raise ContractError("alamat contract tidak ditemukan: {}".format(alamat_c))
    entri = state["contracts"][alamat_c]
    kelas = REGISTRI_CONTRACT.get(entri["nama"])
    if kelas is None:
        raise ContractError("nama contract tidak dikenal: {}".format(entri["nama"]))
    if fungsi in kelas.FUNGSI_PENGUBAH:
        raise ContractError(
            "fungsi pengubah '{}' tidak boleh dipanggil lewat endpoint baca".format(fungsi)
        )
    if fungsi not in kelas.FUNGSI_PEMBACA:
        raise ContractError("fungsi pembaca tidak dikenal: {}".format(fungsi))
    meta = {
        "alamat": entri["alamat"],
        "nama": entri["nama"],
        "deployer": entri["deployer"],
        "block_deploy": entri["block_deploy"],
    }
    return getattr(kelas, fungsi)(entri["state"], args, meta)


def replay(chain):
    """Hitung ulang world state dari genesis hingga block terakhir."""
    from blockchain import tx_id

    st = state_awal()
    for blok in chain[1:]:
        idx = blok["index"]
        for tx in blok.get("transactions", []):
            ctx = {
                "pengirim": tx["pengirim"],
                "nonce_tx": tx["nonce"],
                "timestamp_tx": tx["timestamp"],
                "tx_id": tx_id(tx),
                "block_index": idx,
            }
            st = terapkan_transaksi(st, tx, ctx)
    return st
