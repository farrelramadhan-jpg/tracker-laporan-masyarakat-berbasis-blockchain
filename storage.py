"""
storage.py - Persistensi rantai block secara atomik ke <DATA_DIR>/chain.json.

Pool transaksi tidak dipersistensi (hanya di memori).
Kompatibel Python >= 3.8.
"""
import json
import os

from blockchain import DEFAULT_DIFFICULTY, buat_genesis


NAMA_FILE_CHAIN = "chain.json"


def path_chain(data_dir):
    return os.path.join(data_dir, NAMA_FILE_CHAIN)


def simpan_chain(data_dir, chain):
    """Simpan daftar block ke <data_dir>/chain.json secara atomik (.tmp -> os.replace)."""
    os.makedirs(data_dir, exist_ok=True)
    target = path_chain(data_dir)
    sementara = target + ".tmp"
    isi = json.dumps(chain, indent=2, sort_keys=True)
    with open(sementara, "w", encoding="utf-8") as f:
        f.write(isi)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    os.replace(sementara, target)
    return target


def muat_chain(data_dir, validator=None, difficulty=DEFAULT_DIFFICULTY):
    """Muat chain dari <data_dir>/chain.json.

    Mengembalikan (chain, info):
      - Jika file tidak ada -> mulai dari genesis baru, info["ada_file"] = False.
      - Jika file ada dan valid -> kembalikan chain tersebut, info["valid"] = True.
      - Jika file ada tetapi isi rantai tidak valid -> TETAP kembalikan chain yang dimuat
        dengan info["valid"] = False dan index_rusak agar node bisa mencatat [CP9] dan
        memperbaiki lewat resolve.
      - Jika file rusak secara sintaks JSON / bukan list -> fallback genesis dengan
        info["valid"] = False.
    """
    target = path_chain(data_dir)
    if not os.path.exists(target):
        return [buat_genesis(difficulty)], {
            "ada_file": False,
            "valid": True,
            "index_rusak": None,
            "alasan": "file belum ada, mulai dari genesis",
            "detail": "",
        }

    try:
        with open(target, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        return [buat_genesis(difficulty)], {
            "ada_file": True,
            "valid": False,
            "index_rusak": 0,
            "alasan": "file chain.json rusak: {}".format(e),
            "detail": "",
        }

    if not isinstance(data, list) or not data:
        return [buat_genesis(difficulty)], {
            "ada_file": True,
            "valid": False,
            "index_rusak": 0,
            "alasan": "format chain.json bukan daftar block yang valid",
            "detail": "",
        }

    if validator is not None:
        hasil = validator(data)
        info = dict(hasil)
        info["ada_file"] = True
        return data, info

    return data, {
        "ada_file": True,
        "valid": True,
        "index_rusak": None,
        "alasan": "dimuat tanpa validator",
        "detail": "",
    }
