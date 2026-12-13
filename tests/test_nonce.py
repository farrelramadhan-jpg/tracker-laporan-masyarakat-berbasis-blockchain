import copy
import shutil
import tempfile
import unittest

from blockchain import Blockchain, Wallet, verifikasi_transaksi


def _isi_contoh(label):
    return {
        "nama_contract": "KontrakLaporan",
        "args": {"nama_instansi": "Instansi {}".format(label)},
    }


class TestNonceTransaksi(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="nonce_keys_")
        self.w1 = Wallet("warga01", folder=self.tmp_dir)
        self.w2 = Wallet("warga02", folder=self.tmp_dir)
        self.bc = Blockchain(difficulty=2)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_urutan_nonce_pool_dan_replay(self):
        self.assertEqual(
            self.bc.info_nonce(self.w1.alamat),
            {"terkonfirmasi": 0, "pending": 0, "berikutnya": 0},
        )

        # nonce 0 diterima
        tx0 = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("A"), nonce=0)
        ok, _, _ = self.bc.tambah_transaksi(tx0)
        self.assertTrue(ok)
        self.assertEqual(
            self.bc.info_nonce(self.w1.alamat),
            {"terkonfirmasi": 0, "pending": 1, "berikutnya": 1},
        )

        # nonce 0 kedua dari pengirim sama ditolak (bentrok pending)
        tx0_bentrok = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("B"), nonce=0)
        ok, alasan, _ = self.bc.tambah_transaksi(tx0_bentrok)
        self.assertFalse(ok)
        self.assertEqual(
            alasan,
            "nonce 0 bentrok dengan transaksi pending; nonce berikutnya = 1",
        )

        # nonce melompat ditolak
        tx_lompat = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("C"), nonce=2)
        ok, alasan, _ = self.bc.tambah_transaksi(tx_lompat)
        self.assertFalse(ok)
        self.assertEqual(alasan, "nonce 2 melompat; nonce berikutnya = 1")

        # tambang block berisi tx0
        blok, _, _, _ = self.bc.proof_of_work(self.bc.siapkan_kandidat())
        ok_b, _, kode = self.bc.tambah_block(blok)
        self.assertTrue(ok_b)
        self.assertEqual(kode, "ok")
        self.assertEqual(
            self.bc.info_nonce(self.w1.alamat),
            {"terkonfirmasi": 1, "pending": 0, "berikutnya": 1},
        )

        # kirim ulang tx lama (replay) ditolak
        ok, alasan, _ = self.bc.tambah_transaksi(tx0)
        self.assertFalse(ok)
        self.assertEqual(
            alasan,
            "nonce 0 sudah dipakai di chain (replay ditolak); nonce berikutnya = 1",
        )

        # tx1 dengan nonce 1 diterima
        tx1 = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("D"), nonce=1)
        ok, _, _ = self.bc.tambah_transaksi(tx1)
        self.assertTrue(ok)

    def test_dua_pengirim_nonce_independen(self):
        tx_w1 = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("W1"), nonce=0)
        tx_w2 = self.w2.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("W2"), nonce=0)
        self.assertTrue(self.bc.tambah_transaksi(tx_w1)[0])
        self.assertTrue(self.bc.tambah_transaksi(tx_w2)[0])
        self.assertEqual(self.bc.info_nonce(self.w1.alamat)["berikutnya"], 1)
        self.assertEqual(self.bc.info_nonce(self.w2.alamat)["berikutnya"], 1)

    def test_ubah_nonce_merusak_signature(self):
        tx = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("Sig"), nonce=0)
        tx_ubah = copy.deepcopy(tx)
        tx_ubah["nonce"] = 1
        ok, alasan = verifikasi_transaksi(tx_ubah)
        self.assertFalse(ok)
        self.assertIn("signature tidak valid", alasan)

    def test_nonce_bool_atau_negatif_ditolak(self):
        tx_bool = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("Bool"), nonce=True)
        ok, _ = verifikasi_transaksi(tx_bool)
        self.assertFalse(ok)
        tx_neg = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("Neg"), nonce=-1)
        ok, _ = verifikasi_transaksi(tx_neg)
        self.assertFalse(ok)

    def test_block_nonce_tidak_berurutan_ditolak(self):
        tx_lompat = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("Lompat"), nonce=1)
        kandidat = {
            "index": 1,
            "timestamp": "2026-12-20T10:00:00",
            "transactions": [tx_lompat],
            "previous_hash": self.bc.chain[-1]["hash"],
            "difficulty": self.bc.difficulty,
        }
        blok_buruk, _, _, _ = self.bc.proof_of_work(kandidat)
        ok, alasan, kode = self.bc.tambah_block(blok_buruk)
        self.assertFalse(ok)
        self.assertEqual(kode, "invalid")
        self.assertIn("nonce transaksi tidak berurutan", alasan)

        rantai_buruk = list(self.bc.chain) + [blok_buruk]
        hasil = self.bc.validasi_rantai(rantai_buruk)
        self.assertFalse(hasil["valid"])
        self.assertEqual(hasil["index_rusak"], 1)
        self.assertIn("nonce transaksi tidak berurutan", hasil["alasan"])

    def test_resolve_bersihkan_pool_nonce_tidak_valid(self):
        bc_peer = Blockchain(difficulty=2)
        tx_peer = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("Peer0"), nonce=0)
        bc_peer.tambah_transaksi(tx_peer)
        blok, _, _, _ = bc_peer.proof_of_work(bc_peer.siapkan_kandidat())
        bc_peer.tambah_block(blok)

        # Di lokal ada tx dengan nonce 0 yang berbeda (bentrok dengan chain peer)
        tx_lokal = self.w1.buat_transaksi("DEPLOY_CONTRACT", _isi_contoh("Lokal0"), nonce=0)
        self.assertTrue(self.bc.tambah_transaksi(tx_lokal)[0])
        self.assertEqual(len(self.bc.pool), 1)

        hasil = self.bc.ganti_jika_lebih_baik([bc_peer.chain])
        self.assertTrue(hasil["diganti"])
        self.assertEqual(len(self.bc.pool), 0)
        self.assertEqual(len(hasil["tx_pool_dibuang"]), 1)


if __name__ == "__main__":
    unittest.main()
