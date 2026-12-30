# DDRMAX ULTIMATE

Language: [Español](README_ES.md) | [English](README.md)

If you want to donate, you can buy me a coffee here [https://ko-fi.com/alberttrujishoo](https://ko-fi.com/alberttrujishoo)

Reproducible builder to create `DDRMAX_ULTIMATE.iso`: a playable PS2 ISO with
**101 songs** = 71 from **DDRMAX US** (`SLUS_204.37`, base) + 30 Japan-exclusive
songs from **DDRMAX JP** (`SLPM_621.54`, donor). Song order and colors are
customizable through `LISTA_CANCIONES.txt`.

This repository **does not include ISOs, BIOS, or proprietary assets**: users
supply their own legal copies of both original ISOs. ELF data, audio,
`SD_CALL.IRX` tables, and graphics are always read from those input ISOs
(read-only).

## Create the ISO (easy way)

Requirements: Windows and Python 3.11 or newer (tested with Python 3.14); the
build uses only the Python standard library. About 12 GB free space for the ISO
and temporary files.

1. Clone or download this repository.
2. Double-click:

   ```
   CREAR_ISO_DDRMAX_ULTIMATE.bat
   ```

3. When prompted, type or drag the path to:
   - **DDRMAX US** ISO (`SLUS_204.37`)
   - **DDRMAX JP** ISO (`SLPM_621.54`)
4. The script validates both ISOs, builds the ISO, runs the automatic audit, and
   shows the final size and SHA-256.

Default output: `out\DDRMAX_ULTIMATE.iso`.

## Create the ISO from the command line

```
python tools\crear_iso_ultimate.py --us-iso "D:\path\SLUS_204.37.DDRMAX US.iso" --jp-iso "D:\path\SLPM_621.54.DDRMAX JP.iso"
```

Useful options:

```
--out PATH        output ISO (default: out\DDRMAX_ULTIMATE.iso)
--force           overwrite the output without asking
```

You can also use the builder directly:

```
python tools\build_ddrmax.py --us-iso "..." --jp-iso "..." --out out\DDRMAX_ULTIMATE.iso
python tools\audit_ddrmax.py --iso out\DDRMAX_ULTIMATE.iso --us-iso "..." --jp-iso "..."
```

## Order and colors (`LISTA_CANCIONES.txt`)

`LISTA_CANCIONES.txt` defines the order and color of all 101 songs. Each song
line has this format:

```
POS | CATEGORIA | COLOR | ID | ORIGEN | TITULO
```

- The **order of the lines** is the exact order of the Select Music wheel.
- The **COLOR** column accepts: `VERDE` (green), `AZUL` (blue), `AMARILLO`
  (yellow), `MORADO` (purple), `ROJO` (red).
- Do not change the `ID` field. All 101 songs must be present, with no
  duplicates or missing entries (the builder validates this and aborts on
  errors).
- Lines starting with `#` are ignored, and `POS` is renumbered when rebuilding.

Example: move the lines in Notepad, save, and run
`CREAR_ISO_DDRMAX_ULTIMATE.bat` or `python tools\crear_iso_ultimate.py` again.

## Contents

```
DDRMAX-ULTIMATE-PS2\
  CREAR_ISO_DDRMAX_ULTIMATE.bat   interactive Windows launcher
  README.md                       this document (English README, default)
  README_ES.md                    Spanish README
  requirements.txt                requirements (standard library only)
  LISTA_CANCIONES.txt             editable order and colors for the 101 songs
  ORDEN_CANCIONES.txt             order/color document (legacy format)
  tools\crear_iso_ultimate.py     script that asks for both ISOs and builds+audits
  tools\build_ddrmax.py           main builder
  tools\audit_ddrmax.py           automatic audit (prints TODO OK)
  tools\ddrmax_common.py          tables/constants for the original ISOs
  tools\make_order_doc.py         utility for ORDEN_CANCIONES.txt
  ddrultimate\                    Konami LZ + ISO9660 reader
  work\extract\                   union.json, audio_map_JP.json (derived data)
  work\reports\                   technical report and reference build data
```

## Current build reference

- ISO: `out\DDRMAX_ULTIMATE.iso` — `1,414,350,848` bytes (690,601 sectors)
- Reference SHA-256: `f01023e5beb0175fc4e48a90fc7018982b7d96621e49704bce1d84a673f18930`
- Audit: `AUDITORIA DDRMAX ULTIMATE: TODO OK (1223 comprobaciones)`
- The build is deterministic: the same ISOs and `LISTA_CANCIONES.txt` produce
  the same SHA-256 (verified from a clean copy of the repository).

Includes: 101 songs visible from startup (unlock patch at `0x177E50` preserving
each category's color), custom order and colors from `LISTA_CANCIONES.txt`, real
`s0` backgrounds for the 30 JP songs, fixed difficulty radar and foot ratings.

## Notes

- Not signed as an original PS2 DVD; on real hardware use a homebrew/modchip
  loading method (OPL via HDD/USB, MX4SIO, FreeMcBoot+HDL, etc.). Not tested on
  physical PS2 hardware, only on PCSX2/Watson.
- No proprietary files from the original games are distributed.
- Full technical report (in Spanish): `work\reports\DDRMAX_ULTIMATE_informe.md`.

# DDRMAX-ULTIMATE-PS2
