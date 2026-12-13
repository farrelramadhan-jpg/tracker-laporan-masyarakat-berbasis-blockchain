# Paket Context AI — Project Based 2

Letakkan folder ini di repo pada `docs/ai/`. Isinya:

| File | Isi |
|---|---|
| `00_ATURAN_AI.md` | Aturan kerja, batasan scope, larangan, kapan harus berhenti & bertanya |
| `01_CONTEXT.md` | Kondisi kode PB1, masukan dosen, spesifikasi teknis lengkap PB2 |
| `02_TASKS.md` | Task T0–T12 berurutan + DoD, matriks checkpoint, naskah demo, pembagian peran |

## Prompt pembuka (salin ke AI lain, lampirkan ketiga file + kode repo)

```
Kamu membantu kelompok kami mengerjakan Project Based 2 Teknologi Blockchain.
Baca berurutan: docs/ai/00_ATURAN_AI.md, docs/ai/01_CONTEXT.md, docs/ai/02_TASKS.md,
lalu baca kode di repo (blockchain.py, node.py).
Patuhi 00_ATURAN_AI.md tanpa pengecualian. Jangan menambah fitur di luar 02_TASKS.md.
Kerjakan HANYA task <Tn> sekarang. Sebelum menulis kode, ringkas dalam 5–10 poin apa
yang akan kamu ubah dan sebutkan bagian spesifikasi yang kurang jelas (jika ada).
Setelah selesai, laporkan sesuai format di 00_ATURAN_AI.md §4.5.
```

Ganti `<Tn>` dengan task yang sedang dikerjakan (mulai dari `T0`). Satu sesi AI = satu task, supaya
riwayat commit per anggota tetap rapi.
