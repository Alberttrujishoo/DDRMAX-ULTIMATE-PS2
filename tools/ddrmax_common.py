"""Acceso y tablas verificadas de DDRMAX JP (SLPM_621.54) y DDRMAX US (SLUS_204.37)."""
from __future__ import annotations

import os
import struct
from pathlib import Path

from ddrultimate.iso9660 import Iso, SECTOR
from ddrultimate.compression import lz_decode

ROOT = Path(__file__).resolve().parent.parent
JP_ISO_DEFAULT = Path(os.environ.get("DDRMAX_JP_ISO", r"D:\DDR TEST\iso\SLPM_621.54.DDRMAX JP.iso"))
US_ISO_DEFAULT = Path(os.environ.get("DDRMAX_US_ISO", r"D:\DDR TEST\iso\SLUS_204.37.DDRMAX US.iso"))

VA_DELTA = 0xFFF80
ZERO_BLOCK = 0x800

JP = dict(
    region="JP", elf_name="SLPM_621.54", elf_size=1535020,
    file_table=0x175B18, file_count=374,
    meta=0x119A60, meta_stride=100, meta_cap=52, songs=44, specials=7,
    preview_table=None,
    audio_table=0x14CE50, audio_count=44,
    bgm_table=0x14CF00, bgm_count=6,
    timeline_table=0x14C9A0, timeline_count=44,
    chart_pack=409, script_pack=410, label_pack=407, tcb_pack=406,
    vid_main=0x111DB0, vid_main_count=253,
    vid_cc=0x111C70, vid_cc_count=10,
    vid_ps=0x111CA0, vid_ps_count=36,
    frame_ptrs=0x11C430, frame_count=299,
    sd_call_file="work/extract/JP_SD_CALL.IRX", sd_table_file=0x17e9c, sd_entries=73,
    title_arr=0x11AEB0, title_count=44,
    title_fallback_table=0x14DB80, title_fallback_stride=16, title_fallback_slots=400,
    song_lists=[],
)
US = dict(
    region="US", elf_name="SLUS_204.37", elf_size=1693032,
    file_table=0x168320, file_count=577,
    meta=0x14AD70, meta_stride=120, meta_cap=79, songs=71, specials=7,
    preview_table=0x14D280,
    audio_table=0x140310, audio_count=71,
    bgm_table=0x140440, bgm_count=6,
    timeline_table=0x13FDD0, timeline_count=71,
    chart_pack=641, script_pack=642, label_pack=639, tcb_pack=638, extra_tcb_pack=644,
    vid_main=0x14D3A0, vid_main_count=427,
    vid_cc=0x14DA50, vid_cc_count=10,
    vid_ps=0x14DA80, vid_ps_count=36,
    frame_ptrs=0x13E740, frame_count=473,
    tbl_music_data=0x14F370, tbl_music_data_count=407,
    sd_call_file="work/extract/US_SD_CALL.IRX", sd_table_file=0x1806c, sd_entries=115,
    # 9 copias de la lista de canciones (71 registros de 20 B cada una)
    song_lists=[0x244510, 0x244AA0, 0x245030, 0x2455D0, 0x245C90,
                0x246720, 0x246CB0, 0x247420, 0x247A90],
    song_list_stride=20, song_list_count=71,
)
CFG = {"JP": JP, "US": US}


def cstr_at(elf: bytes, va: int, maxlen: int = 200, min_va: int = 0x200000) -> str | None:
    if not va:
        return None
    o = va - VA_DELTA
    if not (0 <= o < len(elf) - 1):
        return None
    z = elf.find(b"\0", o, min(len(elf), o + maxlen))
    if z < 0:
        return None
    try:
        return elf[o:z].decode("latin1")
    except Exception:
        return None


def ptr_array(elf: bytes, off: int, count: int) -> list[int]:
    return list(struct.unpack_from(f"<{count}I", elf, off))


def name_list(elf: bytes, off: int, count: int) -> list[str]:
    out = []
    for p in ptr_array(elf, off, count):
        s = cstr_at(elf, p, 16)
        if s is None:
            raise RuntimeError(f"nombre invalido en {off:#x}: {p:#x}")
        out.append(s)
    return out


def file_entries(iso: Iso, elf: bytes, cfg: dict) -> dict[int, dict]:
    out = {}
    for i in range(cfg["file_count"]):
        o = cfg["file_table"] + i * 8
        fid = struct.unpack_from("<H", elf, o)[0]
        so = int.from_bytes(elf[o + 2:o + 5], "little")
        sz = int.from_bytes(elf[o + 5:o + 8], "little")
        out[fid] = dict(index=i, id=fid, off=so * ZERO_BLOCK, size=sz * ZERO_BLOCK,
                        so=so, sz=sz, table_off=o)
    return out


def read_fd(iso: Iso, fd_lba: int, off: int, size: int) -> bytes:
    iso.f.seek(fd_lba * SECTOR + off)
    return iso.f.read(size)


def pack_chunks_from_fd(iso: Iso, fd_lba: int, entry: dict):
    raw = read_fd(iso, fd_lba, entry["off"], entry["size"])
    n = struct.unpack_from("<I", raw, 0)[0] // 4
    offs = list(struct.unpack_from(f"<{n}I", raw, 0))
    chunks = []
    for i, o in enumerate(offs):
        end = offs[i + 1] if i + 1 < n else len(raw)
        chunks.append(raw[o:end])
    return raw, offs, chunks


def read_sd(iso: Iso):
    """Lee SD.BIN: cabecera, offset y datos de cada slot SVAG contiguo."""
    f = iso.files["DATA/SOUND/SD.BIN"]
    entries = []
    P = 0
    while P + 0x20 <= f.size:
        iso.f.seek(f.lba * SECTOR + P)
        h = iso.f.read(0x20)
        if h[:4] != b"Svag":
            break
        total, freq, ch, inter, ls, le = struct.unpack_from("<IIIIII", h, 4)
        slot = ((0x810 + total + SECTOR - 1) // SECTOR) * SECTOR
        entries.append(dict(pos=P, slot=slot, total=total, freq=freq, ch=ch, inter=inter,
                            blocks=slot // SECTOR))
        P += slot
    return entries, P


def sd_call_table_from_bytes(d: bytes, file_off: int, count: int) -> list[dict]:
    out = []
    for k in range(count):
        a, b, c = struct.unpack_from("<3I", d, file_off + 12 * k)
        out.append(dict(block=a, blocks=b, mode=c))
    return out


def sd_call_table(irx_path: Path, file_off: int, count: int) -> list[dict]:
    return sd_call_table_from_bytes(Path(irx_path).read_bytes(), file_off, count)


def read_sd_slot(iso: Iso, sd_entry: dict) -> bytes:
    f = iso.files["DATA/SOUND/SD.BIN"]
    iso.f.seek(f.lba * SECTOR + sd_entry["pos"])
    return iso.f.read(sd_entry["slot"])


def parse_tbl_music_data(elf: bytes, cfg: dict) -> dict[int, dict]:
    """US: tabla de 407 entradas de 20 B {link_num, base_ptr, title_ptr, mc_ptr, artist_ptr}."""
    out = {}
    off = cfg["tbl_music_data"]
    for i in range(cfg["tbl_music_data_count"]):
        p = off + i * 20
        link, bp, tp, mp, ap = struct.unpack_from("<5I", elf, p)
        out[link] = dict(index=i, link=link, base_ptr=bp, title_ptr=tp, mc_ptr=mp,
                         artist_ptr=ap, base=cstr_at(elf, bp, 24), title=cstr_at(elf, tp, 120),
                         artist=cstr_at(elf, ap, 80) if ap else "")
    return out


def meta_records(elf: bytes, cfg: dict):
    out = []
    for i in range(cfg["meta_cap"]):
        o = cfg["meta"] + i * cfg["meta_stride"]
        r = elf[o:o + cfg["meta_stride"]]
        if r[:6] == b"\0" * 6:
            out.append(None)
            continue
        u16 = lambda x: struct.unpack_from("<H", r, x)[0]
        u32 = lambda x: struct.unpack_from("<I", r, x)[0]
        out.append(dict(index=i, base=r[:6].split(b"\0")[0].decode("latin1"),
                        kind=r[6], album=r[7], internal=u16(8), order=u16(10),
                        bpm_max=u16(0x10), bpm_min=u16(0x12), mid=u16(0x14),
                        seq=u16(0x16), hide=u32(0x18), raw=bytes(r)))
    return out


def timeline_lists(elf: bytes, off: int, count: int) -> list[list[int]]:
    out = []
    for p in ptr_array(elf, off, count):
        o = p - VA_DELTA
        L = []
        for k in range(5000):
            v = struct.unpack_from("<h", elf, o + 2 * k)[0]
            if v == -1:
                break
            L.append(v)
        out.append(L)
    return out


def parse_script(data: bytes) -> dict:
    u32 = lambda o: struct.unpack_from("<I", data, o)[0]
    n = u32(8)
    ent_off = (n + 3) * 4
    ents = [tuple(data[ent_off + j * 4:ent_off + j * 4 + 4]) for j in range(n)]
    p = ent_off + n * 4
    scount = u32(p)
    p += 4
    strs = []
    for _ in range(scount):
        w = u32(p)
        p += 4
        s = ""
        for k in range(6):
            ch = (w >> (5 * k)) & 0x1F
            s += chr(0x61 + ch) if ch < 27 else "\0"
        strs.append(s.split("\0", 1)[0])
    return dict(n=n, ents=ents, strs=strs, ent_off=ent_off, strs_off=p - 4 * scount,
                strs_count=scount, tail=data[p:])


def pack_script_name(s: str) -> int:
    w = 0
    for k, ch in enumerate(s):
        v = (ord(ch) - 0x61) & 0x1F
        w |= v << (5 * k)
    return w


def build_chart_pack_offsets(offs: list[int]):
    return list(offs)
