import copy
import shutil
import tempfile
import unittest

from blockchain import Blockchain, Wallet, buat_genesis, verifikasi_transaksi


def _tx_deploy(wallet, nonce=0):
    return wallet.buat_transaksi(
        "DEPLOY_CONTRACT",
        {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "Dinas PU Kota Palu"}},
        nonce=nonce,
    )


class TestPB1Dasar(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="pb1_keys_")
        self.wallet = Wallet("warga01", folder=self.tmp_dir)
        self.bc = Blockchain(difficulty=2)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_genesis_deterministik(self):
        g1 = buat_genesis(2)
        g2 = buat_genesis(2)
        self.assertEqual(g1, g2)
        self.assertEqual(g1["hash"], g2["hash"])

    def test_pow_menghasilkan_prefix(self):
        tx = _tx_deploy(self.wallet, nonce=0)
        ok, _, _ = self.bc.tambah_transaksi(tx)
        self.assertTrue(ok)
        kandidat = self.bc.siapkan_kandidat()
        blok, percobaan, _, laju = self.bc.proof_of_work(kandidat)
        self.assertTrue(blok["hash"].startswith("00"))
        self.assertGreaterEqual(percobaan, 1)
        self.assertGreater(laju, 0)
        ok_b, _, kode = self.bc.tambah_block(blok)
        self.assertTrue(ok_b)
        self.assertEqual(kode, "ok")

    def test_validasi_rantai_deteksi_manipulasi(self):
        tx = _tx_deploy(self.wallet, nonce=0)
        self.bc.tambah_transaksi(tx)
        blok, _, _, _ = self.bc.proof_of_work(self.bc.siapkan_kandidat())
        self.bc.tambah_block(blok)

        hasil_awal = self.bc.validasi_rantai(self.bc.chain)
        self.assertTrue(hasil_awal["valid"])

        rusak = copy.deepcopy(self.bc.chain)
        rusak[1]["transactions"][0]["isi"]["args"]["nama_instansi"] = "Diubah diam-diam"
        hasil_rusak = self.bc.validasi_rantai(rusak)
        self.assertFalse(hasil_rusak["valid"])
        self.assertEqual(hasil_rusak["index_rusak"], 1)

    def test_signature_palsu_ditolak(self):
        tx = _tx_deploy(self.wallet, nonce=0)
        tx_palsu = copy.deepcopy(tx)
        tx_palsu["isi"]["args"]["nama_instansi"] = "Dipalsukan"
        ok, alasan = verifikasi_transaksi(tx_palsu)
        self.assertFalse(ok)
        self.assertIn("signature tidak valid", alasan)


if __name__ == "__main__":
    unittest.main()
