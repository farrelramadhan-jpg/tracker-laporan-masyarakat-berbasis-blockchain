"""
mulai.py - Launcher satu perintah untuk menjalankan project tanpa Docker.

Mendukung:
  - Mode 1 laptop (2 node + seed + web) -> cukup jalankan lalu tekan Enter.
  - Mode 2 laptop / 4 node (lintas LAN/hotspot) -> cukup masukkan IP laptop teman.

Kompatibel Python >= 3.8 (tanpa dependensi eksternal).
"""
import argparse
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))


def cari_python():
    kandidat = [
        os.path.join(ROOT, ".venv", "Scripts", "python.exe"),
        os.path.join(ROOT, ".venv", "bin", "python"),
    ]
    for path in kandidat:
        if os.path.exists(path):
            return path
    return sys.executable


def deteksi_ip_lan():
    """Deteksi IPv4 LAN aktif pada mesin ini."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        finally:
            s.close()
    except OSError:
        pass

    try:
        _, _, ips = socket.gethostbyname_ex(socket.gethostname())
        for ip in ips:
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except OSError:
        pass

    return "127.0.0.1"


def cek_port_terpakai(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def tunggu_node_siap(url, timeout=15):
    batas = time.time() + timeout
    while time.time() < batas:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def reset_data():
    for rel in ("data", os.path.join("webapp", "data")):
        target = os.path.join(ROOT, rel)
        if os.path.exists(target):
            shutil.rmtree(target, ignore_errors=True)
            print("[RESET] Menghapus {}".format(rel))


def buka_jendela(judul, cmd_list, env=None):
    """Jalankan proses di jendela terminal terpisah agar log tiap node mudah dipantau."""
    env_final = os.environ.copy()
    if env:
        env_final.update(env)

    if os.name == "nt":
        # Gunakan cmd /k tanpa tanda kutip luar agar path berspasi aman dan log tetap terbaca.
        cmd_str = subprocess.list2cmdline(cmd_list)
        perintah = "cmd /k title {} && {}".format(judul, cmd_str)
        return subprocess.Popen(
            perintah,
            cwd=ROOT,
            env=env_final,
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )

    # Fallback Linux/macOS: jalankan di background dengan output ke stdout.
    return subprocess.Popen(cmd_list, cwd=ROOT, env=env_final)


def tanya(teks, default=""):
    try:
        hasil = input(teks).strip()
    except (EOFError, KeyboardInterrupt):
        print("\nDibatalkan.")
        sys.exit(0)
    return hasil if hasil else default


def main():
    ap = argparse.ArgumentParser(
        description="Launcher lokal 1 perintah (mode 1 laptop atau 2 laptop / 4 node)"
    )
    ap.add_argument("--ip-sendiri", default=None, help="IP LAN laptop ini")
    ap.add_argument("--ip-teman", default=None, help="IP LAN laptop teman (kosong = 1 laptop)")
    ap.add_argument(
        "--peran",
        choices=["A", "B", "a", "b"],
        default=None,
        help="Peran di mode 2 laptop: A (2 node + Web + Seed) atau B (2 node saja)",
    )
    ap.add_argument("--difficulty", type=int, default=4, help="Difficulty PoW (default: 4)")
    ap.add_argument("--reset", action="store_true", help="Hapus folder data/ dan webapp/data/ dulu")
    ap.add_argument("--tanpa-web", action="store_true", help="Jangan jalankan web Flask")
    ap.add_argument("--tanpa-seed", action="store_true", help="Jangan jalankan seed_demo.py")
    args = ap.parse_args()

    py = cari_python()
    ip_auto = deteksi_ip_lan()

    print("=" * 60)
    print("  Launcher Blockchain Laporan Masyarakat (Tanpa Docker)")
    print("=" * 60)
    print("Python     : {}".format(py))
    print("IP Terdeteksi: {}".format(ip_auto))
    print()

    # Cek apakah port utama sedang dipakai
    port_sibuk = [p for p in (5001, 5002, 6001, 6002) if cek_port_terpakai(p)]
    if port_sibuk:
        print(
            "[PERINGATAN] Port {} sedang dipakai proses lain. "
            "Tutup dulu terminal node lama jika bentrok.".format(
                ", ".join(str(p) for p in port_sibuk)
            )
        )
        print()

    mode_interaktif = args.ip_teman is None and args.peran is None and args.ip_sendiri is None

    if mode_interaktif:
        ip_teman = tanya(
            "IP laptop teman (kosongkan lalu Enter untuk mode 1 laptop): ", default=""
        )
        if ip_teman:
            ip_sendiri = tanya(
                "IP laptop ini [{}]: ".format(ip_auto), default=ip_auto
            )
            peran_in = tanya(
                "Peran laptop ini? [1] Laptop A (2 node + Web + Seed)  [2] Laptop B (2 node saja) [1]: ",
                default="1",
            )
            peran = "B" if peran_in.strip().upper() in ("2", "B") else "A"
        else:
            ip_sendiri = ip_auto
            peran = "A"

        reset_in = tanya("Reset data lama agar mulai bersih? (y/N): ", default="n")
        lakukan_reset = reset_in.lower() in ("y", "ya", "yes")
    else:
        ip_teman = (args.ip_teman or "").strip()
        ip_sendiri = (args.ip_sendiri or ip_auto).strip()
        peran = (args.peran or "A").upper()
        lakukan_reset = args.reset

    jalankan_web = (not args.tanpa_web) and (peran == "A" or not ip_teman)
    jalankan_seed = (not args.tanpa_seed) and jalankan_web

    if lakukan_reset:
        reset_data()

    prefix = "laptopA" if peran == "A" else "laptopB"
    node1_id = "{}-node1".format(prefix) if ip_teman else "node1"
    node2_id = "{}-node2".format(prefix) if ip_teman else "node2"

    if ip_teman:
        peers1 = "127.0.0.1:6002,{0}:6001,{0}:6002".format(ip_teman)
        peers2 = "127.0.0.1:6001,{0}:6001,{0}:6002".format(ip_teman)
        iklan1 = "{}:6001".format(ip_sendiri)
        iklan2 = "{}:6002".format(ip_sendiri)
        urls_pantau = (
            "http://127.0.0.1:5001,http://127.0.0.1:5002,"
            "http://{0}:5001,http://{0}:5002"
        ).format(ip_teman)
    else:
        peers1 = "127.0.0.1:6002"
        peers2 = "127.0.0.1:6001"
        iklan1 = None
        iklan2 = None
        urls_pantau = "http://127.0.0.1:5001,http://127.0.0.1:5002"

    cmd_node1 = [
        py,
        "node.py",
        "--node-id",
        node1_id,
        "--http-port",
        "5001",
        "--p2p-port",
        "6001",
        "--peers",
        peers1,
        "--difficulty",
        str(args.difficulty),
        "--debug",
        "--data-dir",
        os.path.join("data", "node1"),
    ]
    if iklan1:
        cmd_node1.extend(["--alamat-iklan", iklan1])

    cmd_node2 = [
        py,
        "node.py",
        "--node-id",
        node2_id,
        "--http-port",
        "5002",
        "--p2p-port",
        "6002",
        "--peers",
        peers2,
        "--difficulty",
        str(args.difficulty),
        "--debug",
        "--data-dir",
        os.path.join("data", "node2"),
    ]
    if iklan2:
        cmd_node2.extend(["--alamat-iklan", iklan2])

    print()
    print("[1/3] Menyalakan {} (HTTP 5001 / P2P 6001)...".format(node1_id))
    buka_jendela("{} (HTTP 5001 / P2P 6001)".format(node1_id), cmd_node1)

    print("[2/3] Menyalakan {} (HTTP 5002 / P2P 6002)...".format(node2_id))
    buka_jendela("{} (HTTP 5002 / P2P 6002)".format(node2_id), cmd_node2)

    print("Menunggu {} siap...".format(node1_id))
    siap = tunggu_node_siap("http://127.0.0.1:5001/status", timeout=15)
    if not siap:
        print("[PERINGATAN] Node 1 belum merespons dalam 15 detik. Cek jendela terminal node1.")

    if jalankan_seed and siap:
        print("[SEED] Menyiapkan contract & data awal (idempoten)...")
        hasil_seed = subprocess.run(
            [py, os.path.join("tools", "seed_demo.py"), "--node", "http://127.0.0.1:5001"],
            cwd=ROOT,
        )
        if hasil_seed.returncode != 0:
            print("[PERINGATAN] Seed selesai dengan error (kode {}).".format(hasil_seed.returncode))

    if jalankan_web:
        print("[3/3] Menyalakan Web Flask (port 8000)...")
        buka_jendela(
            "Web Flask Laporan Masyarakat (8000)",
            [py, "-m", "webapp.app"],
            env={
                "NODE_URL": "http://127.0.0.1:5001",
                "NODE_URLS_PANTAU": urls_pantau,
            },
        )
    else:
        print("[3/3] Mode Laptop B: Web tidak dijalankan di sini (pakai Web dari Laptop A).")

    print()
    print("=" * 60)
    print("  SELESAI DILUNCURKAN")
    print("=" * 60)
    if jalankan_web:
        print("Web lokal  : http://127.0.0.1:8000")
        if ip_teman:
            print("Web LAN    : http://{}:8000 (bisa dibuka dari laptop teman)".format(ip_sendiri))
        print("Pantau node: http://127.0.0.1:8000/jaringan")
    elif ip_teman:
        print("Buka web dari Laptop A: http://{}:8000/jaringan".format(ip_teman))

    if ip_teman:
        print()
        print("Catatan 2 Laptop:")
        print("- Pastikan di laptop teman juga menjalankan 'mulai' dengan IP teman = {}".format(ip_sendiri))
        print("- Jika koneksi antar laptop gagal, buka Firewall (PowerShell Admin) di kedua laptop:")
        print(
            '  New-NetFirewallRule -DisplayName "Blockchain PB2" -Direction Inbound '
            "-Protocol TCP -LocalPort 5001,5002,6001,6002,8000 -Action Allow"
        )
    print()


if __name__ == "__main__":
    main()
