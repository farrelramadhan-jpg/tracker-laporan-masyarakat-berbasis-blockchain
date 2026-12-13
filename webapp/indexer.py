"""
webapp/indexer.py - Sinkronisasi satu arah dari blockchain -> SQLite (rebuild & checksum).

Memakai `blockchain.py` dan `contract.py` yang sama persis dengan node untuk memvalidasi
dan me-replay rantai. Chain tidak pernah diubah atau dibangun dari DB.
Kompatibel Python >= 3.8.
"""
import hashlib
import json

from blockchain import DEFAULT_DIFFICULTY, Blockchain, canonical
from contract import ContractError, replay
from webapp.db import ambil_meta, inisialisasi_db, koneksi_db


class Indexer:
    def __init__(self, klien, db_path, contract_address=None):
        self.klien = klien
        self.db_path = db_path
        self.contract_address = contract_address or None
        inisialisasi_db(self.db_path)

    def _pilih_contract(self, state):
        kontrak = state.get("contracts", {})
        if self.contract_address and self.contract_address in kontrak:
            return self.contract_address, kontrak[self.contract_address]
        kandidat = [
            (entri.get("block_deploy") if entri.get("block_deploy") is not None else -1, addr, entri)
            for addr, entri in kontrak.items()
            if entri.get("nama") == "KontrakLaporan"
        ]
        if not kandidat:
            return None, None
        kandidat.sort(key=lambda x: (x[0], x[1]))
        return kandidat[0][1], kandidat[0][2]

    def rebuild_dari_chain(self):
        """Ambil seluruh chain dari node, validasi lokal, replay contract, tulis ulang SQLite."""
        st_s, status = self.klien.status()
        if st_s != 200:
            return {
                "berhasil": False,
                "index_rusak": None,
                "alasan": status.get("pesan", "node tidak terjangkau"),
                "detail": "",
            }
        st_c, data_chain = self.klien.chain()
        if st_c != 200:
            return {
                "berhasil": False,
                "index_rusak": None,
                "alasan": data_chain.get("pesan", "gagal mengambil chain dari node"),
                "detail": "",
            }

        rantai = data_chain.get("chain", [])
        diff = int(status.get("difficulty", DEFAULT_DIFFICULTY))
        bc_lokal = Blockchain(difficulty=diff)
        hasil_val = bc_lokal.validasi_rantai(rantai)
        if not hasil_val["valid"]:
            return {
                "berhasil": False,
                "index_rusak": hasil_val["index_rusak"],
                "alasan": "rebuild ditolak karena chain tidak valid: {}".format(
                    hasil_val["alasan"]
                ),
                "detail": hasil_val.get("detail", ""),
            }

        try:
            state = replay(rantai)
        except ContractError as e:
            return {
                "berhasil": False,
                "index_rusak": None,
                "alasan": "gagal replay contract: {}".format(e),
                "detail": "",
            }

        addr_c, entri_c = self._pilih_contract(state)
        state_c = entri_c["state"] if entri_c is not None else {"laporan": {}, "petugas": {}}
        hash_ujung = rantai[-1]["hash"] if rantai else ""

        conn = koneksi_db(self.db_path)
        try:
            with conn:
                conn.execute("DELETE FROM laporan")
                conn.execute("DELETE FROM petugas")
                conn.execute("DELETE FROM meta")

                for lap in state_c.get("laporan", {}).values():
                    conn.execute(
                        """
                        INSERT INTO laporan (
                            id, judul, lokasi, kategori, deskripsi, status, pelapor,
                            aktif, alasan_hapus, dibuat_block, dibuat_waktu,
                            diubah_block, diubah_waktu
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            lap["id"],
                            lap["judul"],
                            lap["lokasi"],
                            lap["kategori"],
                            lap["deskripsi"],
                            lap["status"],
                            lap["pelapor"],
                            1 if lap["aktif"] else 0,
                            lap["alasan_hapus"],
                            lap["dibuat_block"],
                            lap["dibuat_waktu"],
                            lap["diubah_block"],
                            lap["diubah_waktu"],
                        ),
                    )

                for alamat_p, info_p in state_c.get("petugas", {}).items():
                    conn.execute(
                        "INSERT INTO petugas (alamat, nama, block) VALUES (?, ?, ?)",
                        (alamat_p, info_p["nama"], info_p["block"]),
                    )

                meta_rows = [
                    ("tinggi_terindeks", str(len(rantai))),
                    ("hash_ujung_terindeks", hash_ujung),
                    ("alamat_contract", addr_c or ""),
                ]
                conn.executemany(
                    "INSERT INTO meta (kunci, nilai) VALUES (?, ?)", meta_rows
                )
        finally:
            conn.close()

        return {
            "berhasil": True,
            "dibangun_ulang": True,
            "tinggi": len(rantai),
            "hash_ujung": hash_ujung,
            "alamat_contract": addr_c or "",
            "jumlah_laporan": len(state_c.get("laporan", {})),
            "jumlah_petugas": len(state_c.get("petugas", {})),
            "checksum": self.checksum_tampilan(),
        }

    def sinkron(self):
        """Bandingkan hash ujung node dengan meta SQLite; rebuild bila berbeda."""
        st, ledger = self.klien.ledger()
        if st != 200:
            return {
                "berhasil": False,
                "dibangun_ulang": False,
                "alasan": ledger.get("pesan", "node tidak terjangkau"),
            }
        hash_node = ledger.get("hash_ujung", "")
        hash_db = ambil_meta(self.db_path, "hash_ujung_terindeks")
        if hash_db is not None and hash_db == hash_node:
            return {
                "berhasil": True,
                "dibangun_ulang": False,
                "tinggi": ledger.get("tinggi", 0),
                "hash_ujung": hash_node,
                "checksum": self.checksum_tampilan(),
            }
        return self.rebuild_dari_chain()

    def kosongkan_db(self):
        """Hapus seluruh baris di tabel laporan, petugas, dan meta."""
        conn = koneksi_db(self.db_path)
        try:
            with conn:
                conn.execute("DELETE FROM laporan")
                conn.execute("DELETE FROM petugas")
                conn.execute("DELETE FROM meta")
        finally:
            conn.close()
        return self.checksum_tampilan()

    def checksum_tampilan(self):
        """SHA-256 deterministik dari isi tabel laporan dan petugas yang terurut."""
        conn = koneksi_db(self.db_path)
        try:
            lap = [
                dict(r)
                for r in conn.execute("SELECT * FROM laporan ORDER BY id ASC").fetchall()
            ]
            pet = [
                dict(r)
                for r in conn.execute("SELECT * FROM petugas ORDER BY alamat ASC").fetchall()
            ]
        finally:
            conn.close()
        data = {"laporan": lap, "petugas": pet}
        return hashlib.sha256(canonical(data)).hexdigest()
