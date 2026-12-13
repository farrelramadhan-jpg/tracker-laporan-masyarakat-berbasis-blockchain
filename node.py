"""
node.py - Satu node blockchain PB2: HTTP API untuk web/alat bantu + P2P TCP socket.

Komunikasi antar-node sepenuhnya melalui socket TCP (`p2p.py`).
HTTP server (`ThreadingHTTPServer`) hanya melayani web app dan alat bantu.
Kompatibel Python >= 3.8.
"""
import argparse
import copy
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from blockchain import (
    DEFAULT_DIFFICULTY,
    Blockchain,
    cek_pow,
    hitung_hash,
    tx_id,
    verifikasi_transaksi,
)
from contract import ContractError, alamat_contract, panggil_baca
from p2p import JaringanP2P, buat_pesan
from storage import muat_chain, simpan_chain

_kunci_cetak = threading.Lock()
MAKS_PENOLAKAN = 100


def cetak(teks):
    with _kunci_cetak:
        print(teks, flush=True)


def http_json(method, url, data=None, timeout=15):
    """Panggilan HTTP JSON sederhana (stdlib). -> (status_code atau None, dict)"""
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
    except Exception as e:
        return None, {"error": str(e)}


def _parse_bool_qs(nilai):
    if isinstance(nilai, str):
        rendah = nilai.strip().lower()
        if rendah == "true":
            return True
        if rendah == "false":
            return False
    return nilai


class Node:
    def __init__(
        self,
        node_id="node1",
        http_port=5001,
        p2p_port=6001,
        peers=(),
        alamat_iklan=None,
        difficulty=DEFAULT_DIFFICULTY,
        debug=False,
        data_dir=None,
        host="0.0.0.0",
        interval_ping=5.0,
        timeout_pong=15.0,
        interval_reconnect=5.0,
        log_stdout=True,
    ):
        self.node_id = str(node_id)
        self.http_port = int(http_port)
        self.p2p_port = int(p2p_port)
        self.host = host
        self.debug = bool(debug)
        self.data_dir = data_dir or os.path.join("data", self.node_id)
        self.log_stdout = log_stdout

        self.bc = Blockchain(difficulty=difficulty)
        self.server = None
        self._lock_meta = threading.RLock()
        self._seen_tx = set()
        self._seen_block = set()
        self._waktu_pool = {}
        self._penolakan = []

        # Muat rantai tersimpan jika ada (validasi tanpa membuang rantai rusak)
        chain_dimuat, info_muat = muat_chain(
            self.data_dir, validator=self.bc.validasi_rantai, difficulty=difficulty
        )
        with self.bc.lock:
            self.bc.chain = chain_dimuat
            self.bc._hitung_ulang_state()
            for b in self.bc.chain:
                if isinstance(b, dict) and "hash" in b:
                    self._seen_block.add(b["hash"])
                for t in b.get("transactions", []):
                    try:
                        self._seen_tx.add(tx_id(t))
                    except Exception:
                        pass

        self.log(
            "[CP1] NODE AKTIF | difficulty={} | genesis_hash={} | tinggi={}".format(
                self.bc.difficulty, self.genesis_hash(), len(self.bc.chain)
            )
        )
        if info_muat["ada_file"]:
            if info_muat["valid"]:
                self.log(
                    "[CP1] Rantai dimuat dari {} ({} block, VALID)".format(
                        self.data_dir, len(self.bc.chain)
                    )
                )
            else:
                self.log(
                    "[CP9] rantai tersimpan TIDAK VALID mulai block #{}: {}".format(
                        info_muat["index_rusak"], info_muat["alasan"]
                    )
                )
        else:
            simpan_chain(self.data_dir, self.bc.chain)

        iklan = alamat_iklan or "127.0.0.1:{}".format(self.p2p_port)
        self.p2p = JaringanP2P(
            node_id=self.node_id,
            port=self.p2p_port,
            peers=peers,
            alamat_iklan=iklan,
            penangan=self,
            host=self.host,
            interval_ping=interval_ping,
            timeout_pong=timeout_pong,
            interval_reconnect=interval_reconnect,
            callback_log=self.log,
        )

    def log(self, teks):
        if self.log_stdout:
            cetak("[{:%H:%M:%S} Node:{}] {}".format(datetime.now(), self.node_id, teks))

    def genesis_hash(self):
        with self.bc.lock:
            return self.bc.chain[0]["hash"] if self.bc.chain else ""

    def _simpan(self):
        with self.bc.lock:
            salinan = copy.deepcopy(self.bc.chain)
        simpan_chain(self.data_dir, salinan)

    def _catat_penolakan(self, objek, sumber, kode, alasan):
        entri = {
            "waktu": datetime.now().isoformat(timespec="seconds"),
            "objek": objek,
            "sumber": sumber,
            "kode": kode,
            "alasan": alasan,
        }
        with self._lock_meta:
            self._penolakan.append(entri)
            if len(self._penolakan) > MAKS_PENOLAKAN:
                self._penolakan = self._penolakan[-MAKS_PENOLAKAN:]

    def _log_efek_contract_block(self, blok):
        idx = blok["index"]
        for t in blok.get("transactions", []):
            tipe = t.get("tipe")
            isi = t.get("isi", {})
            if tipe == "DEPLOY_CONTRACT":
                addr = alamat_contract(t["pengirim"], t["nonce"])
                self.log(
                    "[CP6] CONTRACT DIDEPLOY alamat={} nama={} deployer={} block=#{}".format(
                        addr, isi.get("nama_contract"), t["pengirim"][:14], idx
                    )
                )
            elif tipe == "CALL_CONTRACT":
                self.log(
                    "[CP6] CONTRACT DIEKSEKUSI fungsi={} alamat={} pengirim={} block=#{}".format(
                        isi.get("fungsi"),
                        str(isi.get("alamat_contract", ""))[:14],
                        t["pengirim"][:14],
                        idx,
                    )
                )

    # ---- siklus hidup ----------------------------------------------------
    def mulai(self, blokir=False):
        self.p2p_port = self.p2p.mulai()
        self.server = ThreadingHTTPServer((self.host, self.http_port), buat_handler(self))
        self.http_port = self.server.server_address[1]
        self.log(
            "[CP1] HTTP API di http://{}:{} | P2P TCP di {}:{}".format(
                self.host, self.http_port, self.host, self.p2p_port
            )
        )
        if blokir:
            self.server.serve_forever()
        else:
            t = threading.Thread(target=self.server.serve_forever, daemon=True)
            t.start()
        return self.http_port, self.p2p_port

    def berhenti(self):
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
            self.server = None
        self.p2p.berhenti()

    # ---- callback P2P ----------------------------------------------------
    def info_lokal(self):
        with self.bc.lock:
            tinggi = len(self.bc.chain)
            ujung = self.bc.chain[-1]["hash"] if self.bc.chain else ""
            gen = self.bc.chain[0]["hash"] if self.bc.chain else ""
            diff = self.bc.difficulty
        return {
            "genesis_hash": gen,
            "difficulty": diff,
            "tinggi": tinggi,
            "hash_ujung": ujung,
        }

    def saat_hello(self, peer_id, data, koneksi):
        tinggi_peer = int(data.get("tinggi", 0))
        with self.bc.lock:
            tinggi_lokal = len(self.bc.chain)
            lokal_valid = self.bc.validasi_rantai(self.bc.chain)["valid"]
        if tinggi_peer > tinggi_lokal or not lokal_valid:
            self.log(
                "[CP11] Peer {} lebih tinggi ({} vs {}), mulai menyusul (resolve)".format(
                    peer_id, tinggi_peer, tinggi_lokal
                )
            )
            self.resolve(target_peers=[peer_id])

    def tangani_pesan(self, peer_id, pesan, koneksi):
        tipe = pesan.get("tipe")
        data = pesan.get("data", {})
        id_pesan = pesan.get("id_pesan")

        if tipe == "GET_CHAIN":
            with self.bc.lock:
                rantai = copy.deepcopy(self.bc.chain)
            try:
                koneksi.kirim(
                    buat_pesan("CHAIN", {"chain": rantai}, balasan_untuk=id_pesan)
                )
            except OSError:
                pass
            return

        if tipe == "TX":
            tx = data.get("transaction")
            if not isinstance(tx, dict):
                return
            try:
                tid = tx_id(tx)
            except Exception:
                tid = None
            with self._lock_meta:
                if tid and (tid in self._seen_tx or tid in self.bc.tx_id_rantai()):
                    # Diabaikan diam-diam agar tidak memicu penolakan palsu
                    return
                if tid:
                    self._seen_tx.add(tid)
            hasil = self.terima_transaksi(tx, sumber="peer:{}".format(peer_id), asal_peer=peer_id)
            if hasil["diterima"]:
                self._kirim_balasan(
                    koneksi, "ACK", {"ref_tipe": "TX", "kode": "ok", "alasan": hasil["pesan"]}, id_pesan
                )
            else:
                self._kirim_balasan(
                    koneksi,
                    "REJECT",
                    {"ref_tipe": "TX", "kode": "invalid", "alasan": hasil["pesan"]},
                    id_pesan,
                )
            return

        if tipe == "BLOCK":
            blok = data.get("block")
            h = blok.get("hash") if isinstance(blok, dict) else None
            with self._lock_meta:
                if h and h in self._seen_block:
                    return
            hasil = self.terima_block(blok, peer_id, koneksi)
            if hasil["diterima"]:
                self._kirim_balasan(
                    koneksi,
                    "ACK",
                    {"ref_tipe": "BLOCK", "kode": "ok", "alasan": hasil["pesan"]},
                    id_pesan,
                )
            else:
                self._kirim_balasan(
                    koneksi,
                    "REJECT",
                    {
                        "ref_tipe": "BLOCK",
                        "kode": hasil["kode"],
                        "alasan": hasil["pesan"],
                    },
                    id_pesan,
                )
                if hasil["kode"] in ("ahead", "prev_mismatch"):
                    threading.Thread(
                        target=self.resolve,
                        kwargs={"target_peers": [peer_id]},
                        daemon=True,
                    ).start()

    def _kirim_balasan(self, koneksi, tipe, data, balasan_untuk):
        try:
            koneksi.kirim(buat_pesan(tipe, data, balasan_untuk=balasan_untuk))
        except OSError:
            pass

    # ---- transaksi -------------------------------------------------------
    def terima_transaksi(self, tx, sumber="web", asal_peer=None):
        ok, alasan, tid = self.bc.tambah_transaksi(tx)
        if ok:
            with self._lock_meta:
                self._seen_tx.add(tid)
                self._waktu_pool[tid] = time.time()
            self.log(
                "[CP2] TRANSAKSI DITERIMA tx={} tipe={} pengirim={} nonce={} | pool={}".format(
                    tid[:12], tx["tipe"], tx["pengirim"][:12], tx["nonce"], len(self.bc.pool)
                )
            )
            self.p2p.siarkan("TX", {"transaction": tx}, kecuali=asal_peer)
        else:
            if "DITOLAK CONTRACT:" in alasan:
                tag = "[CP7]"
                kode = "contract_error"
            elif "nonce" in alasan.lower():
                tag = "[NONCE]"
                kode = "nonce_error"
            else:
                tag = "[CP2]"
                kode = "invalid"
            self._catat_penolakan("tx", sumber, kode, alasan)
            label = "tx={} ".format(tid[:12]) if tid else ""
            self.log("{} TRANSAKSI DITOLAK ({}) {}alasan: {}".format(tag, sumber, label, alasan))
        return {
            "diterima": ok,
            "pesan": alasan,
            "tx_id": tid,
            "pool": len(self.bc.pool),
        }

    # ---- penambangan -----------------------------------------------------
    def tambang(self, siarkan=True):
        def saat_tolak_kandidat(tx_gagal, alasan):
            tid = tx_id(tx_gagal)
            self._catat_penolakan("tx", "mine", "contract_error", alasan)
            self.log("[CP7] Transaksi {} dikeluarkan saat mining: {}".format(tid[:12], alasan))

        kandidat = self.bc.siapkan_kandidat(callback_tolak=saat_tolak_kandidat)
        if kandidat is None:
            self.log("[CP2] MINING DITOLAK: pool kosong")
            return {"berhasil": False, "pesan": "pool kosong"}

        self.log(
            "[CP2] BLOCK CANDIDATE #{} dibentuk: {} transaksi | difficulty={}".format(
                kandidat["index"], len(kandidat["transactions"]), kandidat["difficulty"]
            )
        )
        blok, percobaan, detik, laju = self.bc.proof_of_work(
            kandidat, callback_log=self.log
        )
        self.log(
            "[POW] Selesai: percobaan={:,} | nonce={} | waktu={:.3f}s | laju={:,.0f} H/s | hash={}".format(
                percobaan, blok["nonce"], detik, laju, blok["hash"]
            )
        )

        ok, alasan, kode = self.bc.tambah_block(blok)
        if not ok:
            self._catat_penolakan("block", "lokal", kode, alasan)
            self.log("[CP12] BLOCK #{} DITOLAK lokal: {}".format(blok["index"], alasan))
            return {"berhasil": False, "pesan": alasan}

        with self._lock_meta:
            self._seen_block.add(blok["hash"])
            for t in blok["transactions"]:
                self._waktu_pool.pop(tx_id(t), None)
        self._simpan()
        self.log(
            "[CP2] BLOCK #{} DITERIMA ke rantai | tinggi={} | pool={}".format(
                blok["index"], len(self.bc.chain), len(self.bc.pool)
            )
        )
        self._log_efek_contract_block(blok)

        if siarkan:
            n_peer = self.p2p.siarkan("BLOCK", {"block": blok})
            self.log(
                "[CP11] BROADCAST block #{} via socket ke {} peer".format(
                    blok["index"], n_peer
                )
            )

        return {
            "berhasil": True,
            "index": blok["index"],
            "nonce": blok["nonce"],
            "hash": blok["hash"],
            "percobaan": percobaan,
            "waktu_detik": round(detik, 3),
            "laju_hash": round(laju, 1),
            "panjang_rantai": len(self.bc.chain),
            "pool": len(self.bc.pool),
        }

    # ---- penerimaan block & resolve -------------------------------------
    def terima_block(self, blok, peer_id, koneksi=None):
        ok, alasan, kode = self.bc.tambah_block(blok)
        idx = blok.get("index", "?") if isinstance(blok, dict) else "?"
        if ok:
            with self._lock_meta:
                self._seen_block.add(blok["hash"])
                for t in blok.get("transactions", []):
                    tid = tx_id(t)
                    self._seen_tx.add(tid)
                    self._waktu_pool.pop(tid, None)
            if koneksi is not None:
                koneksi.tinggi_peer = max(koneksi.tinggi_peer, len(self.bc.chain))
                koneksi.hash_ujung_peer = blok["hash"]
            self._simpan()
            self.log(
                "[CP11] BLOCK #{} dari peer {} DITERIMA | tinggi={} | pool={}".format(
                    idx, peer_id, len(self.bc.chain), len(self.bc.pool)
                )
            )
            self._log_efek_contract_block(blok)
            self.p2p.siarkan("BLOCK", {"block": blok}, kecuali=peer_id)
            return {
                "diterima": True,
                "kode": "ok",
                "pesan": "diterima, tinggi rantai {}".format(len(self.bc.chain)),
            }

        tag = "[CP12]" if kode in ("invalid", "prev_mismatch") else "[CP11]"
        self._catat_penolakan("block", "peer:{}".format(peer_id), kode, alasan)
        self.log(
            "{} BLOCK #{} dari peer {} DITOLAK [{}]: {}".format(
                tag, idx, peer_id, kode, alasan
            )
        )
        return {"diterima": False, "kode": kode, "pesan": alasan}

    def resolve(self, target_peers=None):
        peers = list(target_peers) if target_peers is not None else self.p2p.peer_terhubung()
        self.log("[CP11] RESOLVE: meminta GET_CHAIN ke {} peer".format(len(peers)))
        rantai_peer = []
        for pid in peers:
            balasan = self.p2p.minta(pid, "GET_CHAIN", {}, timeout=10.0)
            if balasan is not None and balasan.get("tipe") == "CHAIN":
                ch = balasan.get("data", {}).get("chain")
                if isinstance(ch, list):
                    self.log("[CP11]   peer {}: rantai {} block".format(pid, len(ch)))
                    rantai_peer.append(ch)
            else:
                self.log("[CP11]   peer {}: tidak merespons GET_CHAIN".format(pid))

        hasil = self.bc.ganti_jika_lebih_baik(rantai_peer)
        if hasil["diganti"]:
            with self._lock_meta:
                for b in self.bc.chain:
                    self._seen_block.add(b["hash"])
                    for t in b.get("transactions", []):
                        tid = tx_id(t)
                        self._seen_tx.add(tid)
                        self._waktu_pool.pop(tid, None)
            self._simpan()
            self.log(
                "[CP11] RESOLVE: rantai DIGANTI {} -> {} block".format(
                    hasil["panjang_lama"], hasil["panjang_baru"]
                )
            )
            for tid, alasan_buang in hasil.get("tx_pool_dibuang", []):
                self.log("[NONCE] Pool dibersihkan pasca-resolve tx={}: {}".format(str(tid)[:12], alasan_buang))
            self.log("[POOL] Pool diperbarui pasca-resolve: {} pending".format(len(self.bc.pool)))
        else:
            self.log(
                "[CP11] RESOLVE: rantai lokal dipertahankan ({} block)".format(hasil["panjang"])
            )
        return hasil

    # ---- validasi, ledger, pool, contracts, tamper -----------------------
    def validasi(self):
        with self.bc.lock:
            salinan = copy.deepcopy(self.bc.chain)
        hasil = self.bc.validasi_rantai(salinan)
        status_block = self._status_per_block(salinan)
        hasil["status_block"] = status_block
        hasil["tinggi"] = len(salinan)
        if hasil["valid"]:
            self.log("[CP8] VALIDASI RANTAI: VALID ({} block)".format(len(salinan)))
        else:
            self.log(
                "[CP9] VALIDASI RANTAI: TIDAK VALID | block #{} | {}".format(
                    hasil["index_rusak"], hasil["alasan"]
                )
            )
        return hasil

    def _status_per_block(self, rantai):
        daftar = []
        for i, b in enumerate(rantai):
            h = str(b.get("hash", ""))
            if i == 0:
                ok_g = b == self.bc.validasi_rantai([b]) or (
                    b.get("index") == 0 and hitung_hash(b) == h
                )
                ok_g = self.bc.validasi_rantai([b])["valid"]
                daftar.append(
                    {
                        "index": 0,
                        "hash_pendek": h[:16],
                        "valid": ok_g,
                        "alasan": "ok (genesis)" if ok_g else "genesis tidak sesuai",
                    }
                )
                continue
            alasan = "ok"
            valid = True
            try:
                if hitung_hash(b) != h:
                    valid, alasan = False, "hash block tidak cocok dengan isinya"
                elif b.get("previous_hash") != rantai[i - 1].get("hash"):
                    valid, alasan = False, "previous_hash tidak cocok"
                elif b.get("difficulty") != self.bc.difficulty:
                    valid, alasan = False, "difficulty tidak cocok"
                elif not h.startswith(self.bc.prefix):
                    valid, alasan = False, "proof of work tidak valid"
                else:
                    for t in b.get("transactions", []):
                        ok_t, al_t = verifikasi_transaksi(t)
                        if not ok_t:
                            valid, alasan = False, al_t
                            break
            except Exception as e:
                valid, alasan = False, "struktur rusak: {}".format(e)
            daftar.append(
                {
                    "index": i,
                    "hash_pendek": h[:16],
                    "valid": valid,
                    "alasan": alasan,
                }
            )
        return daftar

    def info_ledger(self):
        with self.bc.lock:
            rantai = copy.deepcopy(self.bc.chain)
        tinggi = len(rantai)
        hash_ujung = rantai[-1]["hash"] if rantai else ""
        genesis = rantai[0]["hash"] if rantai else ""
        ringkasan_block = []
        for b in rantai:
            ringkasan_block.append(
                {
                    "index": b["index"],
                    "hash": b["hash"],
                    "hash_pendek": b["hash"][:16],
                    "prev_pendek": str(b["previous_hash"])[:16],
                    "nonce": b["nonce"],
                    "difficulty": b["difficulty"],
                    "jumlah_tx": len(b.get("transactions", [])),
                    "timestamp": b["timestamp"],
                }
            )
        peers_info = []
        for e in self.p2p.ringkasan_koneksi():
            sinkron_peer = bool(
                e["status"] == "TERHUBUNG"
                and e["tinggi_peer"] == tinggi
                and e["hash_ujung_peer"] == hash_ujung
            )
            peers_info.append(
                {
                    "node_id": e["node_id"],
                    "alamat": e["alamat"],
                    "status": e["status"],
                    "tinggi_peer": e["tinggi_peer"],
                    "hash_ujung_peer": e["hash_ujung_peer"],
                    "sinkron": sinkron_peer,
                }
            )
        terhubung = [p for p in peers_info if p["status"] == "TERHUBUNG"]
        semua_sinkron = all(p["sinkron"] for p in terhubung) if terhubung else True
        return {
            "node_id": self.node_id,
            "genesis_hash": genesis,
            "tinggi": tinggi,
            "hash_ujung": hash_ujung,
            "difficulty": self.bc.difficulty,
            "sinkron": semua_sinkron,
            "blocks": ringkasan_block,
            "peers": peers_info,
        }

    def info_pool(self):
        sekarang = time.time()
        with self.bc.lock:
            salinan = list(self.bc.pool)
        daftar = []
        with self._lock_meta:
            for t in salinan:
                tid = tx_id(t)
                isi = t.get("isi", {})
                fungsi = isi.get("fungsi") or isi.get("nama_contract") or "-"
                masuk = self._waktu_pool.get(tid, sekarang)
                daftar.append(
                    {
                        "tx_id": tid,
                        "tipe": t.get("tipe"),
                        "fungsi": fungsi,
                        "pengirim": t.get("pengirim"),
                        "nonce": t.get("nonce"),
                        "timestamp": t.get("timestamp"),
                        "umur_detik": round(max(0.0, sekarang - masuk), 2),
                    }
                )
        return {"jumlah": len(daftar), "pool": daftar}

    def daftar_contracts(self):
        with self.bc.lock:
            kontrak = copy.deepcopy(self.bc.state.get("contracts", {}))
        hasil = []
        for alamat, entri in kontrak.items():
            hasil.append(
                {
                    "alamat": alamat,
                    "nama": entri["nama"],
                    "deployer": entri["deployer"],
                    "block_deploy": entri["block_deploy"],
                }
            )
        hasil.sort(key=lambda x: (x["block_deploy"] if x["block_deploy"] is not None else -1, x["alamat"]))
        return {"jumlah": len(hasil), "contracts": hasil}

    def tamper_block(self, idx):
        with self.bc.lock:
            if idx <= 0 or idx >= len(self.bc.chain):
                return False, "index block di luar rentang (harus 1..{})".format(
                    len(self.bc.chain) - 1
                )
            blok = self.bc.chain[idx]
            if not blok.get("transactions"):
                return False, "block #{} tidak memiliki transaksi".format(idx)
            isi = blok["transactions"][0].get("isi", {})
            args = isi.get("args")
            if isinstance(args, dict):
                diubah = False
                for k, v in args.items():
                    if isinstance(v, str):
                        args[k] = v + " [DIUBAH]"
                        diubah = True
                        break
                if not diubah:
                    args["_tamper"] = "DIUBAH"
            else:
                isi["_tamper"] = "DIUBAH"
        self._simpan()
        self.log(
            "[CP9] DEBUG TAMPER: args transaksi pertama di block #{} diubah tanpa hitung ulang hash".format(
                idx
            )
        )
        return True, "block #{} dimanipulasi".format(idx)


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
            mentah = self.rfile.read(n) if n > 0 else b"{}"
            return json.loads(mentah.decode("utf-8") or "{}")

        def do_GET(self):
            try:
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path.rstrip("/") or "/"
                qs = urllib.parse.parse_qs(parsed.query)

                if path == "/status":
                    with node.bc.lock:
                        tinggi = len(node.bc.chain)
                        jml_pool = len(node.bc.pool)
                    self._kirim(
                        200,
                        {
                            "node_id": node.node_id,
                            "http_port": node.http_port,
                            "p2p_port": node.p2p_port,
                            "tinggi": tinggi,
                            "panjang_rantai": tinggi,
                            "pool": jml_pool,
                            "jumlah_peer_terhubung": len(node.p2p.peer_terhubung()),
                            "difficulty": node.bc.difficulty,
                            "genesis_hash": node.genesis_hash(),
                            "debug": node.debug,
                        },
                    )
                elif path == "/chain":
                    dari = int(qs.get("dari", ["0"])[0])
                    with node.bc.lock:
                        rantai = copy.deepcopy(node.bc.chain)
                    potongan = rantai[dari:] if dari > 0 else rantai
                    self._kirim(
                        200,
                        {
                            "length": len(potongan),
                            "tinggi": len(rantai),
                            "dari": dari,
                            "chain": potongan,
                        },
                    )
                elif path.startswith("/blocks/"):
                    bagian = path.split("/")
                    # /blocks/<i> atau /blocks/<i>/pow
                    if len(bagian) == 3:
                        idx = int(bagian[2])
                        with node.bc.lock:
                            if idx < 0 or idx >= len(node.bc.chain):
                                self._kirim(404, {"pesan": "block tidak ditemukan"})
                                return
                            blok = copy.deepcopy(node.bc.chain[idx])
                        self._kirim(200, blok)
                    elif len(bagian) == 4 and bagian[3] == "pow":
                        idx = int(bagian[2])
                        with node.bc.lock:
                            if idx < 0 or idx >= len(node.bc.chain):
                                self._kirim(404, {"pesan": "block tidak ditemukan"})
                                return
                            blok = copy.deepcopy(node.bc.chain[idx])
                        hasil = cek_pow(blok)
                        hasil["index"] = blok["index"]
                        hasil["hash"] = blok["hash"]
                        hasil["difficulty"] = blok["difficulty"]
                        self._kirim(200, hasil)
                    else:
                        self._kirim(404, {"pesan": "endpoint tidak ada"})
                elif path == "/ledger":
                    self._kirim(200, node.info_ledger())
                elif path == "/connections":
                    koneksi = node.p2p.ringkasan_koneksi()
                    self._kirim(
                        200,
                        {
                            "node_id": node.node_id,
                            "jumlah_terhubung": len(node.p2p.peer_terhubung()),
                            "koneksi": koneksi,
                        },
                    )
                elif path == "/pool":
                    self._kirim(200, node.info_pool())
                elif path.startswith("/nonce/"):
                    alamat = urllib.parse.unquote(path[len("/nonce/"):])
                    info = node.bc.info_nonce(alamat)
                    info["alamat"] = alamat
                    self._kirim(200, info)
                elif path == "/rejections":
                    with node._lock_meta:
                        daftar = list(reversed(node._penolakan))
                    self._kirim(200, {"jumlah": len(daftar), "penolakan": daftar})
                elif path == "/validate":
                    self._kirim(200, node.validasi())
                elif path == "/contracts":
                    self._kirim(200, node.daftar_contracts())
                elif path.startswith("/contracts/"):
                    bagian = path.split("/")
                    # /contracts/<alamat>/state atau /contracts/<alamat>/baca
                    if len(bagian) == 4 and bagian[3] == "state":
                        alamat = bagian[2]
                        with node.bc.lock:
                            entri = node.bc.state["contracts"].get(alamat)
                            if entri is None:
                                self._kirim(404, {"pesan": "contract tidak ditemukan"})
                                return
                            salinan = copy.deepcopy(entri)
                        self._kirim(200, salinan)
                    elif len(bagian) == 4 and bagian[3] == "baca":
                        alamat = bagian[2]
                        fungsi = qs.get("fungsi", [""])[0]
                        args = {}
                        for k, vals in qs.items():
                            if k == "fungsi":
                                continue
                            args[k] = _parse_bool_qs(vals[0])
                        try:
                            with node.bc.lock:
                                hasil = panggil_baca(node.bc.state, alamat, fungsi, args)
                            self._kirim(200, {"berhasil": True, "hasil": hasil})
                        except ContractError as e:
                            self._kirim(
                                400,
                                {"berhasil": False, "pesan": "DITOLAK CONTRACT: {}".format(e)},
                            )
                    else:
                        self._kirim(404, {"pesan": "endpoint tidak ada"})
                else:
                    self._kirim(404, {"pesan": "endpoint tidak ada"})
            except ValueError as e:
                self._kirim(400, {"pesan": "parameter tidak valid: {}".format(e)})
            except Exception as e:
                self._kirim(500, {"pesan": "error: {}".format(e)})

        def do_POST(self):
            try:
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path.rstrip("/") or "/"
                data = self._baca()

                if path == "/transactions/new":
                    if "transaction" not in data:
                        self._kirim(400, {"diterima": False, "pesan": "field transaction wajib ada"})
                        return
                    hasil = node.terima_transaksi(data["transaction"], sumber="web")
                    self._kirim(201 if hasil["diterima"] else 400, hasil)
                elif path == "/mine":
                    hasil = node.tambang(siarkan=data.get("siarkan", True))
                    self._kirim(200 if hasil["berhasil"] else 400, hasil)
                elif path == "/resolve":
                    hasil = node.resolve()
                    self._kirim(
                        200,
                        {
                            "diganti": hasil["diganti"],
                            "panjang_rantai": len(node.bc.chain),
                            "panjang_lama": hasil.get("panjang_lama", len(node.bc.chain)),
                            "panjang_baru": hasil.get("panjang_baru", len(node.bc.chain)),
                            "tx_dikembalikan": hasil.get("tx_dikembalikan", 0),
                            "milik_valid": hasil.get("milik_valid", True),
                        },
                    )
                elif path == "/debug/tamper":
                    if not node.debug:
                        self._kirim(403, {"pesan": "endpoint hanya aktif dengan DEBUG=1 / --debug"})
                        return
                    idx = int(data["index"])
                    ok, pesan = node.tamper_block(idx)
                    self._kirim(200 if ok else 400, {"berhasil": ok, "pesan": pesan})
                else:
                    self._kirim(404, {"pesan": "endpoint tidak ada"})
            except Exception as e:
                self._kirim(500, {"pesan": "error: {}".format(e)})

    return Handler


def _env_bool(nama, default=False):
    v = os.environ.get(nama)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "ya")


def main():
    ap = argparse.ArgumentParser(description="Node blockchain PB2 (HTTP API + P2P Socket)")
    ap.add_argument("--node-id", default=os.environ.get("NODE_ID", "node1"))
    ap.add_argument(
        "--http-port",
        "--port",
        dest="http_port",
        type=int,
        default=int(os.environ.get("HTTP_PORT", "5001")),
    )
    ap.add_argument(
        "--p2p-port",
        type=int,
        default=int(os.environ.get("P2P_PORT", "6001")),
    )
    ap.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    ap.add_argument("--peers", default=os.environ.get("PEERS", ""), help="host:port dipisah koma")
    ap.add_argument("--alamat-iklan", default=os.environ.get("ALAMAT_IKLAN") or None)
    ap.add_argument(
        "--difficulty",
        type=int,
        default=int(os.environ.get("DIFFICULTY", str(DEFAULT_DIFFICULTY))),
    )
    ap.add_argument("--debug", action="store_true", default=_env_bool("DEBUG", False))
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR") or None)
    a = ap.parse_args()

    peers = [p.strip() for p in a.peers.split(",") if p.strip()]
    node = Node(
        node_id=a.node_id,
        http_port=a.http_port,
        p2p_port=a.p2p_port,
        peers=peers,
        alamat_iklan=a.alamat_iklan,
        difficulty=a.difficulty,
        debug=a.debug,
        data_dir=a.data_dir,
        host=a.host,
    )
    try:
        node.mulai(blokir=True)
    except KeyboardInterrupt:
        node.log("node dihentikan")
        node.berhenti()


if __name__ == "__main__":
    main()
