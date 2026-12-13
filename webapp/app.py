"""
webapp/app.py - Aplikasi web CRUD Flask untuk PB2 Blockchain Laporan Masyarakat.

Prinsip wajib:
- Aturan bisnis HANYA ditegakkan oleh smart contract di node; controller Flask tidak
  melakukan pengecekan status/kepemilikan/peran, dan UI tidak menyembunyikan tombol aksi.
- SQLite hanya read-model hasil sinkronisasi satu arah dari chain.
Jalankan dari root repo: python -m webapp.app
Kompatibel Python >= 3.8.
"""
import os
from flask import Flask, flash, redirect, render_template, request, session, url_for

from blockchain import Wallet
from contract import KATEGORI_VALID, alamat_contract
from webapp.db import (
    ambil_laporan_db,
    ambil_meta,
    daftar_laporan_db,
    daftar_petugas_db,
)
from webapp.indexer import Indexer
from webapp.klien_node import KlienNode

DAFTAR_IDENTITAS = [
    ("warga01", "Warga 01"),
    ("warga02", "Warga 02"),
    ("petugas_pu", "Petugas Dinas PU"),
    ("admin", "Admin Dinas"),
]
STATUS_PILIHAN = ["DILAPORKAN", "DIVERIFIKASI", "DIPROSES", "SELESAI", "DITOLAK"]


def buat_app(konfig=None):
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    konfig = konfig or {}
    node_url = konfig.get("NODE_URL") or os.environ.get("NODE_URL", "http://127.0.0.1:5001")
    pantau_env = konfig.get("NODE_URLS_PANTAU") or os.environ.get(
        "NODE_URLS_PANTAU", node_url
    )
    if isinstance(pantau_env, str):
        node_urls_pantau = [u.strip() for u in pantau_env.split(",") if u.strip()]
    else:
        node_urls_pantau = list(pantau_env)

    db_path = konfig.get("DB_PATH") or os.environ.get(
        "DB_PATH", os.path.join("webapp", "data", "app.db")
    )
    keys_dir = konfig.get("KEYS_DIR") or os.environ.get(
        "KEYS_DIR", os.path.join("webapp", "keys")
    )
    contract_env = konfig.get("CONTRACT_ADDRESS")
    if contract_env is None:
        contract_env = os.environ.get("CONTRACT_ADDRESS", "").strip() or None

    app.secret_key = konfig.get("FLASK_SECRET") or os.environ.get(
        "FLASK_SECRET", "rahasia-demo-pb2"
    )
    app.config["NODE_URL"] = node_url
    app.config["NODE_URLS_PANTAU"] = node_urls_pantau
    app.config["DB_PATH"] = db_path
    app.config["KEYS_DIR"] = keys_dir
    app.config["CONTRACT_ADDRESS"] = contract_env

    klien = KlienNode(node_url)
    indexer = Indexer(klien, db_path, contract_address=contract_env)
    app.klien = klien
    app.indexer = indexer

    wallets = {}
    for nama, _ in DAFTAR_IDENTITAS:
        wallets[nama] = Wallet(nama, folder=keys_dir)
    app.wallets = wallets

    def wallet_aktif():
        nama = session.get("identitas", "warga01")
        if nama not in wallets:
            nama = "warga01"
        return wallets[nama]

    def cari_alamat_contract():
        if contract_env:
            return contract_env
        st, resp = klien.contracts()
        if st == 200:
            for c in resp.get("contracts", []):
                if c.get("nama") == "KontrakLaporan":
                    return c.get("alamat")
        return ambil_meta(db_path, "alamat_contract") or None

    def eksekusi_tulis(tipe, isi):
        """Alur tulis standar §8.2: ambil nonce -> sign -> kirim tx -> mine -> sinkron."""
        w = wallet_aktif()
        st_n, info_n = klien.nonce(w.alamat)
        if st_n != 200:
            flash(
                "Gagal mengambil nonce dari node: {}".format(
                    info_n.get("pesan", "node tidak terjangkau")
                ),
                "gagal",
            )
            return False, None
        nonce_tx = info_n["berikutnya"]
        tx = w.buat_transaksi(tipe, isi, nonce=nonce_tx)

        st_tx, resp_tx = klien.kirim_transaksi(tx)
        if st_tx != 201 or not resp_tx.get("diterima"):
            flash(resp_tx.get("pesan", "Transaksi ditolak oleh node"), "gagal")
            return False, resp_tx

        st_m, resp_m = klien.mine(siarkan=True)
        if st_m != 200 or not resp_m.get("berhasil"):
            flash(
                "Mining gagal: {}".format(resp_m.get("pesan", "kesalahan node")),
                "gagal",
            )
            return False, resp_m

        indexer.sinkron()
        flash(
            "Tercatat di block #{} (nonce PoW {}, nonce transaksi {})".format(
                resp_m["index"], resp_m["nonce"], nonce_tx
            ),
            "sukses",
        )
        return True, {"mine": resp_m, "nonce_tx": nonce_tx, "pengirim": w.alamat}

    @app.context_processor
    def konteks_global():
        w = wallet_aktif()
        st_n, info_n = klien.nonce(w.alamat)
        nonce_aktif = info_n.get("berikutnya") if st_n == 200 else "?"
        return {
            "daftar_identitas": DAFTAR_IDENTITAS,
            "identitas_aktif": w.nama,
            "alamat_aktif": w.alamat,
            "nonce_aktif": nonce_aktif,
            "wallets_info": {k: v.alamat for k, v in wallets.items()},
            "node_url": node_url,
        }

    # ---- Identitas & Beranda ---------------------------------------------
    @app.route("/identitas", methods=["POST"])
    def ganti_identitas():
        pilihan = request.form.get("identitas", "warga01")
        if pilihan in wallets:
            session["identitas"] = pilihan
            flash(
                "Identitas aktif diganti ke {} ({})".format(
                    pilihan, wallets[pilihan].alamat[:14]
                ),
                "info",
            )
        return redirect(request.referrer or url_for("beranda"))

    @app.route("/")
    def beranda():
        st_s, status = klien.status()
        st_v, validasi = klien.validate()
        addr = cari_alamat_contract()
        return render_template(
            "index.html",
            node_online=(st_s == 200),
            status=status if st_s == 200 else {},
            validasi=validasi if st_v == 200 else None,
            alamat_contract=addr,
        )

    # ---- CRUD Laporan ----------------------------------------------------
    @app.route("/laporan")
    def daftar_laporan():
        indexer.sinkron()
        baris = daftar_laporan_db(db_path, aktif=True)
        return render_template("laporan_daftar.html", daftar=baris)

    @app.route("/laporan/nonaktif")
    def daftar_laporan_nonaktif():
        indexer.sinkron()
        baris = daftar_laporan_db(db_path, aktif=False)
        return render_template("laporan_nonaktif.html", daftar=baris)

    @app.route("/laporan/baru", methods=["GET", "POST"])
    def buat_laporan_baru():
        if request.method == "POST":
            addr = cari_alamat_contract()
            if not addr:
                flash("Contract belum dideploy. Silakan deploy di halaman Contract.", "gagal")
                return redirect(url_for("halaman_contract"))
            isi = {
                "alamat_contract": addr,
                "fungsi": "buat_laporan",
                "args": {
                    "judul": request.form.get("judul", ""),
                    "lokasi": request.form.get("lokasi", ""),
                    "kategori": request.form.get("kategori", ""),
                    "deskripsi": request.form.get("deskripsi", ""),
                },
            }
            ok, _ = eksekusi_tulis("CALL_CONTRACT", isi)
            if ok:
                return redirect(url_for("daftar_laporan"))
        return render_template(
            "laporan_baru.html", kategori_list=sorted(KATEGORI_VALID)
        )

    @app.route("/laporan/<lid>")
    def detail_laporan(lid):
        addr = cari_alamat_contract()
        laporan = ambil_laporan_db(db_path, lid)
        riwayat = []
        sumber_error = None
        if addr:
            st_l, resp_l = klien.baca_contract(addr, "lihat_laporan", {"id_laporan": lid})
            if st_l == 200 and resp_l.get("berhasil"):
                laporan = resp_l["hasil"]
            st_r, resp_r = klien.baca_contract(addr, "riwayat_laporan", {"id_laporan": lid})
            if st_r == 200 and resp_r.get("berhasil"):
                riwayat = resp_r["hasil"]
            else:
                sumber_error = resp_r.get("pesan")
        return render_template(
            "laporan_detail.html",
            laporan=laporan,
            lid=lid,
            riwayat=riwayat,
            sumber_error=sumber_error,
        )

    @app.route("/laporan/<lid>/ubah", methods=["GET", "POST"])
    def ubah_laporan(lid):
        addr = cari_alamat_contract()
        laporan = ambil_laporan_db(db_path, lid)
        if addr and laporan is None:
            st_l, resp_l = klien.baca_contract(addr, "lihat_laporan", {"id_laporan": lid})
            if st_l == 200 and resp_l.get("berhasil"):
                laporan = resp_l["hasil"]
        if request.method == "POST":
            if not addr:
                flash("Contract belum dideploy.", "gagal")
                return redirect(url_for("halaman_contract"))
            isi = {
                "alamat_contract": addr,
                "fungsi": "ubah_laporan",
                "args": {
                    "id_laporan": lid,
                    "judul": request.form.get("judul", ""),
                    "lokasi": request.form.get("lokasi", ""),
                    "kategori": request.form.get("kategori", ""),
                    "deskripsi": request.form.get("deskripsi", ""),
                },
            }
            ok, _ = eksekusi_tulis("CALL_CONTRACT", isi)
            if ok:
                return redirect(url_for("detail_laporan", lid=lid))
        return render_template(
            "laporan_ubah.html",
            laporan=laporan,
            lid=lid,
            kategori_list=sorted(KATEGORI_VALID),
        )

    @app.route("/laporan/<lid>/status", methods=["GET", "POST"])
    def ubah_status_laporan(lid):
        addr = cari_alamat_contract()
        laporan = ambil_laporan_db(db_path, lid)
        if addr and laporan is None:
            st_l, resp_l = klien.baca_contract(addr, "lihat_laporan", {"id_laporan": lid})
            if st_l == 200 and resp_l.get("berhasil"):
                laporan = resp_l["hasil"]
        if request.method == "POST":
            if not addr:
                flash("Contract belum dideploy.", "gagal")
                return redirect(url_for("halaman_contract"))
            isi = {
                "alamat_contract": addr,
                "fungsi": "ubah_status",
                "args": {
                    "id_laporan": lid,
                    "status_baru": request.form.get("status_baru", ""),
                    "catatan": request.form.get("catatan", ""),
                },
            }
            ok, _ = eksekusi_tulis("CALL_CONTRACT", isi)
            if ok:
                return redirect(url_for("detail_laporan", lid=lid))
        return render_template(
            "laporan_status.html",
            laporan=laporan,
            lid=lid,
            status_list=STATUS_PILIHAN,
        )

    @app.route("/laporan/<lid>/hapus", methods=["GET", "POST"])
    def hapus_laporan(lid):
        addr = cari_alamat_contract()
        laporan = ambil_laporan_db(db_path, lid)
        if request.method == "POST":
            if not addr:
                flash("Contract belum dideploy.", "gagal")
                return redirect(url_for("halaman_contract"))
            isi = {
                "alamat_contract": addr,
                "fungsi": "hapus_laporan",
                "args": {
                    "id_laporan": lid,
                    "alasan": request.form.get("alasan", ""),
                },
            }
            ok, _ = eksekusi_tulis("CALL_CONTRACT", isi)
            if ok:
                return redirect(url_for("daftar_laporan_nonaktif"))
        return render_template("laporan_hapus.html", laporan=laporan, lid=lid)

    # ---- Smart Contract --------------------------------------------------
    @app.route("/contract")
    def halaman_contract():
        addr = cari_alamat_contract()
        info_c = None
        if addr:
            st, resp = klien.baca_contract(addr, "info_contract")
            if st == 200 and resp.get("berhasil"):
                info_c = resp["hasil"]
        return render_template(
            "contract.html",
            alamat_contract=addr,
            info_contract=info_c,
            petugas_db=daftar_petugas_db(db_path),
        )

    @app.route("/contract/deploy", methods=["POST"])
    def deploy_contract():
        nama_instansi = request.form.get("nama_instansi", "Dinas PU Kota Palu")
        ok, hasil = eksekusi_tulis(
            "DEPLOY_CONTRACT",
            {
                "nama_contract": "KontrakLaporan",
                "args": {"nama_instansi": nama_instansi},
            },
        )
        if ok and hasil:
            addr_baru = alamat_contract(hasil["pengirim"], hasil["nonce_tx"])
            flash("Alamat contract baru: {}".format(addr_baru), "info")
        return redirect(url_for("halaman_contract"))

    @app.route("/contract/petugas", methods=["POST"])
    def daftar_petugas():
        addr = cari_alamat_contract()
        if not addr:
            flash("Contract belum dideploy.", "gagal")
            return redirect(url_for("halaman_contract"))
        isi = {
            "alamat_contract": addr,
            "fungsi": "daftar_petugas",
            "args": {
                "alamat": request.form.get("alamat", ""),
                "nama": request.form.get("nama", ""),
            },
        }
        eksekusi_tulis("CALL_CONTRACT", isi)
        return redirect(url_for("halaman_contract"))

    # ---- Integritas & Replay DB (T9) -------------------------------------
    @app.route("/integritas")
    def halaman_integritas():
        st_v, validasi = klien.validate()
        checksum_sekarang = indexer.checksum_tampilan()
        return render_template(
            "integritas.html",
            validasi=validasi if st_v == 200 else None,
            checksum_sekarang=checksum_sekarang,
            checksum_sebelum=session.get("checksum_sebelum"),
            checksum_kosong=session.get("checksum_kosong"),
            checksum_sesudah=session.get("checksum_sesudah"),
            tinggi_terindeks=ambil_meta(db_path, "tinggi_terindeks", "0"),
            hash_terindeks=ambil_meta(db_path, "hash_ujung_terindeks", "-"),
            jumlah_laporan_db=len(daftar_laporan_db(db_path, aktif=True))
            + len(daftar_laporan_db(db_path, aktif=False)),
        )

    @app.route("/integritas/verifikasi", methods=["POST"])
    def aksi_verifikasi():
        st_v, validasi = klien.validate()
        if st_v != 200:
            flash("Gagal menghubungi node untuk verifikasi.", "gagal")
        elif validasi.get("valid"):
            flash(
                "VALID — {} block konsisten".format(validasi.get("tinggi", 0)),
                "sukses",
            )
        else:
            flash(
                "TIDAK VALID — block pertama rusak #{}: {}".format(
                    validasi.get("index_rusak"), validasi.get("alasan")
                ),
                "gagal",
            )
        return redirect(url_for("halaman_integritas"))

    @app.route("/integritas/kosongkan", methods=["POST"])
    def aksi_kosongkan_db():
        session["checksum_sebelum"] = indexer.checksum_tampilan()
        session["checksum_kosong"] = indexer.kosongkan_db()
        session.pop("checksum_sesudah", None)
        flash(
            "Database SQLite dikosongkan. Checksum sebelum = {}".format(
                session["checksum_sebelum"][:16]
            ),
            "info",
        )
        return redirect(url_for("halaman_integritas"))

    @app.route("/integritas/rebuild", methods=["POST"])
    def aksi_rebuild_db():
        hasil = indexer.rebuild_dari_chain()
        if not hasil.get("berhasil"):
            idx = hasil.get("index_rusak")
            info_idx = " (block #{})".format(idx) if idx is not None else ""
            flash(
                "Rebuild ditolak{}: {}".format(info_idx, hasil.get("alasan")),
                "gagal",
            )
        else:
            session["checksum_sesudah"] = hasil["checksum"]
            flash(
                "DB dibangun ulang dari chain ({} block). Checksum sesudah = {}".format(
                    hasil["tinggi"], hasil["checksum"][:16]
                ),
                "sukses",
            )
        return redirect(url_for("halaman_integritas"))

    # ---- Jaringan & Pemeriksaan (T9) -------------------------------------
    @app.route("/jaringan")
    def halaman_jaringan():
        ledger_semua = []
        for url in node_urls_pantau:
            kn = KlienNode(url, timeout=5)
            st_l, data_l = kn.ledger()
            if st_l == 200:
                ledger_semua.append(
                    {
                        "url": url,
                        "terjangkau": True,
                        "node_id": data_l.get("node_id"),
                        "tinggi": data_l.get("tinggi"),
                        "hash_ujung": data_l.get("hash_ujung", ""),
                        "genesis_hash": data_l.get("genesis_hash", ""),
                        "sinkron": data_l.get("sinkron"),
                        "blocks": data_l.get("blocks", []),
                    }
                )
            else:
                ledger_semua.append(
                    {
                        "url": url,
                        "terjangkau": False,
                        "node_id": "-",
                        "tinggi": "-",
                        "hash_ujung": "",
                        "genesis_hash": "",
                        "sinkron": False,
                        "blocks": [],
                    }
                )

        # Tandai konsistensi lintas node yang terjangkau
        ujung_set = {
            (n["tinggi"], n["hash_ujung"]) for n in ledger_semua if n["terjangkau"]
        }
        lintas_sinkron = len(ujung_set) <= 1

        st_c, conn_data = klien.connections()
        st_p, pool_data = klien.pool()
        st_r, rej_data = klien.rejections()

        cek_alamat = request.args.get("cek_alamat", "").strip()
        hasil_nonce = None
        if cek_alamat:
            st_n, data_n = klien.nonce(cek_alamat)
            hasil_nonce = data_n if st_n == 200 else {"error": data_n.get("pesan")}

        cek_block = request.args.get("cek_block", "").strip()
        hasil_pow = None
        if cek_block != "":
            try:
                idx_b = int(cek_block)
                st_b, data_b = klien.cek_pow(idx_b)
                hasil_pow = data_b if st_b == 200 else {"error": data_b.get("pesan")}
            except ValueError:
                hasil_pow = {"error": "Nomor block harus berupa bilangan bulat"}

        return render_template(
            "jaringan.html",
            ledger_semua=ledger_semua,
            lintas_sinkron=lintas_sinkron,
            koneksi=conn_data.get("koneksi", []) if st_c == 200 else [],
            pool=pool_data.get("pool", []) if st_p == 200 else [],
            penolakan=rej_data.get("penolakan", []) if st_r == 200 else [],
            cek_alamat=cek_alamat,
            hasil_nonce=hasil_nonce,
            cek_block=cek_block,
            hasil_pow=hasil_pow,
            auto_refresh=request.args.get("auto") == "1",
        )

    @app.route("/jaringan/resolve", methods=["POST"])
    def aksi_resolve():
        st, resp = klien.resolve()
        if st != 200:
            flash("Resolve gagal: {}".format(resp.get("pesan", "error")), "gagal")
        else:
            indexer.sinkron()
            if resp.get("diganti"):
                flash(
                    "Resolve selesai: rantai diganti menjadi {} block".format(
                        resp.get("panjang_rantai")
                    ),
                    "sukses",
                )
            else:
                flash(
                    "Resolve selesai: rantai lokal sudah terpanjang ({} block)".format(
                        resp.get("panjang_rantai")
                    ),
                    "info",
                )
        return redirect(url_for("halaman_jaringan"))

    return app


def main():
    port = int(os.environ.get("WEB_PORT", "8000"))
    app = buat_app()
    app.run(host="0.0.0.0", port=port, debug=False)


if __name__ == "__main__":
    main()
