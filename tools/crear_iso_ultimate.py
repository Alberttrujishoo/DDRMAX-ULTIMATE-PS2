#!/usr/bin/env python3
r"""Crea una ISO jugable de DDRMAX ULTIMATE a partir de las ISOs originales
de DDRMAX US (SLUS_204.37) y DDRMAX JP (SLPM_621.54).

Uso interactivo:
    python tools\crear_iso_ultimate.py

Uso con argumentos:
    python tools\crear_iso_ultimate.py --us-iso "DDRMAX US.iso" --jp-iso "DDRMAX JP.iso" ^
        --out "out\DDRMAX_ULTIMATE.iso"

El script valida las dos ISOs de entrada, ejecuta el builder y la auditoria
automatica, y muestra el resultado final.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ddrultimate.iso9660 import Iso

BUILDER = ROOT / "tools" / "build_ddrmax.py"
AUDIT = ROOT / "tools" / "audit_ddrmax.py"
DEFAULT_OUT = ROOT / "out" / "DDRMAX_ULTIMATE.iso"
US_ELF = "SLUS_204.37"
JP_ELF = "SLPM_621.54"


def clean_path(text: str) -> Path:
    text = text.strip().strip('"').strip("'")
    return Path(os.path.expandvars(os.path.expanduser(text)))


def ask_iso(label: str, hint: str) -> Path:
    print()
    print(label)
    print("  " + hint)
    while True:
        try:
            raw = input("Ruta de la ISO (puedes arrastrarla a esta ventana): ").strip()
        except EOFError:
            raise SystemExit("Entrada cancelada.")
        if not raw:
            print("  Debes indicar una ruta.")
            continue
        p = clean_path(raw)
        if not p.is_file():
            print(f"  No existe el fichero: {p}")
            continue
        return p


def validate_iso(path: Path, expected_elf: str, label: str) -> None:
    try:
        iso = Iso(str(path))
        files = iso.files
        iso.close()
    except Exception as e:
        raise SystemExit(f"ERROR: no se pudo abrir la ISO {label}: {path}\n  {e}")
    if expected_elf not in files:
        raise SystemExit(
            f"ERROR: la ISO indicada como {label} no contiene {expected_elf}.\n"
            f"  Asegurate de usar la version correcta de DDRMAX."
        )


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(8 * 1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def main() -> int:
    print("=" * 70)
    print(" DDRMAX ULTIMATE - Creador de ISO (101 canciones)")
    print("=" * 70)
    print("Necesitas copias legales en disco de:")
    print("  - DDRMAX US (SLUS_204.37)")
    print("  - DDRMAX JP (SLPM_621.54)")
    print("El resultado tendra las 101 canciones, todas desbloqueadas, con el")
    print("orden y los colores indicados en LISTA_CANCIONES.txt.")

    ap = argparse.ArgumentParser(description="Crea DDRMAX_ULTIMATE.iso a partir de las ISOs US y JP")
    ap.add_argument("--us-iso", default=None, help="ISO original DDRMAX US (SLUS_204.37)")
    ap.add_argument("--jp-iso", default=None, help="ISO original DDRMAX JP (SLPM_621.54)")
    ap.add_argument("--out", default=None, help="ISO de salida (por defecto out/DDRMAX_ULTIMATE.iso)")
    ap.add_argument("--force", action="store_true", help="sobrescribir la salida sin preguntar")
    args = ap.parse_args()

    us = clean_path(args.us_iso) if args.us_iso else ask_iso(
        "1) ISO de DDRMAX US:", "Ejemplo: D:\\isos\\SLUS_204.37.DDRMAX US.iso")
    jp = clean_path(args.jp_iso) if args.jp_iso else ask_iso(
        "2) ISO de DDRMAX JP:", "Ejemplo: D:\\isos\\SLPM_621.54.DDRMAX JP.iso")

    if not us.is_file():
        raise SystemExit(f"ERROR: no existe la ISO US: {us}")
    if not jp.is_file():
        raise SystemExit(f"ERROR: no existe la ISO JP: {jp}")
    if us.resolve() == jp.resolve():
        raise SystemExit("ERROR: las ISOs US y JP no pueden ser el mismo archivo.")

    validate_iso(us, US_ELF, "US")
    validate_iso(jp, JP_ELF, "JP")

    out = clean_path(args.out) if args.out else DEFAULT_OUT
    if not out.is_absolute():
        out = (ROOT / out).resolve()
    if out.exists() and not args.force:
        try:
            resp = input(f"\nLa salida {out} ya existe. Sobrescribir? [s/N]: ").strip().lower()
        except EOFError:
            resp = ""
        if resp not in ("s", "si", "s?", "y", "yes"):
            raise SystemExit("Cancelado.")

    out.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["DDRMAX_US_ISO"] = str(us)
    env["DDRMAX_JP_ISO"] = str(jp)

    print()
    print("== Construyendo ISO ==")
    print(f"  US: {us}")
    print(f"  JP: {jp}")
    print(f"  Salida: {out}")
    r = subprocess.run(
        [sys.executable, str(BUILDER), "--us-iso", str(us), "--jp-iso", str(jp), "--out", str(out)],
        cwd=str(ROOT), env=env,
    )
    if r.returncode != 0:
        print("ERROR: el builder fallo. Revisa los mensajes anteriores.")
        return 1

    print()
    print("== Auditando ISO ==")
    r = subprocess.run(
        [sys.executable, str(AUDIT), "--iso", str(out), "--us-iso", str(us), "--jp-iso", str(jp)],
        cwd=str(ROOT), env=env,
    )
    if r.returncode != 0:
        print("ERROR: la auditoria fallo.")
        return 1

    print()
    print("=" * 70)
    print(" ISO CREADA CORRECTAMENTE")
    print("=" * 70)
    print(f"  Archivo : {out}")
    print(f"  Tamano  : {out.stat().st_size} bytes")
    print(f"  SHA-256 : {sha256(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
