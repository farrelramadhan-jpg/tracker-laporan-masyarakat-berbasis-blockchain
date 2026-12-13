"""
tools/uji_pelanggaran.py - Bukti CP7: kirim transaksi pelanggar R3/R4/R5 LANGSUNG ke HTTP node.

Membypass antarmuka web Flask sepenuhnya untuk membuktikan aturan domain ditegakkan
oleh smart contract di node, bukan oleh controller web.

Pemakaian:
  python tools/uji_pelanggaran.py --node http://127.0.0.1:5001
Kompatibel Python >= 3.8.
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from blockchain import Wallet
from webapp.klien_node import KlienNode


def jalankan_uji_pelanggaran(node_url, keys_dir="webapp/keys"):
    klien = KlienNode(node_url)
    st_s, info_s = klien.status()
    if st_s != 200:
        raise RuntimeError("Node {} tidak terjangkau: {}".format(node_url, info_s))
    tinggi_awal = info_s["tinggi"]

    _, c_resp = klien.contracts()
    kontrak_list = [c for c in c_resp.get("contracts", []) if c.get("nama") == "KontrakLaporan"]
    if not kontrak_list:
        raise RuntimeError("Contract belum dideploy. Jalankan tools/seed_demo.py lebih dulu.")
    addr = kontrak_list[0]["alamat"]

    _, lap_resp = klien.baca_contract(addr, "daftar_laporan", {"termasuk_nonaktif": False})
    lap_aktif = lap_resp.get("hasil", [])
    if not lap_aktif:
        raise RuntimeError("Belum ada laporan aktif untuk diuji.")

    warga1 = Wallet("warga01", folder=keys_dir)
    warga2 = Wallet("warga02", folder=keys_dir)
    petugas = Wallet("petugas_pu", folder=keys_dir)

    # Pilih laporan milik warga01 bila ada, selain itu laporan aktif pertama
    target_lap = None
    for l in lap_aktif:
        if l["pelapor"] == warga1.alamat and l["status"] == "DILAPORKAN":
            target_lap = l
            break
    if target_lap is None:
        target_lap = lap_aktif[0]
    lid = target_lap["id"]
    bukan_pelapor = warga2 if target_lap["pelapor"] != warga2.alamat else warga1
    pelapor_asli = warga1 if target_lap["pelapor"] == warga1.alamat else warga2

    kasus = [
        (
            "R3 — Bukan pelapor mengubah laporan",
            bukan_pelapor,
            {
                "alamat_contract": addr,
                "fungsi": "ubah_laporan",
                "args": {"id_laporan": lid, "judul": "Judul dibajak langsung lewat HTTP"},
            },
        ),
        (
            "R4 — Warga biasa mencoba ubah status",
            pelapor_asli,
            {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {"id_laporan": lid, "status_baru": "DIVERIFIKASI", "catatan": "Bypass web"},
            },
        ),
        (
            "R4 — Petugas melompat langsung ke SELESAI",
            petugas,
            {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {"id_laporan": lid, "status_baru": "SELESAI", "catatan": "Lompat status"},
            },
        ),
        (
            "R5 — Bukan pelapor menghapus laporan",
            bukan_pelapor,
            {
                "alamat_contract": addr,
                "fungsi": "hapus_laporan",
                "args": {"id_laporan": lid, "alasan": "Mencoba hapus laporan orang lain"},
            },
        ),
        (
            "R5 — Pelapor menghapus dengan alasan < 5 karakter",
            pelapor_asli,
            {
                "alamat_contract": addr,
                "fungsi": "hapus_laporan",
                "args": {"id_laporan": lid, "alasan": "abc"},
            },
        ),
    ]

    semua_ditolak = True
    hasil_detail = []
    for label, wallet, isi in kasus:
        nonce = klien.nonce(wallet.alamat)[1]["berikutnya"]
        tx = wallet.buat_transaksi("CALL_CONTRACT", isi, nonce=nonce)
        st, resp = klien.kirim_transaksi(tx)
        ditolak = st == 400 and not resp.get("diterima") and "DITOLAK CONTRACT:" in resp.get("pesan", "")
        print("[CP7] {} -> HTTP {}: {}".format(label, st, resp.get("pesan")))
        if not ditolak:
            semua_ditolak = False
        hasil_detail.append((label, ditolak, resp.get("pesan")))

    tinggi_akhir = klien.status()[1]["tinggi"]
    print(
        "[CP7] Tinggi rantai: awal={} -> akhir={} ({})".format(
            tinggi_awal,
            tinggi_akhir,
            "TIDAK BERUBAH" if tinggi_awal == tinggi_akhir else "BERUBAH!",
        )
    )
    return {
        "semua_ditolak": semua_ditolak and tinggi_awal == tinggi_akhir,
        "tinggi_awal": tinggi_awal,
        "tinggi_akhir": tinggi_akhir,
        "detail": hasil_detail,
    }


def main():
    ap = argparse.ArgumentParser(description="Uji pelanggaran aturan domain langsung ke node (CP7)")
    ap.add_argument("--node", default="http://127.0.0.1:5001", help="URL HTTP node")
    ap.add_argument("--keys-dir", default="webapp/keys", help="Folder wallet demo")
    a = ap.parse_args()
    hasil = jalankan_uji_pelanggaran(a.node, a.keys_dir)
    if not hasil["semua_ditolak"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
