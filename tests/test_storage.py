import json
import os
import shutil
import tempfile
import unittest

from blockchain import Blockchain, Wallet, buat_genesis
from storage import muat_chain, path_chain, simpan_chain


class TestStorage(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="storage_test_")
        self.keys_dir = os.path.join(self.tmp_dir, "keys")
        self.data_dir = os.path.join(self.tmp_dir, "data")
        self.w = Wallet("warga01", folder=self.keys_dir)
        self.bc = Blockchain(difficulty=2)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_file_tidak_ada_mulai_dari_genesis(self):
        chain, info = muat_chain(
            self.data_dir, validator=self.bc.validasi_rantai, difficulty=2
        )
        self.assertFalse(info["ada_file"])
        self.assertTrue(info["valid"])
        self.assertEqual(chain, [buat_genesis(2)])

    def test_simpan_dan_muat_identik_atomik(self):
        tx = self.w.buat_transaksi(
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "PU"}},
            nonce=0,
        )
        self.bc.tambah_transaksi(tx)
        blok, _, _, _ = self.bc.proof_of_work(self.bc.siapkan_kandidat())
        self.bc.tambah_block(blok)

        target = simpan_chain(self.data_dir, self.bc.chain)
        self.assertTrue(os.path.exists(target))
        self.assertFalse(os.path.exists(target + ".tmp"))

        chain_dimuat, info = muat_chain(
            self.data_dir, validator=self.bc.validasi_rantai, difficulty=2
        )
        self.assertTrue(info["ada_file"])
        self.assertTrue(info["valid"])
        self.assertEqual(chain_dimuat, self.bc.chain)

    def test_rantai_tidak_valid_tetap_dimuat_dan_dilaporkan(self):
        tx = self.w.buat_transaksi(
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "PU"}},
            nonce=0,
        )
        self.bc.tambah_transaksi(tx)
        blok, _, _, _ = self.bc.proof_of_work(self.bc.siapkan_kandidat())
        self.bc.tambah_block(blok)
        simpan_chain(self.data_dir, self.bc.chain)

        # Ubah isi file langsung untuk simulasi tamper pada disk
        p = path_chain(self.data_dir)
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        data[1]["transactions"][0]["isi"]["args"]["nama_instansi"] = "RUSAK"
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f)

        chain_dimuat, info = muat_chain(
            self.data_dir, validator=self.bc.validasi_rantai, difficulty=2
        )
        self.assertTrue(info["ada_file"])
        self.assertFalse(info["valid"])
        self.assertEqual(info["index_rusak"], 1)
        self.assertEqual(len(chain_dimuat), 2)
        self.assertEqual(
            chain_dimuat[1]["transactions"][0]["isi"]["args"]["nama_instansi"], "RUSAK"
        )

    def test_file_json_rusak_melaporkan_tidak_valid(self):
        os.makedirs(self.data_dir, exist_ok=True)
        with open(path_chain(self.data_dir), "w", encoding="utf-8") as f:
            f.write("{json rusak")

        chain_dimuat, info = muat_chain(
            self.data_dir, validator=self.bc.validasi_rantai, difficulty=2
        )
        self.assertTrue(info["ada_file"])
        self.assertFalse(info["valid"])
        self.assertEqual(info["index_rusak"], 0)
        self.assertEqual(chain_dimuat, [buat_genesis(2)])


if __name__ == "__main__":
    unittest.main()
