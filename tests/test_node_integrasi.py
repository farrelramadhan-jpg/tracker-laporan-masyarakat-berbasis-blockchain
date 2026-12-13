import os
import shutil
import tempfile
import time
import unittest

from blockchain import Wallet
from contract import alamat_contract
from node import Node, http_json


def _tunggu(kondisi, batas_detik=6.0, interval=0.05):
    mulai = time.monotonic()
    while time.monotonic() - mulai < batas_detik:
        if kondisi():
            return True
        time.sleep(interval)
    return False


class TestNodeIntegrasi(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="node_int_")
        self.keys_dir = os.path.join(self.tmp_dir, "keys")
        self.data_a = os.path.join(self.tmp_dir, "data_a")
        self.data_b = os.path.join(self.tmp_dir, "data_b")
        self.admin = Wallet("admin", folder=self.keys_dir)
        self.warga = Wallet("warga01", folder=self.keys_dir)
        self.nodes = []

    def tearDown(self):
        for n in self.nodes:
            try:
                n.berhenti()
            except Exception:
                pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _mulai_node(self, node_id, data_dir, peers=(), http_port=0, p2p_port=0):
        n = Node(
            node_id=node_id,
            http_port=http_port,
            p2p_port=p2p_port,
            peers=peers,
            difficulty=2,
            debug=True,
            data_dir=data_dir,
            host="127.0.0.1",
            interval_ping=0.2,
            timeout_pong=2.0,
            interval_reconnect=0.2,
            log_stdout=False,
        )
        hp, pp = n.mulai(blokir=False)
        self.nodes.append(n)
        return n, "http://127.0.0.1:{}".format(hp), pp

    def test_integrasi_dua_node_penuh(self):
        node_a, url_a, p2p_a = self._mulai_node("node-a", self.data_a)
        node_b, url_b, p2p_b = self._mulai_node(
            "node-b", self.data_b, peers=["127.0.0.1:{}".format(p2p_a)]
        )

        # Tunggu kedua node saling terhubung via socket
        self.assertTrue(
            _tunggu(
                lambda: "node-b" in node_a.p2p.peer_terhubung()
                and "node-a" in node_b.p2p.peer_terhubung()
            )
        )

        # Endpoint lama PB1 sudah dihapus
        st_old, _ = http_json("POST", url_a + "/blocks/receive", {"block": {}})
        self.assertEqual(st_old, 404)
        st_reg, _ = http_json("POST", url_a + "/peers/register", {"peers": []})
        self.assertEqual(st_reg, 404)

        # /mine dengan pool kosong -> 400
        st_empty, resp_empty = http_json("POST", url_a + "/mine", {})
        self.assertEqual(st_empty, 400)
        self.assertFalse(resp_empty["berhasil"])
        self.assertEqual(resp_empty["pesan"], "pool kosong")

        # 1. Kirim tx deploy ke Node A -> muncul di pool Node B
        tx_dep = self.admin.buat_transaksi(
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "Dinas PU Palu"}},
            nonce=0,
        )
        st, resp = http_json("POST", url_a + "/transactions/new", {"transaction": tx_dep})
        self.assertEqual(st, 201)
        self.assertTrue(resp["diterima"])

        self.assertTrue(
            _tunggu(lambda: http_json("GET", url_b + "/pool")[1]["jumlah"] == 1)
        )

        # 2. Tambang di A -> B menerima block & tinggi sama
        st_m, resp_m = http_json("POST", url_a + "/mine", {"siarkan": True})
        self.assertEqual(st_m, 200)
        self.assertTrue(resp_m["berhasil"])
        self.assertEqual(resp_m["index"], 1)

        self.assertTrue(
            _tunggu(lambda: http_json("GET", url_b + "/status")[1]["tinggi"] == 2)
        )

        # 3. Cek /ledger keduanya sinkron=True
        self.assertTrue(
            _tunggu(
                lambda: http_json("GET", url_a + "/ledger")[1]["sinkron"]
                and http_json("GET", url_b + "/ledger")[1]["sinkron"]
            )
        )

        # Cek endpoint GET lain: /contracts, /baca, /blocks/1/pow, /nonce, /connections
        addr = alamat_contract(self.admin.alamat, 0)
        _, c_list = http_json("GET", url_b + "/contracts")
        self.assertEqual(c_list["jumlah"], 1)
        self.assertEqual(c_list["contracts"][0]["alamat"], addr)

        st_baca, resp_baca = http_json(
            "GET", url_b + "/contracts/{}/baca?fungsi=info_contract".format(addr)
        )
        self.assertEqual(st_baca, 200)
        self.assertEqual(resp_baca["hasil"]["nama_instansi"], "Dinas PU Palu")

        st_pow, resp_pow = http_json("GET", url_a + "/blocks/1/pow")
        self.assertEqual(st_pow, 200)
        self.assertTrue(resp_pow["memenuhi_target"])
        self.assertTrue(resp_pow["cocok"])

        st_n, resp_n = http_json("GET", url_a + "/nonce/" + self.admin.alamat)
        self.assertEqual(st_n, 200)
        self.assertEqual(resp_n["terkonfirmasi"], 1)
        self.assertEqual(resp_n["berikutnya"], 1)

        # 4. Transaksi pelanggar contract -> 400 tanpa block baru, tercatat di /rejections
        tx_ilegal = self.warga.buat_transaksi(
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "daftar_petugas",
                "args": {"alamat": self.warga.alamat, "nama": "Ilegal"},
            },
            nonce=0,
        )
        st_il, resp_il = http_json("POST", url_a + "/transactions/new", {"transaction": tx_ilegal})
        self.assertEqual(st_il, 400)
        self.assertFalse(resp_il["diterima"])
        self.assertIn("DITOLAK CONTRACT:", resp_il["pesan"])
        self.assertEqual(http_json("GET", url_a + "/status")[1]["tinggi"], 2)
        _, rej = http_json("GET", url_a + "/rejections")
        self.assertGreaterEqual(rej["jumlah"], 1)

        # 5. Node B dimatikan, Node A menambang 2 block, Node B nyala lagi dari file -> menyusul otomatis
        node_b.berhenti()
        self.nodes.remove(node_b)

        for i in range(2):
            nonce_w = http_json("GET", url_a + "/nonce/" + self.warga.alamat)[1]["berikutnya"]
            tx_lap = self.warga.buat_transaksi(
                "CALL_CONTRACT",
                {
                    "alamat_contract": addr,
                    "fungsi": "buat_laporan",
                    "args": {
                        "judul": "Laporan jalan rusak ke-{}".format(i + 1),
                        "lokasi": "Jl. Maleo Sektor {}".format(i + 1),
                        "kategori": "JALAN_RUSAK",
                        "deskripsi": "Kerusakan cukup berat memerlukan perbaikan segera.",
                    },
                },
                nonce=nonce_w,
            )
            self.assertEqual(
                http_json("POST", url_a + "/transactions/new", {"transaction": tx_lap})[0],
                201,
            )
            self.assertEqual(http_json("POST", url_a + "/mine", {"siarkan": True})[0], 200)

        self.assertEqual(http_json("GET", url_a + "/status")[1]["tinggi"], 4)

        node_b2, url_b2, _ = self._mulai_node(
            "node-b",
            self.data_b,
            peers=["127.0.0.1:{}".format(p2p_a)],
            p2p_port=p2p_b,
        )
        self.assertTrue(
            _tunggu(lambda: http_json("GET", url_b2 + "/status")[1]["tinggi"] == 4, batas_detik=6.0)
        )
        self.assertTrue(http_json("GET", url_b2 + "/validate")[1]["valid"])

        # 6. /debug/tamper di Node A -> /validate melaporkan index 1 -> POST /resolve memulihkan
        st_t, _ = http_json("POST", url_a + "/debug/tamper", {"index": 1})
        self.assertEqual(st_t, 200)
        val_rusak = http_json("GET", url_a + "/validate")[1]
        self.assertFalse(val_rusak["valid"])
        self.assertEqual(val_rusak["index_rusak"], 1)

        st_res, resp_res = http_json("POST", url_a + "/resolve", {})
        self.assertEqual(st_res, 200)
        self.assertTrue(resp_res["diganti"])
        val_pulih = http_json("GET", url_a + "/validate")[1]
        self.assertTrue(val_pulih["valid"])


if __name__ == "__main__":
    unittest.main()
