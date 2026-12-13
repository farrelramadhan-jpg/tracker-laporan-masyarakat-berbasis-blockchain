import os
import shutil
import tempfile
import time
import unittest

from node import Node
from tools.gladi_checkpoint import jalankan_gladi


class TestToolsDanGladi(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="gladi_e2e_")
        self.keys_dir = os.path.join(self.tmp_dir, "keys")
        self.db_path = os.path.join(self.tmp_dir, "gladi.db")
        self.n1 = Node(
            node_id="gladi-node1",
            http_port=0,
            p2p_port=0,
            peers=(),
            difficulty=2,
            debug=True,
            data_dir=os.path.join(self.tmp_dir, "data1"),
            host="127.0.0.1",
            interval_ping=0.2,
            timeout_pong=2.0,
            interval_reconnect=0.2,
            log_stdout=False,
        )
        hp1, pp1 = self.n1.mulai(blokir=False)
        self.url1 = "http://127.0.0.1:{}".format(hp1)

        self.n2 = Node(
            node_id="gladi-node2",
            http_port=0,
            p2p_port=0,
            peers=["127.0.0.1:{}".format(pp1)],
            difficulty=2,
            debug=True,
            data_dir=os.path.join(self.tmp_dir, "data2"),
            host="127.0.0.1",
            interval_ping=0.2,
            timeout_pong=2.0,
            interval_reconnect=0.2,
            log_stdout=False,
        )
        hp2, pp2 = self.n2.mulai(blokir=False)
        self.url2 = "http://127.0.0.1:{}".format(hp2)
        self.p2p2 = "127.0.0.1:{}".format(pp2)

        mulai = time.monotonic()
        while time.monotonic() - mulai < 5.0:
            if "gladi-node2" in self.n1.p2p.peer_terhubung():
                break
            time.sleep(0.05)

    def tearDown(self):
        self.n2.berhenti()
        self.n1.berhenti()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_gladi_cp1_sampai_cp12_dan_nonce(self):
        semua_ok, hasil = jalankan_gladi(
            self.url1, self.url2, self.p2p2, keys_dir=self.keys_dir, db_path=self.db_path
        )
        for cp, ok, alasan in hasil:
            self.assertTrue(ok, "{} gagal: {}".format(cp, alasan))
        self.assertTrue(semua_ok)


if __name__ == "__main__":
    unittest.main()
