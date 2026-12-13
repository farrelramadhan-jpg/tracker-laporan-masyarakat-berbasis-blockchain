"""
p2p.py - Lapisan jaringan P2P berbasis TCP socket standar Python + connection pool.

Framing: 4 byte panjang (big-endian unsigned int) + payload JSON UTF-8 (maks 10 MB).
Tidak mengimpor blockchain.py; logika domain diserahkan ke callback `penangan`.
Kompatibel Python >= 3.8.
"""
import json
import queue
import socket
import struct
import threading
import time
import uuid
from datetime import datetime


VERSI_PROTOKOL = "pb2-1.0"
MAKS_PAYLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
INTERVAL_LOG_RECONNECT_DETIK = 30.0


def buat_pesan(tipe, data=None, balasan_untuk=None):
    """Buat amplop pesan P2P standar."""
    return {
        "tipe": tipe,
        "id_pesan": str(uuid.uuid4()),
        "balasan_untuk": balasan_untuk,
        "data": {} if data is None else data,
    }


def _recv_exact(sock, jumlah):
    potongan = []
    terbaca = 0
    while terbaca < jumlah:
        buf = sock.recv(jumlah - terbaca)
        if not buf:
            if terbaca == 0:
                return None
            raise ConnectionError("koneksi terputus sebelum frame lengkap")
        potongan.append(buf)
        terbaca += len(buf)
    return b"".join(potongan)


def kirim_pesan(sock, pesan, maks_bytes=MAKS_PAYLOAD_BYTES):
    """Kirim satu pesan dict dengan framing 4-byte length prefix + JSON UTF-8."""
    payload = json.dumps(pesan, separators=(",", ":")).encode("utf-8")
    if len(payload) > maks_bytes:
        raise ValueError(
            "ukuran payload ({} byte) melebihi batas {} byte".format(len(payload), maks_bytes)
        )
    frame = struct.pack(">I", len(payload)) + payload
    sock.sendall(frame)
    return len(payload)


def terima_pesan(sock, maks_bytes=MAKS_PAYLOAD_BYTES):
    """Terima satu pesan dict dari socket. Mengembalikan None bila EOF bersih."""
    header = _recv_exact(sock, 4)
    if header is None:
        return None
    panjang = struct.unpack(">I", header)[0]
    if panjang == 0 or panjang > maks_bytes:
        raise ValueError(
            "panjang frame tidak valid atau melebihi batas: {} byte".format(panjang)
        )
    mentah = _recv_exact(sock, panjang)
    if mentah is None:
        return None
    try:
        obj = json.loads(mentah.decode("utf-8"))
    except Exception as e:
        raise ValueError("JSON pesan rusak: {}".format(e))
    if not isinstance(obj, dict) or "tipe" not in obj:
        raise ValueError("struktur pesan P2P tidak valid")
    return obj


def parse_alamat_peer(teks):
    """Parse 'host:port' -> (host, int(port)) atau None jika kosong/tidak valid."""
    if not teks:
        return None
    teks = teks.strip()
    if ":" not in teks:
        return None
    host, port_str = teks.rsplit(":", 1)
    host = host.strip()
    port_str = port_str.strip()
    if not host or not port_str:
        return None
    try:
        port = int(port_str)
    except ValueError:
        return None
    if port <= 0 or port > 65535:
        return None
    return host, port


def _waktu_iso():
    return datetime.now().isoformat(timespec="seconds")


class KoneksiPeer:
    """Satu koneksi TCP aktif dengan kunci kirim & metadata connection pool."""

    def __init__(self, sock, alamat, arah):
        self.sock = sock
        self.alamat = alamat
        self.arah = arah  # "masuk" | "keluar"
        self.node_id = None
        self.alamat_iklan = alamat
        self.status = "TERHUBUNG"
        self.terhubung_sejak = _waktu_iso()
        self.terakhir_terlihat = _waktu_iso()
        self.terakhir_terlihat_mono = time.monotonic()
        self.latensi_ms = None
        self.pesan_masuk = 0
        self.pesan_keluar = 0
        self.tinggi_peer = 0
        self.hash_ujung_peer = ""
        self.lock_kirim = threading.Lock()
        self.ditutup = False

    def kirim(self, pesan):
        with self.lock_kirim:
            if self.ditutup:
                raise ConnectionError("koneksi sudah ditutup")
            kirim_pesan(self.sock, pesan)
            self.pesan_keluar += 1

    def tutup(self):
        with self.lock_kirim:
            if self.ditutup:
                return
            self.ditutup = True
            self.status = "TERPUTUS"
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass

    def ringkasan(self):
        return {
            "node_id": self.node_id,
            "alamat": self.alamat_iklan or self.alamat,
            "arah": self.arah,
            "status": self.status,
            "terhubung_sejak": self.terhubung_sejak,
            "terakhir_terlihat": self.terakhir_terlihat,
            "latensi_ms": self.latensi_ms,
            "pesan_masuk": self.pesan_masuk,
            "pesan_keluar": self.pesan_keluar,
            "tinggi_peer": self.tinggi_peer,
            "hash_ujung_peer": self.hash_ujung_peer,
        }


class JaringanP2P:
    """Pengelola socket P2P, connection pool, heartbeat, dedup koneksi, dan RPC sederhana."""

    def __init__(
        self,
        node_id,
        port,
        peers=(),
        alamat_iklan=None,
        penangan=None,
        host="0.0.0.0",
        interval_ping=5.0,
        timeout_pong=15.0,
        interval_reconnect=5.0,
        callback_log=None,
    ):
        self.node_id = str(node_id)
        self.host = host
        self.port = int(port)
        self.alamat_iklan = alamat_iklan or "127.0.0.1:{}".format(self.port)
        self.penangan = penangan
        self.interval_ping = float(interval_ping)
        self.timeout_pong = float(timeout_pong)
        self.interval_reconnect = float(interval_reconnect)
        self.callback_log = callback_log

        self.peers_konfig = []
        for p in peers:
            hasil = parse_alamat_peer(p)
            if hasil is not None:
                norm = "{}:{}".format(hasil[0], hasil[1])
                if norm not in self.peers_konfig:
                    self.peers_konfig.append(norm)

        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._server_sock = None
        self._threads = []

        # koneksi aktif terindeks berdasarkan peer node_id
        self._koneksi_aktif = {}
        # riwayat/entri pool untuk peer yang dikonfigurasi atau pernah terhubung
        self._entri_pool = {}
        for alamat in self.peers_konfig:
            self._entri_pool[alamat] = {
                "node_id": None,
                "alamat": alamat,
                "arah": "keluar",
                "status": "TERPUTUS",
                "terhubung_sejak": None,
                "terakhir_terlihat": None,
                "latensi_ms": None,
                "pesan_masuk": 0,
                "pesan_keluar": 0,
                "tinggi_peer": 0,
                "hash_ujung_peer": "",
            }

        self._alamat_ke_node_id = {}
        self._log_reconnect_terakhir = {}
        self._menunggu_balasan = {}
        self._ping_waktu = {}

    def _log(self, teks):
        if self.callback_log is not None:
            self.callback_log(teks)

    def _info_lokal(self):
        if self.penangan is not None and hasattr(self.penangan, "info_lokal"):
            return self.penangan.info_lokal()
        return {
            "genesis_hash": "",
            "difficulty": 4,
            "tinggi": 1,
            "hash_ujung": "",
        }

    # ---- siklus hidup ----------------------------------------------------
    def mulai(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        self.port = srv.getsockname()[1]
        if self.alamat_iklan.endswith(":0"):
            self.alamat_iklan = self.alamat_iklan[:-2] + ":{}".format(self.port)
        srv.listen(32)
        srv.settimeout(0.5)
        self._server_sock = srv

        t_listen = threading.Thread(target=self._loop_terima, name="p2p-listen", daemon=True)
        t_reconn = threading.Thread(target=self._loop_reconnect, name="p2p-reconn", daemon=True)
        t_ping = threading.Thread(target=self._loop_heartbeat, name="p2p-ping", daemon=True)
        self._threads = [t_listen, t_reconn, t_ping]
        for t in self._threads:
            t.start()
        self._log("[P2P] Listener TCP aktif di {}:{}".format(self.host, self.port))
        return self.port

    def berhenti(self):
        self._stop.set()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None

        with self._lock:
            daftar = list(self._koneksi_aktif.values())
            self._koneksi_aktif.clear()
            for q in self._menunggu_balasan.values():
                try:
                    q.put_nowait(None)
                except Exception:
                    pass
            self._menunggu_balasan.clear()

        for k in daftar:
            k.tutup()

        for t in self._threads:
            t.join(timeout=2.0)

    # ---- penerimaan & koneksi keluar ------------------------------------
    def _loop_terima(self):
        while not self._stop.is_set():
            try:
                sock, addr = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            alamat = "{}:{}".format(addr[0], addr[1])
            t = threading.Thread(
                target=self._tangani_koneksi,
                args=(sock, alamat, "masuk", None),
                daemon=True,
            )
            t.start()

    def _sedang_terhubung_ke_alamat(self, alamat):
        with self._lock:
            nid = self._alamat_ke_node_id.get(alamat)
            if nid and nid in self._koneksi_aktif:
                return True
            for k in self._koneksi_aktif.values():
                if k.alamat == alamat or k.alamat_iklan == alamat:
                    return True
            return False

    def _loop_reconnect(self):
        while not self._stop.is_set():
            for alamat in list(self.peers_konfig):
                if self._stop.is_set():
                    break
                if self._sedang_terhubung_ke_alamat(alamat):
                    continue
                self._coba_hubung_peer(alamat)
            self._stop.wait(self.interval_reconnect)

    def _coba_hubung_peer(self, alamat):
        hasil = parse_alamat_peer(alamat)
        if hasil is None:
            return False
        host, port = hasil
        with self._lock:
            if alamat in self._entri_pool:
                self._entri_pool[alamat]["status"] = "MENCOBA"
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3.0)
        try:
            sock.connect((host, port))
        except OSError as e:
            try:
                sock.close()
            except OSError:
                pass
            with self._lock:
                if alamat in self._entri_pool:
                    self._entri_pool[alamat]["status"] = "TERPUTUS"
            sekarang = time.monotonic()
            terakhir = self._log_reconnect_terakhir.get(alamat, -999.0)
            if sekarang - terakhir >= INTERVAL_LOG_RECONNECT_DETIK:
                self._log_reconnect_terakhir[alamat] = sekarang
                self._log("[P2P] Gagal terhubung ke peer {}: {}".format(alamat, e))
            return False

        self._log_reconnect_terakhir.pop(alamat, None)
        t = threading.Thread(
            target=self._tangani_koneksi,
            args=(sock, alamat, "keluar", alamat),
            daemon=True,
        )
        t.start()
        return True

    # ---- handshake & pembacaan pesan ------------------------------------
    def _kirim_hello(self, koneksi):
        info = self._info_lokal()
        pesan = buat_pesan(
            "HELLO",
            {
                "node_id": self.node_id,
                "versi": VERSI_PROTOKOL,
                "genesis_hash": info["genesis_hash"],
                "difficulty": info["difficulty"],
                "alamat_iklan": self.alamat_iklan,
                "tinggi": info["tinggi"],
                "hash_ujung": info["hash_ujung"],
            },
        )
        koneksi.kirim(pesan)

    def _tangani_koneksi(self, sock, alamat, arah, kunci_konfig):
        koneksi = KoneksiPeer(sock, alamat, arah)
        terdaftar = False
        try:
            sock.settimeout(5.0)
            self._kirim_hello(koneksi)
            pesan_hello = terima_pesan(sock)
            if pesan_hello is None:
                return
            koneksi.pesan_masuk += 1
            koneksi.terakhir_terlihat = _waktu_iso()
            koneksi.terakhir_terlihat_mono = time.monotonic()

            if pesan_hello.get("tipe") == "REJECT":
                alasan = pesan_hello.get("data", {}).get("alasan", "ditolak peer")
                self._log("[CP1] Handshake HELLO ditolak oleh {}: {}".format(alamat, alasan))
                return
            if pesan_hello.get("tipe") != "HELLO":
                self._log("[P2P] Pesan awal bukan HELLO dari {}".format(alamat))
                return

            data = pesan_hello.get("data", {})
            peer_id = str(data.get("node_id", "")).strip()
            if not peer_id or peer_id == self.node_id:
                return

            info = self._info_lokal()
            if data.get("genesis_hash") != info["genesis_hash"]:
                alasan = "hash genesis tidak cocok"
                try:
                    koneksi.kirim(
                        buat_pesan(
                            "REJECT",
                            {"ref_tipe": "HELLO", "kode": "genesis_mismatch", "alasan": alasan},
                            balasan_untuk=pesan_hello.get("id_pesan"),
                        )
                    )
                except OSError:
                    pass
                self._log("[CP1] HELLO ditolak dari {} ({}): {}".format(peer_id, alamat, alasan))
                return
            if data.get("difficulty") != info["difficulty"]:
                alasan = "difficulty tidak cocok (lokal={}, peer={})".format(
                    info["difficulty"], data.get("difficulty")
                )
                try:
                    koneksi.kirim(
                        buat_pesan(
                            "REJECT",
                            {"ref_tipe": "HELLO", "kode": "difficulty_mismatch", "alasan": alasan},
                            balasan_untuk=pesan_hello.get("id_pesan"),
                        )
                    )
                except OSError:
                    pass
                self._log("[CP1] HELLO ditolak dari {} ({}): {}".format(peer_id, alamat, alasan))
                return

            koneksi.node_id = peer_id
            koneksi.alamat_iklan = data.get("alamat_iklan") or alamat
            koneksi.tinggi_peer = int(data.get("tinggi", 0))
            koneksi.hash_ujung_peer = str(data.get("hash_ujung", ""))

            # Dedup koneksi per node_id
            terdaftar = self._daftarkan_koneksi(koneksi, kunci_konfig)
            if not terdaftar:
                return

            self._log(
                "[CP1] Handshake HELLO diterima: peer={} ({}) arah={} tinggi={}".format(
                    peer_id, koneksi.alamat_iklan, arah, koneksi.tinggi_peer
                )
            )
            if self.penangan is not None and hasattr(self.penangan, "saat_hello"):
                threading.Thread(
                    target=self.penangan.saat_hello,
                    args=(peer_id, data, koneksi),
                    daemon=True,
                ).start()

            sock.settimeout(1.0)
            while not self._stop.is_set() and not koneksi.ditutup:
                try:
                    pesan = terima_pesan(sock)
                except socket.timeout:
                    continue
                if pesan is None:
                    break
                koneksi.pesan_masuk += 1
                koneksi.terakhir_terlihat = _waktu_iso()
                koneksi.terakhir_terlihat_mono = time.monotonic()
                self._proses_pesan_masuk(koneksi, pesan)
        except ValueError as e:
            self._log("[P2P] Pesan rusak dari {}: {}".format(alamat, e))
        except OSError:
            pass
        finally:
            koneksi.tutup()
            if terdaftar:
                self._hapus_koneksi(koneksi, kunci_konfig)

    def _daftarkan_koneksi(self, baru, kunci_konfig):
        peer_id = baru.node_id
        arah_dipilih = "keluar" if self.node_id < peer_id else "masuk"
        lama_ditutup = None
        with self._lock:
            lama = self._koneksi_aktif.get(peer_id)
            if lama is not None and not lama.ditutup:
                if baru.arah == arah_dipilih and lama.arah != arah_dipilih:
                    lama_ditutup = lama
                    self._koneksi_aktif[peer_id] = baru
                else:
                    return False
            else:
                self._koneksi_aktif[peer_id] = baru

            if kunci_konfig:
                self._alamat_ke_node_id[kunci_konfig] = peer_id
            if baru.alamat_iklan:
                self._alamat_ke_node_id[baru.alamat_iklan] = peer_id
                if baru.alamat_iklan in self._entri_pool:
                    self._entri_pool.pop(baru.alamat_iklan, None)
            if kunci_konfig and kunci_konfig in self._entri_pool:
                self._entri_pool.pop(kunci_konfig, None)
            self._entri_pool[peer_id] = baru.ringkasan()

        if lama_ditutup is not None:
            lama_ditutup.tutup()
        return True

    def _hapus_koneksi(self, koneksi, kunci_konfig):
        peer_id = koneksi.node_id
        with self._lock:
            aktif = self._koneksi_aktif.get(peer_id)
            if aktif is koneksi:
                self._koneksi_aktif.pop(peer_id, None)
                ringkasan = koneksi.ringkasan()
                ringkasan["status"] = "TERPUTUS"
                self._entri_pool[peer_id] = ringkasan
                self._log("[P2P] Koneksi ke peer {} terputus".format(peer_id))

    def _proses_pesan_masuk(self, koneksi, pesan):
        tipe = pesan.get("tipe")
        data = pesan.get("data", {})
        balasan_untuk = pesan.get("balasan_untuk")

        if tipe == "PING":
            koneksi.tinggi_peer = int(data.get("tinggi", koneksi.tinggi_peer))
            koneksi.hash_ujung_peer = str(data.get("hash_ujung", koneksi.hash_ujung_peer))
            info = self._info_lokal()
            pong = buat_pesan(
                "PONG",
                {
                    "tinggi": info["tinggi"],
                    "hash_ujung": info["hash_ujung"],
                    "waktu": data.get("waktu"),
                },
                balasan_untuk=pesan.get("id_pesan"),
            )
            try:
                koneksi.kirim(pong)
            except OSError:
                koneksi.tutup()
            return

        if tipe == "PONG":
            koneksi.tinggi_peer = int(data.get("tinggi", koneksi.tinggi_peer))
            koneksi.hash_ujung_peer = str(data.get("hash_ujung", koneksi.hash_ujung_peer))
            waktu_kirim = self._ping_waktu.pop(balasan_untuk, None)
            if waktu_kirim is not None:
                koneksi.latensi_ms = round((time.perf_counter() - waktu_kirim) * 1000.0, 2)
            return

        if balasan_untuk:
            with self._lock:
                q = self._menunggu_balasan.get(balasan_untuk)
            if q is not None:
                q.put(pesan)
                return

        if self.penangan is not None and hasattr(self.penangan, "tangani_pesan"):
            self.penangan.tangani_pesan(koneksi.node_id, pesan, koneksi)

    # ---- heartbeat -------------------------------------------------------
    def _loop_heartbeat(self):
        while not self._stop.is_set():
            self._stop.wait(self.interval_ping)
            if self._stop.is_set():
                break
            sekarang = time.monotonic()
            info = self._info_lokal()
            with self._lock:
                daftar = list(self._koneksi_aktif.values())
            for k in daftar:
                if sekarang - k.terakhir_terlihat_mono > self.timeout_pong:
                    self._log(
                        "[P2P] Timeout PONG (> {}s) dari peer {}, menandai TERPUTUS".format(
                            int(self.timeout_pong), k.node_id
                        )
                    )
                    k.tutup()
                    continue
                ping = buat_pesan(
                    "PING",
                    {
                        "tinggi": info["tinggi"],
                        "hash_ujung": info["hash_ujung"],
                        "waktu": time.time(),
                    },
                )
                self._ping_waktu[ping["id_pesan"]] = time.perf_counter()
                try:
                    k.kirim(ping)
                except OSError:
                    k.tutup()

    # ---- API kirim / siar / minta / status -------------------------------
    def peer_terhubung(self):
        with self._lock:
            return list(self._koneksi_aktif.keys())

    def kirim_ke(self, node_id, tipe, data=None, balasan_untuk=None):
        with self._lock:
            k = self._koneksi_aktif.get(node_id)
        if k is None or k.ditutup:
            return False
        pesan = buat_pesan(tipe, data, balasan_untuk=balasan_untuk)
        try:
            k.kirim(pesan)
            return True
        except OSError:
            k.tutup()
            return False

    def siarkan(self, tipe, data, kecuali=None):
        if kecuali is None:
            kecuali_set = set()
        elif isinstance(kecuali, str):
            kecuali_set = {kecuali}
        else:
            kecuali_set = set(kecuali)

        with self._lock:
            target = [
                k for nid, k in self._koneksi_aktif.items() if nid not in kecuali_set
            ]

        terkirim = 0
        for k in target:
            pesan = buat_pesan(tipe, data)
            try:
                k.kirim(pesan)
                terkirim += 1
            except OSError:
                k.tutup()
        return terkirim

    def minta(self, node_id, tipe, data=None, timeout=10.0):
        with self._lock:
            k = self._koneksi_aktif.get(node_id)
            if k is None or k.ditutup:
                return None
            pesan = buat_pesan(tipe, data)
            id_p = pesan["id_pesan"]
            q = queue.Queue(maxsize=1)
            self._menunggu_balasan[id_p] = q

        try:
            k.kirim(pesan)
            return q.get(timeout=timeout)
        except (OSError, queue.Empty):
            return None
        finally:
            with self._lock:
                self._menunggu_balasan.pop(id_p, None)

    def ringkasan_koneksi(self):
        with self._lock:
            hasil = []
            tercatat = set()
            for nid, k in self._koneksi_aktif.items():
                hasil.append(k.ringkasan())
                tercatat.add(nid)
            for kunci, entri in self._entri_pool.items():
                if entri.get("node_id") in tercatat:
                    continue
                if kunci in tercatat:
                    continue
                hasil.append(dict(entri))
            hasil.sort(key=lambda x: (x.get("node_id") or "", x.get("alamat") or ""))
            return hasil
