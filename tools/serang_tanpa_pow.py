"""
tools/serang_tanpa_pow.py - Alat demo CP12: koneksi socket sebagai peer palsu dan kirim block ilegal.

Menguji 3 skenario penolakan:
  (a) Block dengan hash cocok isi, tetapi tidak memenuhi difficulty PoW.
  (b) Block dengan hash diklaim ber-prefix nol (0000...), tetapi tidak cocok isi.
  (c) Block dengan previous_hash salah.

Pemakaian:
  python tools/serang_tanpa_pow.py --target 127.0.0.1:6002
Kompatibel Python >= 3.8.
"""
import argparse
import os
import shutil
import socket
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from blockchain import Wallet, hitung_hash
from p2p import VERSI_PROTOKOL, buat_pesan, kirim_pesan, parse_alamat_peer, terima_pesan


def _tunggu_balasan(sock, id_pesan, timeout=5.0):
    sock.settimeout(timeout)
    while True:
        pesan = terima_pesan(sock)
        if pesan is None:
            return None
        if pesan.get("balasan_untuk") == id_pesan:
            return pesan


def jalankan_serangan(target):
    hasil_parse = parse_alamat_peer(target)
    if hasil_parse is None:
        raise ValueError("Format --target harus HOST:P2P_PORT, contoh 127.0.0.1:6002")
    host, port = hasil_parse

    tmp_keys = tempfile.mkdtemp(prefix="cp12_atk_")
    try:
        wallet_palsu = Wallet("penyerang_cp12", folder=tmp_keys)
        tx = wallet_palsu.buat_transaksi(
            "DEPLOY_CONTRACT",
            {"nama_contract": "KontrakLaporan", "args": {"nama_instansi": "Instansi Palsu"}},
            nonce=0,
        )

        sock = socket.create_connection((host, port), timeout=5.0)
        try:
            # 1. Baca HELLO dari target agar genesis_hash & difficulty persis sama
            hello_target = terima_pesan(sock)
            if not hello_target or hello_target.get("tipe") != "HELLO":
                raise RuntimeError("Target tidak mengirim HELLO: {}".format(hello_target))
            info = hello_target["data"]
            genesis_hash = info["genesis_hash"]
            difficulty = int(info["difficulty"])
            tinggi_awal = int(info["tinggi"])
            hash_ujung = info["hash_ujung"]
            prefix = "0" * difficulty

            print(
                "[CP12] Terhubung ke {} (node_id={}, tinggi={}, difficulty={})".format(
                    target, info.get("node_id"), tinggi_awal, difficulty
                )
            )

            # Kirim HELLO balasan dengan genesis valid
            kirim_pesan(
                sock,
                buat_pesan(
                    "HELLO",
                    {
                        "node_id": "penyerang-cp12",
                        "versi": VERSI_PROTOKOL,
                        "genesis_hash": genesis_hash,
                        "difficulty": difficulty,
                        "alamat_iklan": "127.0.0.1:0",
                        "tinggi": tinggi_awal,
                        "hash_ujung": hash_ujung,
                    },
                ),
            )

            # Bangun 3 block serangan
            # (a) Hash cocok isi tetapi tidak memenuhi difficulty
            blok_a = {
                "index": tinggi_awal,
                "timestamp": "2026-12-20T12:00:00",
                "transactions": [tx],
                "previous_hash": hash_ujung,
                "difficulty": difficulty,
                "nonce": 0,
            }
            while True:
                h_a = hitung_hash(blok_a)
                if not h_a.startswith(prefix):
                    blok_a["hash"] = h_a
                    break
                blok_a["nonce"] += 1

            # (b) Hash diklaim ber-prefix 0000... tetapi tidak cocok dengan isi
            blok_b = dict(blok_a)
            blok_b["hash"] = prefix + "a" * (64 - len(prefix))

            # (c) previous_hash salah
            blok_c = dict(blok_a)
            blok_c["previous_hash"] = "f" * 64
            blok_c["hash"] = hitung_hash(blok_c)

            skenario = [
                ("(a) Hash cocok isi tetapi tanpa PoW valid", blok_a),
                ("(b) Hash diklaim ber-prefix nol tetapi tidak cocok isi", blok_b),
                ("(c) Previous hash salah", blok_c),
            ]

            semua_ditolak = True
            ringkasan = []
            for label, blok in skenario:
                pesan = buat_pesan("BLOCK", {"block": blok})
                kirim_pesan(sock, pesan)
                balasan = _tunggu_balasan(sock, pesan["id_pesan"])
                print("Serangan {}:".format(label))
                if balasan and balasan.get("tipe") == "REJECT":
                    d = balasan.get("data", {})
                    print("  -> REJECT [{}]: {}".format(d.get("kode"), d.get("alasan")))
                    ringkasan.append((label, True, d.get("kode"), d.get("alasan")))
                else:
                    print("  -> TIDAK TERDUGA: {}".format(balasan))
                    semua_ditolak = False
                    ringkasan.append((label, False, "?", str(balasan)))

            # Verifikasi tinggi rantai target tetap sama via GET_CHAIN
            req_chain = buat_pesan("GET_CHAIN", {})
            kirim_pesan(sock, req_chain)
            resp_chain = _tunggu_balasan(sock, req_chain["id_pesan"])
            tinggi_akhir = len(resp_chain["data"]["chain"]) if resp_chain else -1
            print(
                "[CP12] Tinggi rantai target: awal={} -> akhir={} ({})".format(
                    tinggi_awal,
                    tinggi_akhir,
                    "TIDAK BERUBAH" if tinggi_awal == tinggi_akhir else "BERUBAH!",
                )
            )
            return {
                "semua_ditolak": semua_ditolak and tinggi_awal == tinggi_akhir,
                "tinggi_awal": tinggi_awal,
                "tinggi_akhir": tinggi_akhir,
                "ringkasan": ringkasan,
            }
        finally:
            sock.close()
    finally:
        shutil.rmtree(tmp_keys, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description="Uji serangan block tanpa PoW via P2P socket (CP12)")
    ap.add_argument("--target", required=True, help="HOST:P2P_PORT target, mis. 127.0.0.1:6002")
    a = ap.parse_args()
    hasil = jalankan_serangan(a.target)
    if not hasil["semua_ditolak"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
