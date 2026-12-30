"""Build DDRMAX ULTIMATE (base DDRMAX US SLUS_204.37 + canciones exclusivas JP SLPM_621.54).

Uso:
    python tools/build_ddrmax.py                 # union completa (101 canciones)
    python tools/build_ddrmax.py --only byeb     # prueba vertical
    python tools/build_ddrmax.py --elf-only ...
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ddrultimate.iso9660 import Iso, SECTOR
from ddrultimate.compression import lz_decode, lz_compress
from tools import ddrmax_common as C

OUT_ISO = ROOT / "out" / "DDRMAX_ULTIMATE.iso"
OUT_ELF = ROOT / "work" / "final_ddrmax.elf"
REPORT_JSON = ROOT / "work" / "reports" / "build_ddrmax_info.json"

# ---------------------------------------------------------------------------
# Layout en RAM de datos anadidos (un unico PT_LOAD):
#   TOP: 0x1F00000..0x1FF0000. Zona por encima del maximo observado de la arena
#   de decodificacion (0x1E3B000) y por debajo de la pila (0x1FFD000). Alberga
#   el blob (inicio) y las etiquetas nuevas. Los chunks s0 (arte de fondo
#   320x240 de respaldo) de las canciones nuevas se enlazan al s0 real de la
#   cancion 0 US dentro del pack base, de modo que solo se almacenan los
#   streams s1 (fila) y s2 (banner) reales de JP.
# ---------------------------------------------------------------------------
TOP_VA = 0x1F00000
TOP_END = 0x1FF0000
BLOB_VA = TOP_VA
BLOB_SIZE = 0x9600
BLOB_END = BLOB_VA + BLOB_SIZE
# Zona reservada en TOP (antes de las etiquetas) para el stub de arranque
# que carga los streams s0 en los huecos bajos, sus 2 descriptores y la fase.
STUB_VA = BLOB_END                 # 0x1F09600
DESC_VA = STUB_VA + 0xC8
DESC2_VA = DESC_VA + 8
PHASE_VA = STUB_VA + 0xD8
STUB_SIZE = 0x100
ZONE_START = STUB_VA + STUB_SIZE
# Huecos bajos de RAM usados SOLO para los streams s0 (arte de fondo 320x240)
# de las canciones JP nuevas. Se cargan en el arranque mediante un stub que
# llama al gestor de ficheros del juego (0x1131d0) con un descriptor propio.
LOW1_VA = 0x1707000
LOW1_END = 0x17A0000               # 0x99000 B
LOW2_VA = 0x1992000
LOW2_END = 0x19CD000               # 0x3B000 B
S0_BLOB_VA = LOW1_VA
S0_BLOB_SIZE = LOW2_END - LOW1_VA  # 0x2C6000: LOW1 + relleno + LOW2
S0_FID = 0x2C7                     # fid sintetico (fid&7=7 -> ruta estandar)
UNLOCK_FN_VA = 0x177E50
# Orden personalizado de la rueda (sustituye la clave de ordenacion en 0x1672E8)
SORT_DISPATCH_VA = 0x1672E8
SORT_AFTER_ADD_VA = 0x1674A8
RANK_VA = 0x19B8000          # tabla 128 B: rank[id] 0..100 (en LOW2)
CAVE_SORT_VA = 0x19B8080     # cueva MIPS que escribe la clave de orden (LOW2)
COLOR_TABLE_VA = 0x19B8100   # tabla 128 B: codigo de categoria/color por id (LOW2)
COLOR_FN_VA = 0x176EC0       # funcion de categoria del motor (se parchea)
# COLOR del documento -> codigo de categoria que los callers mapean a la paleta
# (0x16015C / 0x16186C): 1->AZUL(2), 2->MORADO(4), 3->VERDE(1), 4->AMARILLO(0), 7->ROJO(5)
COLOR_TO_CAT = {"AMARILLO": 4, "VERDE": 3, "AZUL": 1, "MORADO": 2, "ROJO": 7}
LISTA_DEFAULT = ROOT / "LISTA_CANCIONES.txt"
BOOT_LOAD_CALL = 0x1131d0
BOOT_STATE10_VA = 0x115268         # state 10 del cargador de arranque (inicio)
BOOT_STATE10_RESUME = 0x11526C
LABEL_PACK_VA = 0xAE3000      # destino de carga de fid 639 (label pack)
CHART_PACK_VA = 0xF5E000      # destino de carga de fid 641 (chart pack)
SCRIPT_PACK_VA = 0xF9A800     # nuevo destino de fid 642 (script pack; antes 0xF9C000)
HEAP_BASE_VA = 0xF9F000       # heap inmediatamente despues del script pack
META_CAP = 128
# OJO: los parches de audio/BGM usan addiu con inmediato de 16 bits CON SIGNO
# (0x1A6B68/0x1A6B7C), por lo que AUDIO_VA y BGM_VA deben tener low16 < 0x8000
# y estar en el mismo banco de 64 KB. Por eso van al principio del blob.
AUDIO_VA = BLOB_VA + 0x0000
BGM_VA = BLOB_VA + 0x0200
META_VA = BLOB_VA + 0x0400
PREVIEW_VA = BLOB_VA + 0x4000
SYNTH_VA = BLOB_VA + 0x4200
TL_PTRS_VA = BLOB_VA + 0x4400
TL_DATA_VA = BLOB_VA + 0x4620
LIST_ARRAYS_VA = BLOB_VA + 0x4E20
LIST_ARRAY_STRIDE = 0x7E4
assert (AUDIO_VA >> 16) == (BGM_VA >> 16) and (AUDIO_VA & 0xFFFF) < 0x8000 and (BGM_VA & 0xFFFF) < 0x8000
assert AUDIO_VA + META_CAP * 4 <= BGM_VA
assert BGM_VA + 8 * 4 <= META_VA
assert META_VA + META_CAP * 120 <= PREVIEW_VA
assert PREVIEW_VA + META_CAP * 4 <= SYNTH_VA
assert SYNTH_VA + 0x200 <= TL_PTRS_VA
assert TL_PTRS_VA + (META_CAP + 8) * 4 <= TL_DATA_VA
assert TL_DATA_VA + 0x800 <= LIST_ARRAYS_VA
assert LIST_ARRAYS_VA + 9 * LIST_ARRAY_STRIDE <= BLOB_END

BASE_SONGS = 71
SPECIAL_IDX = 71
SPECIAL_COUNT = 7
# Niveles de dificultad (pies) para las 30 canciones JP-only en el formato del
# META US: palabra 0x24 = Single (L|S<<4|H<<8) y 0x28 = Double (L|S<<4|H<<8).
# Fuente: tabla de dificultades de DDRMAX (DDR Freak, mix 72). Las tres
# canciones que nunca recibieron rating oficial (byeb, then, ollo) usan la
# estimacion publicada en la lista de notas de DDRMAX (3/6/9, 3/5/9, 3/6/8).
JP_ONLY_RATINGS = {
    "byeb": (0x963, 0x963),
    "cowg": (0x853, 0x743),
    "styl": (0x753, 0x652),
    "itri": (0x754, 0x854),
    "oyou": (0x852, 0x952),
    "fant": (0x953, 0x961),
    "fire": (0x751, 0x852),
    "then": (0x953, 0x953),
    "ollo": (0x863, 0x863),
    "frec": (0x753, 0x854),
    "ghos": (0x863, 0x853),
    "groo": (0x864, 0x863),
    "offu": (0x751, 0x852),
    "imin": (0x853, 0x743),
    "just": (0x952, 0x743),
    "etsg": (0x652, 0x743),
    "lovi": (0x862, 0x853),
    "mira": (0x752, 0x852),
    "mysw": (0x843, 0x854),
    "nori": (0x753, 0x853),
    "onth": (0x752, 0x753),
    "sode": (0x953, 0x962),
    "some": (0x753, 0x753),
    "tele": (0x753, 0x753),
    "cent": (0x752, 0x752),
    "true": (0x752, 0x753),
    "twil": (0x953, 0x853),
    "witc": (0x843, 0x862),
    "wwwb": (0x741, 0x742),
    "yozo": (0x852, 0x942),
}
US_SD_TABLE_VA = 0x6B000          # nueva tabla SD_CALL (256 entradas) dentro del IRX
US_PREVIEW_BLOCKS = 0xBF800 // SECTOR  # 383 sectores: previews JP
ZERO_BLOCK = 0x800

# Referencias LUI+ADDIU/ORI verificadas en el ELF US
META_REFS = [
    (0x176DF8, 0x176E00), (0x176E50, 0x176E58), (0x176E78, 0x176E7C),
    (0x176F94, 0x176FA8), (0x177A6C, 0x177A74), (0x177C2C, 0x177B2C),
    (0x177D10, 0x177D18), (0x177DA4, 0x177DAC),
]
# addiu v0,zero,0x4f -> capacidad META en el init de la tabla internal->registro (0x54ee10)
META_PTR_INIT_COUNT = 0x1779DC
PREVIEW_REF = (0x177AB0, 0x177AB4)
AUDIO_REFS = [(0x1A6CA0, 0x1A6CAC), (0x1A6CF0, 0x1A6CFC)]
BGM_REF = (0x1A6C50, 0x1A6C5C)
TL_REF = (0x19F644, 0x19F660)
META_CAP_SLTIS = [0x12BA10, 0x12BAA0, 0x176E28, 0x176E40, 0x176E9C]
SONG_COUNT_SLTIS = [
    0x161FE4, 0x162024, 0x177AD0, 0x17B74C, 0x17DDFC, 0x196268, 0x1A7084,
    0x1C7434, 0x1D60BC, 0x1D60F0, 0x1DD3DC, 0x1DF83C, 0x1DFA48, 0x1DFC70,
    0x1F9034, 0x1FDA98,
]


def align_up(x, a):
    return (x + a - 1) // a * a


def va_to_off(va):
    return va - C.VA_DELTA


def read_word(elf, va):
    return struct.unpack_from("<I", elf, va_to_off(va))[0]


def get_ref_target(elf, lui_va, addiu_va):
    w1 = read_word(elf, lui_va)
    w2 = read_word(elf, addiu_va)
    assert (w1 >> 26) == 0x0F, (hex(lui_va), hex(w1))
    assert (w2 >> 26) in (0x09, 0x0D), (hex(addiu_va), hex(w2))
    base = (w1 & 0xFFFF) << 16
    imm = w2 & 0xFFFF
    val = base + (imm if (w2 >> 26) == 0x0D else (imm if imm < 0x8000 else imm - 0x10000))
    return val


def patch_ref(elf, lui_va, addiu_va, old_target, new_target):
    cur = get_ref_target(elf, lui_va, addiu_va)
    assert cur == old_target, (hex(lui_va), hex(addiu_va), hex(cur), hex(old_target))
    hi = ((new_target + 0x8000) >> 16) & 0xFFFF
    lo = new_target & 0xFFFF
    o = va_to_off(lui_va)
    w = struct.unpack_from("<I", elf, o)[0]
    struct.pack_into("<I", elf, o, (w & 0xFFFF0000) | hi)
    o = va_to_off(addiu_va)
    w = struct.unpack_from("<I", elf, o)[0]
    struct.pack_into("<I", elf, o, (w & 0xFFFF0000) | lo)


def build_boot_stub(desc_va: int, desc2_va: int | None = None, phase_va: int | None = None) -> bytes:
    """Stub MIPS en TOP para cargar los dos blobs s0 (LOW1 y LOW2) usando la
    maquina de estados del cargador de arranque. Sustituye la instruccion de
    state 10 (0x115268): fase 0 lanza LOW1, fase 1 lanza LOW2, fase 2 ejecuta
    el state 10 original. Tras lanzar cada carga pasa al state 0xC (espera de
    fin de carga, 0x112f40) con estado siguiente 0xA (state 10)."""
    if desc2_va is None:
        desc2_va = desc_va + 8
    if phase_va is None:
        phase_va = PHASE_VA
    code: list[int] = []
    labels: dict[str, int] = {}
    fixups: list[tuple] = []

    def w(x):
        code.append(x & 0xFFFFFFFF)

    def L(name):
        labels[name] = len(code) * 4

    def addiu(rt, rs, imm):
        w((0x09 << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF))

    def lui(rt, imm):
        w((0x0F << 26) | (rt << 16) | (imm & 0xFFFF))

    def ori(rt, rs, imm):
        w((0x0D << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF))

    def lw(rt, off, base):
        w((0x23 << 26) | (base << 21) | (rt << 16) | (off & 0xFFFF))

    def sw(rt, off, base):
        w((0x2B << 26) | (base << 21) | (rt << 16) | (off & 0xFFFF))

    def lui_addiu(rt, va):
        lui(rt, ((va + 0x8000) >> 16) & 0xFFFF)
        addiu(rt, rt, va & 0xFFFF)

    def branch(op, rs, rt, label):
        fixups.append(("b", len(code), label, op, rs, rt))
        w(0)

    def jump(op, target=None, label=None):
        fixups.append(("j", len(code), label, op, target))
        w(0)

    w((0x27BD << 16) | 0xFFE0)          # addiu sp, sp, -0x20
    w(0xFFBF0000)                         # sd ra, 0(sp)
    lui_addiu(8, phase_va)                # t0 = &phase
    lw(9, 0, 8)                           # t1 = phase
    branch(0x04, 9, 0, "phase0")          # beq t1, zero, phase0
    addiu(10, 0, 1)                       # delay: t2 = 1
    branch(0x04, 9, 10, "phase1")         # beq t1, 1, phase1
    w(0)
    # fase 2: replicar state 10 original
    w(0xDFBF0000)                         # ld ra, 0(sp)
    addiu(29, 29, 0x20)                   # addiu sp, sp, 0x20
    addiu(2, 0, 1)                        # addiu v0, zero, 1
    jump(0x02, target=BOOT_STATE10_RESUME)  # j 0x11526c
    w(0)
    L("phase0")
    lui_addiu(4, desc_va)                 # a0 = &desc1
    lui(5, 0x170); ori(5, 5, 0x7000)      # a1 = 0x1707000
    jump(0x03, target=BOOT_LOAD_CALL)     # jal 0x1131d0
    w(0)
    branch(0x04, 2, 0, "stay")            # beq v0, zero, stay
    w(0)
    addiu(10, 0, 1); lui_addiu(8, phase_va); sw(10, 0, 8)  # phase = 1
    jump(0x02, label="set_wait"); w(0)
    L("phase1")
    lui_addiu(4, desc2_va)                # a0 = &desc2
    lui(5, 0x199); ori(5, 5, 0x2000)      # a1 = 0x1992000
    jump(0x03, target=BOOT_LOAD_CALL)     # jal 0x1131d0
    w(0)
    branch(0x04, 2, 0, "stay")            # beq v0, zero, stay
    w(0)
    addiu(10, 0, 2); lui_addiu(8, phase_va); sw(10, 0, 8)  # phase = 2
    L("set_wait")
    addiu(10, 0, 0xA)                     # saved next state = 0xA (state 10)
    sw(10, -0x682C, 28)                   # sw t2, -0x682c(gp)
    addiu(10, 0, 0xC)                     # current state = 0xC (wait load)
    sw(10, -0x6828, 28)                   # sw t2, -0x6828(gp)
    jump(0x02, label="end"); w(0)
    L("stay")
    L("end")
    w(0xDFBF0000)                         # ld ra, 0(sp)
    addiu(29, 29, 0x20)                   # addiu sp, sp, 0x20
    jump(0x02, target=0x1152AC)           # j epilogo comun del state machine
    w(0)
    # resolver branches y saltos
    for fx in fixups:
        if fx[0] == "b":
            _, idx, label, op, rs, rt = fx
            off = (labels[label] - (idx * 4 + 4)) // 4
            code[idx] = (op << 26) | (rs << 21) | (rt << 16) | (off & 0xFFFF)
        else:
            _, idx, label, op, target = fx
            if target is None:
                target = STUB_VA + labels[label]
            code[idx] = (op << 26) | ((target >> 2) & 0x03FFFFFF)
    return b"".join(struct.pack("<I", x) for x in code)


def build_sort_cave(rank_va: int, return_va: int) -> bytes:
    """Cueva MIPS: para la cancion s4 escribe en la pila la clave de orden
    key = 100 - rank[id] en [sp+0xb0+4*id] y 1 en [sp+0x4a0+4*id]; luego
    vuelve a 0x1674A8 (tras el dispatch de modos de ordenacion)."""
    hi = ((rank_va + 0x8000) >> 16) & 0xFFFF
    lo = rank_va & 0xFFFF
    def r(rs, rt, rd, sa, funct):
        return (rs << 21) | (rt << 16) | (rd << 11) | (sa << 6) | funct
    words = [
        (0x0F << 26) | (8 << 16) | hi,              # lui t0, hi(RANK_VA)
        (0x09 << 26) | (8 << 21) | (8 << 16) | lo,  # addiu t0, t0, lo
        r(8, 20, 8, 0, 0x21),                       # addu t0, t0, s4
        (0x24 << 26) | (8 << 21) | (9 << 16),       # lbu t1, 0(t0)
        (0x09 << 26) | (10 << 16) | 100,            # addiu t2, zero, 100
        r(10, 9, 10, 0, 0x23),                      # subu t2, t2, t1
        r(0, 20, 8, 2, 0x00),                       # sll t0, s4, 2
        r(8, 29, 8, 0, 0x21),                       # addu t0, t0, sp
        (0x2B << 26) | (8 << 21) | (10 << 16) | 0xB0,  # sw t2, 0xb0(t0)
        (0x09 << 26) | (11 << 16) | 1,              # addiu t3, zero, 1
        (0x2B << 26) | (8 << 21) | (11 << 16) | 0x4A0, # sw t3, 0x4a0(t0)
        (0x02 << 26) | ((return_va >> 2) & 0x03FFFFFF),  # j 0x1674A8
        0x00000000,                                 # nop
    ]
    return b"".join(struct.pack("<I", w) for w in words)


def build_color_stub(table_va: int) -> bytes:
    """Stub para 0x176EC0: devuelve el codigo de categoria/color de la cancion
    segun su id interno (u16 en META+8) leido de COLOR_TABLE_VA."""
    hi = ((table_va + 0x8000) >> 16) & 0xFFFF
    lo = table_va & 0xFFFF
    def r(rs, rt, rd, sa, funct):
        return (rs << 21) | (rt << 16) | (rd << 11) | (sa << 6) | funct
    words = [
        (0x25 << 26) | (4 << 21) | (8 << 16) | 8,   # lhu t0, 8(a0) (id interno)
        (0x0F << 26) | (9 << 16) | hi,               # lui t1, hi(COLOR_TABLE_VA)
        (0x09 << 26) | (9 << 21) | (9 << 16) | lo,   # addiu t1, t1, lo
        r(9, 8, 9, 0, 0x21),                         # addu t1, t1, t0
        (0x24 << 26) | (9 << 21) | (2 << 16),        # lbu v0, 0(t1)
        0x03E00008,                                  # jr ra
        0x00000000,                                  # nop
    ]
    return b"".join(struct.pack("<I", w) for w in words)


def parse_lista_rows(path: Path) -> list[tuple[str, str]]:
    """Devuelve [(ID, COLOR), ...] en el orden de las lineas de LISTA."""
    txt = Path(path).read_text(encoding="utf-8-sig")
    rows = []
    for ln in txt.splitlines():
        s = ln.strip()
        if not s or s.startswith("#") or "|" not in s:
            continue
        parts = [x.strip() for x in s.split("|")]
        if len(parts) >= 4 and parts[0].isdigit():
            if len(parts) < 3 or not parts[2]:
                raise RuntimeError(f"{path}: falta COLOR en la linea: {s}")
            color = parts[2].upper()
            if color not in COLOR_TO_CAT:
                raise RuntimeError(f"{path}: COLOR desconocido {color!r} (validos: {list(COLOR_TO_CAT)})")
            rows.append((parts[3], color))
    return rows


def parse_lista_file(path: Path, valid_bases: set[str]) -> list[str]:
    """Lee LISTA_CANCIONES.txt y devuelve los codigos ID en el orden de sus
    lineas (formato: POS | CATEGORIA | COLOR | ID | ORIGEN | TITULO)."""
    txt = Path(path).read_text(encoding="utf-8-sig")
    ids = []
    for ln in txt.splitlines():
        s = ln.strip()
        if not s or s.startswith("#") or "|" not in s:
            continue
        parts = [x.strip() for x in s.split("|")]
        if len(parts) >= 4 and parts[0].isdigit():
            ids.append(parts[3])
    if len(ids) != len(set(ids)):
        raise RuntimeError(f"{path}: IDs duplicados en la lista")
    if set(ids) != valid_bases:
        missing = sorted(valid_bases - set(ids))
        extra = sorted(set(ids) - valid_bases)
        raise RuntimeError(f"{path}: faltan {missing} / sobran {extra}")
    return ids


def patch_imm16(elf, va, old_imm, new_imm):
    o = va_to_off(va)
    w = struct.unpack_from("<I", elf, o)[0]
    assert (w & 0xFFFF) == old_imm, (hex(va), hex(w), hex(old_imm))
    struct.pack_into("<I", elf, o, (w & 0xFFFF0000) | (new_imm & 0xFFFF))


def writes_reg(w):
    op = w >> 26
    rt = (w >> 16) & 31
    if op in (0x09, 0x0D, 0x0F, 0x08, 0x0A, 0x0B, 0x0C, 0x0E):
        return rt
    if op == 0:
        funct = w & 0x3F
        rd = (w >> 11) & 31
        if funct in (0, 2, 3, 4, 6, 7, 0x21, 0x23, 0x24, 0x25, 0x26, 0x27, 0x18, 0x19, 0x1A, 0x1B, 0x09):
            return rd
        if funct == 0x08:
            return 31
    if op in (0x20, 0x21, 0x23, 0x24, 0x25, 0x28, 0x29, 0x2B):
        return rt
    if op == 0x03:
        return 31
    return None


def find_addr_refs(elf, lo, hi, span=10):
    out = []
    for va in range(0x100000, 0x100000 + len(elf) - 0x80, 4):
        o = va - C.VA_DELTA
        w = struct.unpack_from("<I", elf, o)[0]
        if (w >> 26) != 0x0F:
            continue
        rt = (w >> 16) & 31
        base = (w & 0xFFFF) << 16
        alive = True
        for k in range(1, span):
            if not alive or o + 4 * k + 4 > len(elf):
                break
            w2 = struct.unpack_from("<I", elf, o + 4 * k)[0]
            rs = (w2 >> 21) & 31
            op = w2 >> 26
            if rs == rt and op in (0x09, 0x0D):
                imm = w2 & 0xFFFF
                val = base + (imm if op == 0x0D else (imm if imm < 0x8000 else imm - 0x10000))
                if lo <= val < hi:
                    out.append((va, va + 4 * k, val))
            if writes_reg(w2) == rt:
                alive = False
    return out


# ---------------------------------------------------------------------------
# ISO9660: localizar registros de directorio y parchear LBA/tamano
# ---------------------------------------------------------------------------
def find_dir_records(iso_path):
    out = {}
    with open(iso_path, "rb") as f:
        f.seek(16 * SECTOR)
        pvd = f.read(SECTOR)
        root = pvd[156:190]

        def walk(lba, size, prefix):
            f.seek(lba * SECTOR)
            data = f.read(size)
            base_off = lba * SECTOR
            i = 0
            while i < len(data):
                n = data[i]
                if n == 0:
                    i = (i // SECTOR + 1) * SECTOR
                    continue
                rec = data[i:i + n]
                name = rec[33:33 + rec[32]].decode("latin1")
                if name not in ("\0", "\1"):
                    nm = name.split(";")[0]
                    rel = prefix + nm
                    at = struct.unpack_from("<I", rec, 2)[0]
                    ln = struct.unpack_from("<I", rec, 10)[0]
                    out[rel] = dict(rec_off=base_off + i, rec_len=n, lba=at, size=ln)
                    if rec[25] & 2:
                        walk(at, ln, rel + "/")
                i += n

        walk(struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0], "")
    return out


def dir_patch_lba_size(rec, lba=None, size=None):
    b = bytearray()
    if lba is not None:
        b += struct.pack("<I", lba) + struct.pack(">I", lba)
    if size is not None:
        b += struct.pack("<I", size) + struct.pack(">I", size)
    return bytes(b)


# ---------------------------------------------------------------------------
# SD_CALL.IRX US: extender tabla 115 -> 256 entradas y reubicarla
# ---------------------------------------------------------------------------
def build_us_sd_call_irx(orig: bytes, new_entries: list[tuple[int, int, int]],
                         table_va: int = US_SD_TABLE_VA) -> bytes:
    assert orig[:4] == b"\x7fELF"
    old_table_fo = 0x1806C
    old_count = 115
    ent_size = 12
    old_tbl = orig[old_table_fo:old_table_fo + old_count * ent_size]
    assert len(old_tbl) == old_count * ent_size
    assert struct.unpack_from("<3I", old_tbl, 0)[0] == 0
    new_table = bytearray(256 * ent_size)
    new_table[:old_count * ent_size] = old_tbl
    for k, (blk, nblk, mode) in enumerate(new_entries):
        idx = old_count + k
        assert idx < 256
        struct.pack_into("<3I", new_table, idx * ent_size, blk, nblk, mode)
    p_off = 0xA0
    # PH1 (segundo program header)
    e_phoff = struct.unpack_from("<I", orig, 0x1C)[0]
    ph1 = e_phoff + 0x20
    p_type, p_offset, p_vaddr, p_paddr, old_filesz, old_memsz, flags, align = struct.unpack_from("<IIIIIIII", orig, ph1)
    assert p_type == 1 and p_offset == p_off and p_vaddr == 0, (p_type, hex(p_offset), hex(p_vaddr))
    old_seg_end = p_off + old_filesz
    table_fo = p_off + table_va
    assert table_fo >= old_seg_end
    new_filesz = table_va + len(new_table)
    new_seg_end = p_off + new_filesz
    out = bytearray(orig[:old_seg_end])
    out.extend(b"\0" * (table_fo - len(out)))
    out[table_fo:table_fo + len(new_table)] = new_table
    delta = new_seg_end - old_seg_end
    tail = bytearray(orig[old_seg_end:])
    out.extend(tail)
    # desplazar cabeceras de seccion y offsets de seccion
    e_shoff = struct.unpack_from("<I", orig, 0x20)[0]
    e_shentsize, e_shnum = struct.unpack_from("<HH", orig, 0x2E)
    new_shoff = e_shoff + delta if e_shoff >= old_seg_end else e_shoff
    struct.pack_into("<I", out, 0x20, new_shoff)
    if e_shoff >= old_seg_end and e_shoff + e_shentsize * e_shnum <= len(orig):
        for i in range(e_shnum):
            dst = new_shoff + i * e_shentsize
            sh_off = struct.unpack_from("<I", orig, e_shoff + i * e_shentsize + 16)[0]
            if sh_off >= old_seg_end:
                struct.pack_into("<I", out, dst + 16, sh_off + delta)
    struct.pack_into("<IIIIIIII", out, ph1, p_type, p_off, p_vaddr, p_paddr,
                     new_filesz, new_filesz, flags, align)
    # parchear referencia a la tabla en el codigo IOP (VA 0x2c0c/0x2c10 -> file 0x2cac/0x2cb0)
    a = 0x2CAC
    w = struct.unpack_from("<I", out, a)[0]
    assert (w >> 26) == 0x0F and (w & 0xFFFF) == 0x0001, hex(w)
    hi = ((table_va + 0x8000) >> 16) & 0xFFFF
    struct.pack_into("<I", out, a, (w & 0xFFFF0000) | hi)
    a = 0x2CB0
    w = struct.unpack_from("<I", out, a)[0]
    assert (w >> 26) == 0x09 and (w & 0xFFFF) == 0x7FCC, hex(w)
    struct.pack_into("<I", out, a, (w & 0xFFFF0000) | (table_va & 0xFFFF))
    return bytes(out)


def sha256_file(path, chunk=8 * 1024 * 1024):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


class Disc:
    def __init__(self, iso_path, cfg):
        self.cfg = cfg
        self.path = Path(iso_path)
        self.iso = Iso(self.path)
        self.elf = self.iso.read(cfg["elf_name"])
        self.fd_lba = self.iso.files["DATA/FILEDATA.BIN"].lba
        self.fd_size = self.iso.files["DATA/FILEDATA.BIN"].size
        self.entries = C.file_entries(self.iso, self.elf, cfg)
        self.sd_lba = self.iso.files["DATA/SOUND/SD.BIN"].lba
        self.sd_size = self.iso.files["DATA/SOUND/SD.BIN"].size

    def read_entry(self, fid, data_only=False):
        e = self.entries[fid]
        self.iso.f.seek(self.fd_lba * SECTOR + e["off"])
        return self.iso.f.read(e["size"])

    def pack_chunks(self, fid):
        return C.pack_chunks_from_fd(self.iso, self.fd_lba, self.entries[fid])[2]

    def close(self):
        self.iso.close()


def build_pack(base_chunks: list[bytes], new_chunks: list[bytes]) -> bytes:
    chunks = list(base_chunks) + list(new_chunks)
    n = len(chunks)
    out = bytearray(4 * n)
    pos = 4 * n
    for i, c in enumerate(chunks):
        struct.pack_into("<I", out, 4 * i, pos)
        out += c
        pos += len(c)
    pad = align_up(len(out), SECTOR) - len(out)
    out += b"\0" * pad
    return bytes(out)


def build_pack_links(base_chunks: list[bytes], new_chunks: list[bytes], base_va: int, new_vas: list[int],
                     append_new: bool = False) -> bytes:
    """Pack con los chunks base contiguos y los nuevos en direcciones arbitrarias
    (la tabla guarda offsets relativos a base_va; los lectores suman base_va).
    Si append_new=True los chunks nuevos van tambien al cuerpo del pack."""
    n = len(base_chunks) + len(new_chunks)
    assert len(new_vas) == len(new_chunks)
    tab = [0] * n
    body = bytearray()
    pos = 4 * n
    for i, c in enumerate(base_chunks):
        tab[i] = pos
        body += c
        pos += len(c)
    for j, (c, va) in enumerate(zip(new_chunks, new_vas)):
        tab[len(base_chunks) + j] = (va - base_va) & 0xFFFFFFFF
        if append_new:
            body += c
    out = bytearray(b"".join(struct.pack("<I", x) for x in tab) + bytes(body))
    out += b"\0" * (align_up(len(out), SECTOR) - len(out))
    return bytes(out)


def remap_script_bytes(data: bytes, jp_cc: list[str], us_cc: list[str],
                       jp_ps: list[str], us_ps: list[str]) -> tuple[bytes, dict]:
    sc = C.parse_script(data)
    out = bytearray(data)
    ent_off = sc["ent_off"]
    cc_map = {i: us_cc.index(nm) for i, nm in enumerate(jp_cc)}
    ps_map = {i: us_ps.index(nm) for i, nm in enumerate(jp_ps)}
    changes = []
    for j, e in enumerate(sc["ents"]):
        if (e[0] >> 4) == 9:
            continue
        b = e[1]
        if 20 <= b < 30:
            ci = b - 20
            nb = 20 + cc_map[ci]
            if nb != b:
                out[ent_off + j * 4 + 1] = nb
                changes.append(dict(ent=j, old=b, new=nb, kind="cc"))
        elif 100 <= b < 256:
            pi = b - 100
            if pi not in ps_map:
                raise RuntimeError(f"ps JP {pi} sin equivalente US")
            nb = 100 + ps_map[pi]
            if nb != b:
                out[ent_off + j * 4 + 1] = nb
                changes.append(dict(ent=j, old=b, new=nb, kind="ps"))
    return bytes(out), dict(changes=changes)


def remap_timeline(tl: list[int], jp_m, jp_cc, jp_ps, us_m, us_cc, us_ps):
    out = []
    for fi in tl:
        if fi < len(jp_m):
            out.append(us_m.index(jp_m[fi]))
        elif fi < len(jp_m) + len(jp_cc):
            out.append(len(us_m) + us_cc.index(jp_cc[fi - len(jp_m)]))
        else:
            pi = fi - len(jp_m) - len(jp_cc)
            out.append(len(us_m) + len(us_cc) + us_ps.index(jp_ps[pi]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jp-iso", default=str(C.JP_ISO_DEFAULT))
    ap.add_argument("--us-iso", default=str(C.US_ISO_DEFAULT))
    ap.add_argument("--out", default=str(OUT_ISO))
    ap.add_argument("--only", action="append", default=[])
    ap.add_argument("--elf-only", action="store_true")
    ap.add_argument("--order-file", default=None)
    ap.add_argument("--lista", default=str(LISTA_DEFAULT),
                    help="LISTA_CANCIONES.txt con el orden personalizado de la rueda")
    args = ap.parse_args()
    t0 = time.time()

    union = json.loads((ROOT / "work" / "extract" / "union.json").read_text(encoding="utf-8"))
    jp_only = list(union["jp_only_list"])
    if args.only:
        wanted = [x for grp in args.only for x in grp.split(",") if x]
        selected = [s for s in jp_only if s["base"] in wanted]
        if len(selected) != len(wanted):
            raise RuntimeError(f"no encontradas: {wanted}; disponibles={[s['base'] for s in jp_only]}")
    else:
        selected = jp_only
    if args.order_file:
        # ORDEN_CANCIONES.txt: reordena las canciones JP-only anadidas segun su
        # aparicion en el fichero (lineas con campos separados por ';'; se
        # reconoce el campo que coincide con el codigo base de la cancion)
        ord_txt = Path(args.order_file).read_text(encoding="utf-8-sig")
        listed = []
        by_base = {s["base"]: s for s in selected}
        for ln in ord_txt.splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            for tok in [t.strip() for t in ln.replace("\t", ";").replace("|", ";").split(";")]:
                if tok in by_base and by_base[tok] not in listed:
                    listed.append(by_base[tok])
                    break
        rest = [s for s in selected if s not in listed]
        selected = listed + rest
        print(f"Orden desde {args.order_file}: {len(listed)} listadas, {len(rest)} anadidas al final")
    n_new = len(selected)
    n_songs = BASE_SONGS + n_new
    print(f"Seleccion: {n_new} canciones JP-only -> total {n_songs}")

    jp = Disc(args.jp_iso, C.JP)
    us = Disc(args.us_iso, C.US)
    jp_elf, us_elf = jp.elf, bytearray(us.elf)
    jp_cfg, us_cfg = C.JP, C.US

    # ---------------------------------------------------------- datos base US
    us_meta = C.meta_records(us_elf, us_cfg)
    us_meta_raw = [m["raw"] if m else b"\0" * 120 for m in us_meta]
    us_titles = C.parse_tbl_music_data(us_elf, us_cfg)
    us_prev = list(struct.unpack_from(f"<{BASE_SONGS}I", us_elf, us_cfg["preview_table"]))
    us_audio_ptrs = C.ptr_array(us_elf, us_cfg["audio_table"], us_cfg["audio_count"])
    us_bgm_ptrs = C.ptr_array(us_elf, us_cfg["bgm_table"], us_cfg["bgm_count"])
    us_tl_ptrs = C.ptr_array(us_elf, us_cfg["timeline_table"], us_cfg["timeline_count"])
    us_main = C.name_list(us_elf, us_cfg["vid_main"], us_cfg["vid_main_count"])
    us_cc = C.name_list(us_elf, us_cfg["vid_cc"], us_cfg["vid_cc_count"])
    us_ps = C.name_list(us_elf, us_cfg["vid_ps"], us_cfg["vid_ps_count"])
    us_sd_table = C.sd_call_table_from_bytes(us.iso.read("IRX/SD_CALL.IRX"),
                                             us_cfg["sd_table_file"], us_cfg["sd_entries"])

    # ---------------------------------------------------------- datos base JP
    jp_meta = C.meta_records(jp_elf, jp_cfg)
    jp_titles = [C.cstr_at(jp_elf, p, 120) for p in C.ptr_array(jp_elf, jp_cfg["title_arr"], jp_cfg["title_count"])]
    jp_audio_fids = [struct.unpack_from("<H", jp_elf, p - C.VA_DELTA)[0] for p in C.ptr_array(jp_elf, jp_cfg["audio_table"], jp_cfg["audio_count"])]
    jp_tls = C.timeline_lists(jp_elf, jp_cfg["timeline_table"], jp_cfg["timeline_count"])
    jp_main = C.name_list(jp_elf, jp_cfg["vid_main"], jp_cfg["vid_main_count"])
    jp_cc = C.name_list(jp_elf, jp_cfg["vid_cc"], jp_cfg["vid_cc_count"])
    jp_ps = C.name_list(jp_elf, jp_cfg["vid_ps"], jp_cfg["vid_ps_count"])
    jp_sd_table = C.sd_call_table_from_bytes(jp.iso.read("IRX/SD_CALL.IRX"),
                                             jp_cfg["sd_table_file"], jp_cfg["sd_entries"])
    jp_chart_chunks = jp.pack_chunks(jp_cfg["chart_pack"])
    jp_script_chunks = jp.pack_chunks(jp_cfg["script_pack"])
    jp_label_chunks = jp.pack_chunks(jp_cfg["label_pack"])
    assert len(jp_chart_chunks) == 44 and len(jp_script_chunks) == 44 and len(jp_label_chunks) == 44

    us_chart_chunks = us.pack_chunks(us_cfg["chart_pack"])
    us_script_chunks = us.pack_chunks(us_cfg["script_pack"])
    us_label_chunks = us.pack_chunks(us_cfg["label_pack"])
    assert len(us_chart_chunks) == 71 and len(us_script_chunks) == 71 and len(us_label_chunks) == 71

    # JP: preview por huella (work/extract/audio_map_JP.json)
    amap_path = ROOT / "work" / "extract" / "audio_map_JP.json"
    amap = json.loads(amap_path.read_text(encoding="utf-8")) if amap_path.exists() else []
    preview_by_fid = {}
    for row in amap:
        fid = row["best_fid"]
        if fid not in preview_by_fid or row["score"] > preview_by_fid[fid]["score"]:
            preview_by_fid[fid] = row

    # tabla JP de 20 B con x (misma estructura que las 9 listas US); puede no estar en orden de registro
    jp_list_tbl = 0x14D810
    jp_list_info = {}
    for i in range(44):
        p = jp_list_tbl + i * 20
        b = jp_elf[p:p + 8].split(b"\0")[0].decode("latin1")
        jp_list_info[b] = dict(u=struct.unpack_from("<I", jp_elf, p + 8)[0],
                               w=struct.unpack_from("<H", jp_elf, p + 12)[0],
                               x=struct.unpack_from("<H", jp_elf, p + 14)[0],
                               ptr=struct.unpack_from("<I", jp_elf, p + 16)[0])
    assert set(jp_list_info) == {m["base"] for m in jp_meta[:44]}

    # --------------------------------------------------------- nuevo META
    meta_blob = bytearray(META_CAP * 120)
    for i in range(BASE_SONGS):
        meta_blob[i * 120:(i + 1) * 120] = us_meta_raw[i]
        # NO se toca hide (+0x18): el motor usa hide!=0 para pintar el titulo
        # en amarillo (canciones ocultas/desbloqueables/CS). El desbloqueo se
        # hace parcheando la comprobacion de bit (0x177e50) para que devuelva 1.
    # especiales van despues de las canciones nuevas
    for j in range(SPECIAL_COUNT):
        meta_blob[(SPECIAL_IDX + n_new + j) * 120:(SPECIAL_IDX + n_new + j + 1) * 120] = us_meta_raw[SPECIAL_IDX + j]

    new_songs = []
    synth = bytearray()
    audio_tbl = [0] * META_CAP
    for i in range(BASE_SONGS):
        audio_tbl[i] = us_audio_ptrs[i]
    preview_tbl = [0] * META_CAP
    for i in range(BASE_SONGS):
        preview_tbl[i] = us_prev[i]
    tl_ptrs = [0] * META_CAP
    for i in range(BASE_SONGS):
        tl_ptrs[i] = us_tl_ptrs[i]
    tl_data = bytearray()
    new_sd_slots = bytearray()
    new_sd_entries = []
    new_audio_bytes = bytearray()
    fd_ext = bytearray()
    next_did = 2001

    label_streams = []
    for j, s in enumerate(selected):
        ji = s["index"]
        jm = jp_meta[ji]
        jraw = jm["raw"]
        idx = BASE_SONGS + j
        internal = idx + 1
        base = jm["base"]
        mid = jm["mid"]
        tinfo = us_titles.get(mid)
        if tinfo is None:
            raise RuntimeError(f"mid JP {mid} ({base}) no existe en tblMusicData US")
        title = tinfo["title"] or s.get("title") or base
        # registro US de 120 B
        r = bytearray(120)
        r[0:0x24] = jraw[0:0x24]
        r[0:6] = base.encode("latin1")[:6].ljust(6, b"\0")
        r[6] = 5
        r[7] = 0                      # album: genero por defecto (documentado)
        struct.pack_into("<H", r, 0x08, internal)
        struct.pack_into("<H", r, 0x0A, internal)
        struct.pack_into("<H", r, 0x0C, 0)
        struct.pack_into("<H", r, 0x0E, 0)   # init lo rellena con preview_table
        struct.pack_into("<H", r, 0x14, mid)
        struct.pack_into("<H", r, 0x16, 2)   # seq por defecto (como mayoria US)
        hide_val = 0   # hide = 0 -> desbloqueada
        struct.pack_into("<I", r, 0x18, hide_val)   # hide = 0 -> desbloqueada
        struct.pack_into("<I", r, 0x1C, 0)
        struct.pack_into("<I", r, 0x20, 0)
        # niveles de dificultad US (single/double) en 0x24/0x28
        rat_s, rat_d = JP_ONLY_RATINGS[base]
        struct.pack_into("<I", r, 0x24, rat_s)
        struct.pack_into("<I", r, 0x28, rat_d)
        # bloque radar/notas JP 0x1c..0x63 -> US 0x2c..0x73 (copia completa:
        # cabecera, 5 ejes x 6 columnas [single L/S/H, double L/S/H] y cola)
        r[0x2C:0x74] = jraw[0x1C:0x64]
        meta_blob[idx * 120:(idx + 1) * 120] = r

        # preview: entrada SD nueva (JP preview emparejado por huella con el SVAG JP)
        fid = jp_audio_fids[ji]
        row = preview_by_fid.get(fid)
        if row is None or row["score"] < 0.5:
            raise RuntimeError(f"sin preview fiable para {base} fid {fid}: {row}")
        jp_pv_idx = row["song_index"]
        sd_entry = us_cfg["sd_entries"] + j
        preview_tbl[idx] = 256 + sd_entry
        jp_sd = jp_sd_table[jp_pv_idx]
        assert jp_sd["blocks"] == US_PREVIEW_BLOCKS, (base, jp_pv_idx, jp_sd)
        jp.iso.f.seek(jp.sd_lba * SECTOR + jp_sd["block"] * SECTOR)
        slot = jp.iso.f.read(jp_sd["blocks"] * SECTOR)
        assert slot[:4] == b"Svag"
        new_sd_slots += slot
        new_sd_entries.append((us.sd_size // SECTOR + j * US_PREVIEW_BLOCKS, US_PREVIEW_BLOCKS, 127))

        # audio: SVAG JP -> FILEDATA ext; descriptor sintetico en blob
        raw_svag = jp.read_entry(fid)
        assert len(raw_svag) % ZERO_BLOCK == 0 and raw_svag[:4] == b"Svag"
        new_audio_bytes += raw_svag
        svag_size = len(raw_svag)
        while next_did % 8 == 0 or next_did == 0x40:
            next_did += 1
        did = next_did
        next_did += 1
        desc_va = SYNTH_VA + len(synth)
        synth += struct.pack("<H", did)
        synth += int((us.fd_size + len(fd_ext)) // ZERO_BLOCK).to_bytes(3, "little")  # se rellena luego
        synth += int(len(raw_svag) // ZERO_BLOCK).to_bytes(3, "little")
        audio_tbl[idx] = desc_va

        # timeline JP remapeada por nombre a indices US
        tl = remap_timeline(jp_tls[ji], jp_main, jp_cc, jp_ps, us_main, us_cc, us_ps)
        tl_va = TL_DATA_VA + len(tl_data)
        for v in tl:
            assert 0 <= v < us_cfg["frame_count"]
            tl_data += struct.pack("<h", v)
        tl_data += struct.pack("<h", -1)
        tl_ptrs[idx] = tl_va

        # script: remapear cc/ps JP -> US y recomprimir
        script_raw = lz_decode(jp_script_chunks[ji])
        script_new_raw, sinfo = remap_script_bytes(script_raw, jp_cc, us_cc, jp_ps, us_ps)
        script_comp = lz_compress(script_new_raw)
        assert lz_decode(script_comp) == script_new_raw
        # chart y etiqueta: se conservan los 3 streams reales de JP (s0 fondo
        # 320x240, s1 fila 192x32, s2 banner 256x80); s0 se colocara en los
        # huecos bajos o en TOP y se enlazara con offset relativo al chunk.
        chart_comp = jp_chart_chunks[ji]
        src_lab = jp_label_chunks[ji]
        _a, _b = struct.unpack_from("<II", src_lab, 4)
        label_s0 = src_lab[12:_a]
        label_s1 = src_lab[_a:_b]
        label_s2 = src_lab[_b:]
        label_comp = struct.pack("<III", 12, 12, 12 + len(label_s1)) + label_s1 + label_s2
        label_streams.append((label_s0, label_s1, label_s2))
        new_songs.append(dict(
            base=base, title=title, mid=mid, jp_index=ji, index=idx, internal=internal, order=internal,
            audio_fid=fid, jp_preview=jp_pv_idx, preview_sd=sd_entry, preview_value=256 + sd_entry,
            score=row["score"], timeline=tl, timeline_va=tl_va, script_changes=sinfo["changes"],
            chart_comp=chart_comp, script_comp=script_comp, label_comp=label_comp,
            synth_va=desc_va, svag_size=svag_size,
        ))
        print(f"  + {base:6} JP#{ji:2} -> idx {idx} int {internal} mid {mid} fid {fid} "
              f"preview JP#{jp_pv_idx}->SD {sd_entry} tl={len(tl)} cc_changes={len(sinfo['changes'])} | {title}")

    # completar offsets de audio en descriptores (necesitamos tamano final de packs antes)
    # --------------------------------------------------------- nuevos packs
    new_chart_chunks = [s["chart_comp"] for s in new_songs]
    new_script_chunks = [s["script_comp"] for s in new_songs]
    new_label_chunks = [s["label_comp"] for s in new_songs]
    assert len(label_streams) == len(new_songs)
    # Direcciones fijas de los packs de charts/scripts en RAM: los chunks
    # nuevos de charts van al hueco libre tras el pack de etiquetas
    # (0xAE3000..0xF2C000) y, si no cabe, a la zona ELF; el pack de scripts
    # se mueve de 0xF9C000 a 0xF9A800 para que quepa su tabla de 101 entradas
    # (solo caben exactamente en 0x4800 bytes).
    # Zonas para etiquetas/charts y streams s0:
    #   TOP: resto del segmento ELF (0x1F09700..0x1FF0000)
    #   LOW1/LOW2: huecos bajos cargados en el arranque por el stub (s0)
    n_lab = len(us_label_chunks) + len(new_label_chunks)
    label_core_raw = 4 * n_lab + sum(len(c) for c in us_label_chunks)
    assert label_core_raw == 0x430078, hex(label_core_raw)
    ext_start_va = LABEL_PACK_VA + label_core_raw
    ext_cap = 0xF2C000 - ext_start_va
    chart_ext = bytearray()
    chart_vas = [None] * len(new_chart_chunks)
    chart_ov = []
    for j, ch in enumerate(new_chart_chunks):
        if len(chart_ext) + len(ch) <= ext_cap:
            chart_vas[j] = ext_start_va + len(chart_ext)
            chart_ext += ch
        else:
            chart_ov.append(j)
    zones = [(ZONE_START, TOP_END), (LOW1_VA, LOW1_END), (LOW2_VA, LOW2_END)]
    zone_end = [zs for zs, ze in zones]

    def zalloc(nbytes, align=0x10):
        for zi, (zs, ze) in enumerate(zones):
            cur = align_up(zone_end[zi], align)
            if cur < zs:
                cur = zs
            if cur + nbytes <= ze:
                zone_end[zi] = align_up(cur + nbytes, 0x10)
                return cur
        raise RuntimeError(("sin espacio en zonas", hex(nbytes), [hex(x) for x in zone_end]))

    label_ws = []
    for ch in new_label_chunks:
        label_ws.append((zalloc(len(ch)), ch))
    for j in chart_ov:
        chart_vas[j] = zalloc(len(new_chart_chunks[j]))
    # streams s0 reales (fondo 320x240) de las 30 canciones nuevas: primero
    # los mas grandes para minimizar fragmentacion; los que quepan en TOP
    # van en el segmento ELF y el resto a LOW1/LOW2 (blob cargado por el stub)
    s0_vas = [None] * len(new_songs)
    s0_order = sorted(range(len(new_songs)), key=lambda j: -len(label_streams[j][0]))
    for j in s0_order:
        s0_vas[j] = zalloc(len(label_streams[j][0]))
    top_used_end = zone_end[0]
    assert top_used_end <= TOP_END, hex(top_used_end)
    label_vas = [va for va, _ch in label_ws]
    for j, (s0, s1, s2) in enumerate(label_streams):
        va = label_vas[j]
        s0_va = s0_vas[j]
        hdr = struct.pack("<III", (s0_va - va) & 0xFFFFFFFF, 12, 12 + len(s1))
        ch = hdr + s1 + s2
        assert len(ch) == len(new_label_chunks[j])
        new_label_chunks[j] = ch
        label_ws[j] = (va, ch)
    for j, va in enumerate(label_vas):
        new_songs[j]["label_va"] = va
        new_songs[j]["label_s0_va"] = s0_vas[j]
    n_top_s0 = sum(1 for va in s0_vas if ZONE_START <= va < TOP_END)
    print(f"  zonas: TOP fin {top_used_end:#x}; LOW1 fin {zone_end[1]:#x}; LOW2 fin {zone_end[2]:#x} "
          f"({n_top_s0} s0 en TOP, {len(s0_vas) - n_top_s0} s0 en huecos bajos)")
    # Colocar los streams s0 en TOP (segmento ELF) y en los huecos bajos (blob)
    s0_in_top = {}
    low1_img = bytearray(LOW1_END - LOW1_VA)
    low2_img = bytearray(LOW2_END - LOW2_VA)
    for j, va in enumerate(s0_vas):
        s0 = label_streams[j][0]
        if TOP_VA <= va < TOP_END:
            s0_in_top[va] = s0
        elif LOW1_VA <= va < LOW1_END:
            off = va - LOW1_VA
            low1_img[off:off + len(s0)] = s0
        elif LOW2_VA <= va < LOW2_END:
            off = va - LOW2_VA
            low2_img[off:off + len(s0)] = s0
        else:
            raise RuntimeError(f"s0 va fuera de zonas: {va:#x}")
    # Orden personalizado de la rueda desde LISTA_CANCIONES.txt: tabla rank
    # (128 B) + cueva de ordenacion en el hueco libre de LOW2.
    order_custom = False
    order_bases = None
    order_source = None
    order_colors = None
    if n_new == 30:
        all_internal = {}
        for e in union["us_only_list"]:
            all_internal[e["base"]] = e["internal"]
        for c in union["common_list"]:
            all_internal[c["us"]["base"]] = c["us"]["internal"]
        for s in new_songs:
            all_internal[s["base"]] = s["internal"]
        assert len(all_internal) == 101, len(all_internal)
        lista_path = Path(args.lista)
        if lista_path.exists():
            rows = parse_lista_rows(lista_path)
            order_bases = [b for b, _col in rows]
            if len(order_bases) != len(set(order_bases)):
                raise RuntimeError(f"{lista_path}: IDs duplicados en la lista")
            if set(order_bases) != set(all_internal):
                missing = sorted(set(all_internal) - set(order_bases))
                extra = sorted(set(order_bases) - set(all_internal))
                raise RuntimeError(f"{lista_path}: faltan {missing} / sobran {extra}")
            order_source = str(lista_path)
            order_custom = True
            assert zone_end[2] <= RANK_VA and COLOR_TABLE_VA + 128 <= LOW2_END, (hex(zone_end[2]), hex(RANK_VA))
            rank = bytearray(128)
            color_codes = bytearray(128)
            for pos, (base, color) in enumerate(rows):
                sid = all_internal[base]
                rank[sid] = pos
                color_codes[sid] = COLOR_TO_CAT[color]
            ro = RANK_VA - LOW2_VA
            low2_img[ro:ro + 128] = rank
            co = COLOR_TABLE_VA - LOW2_VA
            low2_img[co:co + 128] = color_codes
            cave = build_sort_cave(RANK_VA, SORT_AFTER_ADD_VA)
            so = CAVE_SORT_VA - LOW2_VA
            low2_img[so:so + len(cave)] = cave
            order_colors = [{"base": base, "color": color} for base, color in rows]
            print(f"  orden/colores personalizados: {len(order_bases)} canciones desde {lista_path}")
    pack_chart = build_pack_links(us_chart_chunks, new_chart_chunks, CHART_PACK_VA, chart_vas)
    assert len(pack_chart) <= SCRIPT_PACK_VA - CHART_PACK_VA, hex(len(pack_chart))

    script_core_raw = 4 * n_lab + sum(len(c) for c in us_script_chunks)
    script_ext_va = SCRIPT_PACK_VA + script_core_raw
    script_vas = []
    _off = 0
    for ch in new_script_chunks:
        script_vas.append(script_ext_va + _off)
        _off += len(ch)
    pack_script = build_pack_links(us_script_chunks, new_script_chunks, SCRIPT_PACK_VA, script_vas, append_new=True)
    assert len(pack_script) <= 0xF9F000 - SCRIPT_PACK_VA, hex(len(pack_script))

    lab_tab = [0] * n_lab
    lab_body = bytearray()
    lab_pos = 4 * n_lab
    for i, ch in enumerate(us_label_chunks):
        lab_tab[i] = lab_pos
        lab_body += ch
        lab_pos += len(ch)
    for j, va in enumerate(label_vas):
        lab_tab[len(us_label_chunks) + j] = (va - LABEL_PACK_VA) & 0xFFFFFFFF
    pack_label = b"".join(struct.pack("<I", x) for x in lab_tab) + bytes(lab_body) + bytes(chart_ext)
    assert len(pack_label) <= 0xF2C000 - LABEL_PACK_VA, hex(len(pack_label))
    pack_label += b"\0" * (align_up(len(pack_label), SECTOR) - len(pack_label))
    print(f"packs nuevos: chart={len(pack_chart)} script={len(pack_script)} label={len(pack_label)} "
          f"(71 chunks base en {LABEL_PACK_VA:#x}; {len(label_ws)} etiquetas en {BLOB_END:#x}..{top_used_end:#x}; "
          f"{len(chart_ext)} B de charts en hueco del label pack)")

    # --------------------------------------------------------- FILEDATA ext
    pack_pos = {}
    fd_ext += pack_chart
    pack_pos["chart"] = 0
    pack_pos["script"] = len(fd_ext)
    fd_ext += pack_script
    pack_pos["label"] = len(fd_ext)
    fd_ext += pack_label
    audio_base_ext = len(fd_ext)
    audio_off_by_song = {}
    cur = audio_base_ext
    for s in new_songs:
        if s["svag_size"] == 0:
            audio_off_by_song[s["base"]] = None
            continue
        # reescribir offset del descriptor (8 B en synth: fid2 + off3 + size3)
        so = (us.fd_size + cur) // ZERO_BLOCK
        assert so < (1 << 24)
        d = s["synth_va"] - SYNTH_VA
        synth[d + 2:d + 5] = int(so).to_bytes(3, "little")
        audio_off_by_song[s["base"]] = cur
        cur += s["svag_size"]
    assert new_audio_bytes[:cur - audio_base_ext] == new_audio_bytes
    fd_ext += new_audio_bytes
    assert len(synth) <= TL_PTRS_VA - SYNTH_VA, (len(synth), hex(TL_PTRS_VA - SYNTH_VA))
    assert len(tl_data) <= LIST_ARRAYS_VA - TL_DATA_VA, (len(tl_data), hex(LIST_ARRAYS_VA - TL_DATA_VA))
    # blobs de streams s0 para los huecos bajos (LOW1 y LOW2 por separado):
    # el stub de arranque los carga en 0x1707000 y 0x1992000 con el gestor de
    # ficheros del juego; no se toca la zona intermedia 0x17A0000..0x1992000
    fd_ext += b"\0" * (align_up(len(fd_ext), ZERO_BLOCK) - len(fd_ext))
    low1_pos = len(fd_ext)
    assert (us.fd_size + low1_pos) % ZERO_BLOCK == 0
    fd_ext += bytes(low1_img)
    low1_so = (us.fd_size + low1_pos) // ZERO_BLOCK
    low1_sz = len(low1_img) // ZERO_BLOCK
    fd_ext += b"\0" * (align_up(len(fd_ext), ZERO_BLOCK) - len(fd_ext))
    low2_pos = len(fd_ext)
    assert (us.fd_size + low2_pos) % ZERO_BLOCK == 0
    fd_ext += bytes(low2_img)
    low2_so = (us.fd_size + low2_pos) // ZERO_BLOCK
    low2_sz = len(low2_img) // ZERO_BLOCK
    assert low1_so < (1 << 24) and low1_sz < (1 << 24)
    assert low2_so < (1 << 24) and low2_sz < (1 << 24)
    fd_ext += b"\0" * (align_up(len(fd_ext), ZERO_BLOCK) - len(fd_ext))
    new_fd_size = us.fd_size + len(fd_ext)

    # actualizar file table US (packs movidos a la extension)
    for fid, key, pack in ((us_cfg["chart_pack"], "chart", pack_chart),
                           (us_cfg["script_pack"], "script", pack_script),
                           (us_cfg["label_pack"], "label", pack_label)):
        e = us.entries[fid]
        so = (us.fd_size + pack_pos[key]) // ZERO_BLOCK
        sz = len(pack) // ZERO_BLOCK
        assert so < (1 << 24) and sz < (1 << 24)
        us_elf[e["table_off"] + 2:e["table_off"] + 5] = int(so).to_bytes(3, "little")
        us_elf[e["table_off"] + 5:e["table_off"] + 8] = int(sz).to_bytes(3, "little")

    # --------------------------------------------------------- listas de 9 arrays
    new_list_bases = [LIST_ARRAYS_VA + i * LIST_ARRAY_STRIDE for i in range(9)]
    new_arrays = []
    for k, old_base in enumerate(us_cfg["song_lists"]):
        new_arr = bytearray(n_songs * 20)
        old_off = old_base - C.VA_DELTA
        old_bytes = us_elf[old_off:old_off + BASE_SONGS * 20]
        assert len(old_bytes) == BASE_SONGS * 20, (hex(old_base), len(old_bytes))
        new_arr[:BASE_SONGS * 20] = old_bytes
        for j, s in enumerate(new_songs):
            ji = s["jp_index"]
            idx = s["index"]
            p = BASE_SONGS * 20 + j * 20
            jp_x = jp_list_info[s["base"]]["x"]
            tptr = us_titles[s["mid"]]["title_ptr"]
            new_arr[p:p + 8] = s["base"].encode("latin1")[:8].ljust(8, b"\0")
            struct.pack_into("<IHH", new_arr, p + 8, idx + 1, s["mid"], jp_x)
            struct.pack_into("<I", new_arr, p + 16, tptr)
        # parchear refs dentro del array original -> nueva copia
        refs = find_addr_refs(us_elf, old_base, old_base + BASE_SONGS * 20)
        for lui_va, addiu_va, old_target in refs:
            new_target = new_list_bases[k] + (old_target - old_base)
            patch_ref(us_elf, lui_va, addiu_va, old_target, new_target)
        print(f"  lista {k}: {len(refs)} refs -> {new_list_bases[k]:#x}")
        new_arrays.append(bytes(new_arr))

    # --------------------------------------------------------- blob final
    blob = bytearray(BLOB_SIZE)
    blob[META_VA - BLOB_VA:META_VA - BLOB_VA + META_CAP * 120] = meta_blob
    blob[PREVIEW_VA - BLOB_VA:PREVIEW_VA - BLOB_VA + META_CAP * 4] = b"".join(struct.pack("<I", x) for x in preview_tbl)
    blob[SYNTH_VA - BLOB_VA:SYNTH_VA - BLOB_VA + len(synth)] = synth
    blob[AUDIO_VA - BLOB_VA:AUDIO_VA - BLOB_VA + META_CAP * 4] = b"".join(struct.pack("<I", x) for x in audio_tbl)
    blob[BGM_VA - BLOB_VA:BGM_VA - BLOB_VA + 8 * 4] = b"".join(struct.pack("<I", x) for x in (us_bgm_ptrs + [0, 0]))
    blob[TL_PTRS_VA - BLOB_VA:TL_PTRS_VA - BLOB_VA + META_CAP * 4] = b"".join(struct.pack("<I", x) for x in tl_ptrs)
    blob[TL_DATA_VA - BLOB_VA:TL_DATA_VA - BLOB_VA + len(tl_data)] = tl_data
    for k, arr in enumerate(new_arrays):
        start = new_list_bases[k] - BLOB_VA
        blob[start:start + len(arr)] = arr
    assert blob[META_VA - BLOB_VA:META_VA - BLOB_VA + len(meta_blob)] == bytes(meta_blob)
    assert blob[AUDIO_VA - BLOB_VA:AUDIO_VA - BLOB_VA + 4 * META_CAP] == b"".join(struct.pack("<I", x) for x in audio_tbl)

    # --------------------------------------------------------- parches ELF
    # META
    for lui_va, addiu_va in META_REFS:
        patch_ref(us_elf, lui_va, addiu_va, 0x24ACF0, META_VA)
    patch_ref(us_elf, *PREVIEW_REF, 0x24D200, PREVIEW_VA)
    # audio: LUI compartido 0x1a6b5c/0x1a6b60 con tablas song/BGM en el mismo banco 64K
    for va in (0x1A6B5C, 0x1A6B60):
        o = va_to_off(va)
        w = struct.unpack_from("<I", us_elf, o)[0]
        assert (w >> 26) == 0x0F, (hex(va), hex(w))
        struct.pack_into("<I", us_elf, o, (w & 0xFFFF0000) | ((AUDIO_VA >> 16) & 0xFFFF))
    assert (AUDIO_VA >> 16) == (BGM_VA >> 16)
    patch_imm16(us_elf, 0x1A6B68, 0x0290, AUDIO_VA & 0xFFFF)
    patch_imm16(us_elf, 0x1A6B7C, 0x03C0, BGM_VA & 0xFFFF)
    for lui_va, addiu_va in AUDIO_REFS:
        patch_ref(us_elf, lui_va, addiu_va, 0x240290, AUDIO_VA)
    patch_ref(us_elf, *BGM_REF, 0x2403C0, BGM_VA)
    patch_ref(us_elf, *TL_REF, 0x23FD4C, TL_PTRS_VA - 4)
    # script pack movido de 0xF9C000 a 0xF9A800: carga de arranque (0x115170)
    # y lector (0x177150: tabla en base-4, stream en base)
    assert SCRIPT_PACK_VA == 0xF9A800
    patch_imm16(us_elf, 0x115170, 0xC000, SCRIPT_PACK_VA & 0xFFFF)
    # tabla en 0xF9A7FC = 0xFA0000 + (-0x5804): se mantiene lui at,0xFA y se
    # cambia solo el offset con signo del lw (0xBFFC = -0x4004 -> 0xA7FC = -0x5804)
    patch_imm16(us_elf, 0x177190, 0xBFFC, (SCRIPT_PACK_VA - 4) & 0xFFFF)
    patch_imm16(us_elf, 0x177198, 0xC000, SCRIPT_PACK_VA & 0xFFFF)
    # arranque: state 10 del cargador pasa por un stub en TOP que lanza la
    # carga asincrona del blob s0 en los huecos bajos (0x1707000)
    orig_w = read_word(us_elf, BOOT_STATE10_VA)
    assert orig_w == 0x24020001, hex(orig_w)
    stub_words = build_boot_stub(DESC_VA)
    stub_code = stub_words
    pod = va_to_off(BOOT_STATE10_VA)
    struct.pack_into("<I", us_elf, pod, 0x08000000 | ((STUB_VA >> 2) & 0x03FFFFFF))
    # limites
    for va in META_CAP_SLTIS:
        patch_imm16(us_elf, va, 0x004F, META_CAP)
    patch_imm16(us_elf, META_PTR_INIT_COUNT, 0x004F, META_CAP)
    for va in SONG_COUNT_SLTIS:
        patch_imm16(us_elf, va, 0x0047, n_songs)
    # Desbloqueo de canciones ocultas conservando META.hide (color amarillo):
    # la funcion 0x177e50 comprueba el bit de desbloqueo en 0x276160/0x276164.
    # Se sustituye por "return 1" (desbloqueada) sin tocar el campo hide.
    for k, nw in enumerate((0x24020001, 0x03E00008, 0x00000000)):  # li v0,1; jr ra; nop
        po = va_to_off(0x177E50 + 4 * k)
        struct.pack_into("<I", us_elf, po, nw)
    if order_custom:
        po = va_to_off(SORT_DISPATCH_VA)
        # j CAVE_SORT_VA ; nop (sustituye lb v1,0x707a(at) + beq ...)
        struct.pack_into("<II", us_elf, po,
                         0x08000000 | ((CAVE_SORT_VA >> 2) & 0x03FFFFFF), 0)
        # color por cancion segun columna COLOR de LISTA_CANCIONES.txt
        cstub = build_color_stub(COLOR_TABLE_VA)
        pco = va_to_off(COLOR_FN_VA)
        us_elf[pco:pco + len(cstub)] = cstub
        print(f"  parche orden: 0x{SORT_DISPATCH_VA:x} -> {CAVE_SORT_VA:#x} (rank en {RANK_VA:#x})")
        print(f"  parche color: 0x{COLOR_FN_VA:x} -> tabla {COLOR_TABLE_VA:#x}")
    print(f"parches ELF: META cap {META_CAP}, canciones {n_songs}, desbloqueo 0x177e50")

    # PH1 unico PT_LOAD: zona TOP con el blob al inicio y las etiquetas/charts
    # nuevos a continuacion.
    seg_va = TOP_VA
    seg_end = align_up(top_used_end, 0x80)
    assert top_used_end <= TOP_END
    seg_size = seg_end - seg_va
    seg_img = bytearray(seg_size)
    seg_img[0:BLOB_SIZE] = blob
    # stub de arranque + descriptor del blob s0
    assert len(stub_code) <= DESC_VA - STUB_VA and DESC2_VA + 8 <= ZONE_START
    seg_img[STUB_VA - seg_va:STUB_VA - seg_va + len(stub_code)] = stub_code
    def mk_s0_desc(so, sz):
        return struct.pack("<H", S0_FID) + int(so).to_bytes(3, "little") + int(sz).to_bytes(3, "little")
    desc1 = mk_s0_desc(low1_so, low1_sz)
    desc2 = mk_s0_desc(low2_so, low2_sz)
    seg_img[DESC_VA - seg_va:DESC_VA - seg_va + 8] = desc1
    seg_img[DESC2_VA - seg_va:DESC2_VA - seg_va + 8] = desc2
    for va, ch in label_ws:
        seg_img[va - seg_va:va - seg_va + len(ch)] = ch
    for va, s0 in s0_in_top.items():
        seg_img[va - seg_va:va - seg_va + len(s0)] = s0
    for j, va in enumerate(chart_vas):
        if seg_va <= va < seg_end:
            ch = new_chart_chunks[j]
            seg_img[va - seg_va:va - seg_va + len(ch)] = ch
    for va, ch in label_ws:
        assert seg_img[va - seg_va:va - seg_va + len(ch)] == ch
    for j, va in enumerate(chart_vas):
        if seg_va <= va < seg_end:
            ch = new_chart_chunks[j]
            assert seg_img[va - seg_va:va - seg_va + len(ch)] == ch
    # el blob no puede solaparse con el ultimo item de TOP
    assert top_used_end <= TOP_END and seg_end <= TOP_END + 0x80
    elf_len = len(us_elf)
    seg_off = align_up(elf_len, 0x80)
    e_phoff = struct.unpack_from("<I", us_elf, 0x1C)[0]
    e_phnum = struct.unpack_from("<H", us_elf, 0x2C)[0]
    assert e_phnum == 2 and e_phoff == 0x34, (e_phoff, e_phnum)
    ph1 = e_phoff + 0x20
    p_type, p_offset, p_vaddr, p_paddr, filesz, memsz, flags, align = struct.unpack_from("<IIIIIIII", us_elf, ph1)
    assert p_type == 1 and filesz == 0 and memsz == 0, (p_type, filesz, memsz)
    struct.pack_into("<IIIIIIII", us_elf, ph1, 1, seg_off, seg_va, seg_va, seg_size, seg_size, 7, 0x80)
    out_elf = bytearray(us_elf)
    out_elf += b"\0" * (seg_off + seg_size - len(out_elf))
    out_elf[seg_off:seg_off + seg_size] = seg_img

    OUT_ELF.parent.mkdir(parents=True, exist_ok=True)
    OUT_ELF.write_bytes(out_elf)
    print(f"ELF final: {len(out_elf)} B ({len(us_elf)} + segmento {seg_size} @ {seg_va:#x}, off {seg_off:#x}; "
          f"fin datos {top_used_end:#x}); sha256 {hashlib.sha256(out_elf).hexdigest()[:16]}")

    # --------------------------------------------------------- SD.BIN / IRX
    new_sd_bytes = us.iso.read("DATA/SOUND/SD.BIN") + bytes(new_sd_slots)
    assert len(new_sd_bytes) % SECTOR == 0
    us_sd_call_orig = us.iso.read("IRX/SD_CALL.IRX")
    new_irx = build_us_sd_call_irx(us_sd_call_orig, [e for e in new_sd_entries if e[2] != 0])
    print(f"SD.BIN: {us.sd_size} -> {len(new_sd_bytes)} B (+{len(new_sd_slots)}); "
          f"SD_CALL.IRX: {len(us_sd_call_orig)} -> {len(new_irx)} B")

    # --------------------------------------------------------- info
    info = dict(
        base="US", base_iso=str(Path(args.us_iso)), donor_iso=str(Path(args.jp_iso)),
        n_base_songs=BASE_SONGS, n_new=n_new, n_songs=n_songs,
        meta_cap=META_CAP, meta_va=META_VA, preview_va=PREVIEW_VA, audio_va=AUDIO_VA,
        bgm_va=BGM_VA, synth_va=SYNTH_VA, timeline_ptrs_va=TL_PTRS_VA, timeline_data_va=TL_DATA_VA,
        list_arrays_va=new_list_bases, blob_va=BLOB_VA, blob_size=BLOB_SIZE,
        zones=[(ZONE_START, TOP_END), (LOW1_VA, LOW1_END), (LOW2_VA, LOW2_END)],
        top_va=TOP_VA, top_end=TOP_END, zone_used_end=top_used_end,
        top_zone_end=zone_end[0], low1_zone_end=zone_end[1], low2_zone_end=zone_end[2],
        boot_stub_va=STUB_VA, boot_desc_va=DESC_VA, boot_desc2_va=DESC2_VA,
        boot_state10_patched=BOOT_STATE10_VA,
        order_custom=order_custom, order_source=order_source, order_bases=order_bases,
        order_colors=order_colors,
        order_rank_va=RANK_VA, cave_sort_va=CAVE_SORT_VA, sort_patch_va=SORT_DISPATCH_VA,
        color_table_va=COLOR_TABLE_VA, color_fn_va=COLOR_FN_VA,
        low1_va=LOW1_VA, low2_va=LOW2_VA, s0_fid=S0_FID,
        low1_fd_off=us.fd_size + low1_pos, low2_fd_off=us.fd_size + low2_pos,
        low1_so=low1_so, low1_sz=low1_sz, low2_so=low2_so, low2_sz=low2_sz,
        low1_size=len(low1_img), low2_size=len(low2_img),
        elf_seg_va=seg_va, elf_seg_size=seg_size, elf_seg_off=seg_off,
        label_pack_va=LABEL_PACK_VA, label_count=len(label_ws),
        chart_pack_va=CHART_PACK_VA, script_pack_va=SCRIPT_PACK_VA,
        chart_vas=chart_vas, script_vas=script_vas,
        chart_ext_va=ext_start_va, chart_ext_size=len(chart_ext),
        fd_old_size=us.fd_size, fd_new_size=new_fd_size, fd_ext_size=len(fd_ext),
        pack_offsets=pack_pos, pack_sizes=dict(chart=len(pack_chart), script=len(pack_script), label=len(pack_label)),
        sd_old_size=us.sd_size, sd_new_size=len(new_sd_bytes),
        irx_old_size=len(us_sd_call_orig), irx_new_size=len(new_irx), sd_table_va=US_SD_TABLE_VA,
        songs=[{k: v for k, v in s.items() if k not in ("chart_comp", "script_comp", "label_comp")} for s in new_songs],
        elf_sha256=hashlib.sha256(out_elf).hexdigest(),
    )
    REPORT_JSON.parent.mkdir(parents=True, exist_ok=True)
    REPORT_JSON.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.elf_only:
        jp.close(); us.close()
        print(f"elf-only: escrito {OUT_ELF}; {time.time()-t0:.1f}s")
        return

    # --------------------------------------------------------- ISO
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    part = out_path.with_name(out_path.name + ".part")
    iso_path = Path(args.us_iso)
    recs = find_dir_records(iso_path)
    FD_PATH = "DATA/FILEDATA.BIN"
    SD_PATH = "DATA/SOUND/SD.BIN"
    ELF_PATH = us_cfg["elf_name"]
    IRX_PATH = "IRX/SD_CALL.IRX"
    DS_PATH = "DSONG.BIN"
    cs_paths = ["DATA/SOUND/CS_SE.HD", "DATA/SOUND/CS_SE.BD", "DATA/SOUND/CS_SE.TD", "DATA/SOUND/EE_STR.TD"]
    for p in [FD_PATH, SD_PATH, ELF_PATH, IRX_PATH, DS_PATH] + cs_paths:
        assert p in recs, p
    orig_fd_end = (recs[FD_PATH]["lba"] * SECTOR + recs[FD_PATH]["size"]) // SECTOR
    assert recs[FD_PATH]["lba"] * SECTOR + recs[FD_PATH]["size"] == orig_fd_end * SECTOR

    # contenidos de ficheros reubicados
    with open(iso_path, "rb") as f:
        moved = {}
        for p in cs_paths + [DS_PATH]:
            r = recs[p]
            f.seek(r["lba"] * SECTOR)
            moved[p] = f.read(r["size"])
        orig_elf_bytes = us.iso.read(ELF_PATH)

    # plan de sectores
    cur = orig_fd_end
    new_lba = {}
    cur += len(fd_ext) // SECTOR  # extension FILEDATA
    for p in cs_paths:
        new_lba[p] = cur
        cur += align_up(len(moved[p]), SECTOR) // SECTOR
    new_lba[SD_PATH] = cur
    cur += len(new_sd_bytes) // SECTOR
    new_lba[IRX_PATH] = cur
    cur += align_up(len(new_irx), SECTOR) // SECTOR
    new_lba[ELF_PATH] = cur
    cur += align_up(len(out_elf), SECTOR) // SECTOR
    new_lba[DS_PATH] = cur
    cur += len(moved[DS_PATH]) // SECTOR
    total_sectors = cur
    print(f"layout ISO: FD ext {len(fd_ext)} B; SD lba {new_lba[SD_PATH]}; IRX lba {new_lba[IRX_PATH]}; "
          f"ELF lba {new_lba[ELF_PATH]}; DSONG lba {new_lba[DS_PATH]}; total {total_sectors} sectores")

    # parches de registros de directorio
    patches = {}
    def set_rec(path, lba=None, size=None):
        r = recs[path]
        if lba is not None:
            patches[r["rec_off"] + 2:r["rec_off"] + 10] = struct.pack("<I", lba) + struct.pack(">I", lba)
        if size is not None:
            patches[r["rec_off"] + 10:r["rec_off"] + 18] = struct.pack("<I", size) + struct.pack(">I", size)
    set_rec(FD_PATH, size=new_fd_size)
    for p in cs_paths:
        set_rec(p, lba=new_lba[p], size=len(moved[p]))
    set_rec(SD_PATH, lba=new_lba[SD_PATH], size=len(new_sd_bytes))
    set_rec(IRX_PATH, lba=new_lba[IRX_PATH], size=len(new_irx))
    set_rec(ELF_PATH, lba=new_lba[ELF_PATH], size=len(out_elf))
    set_rec(DS_PATH, lba=new_lba[DS_PATH], size=len(moved[DS_PATH]))
    # PVD volume space size
    pvd_off = 16 * SECTOR
    patches[pvd_off + 80:pvd_off + 84] = struct.pack("<I", total_sectors)
    patches[pvd_off + 84:pvd_off + 88] = struct.pack(">I", total_sectors)

    with open(iso_path, "rb") as fin, open(part, "wb") as fout:
        # prefijo hasta el final del FILEDATA original (exclusivo)
        remaining = orig_fd_end * SECTOR
        while remaining:
            b = fin.read(min(32 * 1024 * 1024, remaining))
            if not b:
                raise RuntimeError("EOF inesperado copiando prefijo")
            fout.write(b)
            remaining -= len(b)
        # extension FILEDATA
        fout.write(fd_ext)
        # ficheros reubicados
        def write_padded(data, lba, expected_lba):
            cur_lba = fout.tell() // SECTOR
            assert cur_lba == lba, (cur_lba, lba)
            fout.write(data)
            fout.write(b"\0" * (align_up(len(data), SECTOR) - len(data)))
        for p in cs_paths:
            write_padded(moved[p], new_lba[p], cur)
        write_padded(new_sd_bytes, new_lba[SD_PATH], cur)
        write_padded(new_irx, new_lba[IRX_PATH], cur)
        write_padded(bytes(out_elf), new_lba[ELF_PATH], cur)
        # DSONG: ceros (truncado: NTFS devuelve ceros en las zonas no escritas)
        assert fout.tell() // SECTOR == new_lba[DS_PATH]
        fout.truncate(total_sectors * SECTOR)
        fout.seek(total_sectors * SECTOR)
        assert fout.tell() == total_sectors * SECTOR, (fout.tell(), total_sectors * SECTOR)
        # parches en el prefijo
        for sl in sorted(patches, key=lambda s: s.start):
            fout.seek(sl.start)
            fout.write(patches[sl])
        fout.flush()
        os.fsync(fout.fileno())
    os.replace(part, out_path)
    print(f"ISO escrita: {out_path} ({total_sectors} sectores = {total_sectors*SECTOR} B) en {time.time()-t0:.1f}s")
    iso_sha = sha256_file(out_path)
    info["iso_path"] = str(out_path)
    info["iso_size"] = total_sectors * SECTOR
    info["iso_sectors"] = total_sectors
    info["iso_sha256"] = iso_sha
    REPORT_JSON.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SHA-256 ISO:", iso_sha)
    jp.close(); us.close()


if __name__ == "__main__":
    main()
