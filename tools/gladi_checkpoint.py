"""
tools/gladi_checkpoint.py - Gladi otomatis CP1-CP12 + uji Nonce terhadap 2 node aktif.

Tidak menggantikan demo manual di browser; digunakan untuk memverifikasi seluruh
checkpoint sebelum presentasi.

Pemakaian:
  python tools/gladi_checkpoint.py --node1 http://127.0.0.1:5001 --node2 http://127.0.0.1:5002 --p2p2 127.0.0.1:6002
Kompatibel Python >= 3.8.
"""
import argparse
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from blockchain import Wallet
from contract import id_laporan
from tools.seed_demo import jalankan_seed
from tools.serang_tanpa_pow import jalankan_serangan
from tools.uji_pelanggaran import jalankan_uji_pelanggaran
from tools.uji_replay import jalankan_uji_replay
from webapp.db import ambil_laporan_db, daftar_laporan_db
from webapp.indexer import Indexer
from webapp.klien_node import KlienNode


def _tunggu_tinggi(klien, target_tinggi, timeout=6.0):
    mulai = time.monotonic()
    while time.monotonic() - mulai < timeout:
        st, info = klien.status()
        if st == 200 and info.get("tinggi", 0) >= target_tinggi:
            return True
        time.sleep(0.1)
    return False


def _kirim_dan_mine(klien, wallet, tipe, isi):
    nonce = klien.nonce(wallet.alamat)[1]["berikutnya"]
    tx = wallet.buat_transaksi(tipe, isi, nonce=nonce)
    st_t, resp_t = klien.kirim_transaksi(tx)
    if st_t != 201 or not resp_t.get("diterima"):
        return False, resp_t.get("pesan", "ditolak"), nonce, None
    st_m, resp_m = klien.mine(siarkan=True)
    if st_m != 200 or not resp_m.get("berhasil"):
        return False, resp_m.get("pesan", "mining gagal"), nonce, None
    return True, "ok", nonce, resp_m


def jalankan_gladi(node1_url, node2_url, p2p2_target, keys_dir="webapp/keys", db_path=None):
    k1 = KlienNode(node1_url)
    k2 = KlienNode(node2_url)
    temp_db = db_path is None
    if temp_db:
        fd, db_path = tempfile.mkstemp(prefix="gladi_", suffix=".db")
        os.close(fd)

    indexer = Indexer(k1, db_path)
    hasil = []

    def catat(cp, ok, alasan):
        status = "LULUS" if ok else "GAGAL"
        print("[{:5s}] {}: {}".format(status, cp, alasan))
        hasil.append((cp, ok, alasan))

    try:
        # CP1: >= 2 node aktif, genesis identik, P2P terhubung
        st1, s1 = k1.status()
        st2, s2 = k2.status()
        ok_cp1 = (
            st1 == 200
            and st2 == 200
            and s1["genesis_hash"] == s2["genesis_hash"]
            and s1["jumlah_peer_terhubung"] >= 1
        )
        catat(
            "CP1",
            ok_cp1,
            "genesis={} peer_node1={}".format(
                s1.get("genesis_hash", "-")[:16], s1.get("jumlah_peer_terhubung", 0)
            ),
        )

        # Persiapan seed (contract + petugas + 2 laporan)
        addr = jalankan_seed(node1_url, keys_dir)
        warga1 = Wallet("warga01", folder=keys_dir)
        petugas = Wallet("petugas_pu", folder=keys_dir)

        # CP2: Create -> pool -> PoW -> block
        ok_c, msg_c, nonce_c, mine_c = _kirim_dan_mine(
            k1,
            warga1,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "buat_laporan",
                "args": {
                    "judul": "Laporan Gladi CP2 Jalan Rusak",
                    "lokasi": "Jl. Soekarno Hatta Palu",
                    "kategori": "JALAN_RUSAK",
                    "deskripsi": "Permukaan aspal retak dan berlubang sepanjang 20 meter.",
                },
            },
        )
        lid = id_laporan(warga1.alamat, nonce_c)
        catat(
            "CP2",
            ok_c,
            "id={} block=#{} nonce_pow={}".format(
                lid, mine_c["index"] if mine_c else "-", mine_c["nonce"] if mine_c else "-"
            )
            if ok_c
            else msg_c,
        )

        # CP3: Read dari SQLite + nomor block
        indexer.sinkron()
        lap_db = ambil_laporan_db(db_path, lid)
        ok_cp3 = lap_db is not None and lap_db["dibuat_block"] == (mine_c["index"] if mine_c else -1)
        catat(
            "CP3",
            ok_cp3,
            "terbaca di SQLite dengan dibuat_block=#{}".format(
                lap_db["dibuat_block"] if lap_db else "-"
            ),
        )

        # CP4: Update -> block baru, riwayat lama -> baru + waktu
        ok_u, msg_u, _, mine_u = _kirim_dan_mine(
            k1,
            warga1,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_laporan",
                "args": {
                    "id_laporan": lid,
                    "judul": "Laporan Gladi CP4 Jalan Rusak Berat",
                },
            },
        )
        _, riw_resp = k1.baca_contract(addr, "riwayat_laporan", {"id_laporan": lid})
        riw = riw_resp.get("hasil", [])
        ok_cp4 = (
            ok_u
            and len(riw) >= 2
            and riw[-1]["fungsi"] == "ubah_laporan"
            and riw[-1]["perubahan"]["judul"][0] == "Laporan Gladi CP2 Jalan Rusak"
            and riw[-1]["perubahan"]["judul"][1] == "Laporan Gladi CP4 Jalan Rusak Berat"
        )
        catat(
            "CP4",
            ok_cp4,
            "block=#{} riwayat={} entri".format(mine_u["index"] if mine_u else "-", len(riw))
            if ok_cp4
            else msg_u,
        )

        # CP5: Delete (soft delete) -> hilang dari aktif, muncul di nonaktif + riwayat tetap
        ok_d, msg_d, _, mine_d = _kirim_dan_mine(
            k1,
            warga1,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "hapus_laporan",
                "args": {
                    "id_laporan": lid,
                    "alasan": "Ditarik untuk verifikasi soft delete CP5",
                },
            },
        )
        indexer.sinkron()
        aktif_ids = {l["id"] for l in daftar_laporan_db(db_path, aktif=True)}
        nonaktif_ids = {l["id"] for l in daftar_laporan_db(db_path, aktif=False)}
        ok_cp5 = ok_d and (lid not in aktif_ids) and (lid in nonaktif_ids)
        catat(
            "CP5",
            ok_cp5,
            "soft delete di block=#{}, pindah ke nonaktif".format(
                mine_d["index"] if mine_d else "-"
            )
            if ok_cp5
            else msg_d,
        )

        # CP6: Contract terdeploy (alamat) & eksekusi ubah_status oleh petugas_pu
        lap_aktif_list = daftar_laporan_db(db_path, aktif=True)
        target_cp6 = [l for l in lap_aktif_list if l["status"] == "DILAPORKAN"][0]
        ok_st, msg_st, _, mine_st = _kirim_dan_mine(
            k1,
            petugas,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {
                    "id_laporan": target_cp6["id"],
                    "status_baru": "DIVERIFIKASI",
                    "catatan": "Diverifikasi petugas PU saat gladi CP6",
                },
            },
        )
        catat(
            "CP6",
            ok_st,
            "contract={} ubah_status block=#{}".format(
                addr[:14], mine_st["index"] if mine_st else "-"
            )
            if ok_st
            else msg_st,
        )

        # CP7: Pelanggaran ditolak contract tanpa block baru
        hasil_cp7 = jalankan_uji_pelanggaran(node1_url, keys_dir)
        catat(
            "CP7",
            hasil_cp7["semua_ditolak"],
            "tinggi tetap {} -> {}".format(hasil_cp7["tinggi_awal"], hasil_cp7["tinggi_akhir"]),
        )

        # CP8: Validasi chain normal -> VALID
        _, val8 = k1.validate()
        catat("CP8", bool(val8.get("valid")), "tinggi={} block".format(val8.get("tinggi")))

        # CP9: Tamper block #1 -> TIDAK VALID index=1 -> resolve memulihkan
        tinggi_n1 = k1.status()[1]["tinggi"]
        _tunggu_tinggi(k2, tinggi_n1, timeout=5.0)
        k1.tamper(1)
        _, val9_rusak = k1.validate()
        k1.resolve()
        _, val9_pulih = k1.validate()
        ok_cp9 = (
            (not val9_rusak.get("valid"))
            and val9_rusak.get("index_rusak") == 1
            and bool(val9_pulih.get("valid"))
        )
        catat(
            "CP9",
            ok_cp9,
            "tamper terdeteksi di block #{} lalu pulih via resolve".format(
                val9_rusak.get("index_rusak")
            ),
        )

        # CP10: Kosongkan DB -> rebuild -> checksum sama
        indexer.sinkron()
        cs_sebelum = indexer.checksum_tampilan()
        indexer.kosongkan_db()
        rb = indexer.rebuild_dari_chain()
        ok_cp10 = bool(rb.get("berhasil")) and rb.get("checksum") == cs_sebelum
        catat("CP10", ok_cp10, "checksum sebelum == sesudah ({})".format(cs_sebelum[:16]))

        # CP11: Sinkronisasi node2 dengan node1 via socket
        tinggi_n1 = k1.status()[1]["tinggi"]
        terkejar = _tunggu_tinggi(k2, tinggi_n1, timeout=6.0)
        l1 = k1.ledger()[1]
        l2 = k2.ledger()[1]
        ok_cp11 = terkejar and l1["tinggi"] == l2["tinggi"] and l1["hash_ujung"] == l2["hash_ujung"]
        catat(
            "CP11",
            ok_cp11,
            "node1={} block, node2={} block, hash ujung cocok={}".format(
                l1["tinggi"], l2["tinggi"], l1["hash_ujung"] == l2["hash_ujung"]
            ),
        )

        # CP12: Serangan block tanpa PoW via P2P socket ke node2
        hasil_cp12 = jalankan_serangan(p2p2_target)
        catat(
            "CP12",
            hasil_cp12["semua_ditolak"],
            "3 serangan ditolak, tinggi tetap {}".format(hasil_cp12["tinggi_akhir"]),
        )

        # Tambahan Masukan Dosen: Uji Nonce (replay & lompat)
        hasil_nonce = jalankan_uji_replay(node1_url, keys_dir)
        catat(
            "NONCE",
            hasil_nonce["semua_ditolak"],
            "replay & nonce melompat ditolak",
        )
    finally:
        if temp_db and os.path.exists(db_path):
            try:
                os.remove(db_path)
            except OSError:
                pass

    semua_ok = all(ok for _, ok, _ in hasil)
    print("=" * 60)
    print(
        "RINGKASAN GLADI: {}/{} LULUS".format(
            sum(1 for _, ok, _ in hasil if ok), len(hasil)
        )
    )
    return semua_ok, hasil


def main():
    ap = argparse.ArgumentParser(description="Gladi checkpoint CP1-CP12 PB2")
    ap.add_argument("--node1", default="http://127.0.0.1:5001")
    ap.add_argument("--node2", default="http://127.0.0.1:5002")
    ap.add_argument("--p2p2", default="127.0.0.1:6002")
    ap.add_argument("--keys-dir", default="webapp/keys")
    a = ap.parse_args()
    semua_ok, _ = jalankan_gladi(a.node1, a.node2, a.p2p2, a.keys_dir)
    if not semua_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
