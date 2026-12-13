import socket
import struct
import threading
import time
import unittest

from p2p import JaringanP2P, MAKS_PAYLOAD_BYTES, buat_pesan, kirim_pesan, terima_pesan


class PenanganPalsu:
    def __init__(self, genesis_hash="gen-abc", difficulty=4, tinggi=1):
        self.genesis_hash = genesis_hash
        self.difficulty = difficulty
        self.tinggi = tinggi
        self.hash_ujung = genesis_hash
        self.pesan_diterima = []
        self.hello_diterima = []
        self.chain_mock = [{"index": 0, "hash": genesis_hash}]

    def info_lokal(self):
        return {
            "genesis_hash": self.genesis_hash,
            "difficulty": self.difficulty,
            "tinggi": self.tinggi,
            "hash_ujung": self.hash_ujung,
        }

    def saat_hello(self, peer_id, data, koneksi):
        self.hello_diterima.append((peer_id, data))

    def tangani_pesan(self, peer_id, pesan, koneksi):
        self.pesan_diterima.append((peer_id, pesan))
        if pesan.get("tipe") == "GET_CHAIN":
            balasan = buat_pesan(
                "CHAIN",
                {"chain": self.chain_mock},
                balasan_untuk=pesan.get("id_pesan"),
            )
            koneksi.kirim(balasan)


def _tunggu(kondisi, batas_detik=5.0, interval=0.05):
    mulai = time.monotonic()
    while time.monotonic() - mulai < batas_detik:
        if kondisi():
            return True
        time.sleep(interval)
    return False


class TestP2P(unittest.TestCase):
    def setUp(self):
        self.jaringan = []

    def tearDown(self):
        for j in self.jaringan:
            try:
                j.berhenti()
            except Exception:
                pass

    def _buat_node(self, node_id, port=0, peers=(), penangan=None, **kwargs):
        p = penangan or PenanganPalsu()
        j = JaringanP2P(
            node_id=node_id,
            port=port,
            peers=peers,
            alamat_iklan="127.0.0.1:{}".format(port),
            penangan=p,
            host="127.0.0.1",
            interval_ping=kwargs.get("interval_ping", 0.2),
            timeout_pong=kwargs.get("timeout_pong", 1.5),
            interval_reconnect=kwargs.get("interval_reconnect", 0.2),
        )
        self.jaringan.append(j)
        return j, p

    def test_framing_pesan_besar_dan_batas_10mb_dan_json_rusak(self):
        s1, s2 = socket.socketpair()
        try:
            # > 64 KB utuh
            teks_besar = "X" * 100000
            pesan = buat_pesan("TX", {"muatan": teks_besar})
            hasil_baca = []

            def baca():
                hasil_baca.append(terima_pesan(s2))

            t = threading.Thread(target=baca)
            t.start()
            kirim_pesan(s1, pesan)
            t.join(timeout=3.0)
            self.assertEqual(len(hasil_baca), 1)
            self.assertEqual(hasil_baca[0]["data"]["muatan"], teks_besar)

            # > 10 MB ditolak saat kirim
            with self.assertRaises(ValueError):
                kirim_pesan(s1, buat_pesan("TX", {"muatan": "A" * (MAKS_PAYLOAD_BYTES + 10)}))

            # > 10 MB ditolak saat terima
            s1.sendall(struct.pack(">I", MAKS_PAYLOAD_BYTES + 1))
            with self.assertRaises(ValueError):
                terima_pesan(s2)

            # JSON rusak ditolak saat terima
            rusak = b"{bukan json"
            s1.sendall(struct.pack(">I", len(rusak)) + rusak)
            with self.assertRaises(ValueError):
                terima_pesan(s2)
        finally:
            s1.close()
            s2.close()

    def test_hello_ping_siarkan_dan_minta_get_chain(self):
        j1, p1 = self._buat_node("node-a")
        port1 = j1.mulai()
        j2, p2 = self._buat_node("node-b", peers=["127.0.0.1:{}".format(port1)])
        j2.mulai()

        self.assertTrue(_tunggu(lambda: "node-b" in j1.peer_terhubung() and "node-a" in j2.peer_terhubung()))

        # PING/PONG mengisi latensi
        def latensi_terisi():
            for e in j1.ringkasan_koneksi():
                if e["node_id"] == "node-b" and e["latensi_ms"] is not None:
                    return True
            return False

        self.assertTrue(_tunggu(latensi_terisi, batas_detik=3.0))

        # siarkan diterima
        terkirim = j1.siarkan("TX", {"contoh": 123})
        self.assertEqual(terkirim, 1)
        self.assertTrue(_tunggu(lambda: any(m["tipe"] == "TX" for _, m in p2.pesan_diterima)))

        # minta GET_CHAIN berbalas CHAIN
        balasan = j2.minta("node-a", "GET_CHAIN", {}, timeout=3.0)
        self.assertIsNotNone(balasan)
        self.assertEqual(balasan["tipe"], "CHAIN")
        self.assertEqual(balasan["data"]["chain"], p1.chain_mock)

    def test_genesis_berbeda_ditolak(self):
        j1, _ = self._buat_node("node-a", penangan=PenanganPalsu(genesis_hash="gen-1"))
        port1 = j1.mulai()
        j2, _ = self._buat_node(
            "node-b",
            peers=["127.0.0.1:{}".format(port1)],
            penangan=PenanganPalsu(genesis_hash="gen-2"),
        )
        j2.mulai()
        time.sleep(0.5)
        self.assertEqual(j1.peer_terhubung(), [])
        self.assertEqual(j2.peer_terhubung(), [])

    def test_putus_dan_reconnect_otomatis(self):
        j1, _ = self._buat_node("node-a")
        port1 = j1.mulai()
        j2, _ = self._buat_node("node-b", peers=["127.0.0.1:{}".format(port1)])
        j2.mulai()

        self.assertTrue(_tunggu(lambda: "node-a" in j2.peer_terhubung()))

        # Matikan node-a -> node-b melihat status TERPUTUS
        j1.berhenti()
        self.assertTrue(
            _tunggu(
                lambda: any(
                    e["node_id"] == "node-a" and e["status"] == "TERPUTUS"
                    for e in j2.ringkasan_koneksi()
                ),
                batas_detik=3.0,
            )
        )

        # Nyalakan lagi node-a pada port yang sama -> node-b reconnect otomatis
        j1_baru, _ = self._buat_node("node-a", port=port1)
        j1_baru.mulai()
        self.assertTrue(_tunggu(lambda: "node-a" in j2.peer_terhubung(), batas_detik=4.0))

    def test_dedup_koneksi_ganda(self):
        j1, _ = self._buat_node("node-a")
        port1 = j1.mulai()
        j2, _ = self._buat_node("node-b", peers=["127.0.0.1:{}".format(port1)])
        port2 = j2.mulai()

        # Tambahkan juga peer sebaliknya agar kedua sisi saling dial
        j1.peers_konfig.append("127.0.0.1:{}".format(port2))
        j1._coba_hubung_peer("127.0.0.1:{}".format(port2))

        self.assertTrue(_tunggu(lambda: "node-b" in j1.peer_terhubung() and "node-a" in j2.peer_terhubung()))
        time.sleep(0.4)
        self.assertEqual(len(j1.peer_terhubung()), 1)
        self.assertEqual(len(j2.peer_terhubung()), 1)
        aktif_j1 = [e for e in j1.ringkasan_koneksi() if e["status"] == "TERHUBUNG"]
        aktif_j2 = [e for e in j2.ringkasan_koneksi() if e["status"] == "TERHUBUNG"]
        self.assertEqual(len(aktif_j1), 1)
        self.assertEqual(len(aktif_j2), 1)

    def test_json_rusak_dari_peer_tidak_menjatuhkan_node(self):
        j1, _ = self._buat_node("node-a")
        port1 = j1.mulai()
        s = socket.create_connection(("127.0.0.1", port1), timeout=2.0)
        try:
            sampah = b"bukan-json"
            s.sendall(struct.pack(">I", len(sampah)) + sampah)
        finally:
            s.close()
        time.sleep(0.2)
        # Node tetap melayani koneksi sah setelahnya
        j2, _ = self._buat_node("node-b", peers=["127.0.0.1:{}".format(port1)])
        j2.mulai()
        self.assertTrue(_tunggu(lambda: "node-b" in j1.peer_terhubung()))


if __name__ == "__main__":
    unittest.main()
