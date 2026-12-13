"""
tools/seed_demo.py - Menyiapkan data awal demo secara idempoten.

Membuat wallet demo (admin, petugas_pu, warga01, warga02), men-deploy KontrakLaporan,
mendaftarkan petugas_pu, dan membuat 2 laporan contoh bila belum ada.
Kompatibel Python >= 3.8.
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from blockchain import Wallet
from contract import alamat_contract, id_laporan
from webapp.klien_node import KlienNode


def _kirim_dan_tambang(klien, wallet, tipe, isi):
    st_n, info_n = klien.nonce(wallet.alamat)
    if st_n != 200:
        raise RuntimeError("Gagal ambil nonce: {}".format(info_n))
    nonce = info_n["berikutnya"]
    tx = wallet.buat_transaksi(tipe, isi, nonce=nonce)
    st_t, resp_t = klien.kirim_transaksi(tx)
    if st_t != 201 or not resp_t.get("diterima"):
        raise RuntimeError("Transaksi ditolak ({}): {}".format(st_t, resp_t))
    st_m, resp_m = klien.mine(siarkan=True)
    if st_m != 200 or not resp_m.get("berhasil"):
        raise RuntimeError("Mining gagal ({}): {}".format(st_m, resp_m))
    return nonce, resp_m


def jalankan_seed(node_url, keys_dir="webapp/keys"):
    klien = KlienNode(node_url)
    st, info = klien.status()
    if st != 200:
        raise RuntimeError("Node {} tidak terjangkau: {}".format(node_url, info))

    admin = Wallet("admin", folder=keys_dir)
    petugas = Wallet("petugas_pu", folder=keys_dir)
    warga1 = Wallet("warga01", folder=keys_dir)
    warga2 = Wallet("warga02", folder=keys_dir)

    print("Wallet demo (folder: {}):".format(keys_dir))
    for w in (admin, petugas, warga1, warga2):
        print("  {:12s} : {}".format(w.nama, w.alamat))

    # 1. Cek / deploy KontrakLaporan
    _, c_resp = klien.contracts()
    kontrak_list = [
        c for c in c_resp.get("contracts", []) if c.get("nama") == "KontrakLaporan"
    ]
    if kontrak_list:
        addr = kontrak_list[0]["alamat"]
        print("[LEWATI] Contract sudah ada di {}".format(addr))
    else:
        nonce_d, hasil_m = _kirim_dan_tambang(
            klien,
            admin,
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "Dinas PU Kota Palu"}},
        )
        addr = alamat_contract(admin.alamat, nonce_d)
        print(
            "[OK] Contract dideploy alamat={} pada block #{} (nonce PoW={})".format(
                addr, hasil_m["index"], hasil_m["nonce"]
            )
        )

    # 2. Cek / daftar petugas_pu
    _, info_c = klien.baca_contract(addr, "info_contract")
    petugas_map = info_c.get("hasil", {}).get("petugas", {})
    if petugas.alamat in petugas_map:
        print("[LEWATI] Petugas petugas_pu sudah terdaftar")
    else:
        _, hasil_m = _kirim_dan_tambang(
            klien,
            admin,
            "CALL_CONTRACT",
            {
                "alamat_contract": addr,
                "fungsi": "daftar_petugas",
                "args": {"alamat": petugas.alamat, "nama": "Petugas Dinas PU"},
            },
        )
        print("[OK] Petugas petugas_pu didaftarkan pada block #{}".format(hasil_m["index"]))

    # 3. Cek / buat 2 laporan contoh
    _, lap_resp = klien.baca_contract(addr, "daftar_laporan", {"termasuk_nonaktif": True})
    lap_list = lap_resp.get("hasil", [])
    contoh = [
        (
            warga1,
            {
                "judul": "Jalan rusak berlubang di Jl. Maleo",
                "lokasi": "Jl. Maleo dekat Pasar Masomba",
                "kategori": "JALAN_RUSAK",
                "deskripsi": "Lubang besar sekitar 1 meter di badan jalan sangat membahayakan pengendara motor.",
            },
        ),
        (
            warga2,
            {
                "judul": "Lampu jalan padam di Sektor 1",
                "lokasi": "Jl. Sam Ratulangi RT 02",
                "kategori": "LAMPU_JALAN",
                "deskripsi": "Tiga tiang lampu penerangan jalan mati total sejak tiga malam terakhir.",
            },
        ),
    ]

    if len(lap_list) >= 2:
        print("[LEWATI] Sudah ada {} laporan di chain".format(len(lap_list)))
    else:
        mulai_idx = len(lap_list)
        for wallet_p, args in contoh[mulai_idx:]:
            nonce_l, hasil_m = _kirim_dan_tambang(
                klien,
                wallet_p,
                "CALL_CONTRACT",
                {"alamat_contract": addr, "fungsi": "buat_laporan", "args": args},
            )
            lid = id_laporan(wallet_p.alamat, nonce_l)
            print(
                "[OK] Laporan {} dibuat oleh {} pada block #{}".format(
                    lid, wallet_p.nama, hasil_m["index"]
                )
            )

    return addr


def main():
    ap = argparse.ArgumentParser(description="Seed data demo PB2 (idempoten)")
    ap.add_argument("--node", default="http://127.0.0.1:5001", help="URL HTTP node")
    ap.add_argument("--keys-dir", default="webapp/keys", help="Folder wallet demo")
    a = ap.parse_args()
    jalankan_seed(a.node, a.keys_dir)


if __name__ == "__main__":
    main()
