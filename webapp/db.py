"""
webapp/db.py - Skema & koneksi SQLite untuk indeks/state terkini (read model).

Chain adalah satu-satunya sumber kebenaran. Modul ini tidak pernah menulis ke chain.
Kompatibel Python >= 3.8.
"""
import os
import sqlite3


SKEMA_SQL = """
CREATE TABLE IF NOT EXISTS laporan (
    id TEXT PRIMARY KEY,
    judul TEXT,
    lokasi TEXT,
    kategori TEXT,
    deskripsi TEXT,
    status TEXT,
    pelapor TEXT,
    aktif INTEGER,
    alasan_hapus TEXT,
    dibuat_block INTEGER,
    dibuat_waktu TEXT,
    diubah_block INTEGER,
    diubah_waktu TEXT
);

CREATE TABLE IF NOT EXISTS petugas (
    alamat TEXT PRIMARY KEY,
    nama TEXT,
    block INTEGER
);

CREATE TABLE IF NOT EXISTS meta (
    kunci TEXT PRIMARY KEY,
    nilai TEXT
);
"""


def koneksi_db(db_path):
    folder = os.path.dirname(os.path.abspath(db_path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def inisialisasi_db(db_path):
    conn = koneksi_db(db_path)
    try:
        conn.executescript(SKEMA_SQL)
        conn.commit()
    finally:
        conn.close()


def daftar_laporan_db(db_path, aktif=True):
    conn = koneksi_db(db_path)
    try:
        cur = conn.execute(
            "SELECT * FROM laporan WHERE aktif = ? ORDER BY dibuat_block DESC, id ASC",
            (1 if aktif else 0,),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def ambil_laporan_db(db_path, lid):
    conn = koneksi_db(db_path)
    try:
        cur = conn.execute("SELECT * FROM laporan WHERE id = ?", (lid,))
        row = cur.fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def daftar_petugas_db(db_path):
    conn = koneksi_db(db_path)
    try:
        cur = conn.execute("SELECT * FROM petugas ORDER BY block ASC, alamat ASC")
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def ambil_meta(db_path, kunci, default=None):
    conn = koneksi_db(db_path)
    try:
        cur = conn.execute("SELECT nilai FROM meta WHERE kunci = ?", (kunci,))
        row = cur.fetchone()
        return row["nilai"] if row is not None else default
    finally:
        conn.close()
