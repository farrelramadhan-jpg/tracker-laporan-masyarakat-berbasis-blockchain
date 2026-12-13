import copy
import shutil
import tempfile
import unittest

from blockchain import Blockchain, Wallet, tx_id
from contract import (
    ContractError,
    alamat_contract,
    id_laporan,
    panggil_baca,
    replay,
    state_awal,
    terapkan_transaksi,
)


class TestSmartContract(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="contract_keys_")
        self.admin = Wallet("admin", folder=self.tmp_dir)
        self.petugas = Wallet("petugas_pu", folder=self.tmp_dir)
        self.warga1 = Wallet("warga01", folder=self.tmp_dir)
        self.warga2 = Wallet("warga02", folder=self.tmp_dir)
        self.bc = Blockchain(difficulty=2)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _kirim_dan_tambang(self, wallet, tipe, isi):
        nonce = self.bc.info_nonce(wallet.alamat)["berikutnya"]
        tx = wallet.buat_transaksi(tipe, isi, nonce=nonce)
        ok, alasan, _ = self.bc.tambah_transaksi(tx)
        self.assertTrue(ok, "Transaksi gagal masuk pool: {}".format(alasan))
        blok, _, _, _ = self.bc.proof_of_work(self.bc.siapkan_kandidat())
        ok_b, alasan_b, kode = self.bc.tambah_block(blok)
        self.assertTrue(ok_b, "Block gagal diterima: {} ({})".format(alasan_b, kode))
        return tx, blok

    def _setup_contract_dan_petugas(self):
        tx_dep, _ = self._kirim_dan_tambang(
            self.admin,
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "Dinas PU Kota Palu"}},
        )
        addr = alamat_contract(self.admin.alamat, tx_dep["nonce"])
        self._kirim_dan_tambang(
            self.admin,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "daftar_petugas",
                "args": {"alamat": self.petugas.alamat, "nama": "Petugas PU 1"},
            },
        )
        return addr

    def _buat_laporan_contoh(self, addr, wallet=None):
        wallet = wallet or self.warga1
        tx, blok = self._kirim_dan_tambang(
            wallet,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "buat_laporan",
                "args": {
                    "judul": "Jalan rusak parah di Jl Maleo",
                    "lokasi": "Jl. Maleo dekat pasar",
                    "kategori": "JALAN_RUSAK",
                    "deskripsi": "Lubang besar berdiameter 1 meter membahayakan pengendara motor.",
                },
            },
        )
        return id_laporan(wallet.alamat, tx["nonce"]), blok

    def test_r1_daftar_petugas_sukses_dan_penolakan(self):
        tx_dep, _ = self._kirim_dan_tambang(
            self.admin,
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "Dinas PU"}},
        )
        addr = alamat_contract(self.admin.alamat, tx_dep["nonce"])

        # Bukan admin -> ditolak
        tx_non_admin = self.warga1.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "daftar_petugas",
                "args": {"alamat": self.petugas.alamat, "nama": "Petugas"},
            },
            nonce=0,
        )
        ok, alasan, _ = self.bc.tambah_transaksi(tx_non_admin)
        self.assertFalse(ok)
        self.assertTrue(alasan.startswith("DITOLAK CONTRACT:"))
        self.assertEqual(len(self.bc.pool), 0)

        # Format alamat salah -> ditolak
        tx_bad_addr = self.admin.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "daftar_petugas",
                "args": {"alamat": "0x123", "nama": "Petugas"},
            },
            nonce=self.bc.info_nonce(self.admin.alamat)["berikutnya"],
        )
        ok, alasan, _ = self.bc.tambah_transaksi(tx_bad_addr)
        self.assertFalse(ok)
        self.assertIn("DITOLAK CONTRACT:", alasan)

        # Sukses daftar petugas
        self._kirim_dan_tambang(
            self.admin,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "daftar_petugas",
                "args": {"alamat": self.petugas.alamat, "nama": "Petugas PU"},
            },
        )

        # Daftar dua kali -> ditolak
        tx_duplikat = self.admin.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "daftar_petugas",
                "args": {"alamat": self.petugas.alamat, "nama": "Petugas PU Lagi"},
            },
            nonce=self.bc.info_nonce(self.admin.alamat)["berikutnya"],
        )
        ok, alasan, _ = self.bc.tambah_transaksi(tx_duplikat)
        self.assertFalse(ok)
        self.assertIn("sudah terdaftar", alasan)

    def test_r2_buat_laporan_validasi_dan_peran(self):
        addr = self._setup_contract_dan_petugas()

        # Admin tidak boleh buat laporan
        tx_admin = self.admin.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "buat_laporan",
                "args": {
                    "judul": "Jalan rusak sekali",
                    "lokasi": "Jl. Maleo",
                    "kategori": "JALAN_RUSAK",
                    "deskripsi": "Deskripsi cukup panjang untuk laporan ini.",
                },
            },
            nonce=self.bc.info_nonce(self.admin.alamat)["berikutnya"],
        )
        ok, alasan, _ = self.bc.tambah_transaksi(tx_admin)
        self.assertFalse(ok)
        self.assertIn("DITOLAK CONTRACT:", alasan)

        # Petugas tidak boleh buat laporan
        tx_petugas = self.petugas.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "buat_laporan",
                "args": {
                    "judul": "Jalan rusak sekali",
                    "lokasi": "Jl. Maleo",
                    "kategori": "JALAN_RUSAK",
                    "deskripsi": "Deskripsi cukup panjang untuk laporan ini.",
                },
            },
            nonce=0,
        )
        ok, _, _ = self.bc.tambah_transaksi(tx_petugas)
        self.assertFalse(ok)

        # Kategori salah & judul terlalu pendek
        tx_kat = self.warga1.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "buat_laporan",
                "args": {
                    "judul": "Jalan rusak sekali",
                    "lokasi": "Jl. Maleo",
                    "kategori": "BANJIR_TIDAK_ADA",
                    "deskripsi": "Deskripsi cukup panjang untuk laporan ini.",
                },
            },
            nonce=0,
        )
        self.assertFalse(self.bc.tambah_transaksi(tx_kat)[0])

        tx_pendek = self.warga1.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "buat_laporan",
                "args": {
                    "judul": "Hai",
                    "lokasi": "Jl. Maleo",
                    "kategori": "JALAN_RUSAK",
                    "deskripsi": "Deskripsi cukup panjang untuk laporan ini.",
                },
            },
            nonce=0,
        )
        self.assertFalse(self.bc.tambah_transaksi(tx_pendek)[0])

        # Sukses oleh warga
        lid, _ = self._buat_laporan_contoh(addr, self.warga1)
        lap = panggil_baca(self.bc.state, addr, "lihat_laporan", {"id_laporan": lid})
        self.assertEqual(lap["status"], "DILAPORKAN")
        self.assertTrue(lap["aktif"])

    def test_r3_ubah_laporan_dan_riwayat(self):
        addr = self._setup_contract_dan_petugas()
        lid, _ = self._buat_laporan_contoh(addr, self.warga1)

        # Warga lain mengubah -> ditolak
        tx_orang_lain = self.warga2.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_laporan",
                "args": {"id_laporan": lid, "judul": "Judul diubah warga lain"},
            },
            nonce=0,
        )
        ok, alasan, _ = self.bc.tambah_transaksi(tx_orang_lain)
        self.assertFalse(ok)
        self.assertIn("pelapor asli", alasan)
        self.assertEqual(len(self.bc.pool), 0)

        # Tidak ada perubahan nyata -> ditolak
        tx_sama = self.warga1.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_laporan",
                "args": {"id_laporan": lid, "judul": "Jalan rusak parah di Jl Maleo"},
            },
            nonce=self.bc.info_nonce(self.warga1.alamat)["berikutnya"],
        )
        self.assertFalse(self.bc.tambah_transaksi(tx_sama)[0])

        # Sukses ubah judul
        _, blok_ubah = self._kirim_dan_tambang(
            self.warga1,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_laporan",
                "args": {"id_laporan": lid, "judul": "Jalan rusak berat di Jl Maleo Baru"},
            },
        )
        riwayat = panggil_baca(self.bc.state, addr, "riwayat_laporan", {"id_laporan": lid})
        self.assertEqual(len(riwayat), 2)
        entri = riwayat[-1]
        self.assertEqual(entri["fungsi"], "ubah_laporan")
        self.assertEqual(entri["block_index"], blok_ubah["index"])
        self.assertEqual(
            entri["perubahan"]["judul"],
            ["Jalan rusak parah di Jl Maleo", "Jalan rusak berat di Jl Maleo Baru"],
        )

    def test_r4_transisi_status_penuh_dan_penolakan(self):
        addr = self._setup_contract_dan_petugas()
        lid, _ = self._buat_laporan_contoh(addr, self.warga1)

        # Warga biasa ubah status -> ditolak
        tx_warga = self.warga1.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {"id_laporan": lid, "status_baru": "DIVERIFIKASI", "catatan": "ok"},
            },
            nonce=self.bc.info_nonce(self.warga1.alamat)["berikutnya"],
        )
        ok, alasan, _ = self.bc.tambah_transaksi(tx_warga)
        self.assertFalse(ok)
        self.assertIn("petugas terdaftar", alasan)

        # Lompat DILAPORKAN -> SELESAI -> ditolak
        tx_lompat = self.petugas.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {"id_laporan": lid, "status_baru": "SELESAI", "catatan": "Langsung selesai"},
            },
            nonce=0,
        )
        ok, alasan, _ = self.bc.tambah_transaksi(tx_lompat)
        self.assertFalse(ok)
        self.assertIn("transisi status tidak valid", alasan)

        # Transisi penuh: DILAPORKAN -> DIVERIFIKASI -> DIPROSES -> SELESAI
        self._kirim_dan_tambang(
            self.petugas,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {"id_laporan": lid, "status_baru": "DIVERIFIKASI", "catatan": "Terverifikasi"},
            },
        )
        self._kirim_dan_tambang(
            self.petugas,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {"id_laporan": lid, "status_baru": "DIPROSES", "catatan": "Tim turun lapangan"},
            },
        )

        # Catatan kurang dari 5 karakter untuk SELESAI -> ditolak
        tx_cat_pendek = self.petugas.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {"id_laporan": lid, "status_baru": "SELESAI", "catatan": "ok"},
            },
            nonce=self.bc.info_nonce(self.petugas.alamat)["berikutnya"],
        )
        self.assertFalse(self.bc.tambah_transaksi(tx_cat_pendek)[0])

        # SELESAI dengan catatan valid -> sukses
        self._kirim_dan_tambang(
            self.petugas,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {"id_laporan": lid, "status_baru": "SELESAI", "catatan": "Lubang sudah diaspal"},
            },
        )
        lap = panggil_baca(self.bc.state, addr, "lihat_laporan", {"id_laporan": lid})
        self.assertEqual(lap["status"], "SELESAI")

        # Warga tidak bisa menghapus laporan yang sudah bukan DILAPORKAN (R5)
        tx_hapus_gagal = self.warga1.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "hapus_laporan",
                "args": {"id_laporan": lid, "alasan": "Ingin menghapus laporan selesai"},
            },
            nonce=self.bc.info_nonce(self.warga1.alamat)["berikutnya"],
        )
        self.assertFalse(self.bc.tambah_transaksi(tx_hapus_gagal)[0])

    def test_r5_r6_r7_hapus_soft_delete_dan_nonaktif(self):
        addr = self._setup_contract_dan_petugas()
        lid, _ = self._buat_laporan_contoh(addr, self.warga1)

        # R6: ID tidak ada -> ditolak
        tx_missing = self.warga1.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "hapus_laporan",
                "args": {"id_laporan": "LAP-TIDAKADA", "alasan": "Alasan cukup panjang"},
            },
            nonce=self.bc.info_nonce(self.warga1.alamat)["berikutnya"],
        )
        self.assertFalse(self.bc.tambah_transaksi(tx_missing)[0])

        # R5: Alasan terlalu pendek -> ditolak
        tx_alasan_pendek = self.warga1.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "hapus_laporan",
                "args": {"id_laporan": lid, "alasan": "abc"},
            },
            nonce=self.bc.info_nonce(self.warga1.alamat)["berikutnya"],
        )
        self.assertFalse(self.bc.tambah_transaksi(tx_alasan_pendek)[0])

        # R5: Soft delete sukses
        self._kirim_dan_tambang(
            self.warga1,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "hapus_laporan",
                "args": {"id_laporan": lid, "alasan": "Laporan ganda sudah diperbaiki"},
            },
        )
        aktif_list = panggil_baca(self.bc.state, addr, "daftar_laporan", {"termasuk_nonaktif": False})
        semua_list = panggil_baca(self.bc.state, addr, "daftar_laporan", {"termasuk_nonaktif": True})
        self.assertEqual(len(aktif_list), 0)
        self.assertEqual(len(semua_list), 1)
        self.assertFalse(semua_list[0]["aktif"])
        self.assertEqual(len(semua_list[0]["riwayat"]), 2)

        # R7: Laporan nonaktif tidak bisa diubah status maupun isinya
        tx_ubah_nonaktif = self.petugas.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {"id_laporan": lid, "status_baru": "DIVERIFIKASI", "catatan": "Tes"},
            },
            nonce=0,
        )
        ok, alasan, _ = self.bc.tambah_transaksi(tx_ubah_nonaktif)
        self.assertFalse(ok)
        self.assertIn("nonaktif", alasan)

    def test_r8_fungsi_contract_tidak_dikenal_dan_baca_vs_tulis(self):
        addr = self._setup_contract_dan_petugas()

        # Nama contract tidak dikenal
        tx_bad_name = self.admin.buat_transaksi(
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakAsing", "args": {}},
            nonce=self.bc.info_nonce(self.admin.alamat)["berikutnya"],
        )
        self.assertFalse(self.bc.tambah_transaksi(tx_bad_name)[0])

        # Alamat contract tidak ada
        tx_bad_addr = self.warga1.buat_transaksi(
            "CALL_CONTRACT",
            {"alamat_contract": "0x" + "a" * 40, "fungsi": "buat_laporan", "args": {}},
            nonce=0,
        )
        self.assertFalse(self.bc.tambah_transaksi(tx_bad_addr)[0])

        # Fungsi pembaca dikirim sebagai transaksi -> ditolak
        tx_baca = self.warga1.buat_transaksi(
            "CALL_CONTRACT",
            {"alamat_contract": addr, "fungsi": "daftar_laporan", "args": {}},
            nonce=0,
        )
        self.assertFalse(self.bc.tambah_transaksi(tx_baca)[0])

        # Fungsi pengubah lewat endpoint baca -> ditolak
        with self.assertRaises(ContractError):
            panggil_baca(self.bc.state, addr, "buat_laporan", {})

        # info_contract berhasil lewat panggil_baca
        info = panggil_baca(self.bc.state, addr, "info_contract", {})
        self.assertEqual(info["nama_instansi"], "Dinas PU Kota Palu")
        self.assertEqual(info["jumlah_petugas"], 1)

    def test_block_berisi_tx_pelanggar_ditolak_dan_replay_deterministik(self):
        addr = self._setup_contract_dan_petugas()
        lid, _ = self._buat_laporan_contoh(addr, self.warga1)

        # Susun block manual dengan PoW valid namun berisi tx pelanggar R3 (warga2 ubah milik warga1)
        tx_ilegal = self.warga2.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_laporan",
                "args": {"id_laporan": lid, "judul": "Diubah paksa lewat block"},
            },
            nonce=0,
        )
        kandidat = {
            "index": self.bc.chain[-1]["index"] + 1,
            "timestamp": "2026-12-20T12:00:00",
            "transactions": [tx_ilegal],
            "previous_hash": self.bc.chain[-1]["hash"],
            "difficulty": self.bc.difficulty,
        }
        blok_ilegal, _, _, _ = self.bc.proof_of_work(kandidat)
        ok, alasan, kode = self.bc.tambah_block(blok_ilegal)
        self.assertFalse(ok)
        self.assertEqual(kode, "invalid")
        self.assertIn("DITOLAK CONTRACT:", alasan)

        # Determinisme replay & tidak memodifikasi state input
        st1 = replay(self.bc.chain)
        st2 = replay(self.bc.chain)
        self.assertEqual(st1, st2)

        st_input = state_awal()
        st_salinan = copy.deepcopy(st_input)
        tx_dep = self.admin.buat_transaksi(
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "Tes"}},
            nonce=0,
        )
        ctx = {
            "pengirim": tx_dep["pengirim"],
            "nonce_tx": 0,
            "timestamp_tx": tx_dep["timestamp"],
            "tx_id": tx_id(tx_dep),
            "block_index": 1,
        }
        _ = terapkan_transaksi(st_input, tx_dep, ctx)
        self.assertEqual(st_input, st_salinan)


if __name__ == "__main__":
    unittest.main()
