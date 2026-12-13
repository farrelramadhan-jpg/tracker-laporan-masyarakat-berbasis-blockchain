# tidak dipelihara untuk PB2
"""
demo.py - Skenario demo 11 checkpoint Tahap 2 (+ checkpoint 12 bila node lintas laptop).

Mode lokal  : python demo.py
              (menyalakan 3 node di proses ini, port 5001-5003, semua log di satu console)
Mode jaringan: python demo.py --nodes http://IP-A:5001 http://IP-B:5002 http://IP-C:5003
              (node sudah dijalankan lebih dulu dengan: python node.py ... --debug)
"""
import argparse
import copy
import time

from blockchain import Wallet, hitung_hash
from node import Node, cetak, http_json, jalankan


def banner(no, judul):
    cetak("\n" + "=" * 78)
    cetak(f"CHECKPOINT {no} - {judul}")
    cetak("=" * 78)


def say(teks):
    cetak(f"[DEMO] {teks}")


def pool_semua(urls):
    return [http_json("GET", u + "/pool")[1]["jumlah"] for u in urls]


def panjang_semua(urls):
    return [http_json("GET", u + "/status")[1]["panjang_rantai"] for u in urls]


def kirim_tx(url, tx, relay=True):
    status, resp = http_json("POST", url + "/transactions/new", {"transaction": tx, "relay": relay})
    return status, resp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nodes", nargs="*", default=None)
    ap.add_argument("--difficulty", type=int, default=5)
    a = ap.parse_args()

    server_lokal = []
    if a.nodes:
        urls = a.nodes
    else:
        ports = [5001, 5002, 5003]
        urls = [f"http://127.0.0.1:{p}" for p in ports]
        for p in ports:
            peers = [u for u in urls if not u.endswith(str(p))]
            n = Node(p, peers, a.difficulty, debug=True)
            n.log(f"NODE AKTIF di {n.url} | difficulty '{n.bc.prefix}' | peers: {peers}")
            server_lokal.append(jalankan(n, "127.0.0.1", blokir=False))
        time.sleep(0.3)
    A, B, C = urls[0], urls[1], urls[2]
    say(f"Jaringan: Node A={A} | Node B={B} | Node C={C}")

    # ------------------------------------------------------------------ 1
    banner(1, "Pembuatan identitas pengirim")
    warga01 = Wallet("warga01")
    warga02 = Wallet("warga02")
    dinaspu = Wallet("dinaspu")
    for w in (warga01, warga02, dinaspu):
        isi_pem = "".join(w.public_pem.splitlines()[1:-1])
        say(f"{w.nama:8s} alamat      : {w.alamat}")
        say(f"{'':8s} public key  : {isi_pem[:48]}... (dipotong)")
        say(f"{'':8s} private key : disimpan lokal di {w.path} (tidak pernah dikirim ke node)")

    # ------------------------------------------------------------------ 2
    banner(2, "Transaksi dibuat dan ditandatangani")
    tx1 = warga01.buat_transaksi("LAPORAN_BARU", "Jalan rusak di Jl. Maleo, lubang besar dekat pasar")
    tx2 = warga02.buat_transaksi("LAPORAN_BARU", "Lampu jalan padam di Sektor 1")
    tx3 = dinaspu.buat_transaksi("UPDATE_STATUS", "Laporan jalan rusak Jl. Maleo diterima, tim teknisi dijadwalkan")
    for t in (tx1, tx2, tx3):
        say(f"tipe={t['tipe']:14s} isi='{t['isi']}'")
        say(f"  pengirim  = {t['pengirim']}")
        say(f"  signature = {t['signature'][:48]}... (dipotong)")

    # ------------------------------------------------------------------ 3
    banner(3, "Verifikasi signature saat transaksi masuk")
    say("Kirim transaksi SAH ke Node A:")
    status, resp = kirim_tx(A, tx1)
    say(f"  -> status {status}: {resp['pesan']}")
    say("Kirim transaksi yang isinya DIUBAH setelah ditandatangani:")
    palsu = copy.deepcopy(tx2)
    palsu["isi"] = "Lampu jalan padam di Sektor 1 (isi dipalsukan)"
    status, resp = kirim_tx(A, palsu)
    say(f"  -> status {status}: {resp['pesan']}")

    # ------------------------------------------------------------------ 4
    banner(4, "Status pool (jumlah transaksi pending bertambah)")
    say(f"Setelah tx1 diterima  -> pool [A, B, C] = {pool_semua(urls)}")
    kirim_tx(A, tx2)
    say(f"Setelah tx2 diterima  -> pool [A, B, C] = {pool_semua(urls)}")
    kirim_tx(A, tx3)
    say(f"Setelah tx3 diterima  -> pool [A, B, C] = {pool_semua(urls)}")

    # ------------------------------------------------------------------ 5-7
    banner("5, 6, 7", "Block candidate, proof of work, block diterima ke rantai")
    say("Node A menambang block dari pool ...")
    status, hasil = http_json("POST", A + "/mine", {"siarkan": True})
    say(f"Hasil: block #{hasil['index']} | nonce={hasil['nonce']} | percobaan={hasil['percobaan']:,} | waktu={hasil['waktu_detik']} detik")
    say(f"Hash : {hasil['hash']}")
    say(f"Panjang rantai [A, B, C] = {panjang_semua(urls)} | pool [A, B, C] = {pool_semua(urls)}")

    # ------------------------------------------------------------------ 8
    banner(8, "Validasi rantai pada kondisi normal")
    for nama, u in zip("ABC", urls):
        say(f"Node {nama}:")
        http_json("GET", u + "/validate")

    # ------------------------------------------------------------------ 9
    banner(9, "Manipulasi data block lama")
    say("Node A: isi transaksi di block #1 diubah tanpa menghitung ulang hash ...")
    http_json("POST", A + "/debug/tamper", {"index": 1})
    say("Validasi ulang Node A:")
    http_json("GET", A + "/validate")
    say("Node A memulihkan diri lewat resolve (mengambil rantai valid dari peer):")
    http_json("GET", A + "/resolve")
    say("Validasi Node A setelah resolve:")
    http_json("GET", A + "/validate")

    # ------------------------------------------------------------------ 10
    banner(10, "Broadcast antar-node dan sinkronisasi")
    say("(a) Node A menambang block baru dan menyiarkannya ke B dan C:")
    tx4 = warga01.buat_transaksi("LAPORAN_BARU", "Genangan air di depan sekolah setiap hujan")
    kirim_tx(A, tx4)
    http_json("POST", A + "/mine", {"siarkan": True})
    say(f"Panjang rantai [A, B, C] = {panjang_semua(urls)}")

    say("(b) Node A menambang 2 block TANPA siaran -> B dan C tertinggal:")
    tx5 = warga02.buat_transaksi("LAPORAN_BARU", "Saluran drainase tersumbat di Jl. Sam Ratulangi")
    tx6 = dinaspu.buat_transaksi("TANGGAPAN_RESMI", "Drainase Jl. Sam Ratulangi dibersihkan minggu ini")
    kirim_tx(A, tx5, relay=False)
    http_json("POST", A + "/mine", {"siarkan": False})
    kirim_tx(A, tx6, relay=False)
    http_json("POST", A + "/mine", {"siarkan": False})
    say(f"Panjang rantai [A, B, C] = {panjang_semua(urls)}")

    say("(c) Node B menjalankan resolve -> mengambil rantai terpanjang:")
    http_json("GET", B + "/resolve")
    say(f"Panjang rantai [A, B, C] = {panjang_semua(urls)}")

    say("(d) Node B menambang block baru; Node C (masih tertinggal) otomatis sinkron saat menerima siaran:")
    tx7 = warga01.buat_transaksi("LAPORAN_BARU", "Pohon tumbang menutup jalan di Sektor 3")
    kirim_tx(B, tx7)
    http_json("POST", B + "/mine", {"siarkan": True})
    say(f"Panjang rantai [A, B, C] = {panjang_semua(urls)}")

    # ------------------------------------------------------------------ 11
    banner(11, "Penolakan block yang tidak sah")
    status, rantai = http_json("GET", C + "/chain")
    ujung = rantai["chain"][-1]
    tx8 = warga02.buat_transaksi("LAPORAN_BARU", "Papan nama jalan roboh di Jl. Maleo")
    tanpa_pow = {
        "index": ujung["index"] + 1,
        "timestamp": "2026-01-02T00:00:00",
        "transactions": [tx8],
        "previous_hash": ujung["hash"],
        "nonce": 0,
    }
    tanpa_pow["hash"] = hitung_hash(tanpa_pow)
    say("Block (a): hash cocok dengan isinya tetapi TIDAK memiliki proof of work yang valid -> kirim ke Node C")
    status, resp = http_json("POST", C + "/blocks/receive", {"block": tanpa_pow, "sender": "penyerang"})
    say(f"  -> status {status}: {resp['pesan']}")
    prev_salah = dict(tanpa_pow)
    prev_salah["previous_hash"] = "f" * 64
    say("Block (b): previous hash salah -> kirim ke Node C")
    status, resp = http_json("POST", C + "/blocks/receive", {"block": prev_salah, "sender": "penyerang"})
    say(f"  -> status {status}: {resp['pesan']}")
    say(f"Panjang rantai [A, B, C] setelah serangan = {panjang_semua(urls)} (tidak berubah)")

    cetak("\n" + "=" * 78)
    say("RINGKASAN AKHIR")
    cetak("=" * 78)
    for nama, u in zip("ABC", urls):
        http_json("GET", u + "/validate")
    say(f"Panjang rantai [A, B, C] = {panjang_semua(urls)} | pool [A, B, C] = {pool_semua(urls)}")
    for s in server_lokal:
        s.shutdown()


if __name__ == "__main__":
    main()
