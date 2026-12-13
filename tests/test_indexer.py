import os
import shutil
import tempfile
import unittest

from node import Node, http_json
from tools.seed_demo import jalankan_seed
from webapp.app import buat_app
from webapp.db import daftar_laporan_db


class TestIndexerDanWeb(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="webapp_test_")
        self.data_node = os.path.join(self.tmp_dir, "node_data")
        self.db_path = os.path.join(self.tmp_dir, "app.db")
        self.keys_dir = os.path.join(self.tmp_dir, "keys")

        self.node = Node(
            node_id="node-web-test",
            http_port=0,
            p2p_port=0,
            peers=(),
            difficulty=2,
            debug=True,
            data_dir=self.data_node,
            host="127.0.0.1",
            log_stdout=False,
        )
        hp, _ = self.node.mulai(blokir=False)
        self.node_url = "http://127.0.0.1:{}".format(hp)

        self.app = buat_app(
            {
                "NODE_URL": self.node_url,
                "NODE_URLS_PANTAU": [self.node_url, "http://127.0.0.1:59999"],
                "DB_PATH": self.db_path,
                "KEYS_DIR": self.keys_dir,
                "FLASK_SECRET": "test-secret",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.node.berhenti()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _pilih_identitas(self, nama):
        resp = self.client.post(
            "/identitas", data={"identitas": nama}, follow_redirects=True
        )
        self.assertEqual(resp.status_code, 200)

    def test_seed_idempoten_dan_rebuild_checksum_dan_tamper(self):
        # Seed pertama
        addr1 = jalankan_seed(self.node_url, self.keys_dir)
        tinggi_awal = http_json("GET", self.node_url + "/status")[1]["tinggi"]
        # Seed kedua (idempoten, tidak menambah block baru)
        addr2 = jalankan_seed(self.node_url, self.keys_dir)
        self.assertEqual(addr1, addr2)
        self.assertEqual(http_json("GET", self.node_url + "/status")[1]["tinggi"], tinggi_awal)

        # Sinkronkan indexer ke SQLite
        hasil_s = self.app.indexer.sinkron()
        self.assertTrue(hasil_s["berhasil"])
        self.assertEqual(len(daftar_laporan_db(self.db_path, aktif=True)), 2)

        # CP10: kosongkan DB -> daftar kosong -> rebuild -> checksum identik
        checksum_sebelum = self.app.indexer.checksum_tampilan()
        self.app.indexer.kosongkan_db()
        self.assertEqual(len(daftar_laporan_db(self.db_path, aktif=True)), 0)
        self.assertNotEqual(self.app.indexer.checksum_tampilan(), checksum_sebelum)

        hasil_rb = self.app.indexer.rebuild_dari_chain()
        self.assertTrue(hasil_rb["berhasil"])
        self.assertEqual(hasil_rb["checksum"], checksum_sebelum)
        self.assertEqual(len(daftar_laporan_db(self.db_path, aktif=True)), 2)

        # Chain tidak valid -> rebuild ditolak dengan index_rusak, DB tidak berubah
        http_json("POST", self.node_url + "/debug/tamper", {"index": 1})
        hasil_tolak = self.app.indexer.rebuild_dari_chain()
        self.assertFalse(hasil_tolak["berhasil"])
        self.assertEqual(hasil_tolak["index_rusak"], 1)
        self.assertEqual(self.app.indexer.checksum_tampilan(), checksum_sebelum)

    def test_alur_crud_web_pelanggaran_dan_halaman_integritas_jaringan(self):
        jalankan_seed(self.node_url, self.keys_dir)
        self.app.indexer.sinkron()

        # Beranda & daftar aktif
        self.assertEqual(self.client.get("/").status_code, 200)
        resp_list = self.client.get("/laporan")
        self.assertEqual(resp_list.status_code, 200)
        self.assertIn(b"Jalan rusak berlubang di Jl. Maleo", resp_list.data)

        # Create oleh warga01
        self._pilih_identitas("warga01")
        resp_create = self.client.post(
            "/laporan/baru",
            data={
                "judul": "Drainase tersumbat depan sekolah",
                "lokasi": "Jl. Sudirman No 10",
                "kategori": "DRAINASE",
                "deskripsi": "Air hujan meluap ke jalan karena saluran tertutup sampah.",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp_create.status_code, 200)
        self.assertIn(b"Tercatat di block #", resp_create.data)
        self.assertIn(b"nonce PoW", resp_create.data)
        self.assertIn(b"nonce transaksi", resp_create.data)

        laporan_aktif = daftar_laporan_db(self.db_path, aktif=True)
        lap_baru = [l for l in laporan_aktif if "Drainase tersumbat" in l["judul"]][0]
        lid = lap_baru["id"]

        # Update oleh warga01
        resp_ubah = self.client.post(
            "/laporan/{}/ubah".format(lid),
            data={
                "judul": "Drainase tersumbat parah depan sekolah",
                "lokasi": lap_baru["lokasi"],
                "kategori": lap_baru["kategori"],
                "deskripsi": lap_baru["deskripsi"],
            },
            follow_redirects=True,
        )
        self.assertEqual(resp_ubah.status_code, 200)
        self.assertIn(b"Drainase tersumbat parah depan sekolah", resp_ubah.data)
        self.assertIn(b"ubah_laporan", resp_ubah.data)

        # Pelanggaran CP7 lewat browser: warga02 mencoba ubah laporan warga01
        tinggi_sebelum = http_json("GET", self.node_url + "/status")[1]["tinggi"]
        self._pilih_identitas("warga02")
        resp_langgar = self.client.post(
            "/laporan/{}/ubah".format(lid),
            data={
                "judul": "Judul dibajak warga lain",
                "lokasi": lap_baru["lokasi"],
                "kategori": lap_baru["kategori"],
                "deskripsi": lap_baru["deskripsi"],
            },
            follow_redirects=True,
        )
        self.assertEqual(resp_langgar.status_code, 200)
        self.assertIn(b"DITOLAK CONTRACT:", resp_langgar.data)
        self.assertEqual(
            http_json("GET", self.node_url + "/status")[1]["tinggi"], tinggi_sebelum
        )

        # Soft delete oleh warga01
        self._pilih_identitas("warga01")
        resp_hapus = self.client.post(
            "/laporan/{}/hapus".format(lid),
            data={"alasan": "Saluran sudah dibersihkan gotong royong"},
            follow_redirects=True,
        )
        self.assertEqual(resp_hapus.status_code, 200)
        self.assertIn(b"Saluran sudah dibersihkan gotong royong", resp_hapus.data)

        # Halaman Integritas (T9)
        resp_int = self.client.get("/integritas")
        self.assertEqual(resp_int.status_code, 200)
        self.assertIn(b"VALID", resp_int.data)
        self.assertEqual(
            self.client.post("/integritas/kosongkan", follow_redirects=True).status_code, 200
        )
        resp_rb = self.client.post("/integritas/rebuild", follow_redirects=True)
        self.assertEqual(resp_rb.status_code, 200)
        self.assertIn(b"IDENTIK DENGAN SEBELUM DIKOSONGKAN", resp_rb.data)

        # Halaman Jaringan (T9): node mati tampil "tidak terjangkau", cek nonce & PoW jalan
        w_addr = self.app.wallets["warga01"].alamat
        resp_jar = self.client.get(
            "/jaringan?cek_alamat={}&cek_block=1".format(w_addr)
        )
        self.assertEqual(resp_jar.status_code, 200)
        self.assertIn(b"tidak terjangkau", resp_jar.data)
        self.assertIn(b"Nonce Transaksi Berikutnya", resp_jar.data)
        self.assertIn(b"Target PoW: True", resp_jar.data)


if __name__ == "__main__":
    unittest.main()
