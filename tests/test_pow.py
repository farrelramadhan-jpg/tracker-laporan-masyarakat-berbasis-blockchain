import copy
import shutil
import tempfile
import unittest

from blockchain import Blockchain, Wallet, cek_pow


class TestPow(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="pow_keys_")
        self.w = Wallet("warga01", folder=self.tmp_dir)
        self.bc = Blockchain(difficulty=2)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_block_difficulty_berbeda_ditolak(self):
        tx = self.w.buat_transaksi(
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "PU"}},
            nonce=0,
        )
        bc_lain = Blockchain(difficulty=3)
        bc_lain.tambah_transaksi(tx)
        kandidat = {
            "index": 1,
            "timestamp": "2026-12-20T10:00:00",
            "transactions": [tx],
            "previous_hash": self.bc.chain[-1]["hash"],
            "difficulty": 3,
        }
        blok_diff3, _, _, _ = bc_lain.proof_of_work(kandidat)
        ok, alasan, kode = self.bc.tambah_block(blok_diff3)
        self.assertFalse(ok)
        self.assertEqual(kode, "invalid")
        self.assertIn("difficulty", alasan)

    def test_maks_nonce_kecil_refresh_timestamp(self):
        tx = self.w.buat_transaksi(
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "PU"}},
            nonce=0,
        )
        self.bc.tambah_transaksi(tx)
        kandidat = self.bc.siapkan_kandidat()
        ts_awal = kandidat["timestamp"]
        log_pesan = []
        # maks_nonce=3 hampir pasti memicu putaran refresh timestamp pada difficulty=2 (1/256)
        blok, percobaan, detik, laju = self.bc.proof_of_work(
            kandidat, maks_nonce=3, log_setiap=5, callback_log=log_pesan.append
        )
        self.assertTrue(blok["hash"].startswith("00"))
        self.assertLessEqual(blok["nonce"], 3)
        self.assertGreaterEqual(percobaan, 1)
        self.assertGreaterEqual(detik, 0)
        self.assertGreater(laju, 0)
        ok, _, kode = self.bc.tambah_block(blok)
        self.assertTrue(ok)
        self.assertEqual(kode, "ok")
        if percobaan > 4:
            self.assertNotEqual(blok["timestamp"], ts_awal)
            self.assertTrue(any("nonce habis" in p for p in log_pesan))

    def test_cek_pow_valid_dan_diubah(self):
        tx = self.w.buat_transaksi(
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "PU"}},
            nonce=0,
        )
        self.bc.tambah_transaksi(tx)
        blok, _, _, _ = self.bc.proof_of_work(self.bc.siapkan_kandidat())

        hasil = cek_pow(blok)
        self.assertTrue(hasil["cocok"])
        self.assertTrue(hasil["memenuhi_target"])
        self.assertEqual(hasil["target"], "00")
        self.assertEqual(hasil["nonce"], blok["nonce"])
        if blok["nonce"] > 0:
            self.assertIsNotNone(hasil["hash_nonce_minus_1"])
            self.assertNotEqual(hasil["hash_nonce_minus_1"], hasil["hash_dihitung"])

        blok_diubah = copy.deepcopy(blok)
        blok_diubah["nonce"] = blok["nonce"] + 1
        hasil_diubah = cek_pow(blok_diubah)
        self.assertFalse(hasil_diubah["cocok"])
        self.assertFalse(hasil_diubah["memenuhi_target"])


if __name__ == "__main__":
    unittest.main()
