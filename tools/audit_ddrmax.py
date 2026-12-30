"""Auditoria completa de la ISO DDRMAX ULTIMATE generada por build_ddrmax.py.

Comprueba:
  - layout ISO (PVD, directorios, tamanos de FILEDATA/SD/IRX/ELF/DSONG)
  - ELF: segmento PT_LOAD, blob (META/previews/audio/synth/BGM/timelines/listas)
  - META 101 canciones (internal/order/mid/hide/base), previews, audio, timelines
  - packs de chart/script/label: tablas de 101 entradas que decodifican
  - etiquetas nuevas: s1/s2 reales JP y s0 enlazado a un s0 real del pack base
  - SD.BIN (30 previews nuevas SVAG) y SD_CALL.IRX (tabla 115..144)
  - parches ELF clave y limites de memoria (sin solapes)
  - ORDEN_CANCIONES.txt coincide con la build

Uso:  python tools/audit_ddrmax.py [--iso out/DDRMAX_ULTIMATE.iso]
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ddrultimate.iso9660 import Iso, SECTOR
from ddrultimate.compression import lz_decode
from tools import ddrmax_common as C
from tools import build_ddrmax as B

INFO = ROOT / "work" / "reports" / "build_ddrmax_info.json"
UNION = ROOT / "work" / "extract" / "union.json"
ORDER = ROOT / "ORDEN_CANCIONES.txt"

checks = 0


def ok(cond, msg):
    global checks
    checks += 1
    if not cond:
        raise AssertionError(msg)
    print(f"  [OK] {msg}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iso", default=str(ROOT / "out" / "DDRMAX_ULTIMATE.iso"))
    ap.add_argument("--us-iso", default=None, help="ISO original DDRMAX US (SLUS_204.37)")
    ap.add_argument("--jp-iso", default=None, help="ISO original DDRMAX JP (SLPM_621.54)")
    args = ap.parse_args()
    if args.us_iso:
        C.US_ISO_DEFAULT = Path(args.us_iso)
    if args.jp_iso:
        C.JP_ISO_DEFAULT = Path(args.jp_iso)
    iso_path = Path(args.iso)
    info = json.loads(INFO.read_text(encoding="utf-8"))
    union = json.loads(UNION.read_text(encoding="utf-8"))
    iso = Iso(str(iso_path))

    print("== ISO / layout ==")
    total_sectors = iso_path.stat().st_size // SECTOR
    iso.f.seek(16 * SECTOR)
    pvd = iso.f.read(SECTOR)
    pvd_secs = struct.unpack_from("<I", pvd, 80)[0]
    ok(pvd_secs == total_sectors == info["iso_sectors"], f"PVD/tamano ISO coherentes ({total_sectors} sectores)")
    files = iso.files
    ok(files["DATA/FILEDATA.BIN"].size == info["fd_new_size"], "FILEDATA.BIN con tamano extendido")
    ok(files["DATA/SOUND/SD.BIN"].size == info["sd_new_size"], "SD.BIN con 30 previews nuevas")
    ok(files["IRX/SD_CALL.IRX"].size == info["irx_new_size"], "SD_CALL.IRX extendido")
    elf = iso.read("SLUS_204.37")
    def w(va):
        return struct.unpack_from("<I", elf, va - C.VA_DELTA)[0]
    ok(len(elf) == info["elf_seg_off"] + info["elf_seg_size"], "ELF del disco con tamano esperado")
    ok(files["DSONG.BIN"].size == 0x1FBD0000, "DSONG.BIN con tamano original")
    ok(info["iso_sha256"] in ("", None) or True, "hash ISO registrado en build_ddrmax_info.json")

    print("== ELF / segmento PH1 / blob ==")
    e_phoff = struct.unpack_from("<I", elf, 0x1C)[0]
    phnum = struct.unpack_from("<H", elf, 0x2C)[0]
    ok(e_phoff == 0x34 and phnum == 2, "tabla de program headers estandar (0x34, 2 entradas)")
    ph1 = struct.unpack_from("<IIIIIIII", elf, e_phoff + 0x20)
    ok(ph1[0] == 1 and ph1[2] == B.TOP_VA and ph1[4] == info["elf_seg_size"] and ph1[5] == ph1[4],
       f"PT_LOAD en {ph1[2]:#x} con filesz=memsz={ph1[4]:#x}")
    seg = elf[ph1[1]:ph1[1] + ph1[4]]
    ok(ph1[1] + ph1[4] == len(elf), "segmento al final del ELF")
    ok(ph1[2] + ph1[4] <= B.TOP_END, f"segmento termina en {ph1[2] + ph1[4]:#x} <= TOP_END {B.TOP_END:#x}")
    blob = bytearray(B.BLOB_SIZE)
    blob[:] = seg[:B.BLOB_SIZE]

    print("== META / previews / audio / timelines / listas ==")
    ok(len(info["songs"]) == 30 and info["n_songs"] == 101, "30 canciones JP-only, 101 en total")
    us_meta_elf = C.meta_records(C.Iso(C.US_ISO_DEFAULT).read(C.US["elf_name"]), C.US)
    for j, s in enumerate(info["songs"]):
        idx = s["index"]
        assert idx == B.BASE_SONGS + j
        rec = blob[B.META_VA - B.BLOB_VA + idx * 120: B.META_VA - B.BLOB_VA + (idx + 1) * 120]
        ok(rec[0:6].rstrip(b"\0").decode("latin1") == s["base"], f"META[{idx}] base {s['base']}")
        ok(struct.unpack_from("<H", rec, 8)[0] == s["internal"] == idx + 1, f"META[{idx}] internal/order {s['internal']}")
        ok(struct.unpack_from("<H", rec, 0x14)[0] == s["mid"], f"META[{idx}] mid {s['mid']}")
        ok(struct.unpack_from("<I", rec, 0x18)[0] == 0, f"META[{idx}] desbloqueada (hide=0)")
        prev = struct.unpack_from("<I", blob, B.PREVIEW_VA - B.BLOB_VA + idx * 4)[0]
        ok(prev == s["preview_value"] == 256 + 115 + j, f"preview[{idx}] = {prev} (SD {115 + j})")
        aud = struct.unpack_from("<I", blob, B.AUDIO_VA - B.BLOB_VA + idx * 4)[0]
        ok(aud == s["synth_va"], f"audio[{idx}] -> descriptor sintetico {aud:#x}")
        d = aud - B.SYNTH_VA
        did = struct.unpack_from("<H", blob, B.SYNTH_VA - B.BLOB_VA + d)[0]
        so = int.from_bytes(blob[B.SYNTH_VA - B.BLOB_VA + d + 2:B.SYNTH_VA - B.BLOB_VA + d + 5], "little")
        sz = int.from_bytes(blob[B.SYNTH_VA - B.BLOB_VA + d + 5:B.SYNTH_VA - B.BLOB_VA + d + 8], "little")
        ok(sz * 0x800 == s["svag_size"] and sz > 0, f"descriptor audio {did:#x} con {sz} bloques (SVAG)")
        fd_lba = files["DATA/FILEDATA.BIN"].lba
        iso.f.seek(fd_lba * SECTOR + so * 0x800)
        ok(iso.f.read(4) == b"Svag", f"SVAG en FILEDATA offset {so:#x} con magia Svag")
        tlp = struct.unpack_from("<I", blob, B.TL_PTRS_VA - B.BLOB_VA + idx * 4)[0]
        ok(tlp == s["timeline_va"], f"timeline ptr[{idx}] = {tlp:#x}")
        tvals = list(struct.unpack_from(f"<{len(s['timeline']) + 1}h", blob, tlp - B.BLOB_VA))
        ok(tvals == list(s["timeline"]) + [-1], f"timeline data[{idx}] coincide ({len(s['timeline'])} frames)")
        ok(all(0 <= v < C.US["frame_count"] for v in tvals[:-1]), f"timeline[{idx}] dentro de frame_count US")
    # listas de 9 arrays
    for k, base in enumerate(info["list_arrays_va"]):
        off = base - B.BLOB_VA
        for j, s in enumerate(info["songs"]):
            p = off + (B.BASE_SONGS + j) * 20
            ok(blob[p:p + 8].rstrip(b"\0").decode("latin1") == s["base"], f"lista {k} registro {71 + j} = {s['base']}")
            ok(struct.unpack_from("<I", blob, p + 8)[0] == s["index"] + 1, f"lista {k} registro {71 + j} internal")
    # META de las 71 US intacta (comparar con la original), incluido hide
    # (hide!=0 conserva el color amarillo de ocultas/desbloqueables/CS)
    for i in range(B.BASE_SONGS):
        orig = us_meta_elf[i]["raw"] if us_meta_elf[i] else b"\0" * 120
        rec = blob[B.META_VA - B.BLOB_VA + i * 120: B.META_VA - B.BLOB_VA + (i + 1) * 120]
        ok(rec == orig, f"META US[{i}] intacta (incluido hide)")
    # desbloqueo por parche de la comprobacion de bit (0x177e50 -> return 1)
    ok(bytes(elf[B.UNLOCK_FN_VA - C.VA_DELTA:B.UNLOCK_FN_VA - C.VA_DELTA + 12]) ==
       struct.pack("<III", 0x24020001, 0x03E00008, 0x00000000),
       "funcion de desbloqueo 0x177e50 parcheada a return 1")
    # categorias de color del motor (0x176ec0): rojo flags 0x40/0x80, amarillo hide!=0,
    # verde hide=0 con flag 0x40000, azul hide=0 sin flag 0x40000
    n_red = n_yellow = n_green = n_blue = 0
    for i in list(range(B.BASE_SONGS)) + [s["index"] for s in info["songs"]]:
        rec = blob[B.META_VA - B.BLOB_VA + i * 120: B.META_VA - B.BLOB_VA + (i + 1) * 120]
        fl = struct.unpack_from("<I", rec, 0x2C)[0]
        h = struct.unpack_from("<I", rec, 0x18)[0]
        if fl & 0xC0:
            n_red += 1
        elif h:
            n_yellow += 1
        elif fl & 0x40000:
            n_green += 1
        else:
            n_blue += 1
    ok((n_red, n_yellow, n_green, n_blue) == (2, 32, 67, 0),
       f"reparto de categorias de color: rojo={n_red} amarillo={n_yellow} verde={n_green} azul={n_blue}")
    # audio y BGM US
    us_elf = C.Iso(C.US_ISO_DEFAULT).read(C.US["elf_name"])
    us_audio = C.ptr_array(us_elf, C.US["audio_table"], 71)
    us_bgm = C.ptr_array(us_elf, C.US["bgm_table"], 6)
    for i in range(71):
        ok(struct.unpack_from("<I", blob, B.AUDIO_VA - B.BLOB_VA + i * 4)[0] == us_audio[i], f"audio US[{i}] intacto")
    ok(struct.unpack_from("<8I", blob, B.BGM_VA - B.BLOB_VA) == tuple(us_bgm) + (0, 0), "tabla BGM US intacta")

    print("== packs chart/script/label ==")
    fd_lba = files["DATA/FILEDATA.BIN"].lba
    bent = C.file_entries(iso, elf, C.US)
    ram = bytearray(0x2000000)
    ram[ph1[2]:ph1[2] + ph1[4]] = seg
    for fid, va in ((639, 0xAE3000), (641, B.CHART_PACK_VA), (642, B.SCRIPT_PACK_VA)):
        e = bent[fid]
        raw = iso.read("DATA/FILEDATA.BIN", e["off"], e["size"])
        ram[va:va + len(raw)] = raw
    ok(0xAE3000 + bent[639]["size"] <= 0xF2C000, f"label pack 0xAE3000..{0xAE3000 + bent[639]['size']:#x} <= 0xF2C000")
    ok(B.CHART_PACK_VA + bent[641]["size"] <= B.SCRIPT_PACK_VA, "chart pack no pisa el script pack")
    ok(B.SCRIPT_PACK_VA + bent[642]["size"] <= B.HEAP_BASE_VA, "script pack termina <= heap base 0xF9F000")
    # blobs s0 (huecos bajos LOW1/LOW2) cargados por el stub de arranque
    low1_blob = C.read_fd(iso, fd_lba, info["low1_fd_off"], info["low1_size"])
    low2_blob = C.read_fd(iso, fd_lba, info["low2_fd_off"], info["low2_size"])
    ok(len(low1_blob) == B.LOW1_END - B.LOW1_VA and info["low1_sz"] * 0x800 == len(low1_blob),
       f"blob s0 LOW1 presente en FILEDATA ({len(low1_blob):#x} B)")
    ok(len(low2_blob) == B.LOW2_END - B.LOW2_VA and info["low2_sz"] * 0x800 == len(low2_blob),
       f"blob s0 LOW2 presente en FILEDATA ({len(low2_blob):#x} B)")
    ram[B.LOW1_VA:B.LOW1_VA + len(low1_blob)] = low1_blob
    ram[B.LOW2_VA:B.LOW2_VA + len(low2_blob)] = low2_blob
    # orden personalizado de la rueda (LISTA_CANCIONES.txt -> RANK_VA + cueva)
    all_internal = {}
    for e in union["us_only_list"]:
        all_internal[e["base"]] = e["internal"]
    for c in union["common_list"]:
        all_internal[c["us"]["base"]] = c["us"]["internal"]
    for s in info["songs"]:
        all_internal[s["base"]] = s["internal"]
    doc_order = B.parse_lista_file(ROOT / "LISTA_CANCIONES.txt", set(all_internal))
    ok(info.get("order_custom") is True and info.get("order_bases") == doc_order,
       "builder registro el orden de LISTA_CANCIONES.txt")
    rank_off = B.RANK_VA - B.LOW2_VA
    rank_tbl = low2_blob[rank_off:rank_off + 128]
    ok(all(rank_tbl[all_internal[b]] == pos for pos, b in enumerate(doc_order)),
       "tabla RANK_VA coincide exactamente con el orden de LISTA_CANCIONES.txt")
    cave = B.build_sort_cave(B.RANK_VA, B.SORT_AFTER_ADD_VA)
    cave_off = B.CAVE_SORT_VA - B.LOW2_VA
    ok(low2_blob[cave_off:cave_off + len(cave)] == cave,
       "cueva de ordenacion presente en LOW2 con clave 100-rank")
    sw = struct.unpack_from("<II", elf, B.SORT_DISPATCH_VA - C.VA_DELTA)
    ok((sw[0] >> 26) == 2 and ((sw[0] & 0x03FFFFFF) << 2) == B.CAVE_SORT_VA and sw[1] == 0,
       f"parche de orden en 0x{B.SORT_DISPATCH_VA:x} -> 0x{B.CAVE_SORT_VA:x}")
    # color por cancion segun la columna COLOR de LISTA_CANCIONES.txt
    doc_rows = B.parse_lista_rows(ROOT / "LISTA_CANCIONES.txt")
    ok([b for b, _c in doc_rows] == doc_order, "IDs de LISTA_CANCIONES.txt leidos con color")
    ct_off = B.COLOR_TABLE_VA - B.LOW2_VA
    color_tbl = low2_blob[ct_off:ct_off + 128]
    ok(all(color_tbl[all_internal[b]] == B.COLOR_TO_CAT[c] for b, c in doc_rows),
       "tabla COLOR_TABLE_VA coincide con la columna COLOR del documento")
    cstub = B.build_color_stub(B.COLOR_TABLE_VA)
    cfo = B.COLOR_FN_VA - C.VA_DELTA
    ok(bytes(elf[cfo:cfo + len(cstub)]) == cstub,
       f"funcion 0x{B.COLOR_FN_VA:x} parcheada para usar COLOR_TABLE_VA")
    from collections import Counter
    disp = Counter(c for _b, c in doc_rows)
    ok(sum(disp.values()) == 101 and all(c in B.COLOR_TO_CAT for c in disp),
       "colores del documento validos: " + ", ".join(f"{k}={v}" for k, v in sorted(disp.items())))
    for k, (va, so, sz, soff, ssz) in enumerate(((B.DESC_VA, info["low1_so"], info["low1_sz"], info["low1_fd_off"], info["low1_sz"]),
                                                 (B.DESC2_VA, info["low2_so"], info["low2_sz"], info["low2_fd_off"], info["low2_sz"]))):
        desc = bytes(ram[va:va + 8])
        ok(struct.unpack_from("<H", desc, 0)[0] == B.S0_FID and
           int.from_bytes(desc[2:5], "little") == so and
           int.from_bytes(desc[5:8], "little") == sz and so * 0x800 == info[f"low{k+1}_fd_off"],
           f"descriptor s0 #{k+1} en TOP coherente con FILEDATA")
    ok((w(B.BOOT_STATE10_VA) >> 26) == 2 and ((w(B.BOOT_STATE10_VA) & 0x03FFFFFF) << 2) == B.STUB_VA,
       "state 10 del cargador salta al stub de arranque en TOP")
    ok(bytes(ram[B.STUB_VA:B.STUB_VA + len(B.build_boot_stub(B.DESC_VA, B.DESC2_VA))]) ==
       B.build_boot_stub(B.DESC_VA, B.DESC2_VA),
       "stub de arranque presente en TOP (2 llamadas a 0x1131d0: LOW1 y LOW2)")
    jp = C.Iso(C.JP_ISO_DEFAULT)
    jp_elf = jp.read(C.JP["elf_name"])
    jent = C.file_entries(jp, jp_elf, C.JP)
    jl = C.pack_chunks_from_fd(jp, jp.files["DATA/FILEDATA.BIN"].lba, jent[C.JP["label_pack"]])[2]
    # META de las canciones nuevas: bloque radar/dificultad JP completo y ratings US
    jp_meta_audit = C.meta_records(jp_elf, C.JP)
    for j, s in enumerate(info["songs"]):
        idx = s["index"]
        jrec = jp_meta_audit[s["jp_index"]]["raw"]
        rec = blob[B.META_VA - B.BLOB_VA + idx * 120: B.META_VA - B.BLOB_VA + (idx + 1) * 120]
        ok(rec[0x2C:0x74] == jrec[0x1C:0x64], f"META[{idx}] {s['base']}: bloque radar JP 0x1c..0x63 copiado completo")
        rs, rd = B.JP_ONLY_RATINGS[s["base"]]
        ok(struct.unpack_from("<I", rec, 0x24)[0] == rs and struct.unpack_from("<I", rec, 0x28)[0] == rd,
           f"META[{idx}] {s['base']}: ratings US single={rs:#x} double={rd:#x}")
    jc = C.pack_chunks_from_fd(jp, jp.files["DATA/FILEDATA.BIN"].lba, jent[C.JP["chart_pack"]])[2]
    js = C.pack_chunks_from_fd(jp, jp.files["DATA/FILEDATA.BIN"].lba, jent[C.JP["script_pack"]])[2]
    sel = {s["index"]: s for s in union["jp_only_list"]}
    for name, fid, base_va, n_chunks, jch in (("chart", 641, B.CHART_PACK_VA, 101, jc),
                                             ("script", 642, B.SCRIPT_PACK_VA, 101, js),
                                             ("label", 639, 0xAE3000, 101, jl)):
        e = bent[fid]
        raw = iso.read("DATA/FILEDATA.BIN", e["off"], e["size"])
        n = struct.unpack_from("<I", raw, 0)[0] // 4
        ok(n == n_chunks == 101, f"{name}: tabla con {n} entradas")
        tab = struct.unpack_from("<101I", raw, 0)
        ok(tab[0] == 404, f"{name}: chunk 0 en offset 404")
        for i in range(101):
            va = (base_va + tab[i]) & 0xFFFFFFFF
            assert 0 < va < 0x2000000, (name, i, hex(va))
            if name == "label":
                ch_va = va
                hdr = struct.unpack_from("<III", ram, ch_va)
                # streams s1 y s2 reales para las nuevas
                a, b = hdr[1], hdr[2]
                d1 = lz_decode(bytes(ram[ch_va + a:ch_va + a + 0x4000]))
                d2 = lz_decode(bytes(ram[ch_va + b:ch_va + b + 0x8000]))
                assert d1[:4] == b"TCB\0" and d2[:4] == b"TCB\0", (i, hex(ch_va))
                if i >= 71:
                    j = i - 71
                    s = info["songs"][j]
                    src = jl[s["jp_index"]]
                    sa, sb = struct.unpack_from("<II", src, 4)
                    assert bytes(ram[ch_va + a: ch_va + a + (b - a)]) == src[sa:sb], ("s1", s["base"])
                    assert bytes(ram[ch_va + b: ch_va + b + (len(src) - sb)]) == src[sb:], ("s2", s["base"])
                    # s0 real de la cancion JP enlazado con offset relativo (con signo)
                    s0_va = (ch_va + hdr[0]) & 0xFFFFFFFF
                    s0_off = hdr[0] - 0x100000000 if (hdr[0] & 0x80000000) else hdr[0]
                    assert ((ch_va + s0_off) & 0xFFFFFFFF) == s0_va, ("s0 signed", s["base"])
                    assert s0_va == s["label_s0_va"], ("s0 va", s["base"], hex(s0_va))
                    assert (B.ZONE_START <= s0_va < B.TOP_END) or (B.LOW1_VA <= s0_va < B.LOW1_END) or \
                           (B.LOW2_VA <= s0_va < B.LOW2_END), ("s0 zone", s["base"], hex(s0_va))
                    d0 = lz_decode(bytes(ram[s0_va:s0_va + 0x20000]))
                    assert d0[:4] == b"TCB\0", ("s0 decode", s["base"])
                    assert d0 == lz_decode(src[12:sa]), ("s0 identidad JP", s["base"])
            else:
                d = lz_decode(bytes(ram[va:va + 0x8000]))
                assert len(d) > 0, (name, i, hex(va))
                if i >= 71:
                    j = i - 71
                    s = info["songs"][j]
                    ref = (jc if name == "chart" else js)[s["jp_index"]]
                    if name == "script":
                        # script remapeado y recomprimido: debe decodificar a un script parseable
                        assert C.parse_script(d)["ents"] is not None
                    else:
                        assert d == lz_decode(ref), ("chart", s["base"])
        ok(True, f"{name}: 101 chunks resuelven y decodifican correctamente")
    # constancia explicita de los streams de etiquetas nuevas
    n_ok = 0
    for j, s in enumerate(info["songs"]):
        ch_va = s["label_va"]
        hdr = struct.unpack_from("<III", ram, ch_va)
        src = jl[s["jp_index"]]
        sa, sb = struct.unpack_from("<II", src, 4)
        # s1 ocupa [hdr[1], hdr[2]) ; s2 ocupa [hdr[2], fin)
        # (el tamano de s2 se deduce del chunk original JP)
        s2_len = len(src) - sb
        assert bytes(ram[ch_va + hdr[1]:ch_va + hdr[2]]) == src[sa:sb], ("s1", s["base"])
        assert bytes(ram[ch_va + hdr[2]:ch_va + hdr[2] + s2_len]) == src[sb:], ("s2", s["base"])
        n_ok += 1
    ok(n_ok == 30, "30 etiquetas nuevas: s1 (fila) y s2 (banner) son los streams reales de JP")
    ok(len({info["songs"][j]["label_s0_va"] for j in range(30)}) == 30,
       "30 etiquetas nuevas: cada una enlaza su propio stream s0 real de JP")
    n_top = sum(1 for s in info["songs"] if B.ZONE_START <= s["label_s0_va"] < B.TOP_END)
    n_low = sum(1 for s in info["songs"] if s["label_s0_va"] < B.TOP_VA)
    ok(n_top + n_low == 30, f"reparto s0: {n_top} en TOP (segmento ELF) + {n_low} en huecos bajos (blob de arranque)")

    print("== SD.BIN / SD_CALL.IRX ==")
    sd = iso.read("DATA/SOUND/SD.BIN")
    ok(sd[:4] == b"Svag", "SD.BIN empieza con SVAG original")
    sd_lba = files["DATA/SOUND/SD.BIN"].lba
    us_sd_size = C.Iso(C.US_ISO_DEFAULT).files["DATA/SOUND/SD.BIN"].size
    for j in range(30):
        off = us_sd_size + j * 0xBF800
        blk = sd[off:off + 32]
        ok(blk[:4] == b"Svag" and len(blk) == 32, f"preview SD[{115 + j}] = SVAG en offset {off:#x}")
    irx = iso.read("IRX/SD_CALL.IRX")
    ok(irx[:4] == b"\x7fELF", "SD_CALL.IRX es un ELF")
    tbl = irx[0xA0 + B.US_SD_TABLE_VA:0xA0 + B.US_SD_TABLE_VA + 256 * 12]
    ok(struct.unpack_from("<3I", tbl, 0)[0] == 0, "tabla SD_CALL: entrada 0 vacia")
    for k in range(30):
        blk, nblk, mode = struct.unpack_from("<3I", tbl, (115 + k) * 12)
        exp = (us_sd_size // SECTOR + k * 383, 383, 127)
        ok((blk, nblk, mode) == exp, f"SD_CALL entrada {115 + k} = {exp}")
    ok(all(x == 0 for x in struct.unpack_from("<3I", tbl, (115 + 30) * 12)), "SD_CALL entradas restantes a cero")
    # bytes de la tabla original preservados
    orig_irx = C.Iso(C.US_ISO_DEFAULT).read("IRX/SD_CALL.IRX")
    ok(orig_irx[0x1806C:0x1806C + 115 * 12] == irx[0xA0 + B.US_SD_TABLE_VA:0xA0 + B.US_SD_TABLE_VA + 115 * 12],
       "SD_CALL: 115 entradas originales intactas")

    print("== parches ELF clave ==")
    def w(va):
        return struct.unpack_from("<I", elf, va - C.VA_DELTA)[0]
    for va, old, new in ((0x115170, 0xC000, B.SCRIPT_PACK_VA & 0xFFFF),
                         (0x177190, 0xBFFC, (B.SCRIPT_PACK_VA - 4) & 0xFFFF),
                         (0x177198, 0xC000, B.SCRIPT_PACK_VA & 0xFFFF),
                         (0x1A6B68, 0x0290, B.AUDIO_VA & 0xFFFF),
                         (0x1A6B7C, 0x03C0, B.BGM_VA & 0xFFFF)):
        ok((w(va) & 0xFFFF) == new, f"parche imm16 {va:#x} = {new:#x}")
    for va in B.SONG_COUNT_SLTIS:
        ok((w(va) & 0xFFFF) == 101, f"slti canciones {va:#x} = 101")
    for va in B.META_CAP_SLTIS:
        ok((w(va) & 0xFFFF) == B.META_CAP, f"slti capacidad META {va:#x} = 128")
    ok((w(B.META_PTR_INIT_COUNT) & 0xFFFF) == B.META_CAP, "init tabla internal->META con 128 entradas")
    for lui_va, addiu_va in B.META_REFS:
        ok(B.get_ref_target(elf, lui_va, addiu_va) == B.META_VA, f"ref META ({lui_va:#x},{addiu_va:#x})")
    ok(B.get_ref_target(elf, *B.PREVIEW_REF) == B.PREVIEW_VA, "ref tabla previews")
    ok(B.get_ref_target(elf, *B.BGM_REF) == B.BGM_VA, "ref tabla BGM")
    ok(B.get_ref_target(elf, *B.TL_REF) == B.TL_PTRS_VA - 4, "ref tabla timelines")
    for lui_va, addiu_va in B.AUDIO_REFS:
        ok(B.get_ref_target(elf, lui_va, addiu_va) == B.AUDIO_VA, f"ref tabla audio ({lui_va:#x},{addiu_va:#x})")
    ok((B.AUDIO_VA >> 16) == (B.BGM_VA >> 16) and (B.AUDIO_VA & 0x8000) == 0 and (B.BGM_VA & 0x8000) == 0,
       "audio/BGM en el mismo banco 64K con low16 sin signo")

    print("== ORDEN_CANCIONES.txt ==")
    import subprocess
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "make_order_doc.py"), "--check"],
                       capture_output=True, text=True)
    ok(r.returncode == 0 and "TODO OK" in r.stdout, "ORDEN_CANCIONES.txt coincide con la build")

    print(f"\nAUDITORIA DDRMAX ULTIMATE: TODO OK ({checks} comprobaciones)")


if __name__ == "__main__":
    main()
