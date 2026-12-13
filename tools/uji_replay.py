"""
tools/uji_replay.py - Demo mekanisme Nonce Transaksi: kirim ulang tx lama (replay) & nonce melompat.

Pemakaian:
  python tools/uji_replay.py --node http://127.0.0.1:5001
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


def jalankan_uji_replay(node_url, keys_dir="webapp/keys"):
    klien = KlienNode(node_url)
    st_c, data_c = klien.chain()
    if st_c != 200:
        raise RuntimeError("Node {} tidak terjangkau: {}".format(node_url, data_c))

    tx_lama = None
    for b in data_c.get("chain", [])[1:]:
        if b.get("transactions"):
            tx_lama = b["transactions"][0]
            break

    if tx_lama is None:
        raise RuntimeError(
            "Belum ada transaksi di chain. Jalankan tools/seed_demo.py terlebih dahulu."
        )

    # 1. Kirim ulang transaksi yang sudah tercatat di chain (replay)
    print("[NONCE] 1. Mengirim ulang transaksi lama (nonce={}) dari {}...".format(
        tx_lama["nonce"], tx_lama["pengirim"][:14]
    ))
    st_r, resp_r = klien.kirim_transaksi(tx_lama)
    print("  -> HTTP {}: {}".format(st_r, resp_r.get("pesan")))
    replay_ditolak = (st_r == 400 and not resp_r.get("diterima") and "replay" in resp_r.get("pesan", "").lower())

    # 2. Kirim transaksi baru dengan nonce melompat
    warga = Wallet("warga01", folder=keys_dir)
    _, info_n = klien.nonce(warga.alamat)
    nonce_berikutnya = info_n["berikutnya"]
    nonce_lompat = nonce_berikutnya + 5
    tx_lompat = warga.buat_transaksi(
        "DEPLOY_CONTRACT",
        {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "Uji Lompat"}},
        nonce=nonce_lompat,
    )
    print("[NONCE] 2. Mengirim transaksi nonce melompat (dikirim={}, seharusnya={})...".format(
        nonce_lompat, nonce_berikutnya
    ))
    st_l, resp_l = klien.kirim_transaksi(tx_lompat)
    print("  -> HTTP {}: {}".format(st_l, resp_l.get("pesan")))
    lompat_ditolak = (st_l == 400 and not resp_l.get("diterima") and "melompat" in resp_l.get("pesan", "").lower())

    return {
        "semua_ditolak": replay_ditolak and lompat_ditolak,
        "replay": (st_r, resp_r.get("pesan")),
        "lompat": (st_l, resp_l.get("pesan")),
    }


def main():
    ap = argparse.ArgumentParser(description="Uji replay dan nonce melompat (Fokus Nonce)")
    ap.add_argument("--node", default="http://127.0.0.1:5001", help="URL HTTP node")
    ap.add_argument("--keys-dir", default="webapp/keys", help="Folder wallet demo")
    a = ap.parse_args()
    hasil = jalankan_uji_replay(a.node, a.keys_dir)
    if not hasil["semua_ditolak"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
