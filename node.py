"""
node.py - Satu node blockchain (HTTP server bawaan Python) untuk jaringan multi-node.

Jalankan (contoh 3 node di satu laptop, tiga terminal):
  python node.py --port 5001 --peers http://127.0.0.1:5002,http://127.0.0.1:5003
  python node.py --port 5002 --peers http://127.0.0.1:5001,http://127.0.0.1:5003
  python node.py --port 5003 --peers http://127.0.0.1:5001,http://127.0.0.1:5002

Lintas laptop: ganti 127.0.0.1 dengan IP laptop masing-masing dan beri --self-url
(alamat node ini yang dilihat peer), mis. --self-url http://192.168.1.10:5001
"""
import argparse
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from blockchain import Blockchain, tx_id

_kunci_cetak = threading.Lock()


def cetak(teks):
    with _kunci_cetak:
        print(teks, flush=True)


def http_json(method, url, data=None, timeout=15):
    """Panggilan HTTP JSON. -> (status_code atau None, dict)"""
    isi = None if data is None else json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        url, data=isi, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {}
    except Exception as e:  # node tujuan mati / tidak terjangkau
        return None, {"error": str(e)}


class Node:
    def __init__(self, port, peers=(), difficulty=5, self_url=None, debug=False):
        self.port = port
        self.peers = list(peers)
        self.url = self_url or f"http://127.0.0.1:{port}"
        self.bc = Blockchain(difficulty)
        self.debug = debug
        self.server = None

    def log(self, teks):
        cetak(f"[{datetime.now():%H:%M:%S} Node:{self.port}] {teks}")

    # ---- transaksi -------------------------------------------------------
    def terima_transaksi(self, tx, relay=True):
        ok, alasan, tid = self.bc.tambah_transaksi(tx)
        if ok:
            self.log(
                f"[CP3][CP4] TRANSAKSI DITERIMA  tx={tid[:12]} tipe={tx['tipe']} "
                f"dari {tx['pengirim'][:12]}... | pool: {len(self.bc.pool)} pending"
            )
            if relay:
                for p in self.peers:
                    status, _ = http_json(
                        "POST", p + "/transactions/new", {"transaction": tx, "relay": False}
                    )
                    self.log(f"  transaksi diteruskan ke {p} (status {status})")
        else:
            label = f"tx={tid[:12]} " if tid else ""
            self.log(f"[CP3] TRANSAKSI DITOLAK   {label}alasan: {alasan}")
        return {"diterima": ok, "pesan": alasan, "tx_id": tid, "pool": len(self.bc.pool)}

    # ---- penambangan -----------------------------------------------------
    def tambang(self, siarkan=True):
        kandidat = self.bc.siapkan_kandidat()
        if kandidat is None:
            self.log("MINING DITOLAK: pool kosong, tidak ada transaksi untuk dibuatkan block")
            return {"berhasil": False, "pesan": "pool kosong"}
        jenis = ", ".join(t["tipe"] for t in kandidat["transactions"])
        self.log(
            f"[CP5] BLOCK CANDIDATE #{kandidat['index']} dibentuk dari pool: "
            f"{len(kandidat['transactions'])} transaksi [{jenis}]"
        )
        self.log(f"  previous_hash = {kandidat['previous_hash'][:32]}...")
        self.log(f"[CP6] PROOF OF WORK mulai (difficulty '{self.bc.prefix}') ...")
        blok, percobaan, detik = self.bc.proof_of_work(kandidat)
        self.log(
            f"[CP6] PROOF OF WORK selesai: percobaan={percobaan:,} | nonce={blok['nonce']} | "
            f"waktu={detik:.3f} detik"
        )
        self.log(f"[CP6]   hash = {blok['hash']}")
        ok, alasan, _ = self.bc.tambah_block(blok)
        if not ok:
            self.log(f"BLOCK #{blok['index']} DITOLAK oleh node sendiri: {alasan}")
            return {"berhasil": False, "pesan": alasan}
        self.log(
            f"[CP7] BLOCK #{blok['index']} DITERIMA ke rantai | panjang rantai={len(self.bc.chain)} "
            f"| pool: {len(self.bc.pool)} pending"
        )
        if siarkan:
            self.siarkan_block(blok)
        return {
            "berhasil": True,
            "index": blok["index"],
            "nonce": blok["nonce"],
            "hash": blok["hash"],
            "percobaan": percobaan,
            "waktu_detik": round(detik, 3),
            "panjang_rantai": len(self.bc.chain),
            "pool": len(self.bc.pool),
        }

    # ---- broadcast & sinkronisasi ---------------------------------------
    def siarkan_block(self, blok):
        for p in self.peers:
            self.log(f"[CP10] BROADCAST >> mengirim block #{blok['index']} ke {p}")
            status, resp = http_json(
                "POST", p + "/blocks/receive", {"block": blok, "sender": self.url}
            )
            if status is None:
                self.log(f"  << {p} tidak terjangkau: {resp.get('error')}")
            else:
                self.log(f"  << {p} menjawab: {resp.get('pesan')}")

    def terima_block(self, blok, sender):
        ok, alasan, kode = self.bc.tambah_block(blok)
        idx = blok.get("index", "?") if isinstance(blok, dict) else "?"
        if ok:
            self.log(
                f"[CP10] BROADCAST << block #{idx} dari {sender}: DITERIMA | "
                f"panjang rantai={len(self.bc.chain)} | pool: {len(self.bc.pool)} pending"
            )
            return {"diterima": True, "pesan": f"diterima, panjang rantai {len(self.bc.chain)}"}
        tag = "[CP11] " if kode in ("invalid", "prev_mismatch") else "[CP10] "
        self.log(f"{tag}BROADCAST << block #{idx} dari {sender}: DITOLAK ({alasan})")
        pesan = alasan
        if kode in ("ahead", "prev_mismatch"):
            self.log("  rantai lokal tertinggal / bercabang -> menjalankan resolve")
            hasil = self.resolve()
            pesan = f"{alasan}; sinkronisasi: " + (
                f"rantai diganti menjadi {hasil['panjang_baru']} block"
                if hasil["diganti"]
                else "rantai lokal tetap"
            )
        return {"diterima": False, "pesan": pesan}

    def resolve(self):
        self.log(f"[CP10] RESOLVE: meminta rantai dari {len(self.peers)} peer")
        rantai_peer = []
        for p in self.peers:
            status, resp = http_json("GET", p + "/chain")
            if status == 200:
                self.log(f"  {p}: rantai {resp['length']} block")
                rantai_peer.append(resp["chain"])
            else:
                self.log(f"  {p}: tidak terjangkau")
        hasil = self.bc.ganti_jika_lebih_baik(rantai_peer)
        if hasil["diganti"]:
            alasan_ganti = "" if hasil["milik_valid"] else " (rantai lokal tidak valid)"
            self.log(
                f"[CP10] RESOLVE: rantai DIGANTI{alasan_ganti}: {hasil['panjang_lama']} -> "
                f"{hasil['panjang_baru']} block (longest-chain rule)"
            )
            for b in hasil["dibuang"]:
                self.log(
                    f"  block dibuang: #{b['index']} hash={b['hash'][:16]}... "
                    f"({len(b['transactions'])} transaksi)"
                )
            if hasil["tx_dikembalikan"]:
                self.log(f"  {hasil['tx_dikembalikan']} transaksi dari block terbuang dikembalikan ke pool")
        else:
            self.log(f"[CP10] RESOLVE: rantai lokal sudah yang terpanjang ({hasil['panjang']} block), tidak diganti")
        return hasil

    # ---- validasi rantai --------------------------------------------------
    def validasi(self):
        with self.bc.lock:
            salinan = [dict(b) for b in self.bc.chain]
        hasil = self.bc.validasi_rantai(salinan)
        if hasil["valid"]:
            self.log(
                f"[CP8] VALIDASI RANTAI: VALID ({len(salinan)} block diperiksa: hash, "
                f"previous hash, proof of work, signature)"
            )
        else:
            self.log(
                f"[CP9] VALIDASI RANTAI: TIDAK VALID | block pertama yang rusak: "
                f"#{hasil['index_rusak']} | alasan: {hasil['alasan']}"
            )
            if hasil["detail"]:
                self.log(f"  {hasil['detail']}")
        return hasil


def buat_handler(node):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _kirim(self, kode, data):
            isi = json.dumps(data).encode("utf-8")
            self.send_response(kode)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(isi)))
            self.end_headers()
            self.wfile.write(isi)

        def _baca(self):
            n = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            try:
                if self.path == "/chain":
                    with node.bc.lock:
                        rantai = list(node.bc.chain)
                    self._kirim(200, {"length": len(rantai), "chain": rantai})
                elif self.path == "/pool":
                    self._kirim(200, {"jumlah": len(node.bc.pool), "pool": node.bc.pool})
                elif self.path == "/validate":
                    self._kirim(200, node.validasi())
                elif self.path == "/resolve":
                    hasil = node.resolve()
                    self._kirim(
                        200,
                        {
                            "diganti": hasil["diganti"],
                            "panjang_rantai": len(node.bc.chain),
                        },
                    )
                elif self.path == "/status":
                    self._kirim(
                        200,
                        {
                            "port": node.port,
                            "panjang_rantai": len(node.bc.chain),
                            "pool": len(node.bc.pool),
                            "peers": node.peers,
                            "difficulty": node.bc.prefix,
                        },
                    )
                else:
                    self._kirim(404, {"pesan": "endpoint tidak ada"})
            except Exception as e:
                self._kirim(500, {"pesan": f"error: {e}"})

        def do_POST(self):
            try:
                data = self._baca()
                if self.path == "/transactions/new":
                    hasil = node.terima_transaksi(
                        data["transaction"], relay=data.get("relay", True)
                    )
                    self._kirim(201 if hasil["diterima"] else 400, hasil)
                elif self.path == "/mine":
                    hasil = node.tambang(siarkan=data.get("siarkan", True))
                    self._kirim(200 if hasil["berhasil"] else 400, hasil)
                elif self.path == "/blocks/receive":
                    hasil = node.terima_block(data["block"], data.get("sender", "?"))
                    self._kirim(201 if hasil["diterima"] else 400, hasil)
                elif self.path == "/peers/register":
                    for p in data.get("peers", []):
                        if p not in node.peers and p != node.url:
                            node.peers.append(p)
                    self._kirim(200, {"peers": node.peers})
                elif self.path == "/debug/tamper":
                    if not node.debug:
                        self._kirim(403, {"pesan": "jalankan node dengan --debug"})
                        return
                    idx = int(data["index"])
                    with node.bc.lock:
                        blok = node.bc.chain[idx]
                        blok["transactions"][0]["isi"] += " [DIUBAH]"
                    node.log(
                        f"[CP9] DEBUG: isi transaksi di block #{idx} diubah tanpa menghitung ulang hash"
                    )
                    self._kirim(200, {"pesan": f"block #{idx} dimanipulasi"})
                else:
                    self._kirim(404, {"pesan": "endpoint tidak ada"})
            except Exception as e:
                self._kirim(500, {"pesan": f"error: {e}"})

    return Handler


def jalankan(node, host="0.0.0.0", blokir=True):
    server = ThreadingHTTPServer((host, node.port), buat_handler(node))
    node.server = server
    if blokir:
        server.serve_forever()
    else:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    ap = argparse.ArgumentParser(description="Node blockchain laporan masyarakat")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--peers", default="", help="daftar URL peer, dipisah koma")
    ap.add_argument("--self-url", default=None, help="URL node ini yang dilihat peer")
    ap.add_argument("--difficulty", type=int, default=5)
    ap.add_argument("--debug", action="store_true", help="aktifkan endpoint manipulasi untuk demo")
    a = ap.parse_args()
    peers = [p.strip() for p in a.peers.split(",") if p.strip()]
    node = Node(a.port, peers, a.difficulty, a.self_url, a.debug)
    node.log(f"NODE AKTIF di {node.url} | difficulty '{node.bc.prefix}' | peers: {peers or '-'}")
    try:
        jalankan(node, a.host)
    except KeyboardInterrupt:
        node.log("node dihentikan")


if __name__ == "__main__":
    main()