"""Genera ORDEN_CANCIONES.txt a partir de la union y de la build actual.

Formato de cada linea (separada por ';'):
    <pos>;<internal>;<base>;<origen>;<color>;<titulo>

- pos      : posicion 1..101 en la lista construida
- internal : id interno (1..101) usado por META y las 9 listas de canciones
- base     : codigo de 4-6 letras de la cancion (clave para build_ddrmax.py --order-file)
- origen   : US (base), US+JP (comun) o JP (exclusiva importada de JP)
- color    : color de referencia #RRGGBB (paleta ciclica de 12 colores)
- titulo   : titulo

Uso:
    python tools/make_order_doc.py                  # regenera ORDEN_CANCIONES.txt
    python tools/make_order_doc.py --check          # comprueba que coincide con la build
    python tools/build_ddrmax.py --order-file ORDEN_CANCIONES.txt
        (reordena las canciones JP-only anadidas segun su orden en el fichero)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UNION = ROOT / "work" / "extract" / "union.json"
INFO = ROOT / "work" / "reports" / "build_ddrmax_info.json"
OUT = ROOT / "ORDEN_CANCIONES.txt"

PALETTE = ["#E53935", "#FB8C00", "#FDD835", "#43A047", "#00ACC1", "#1E88E5",
           "#5E35B1", "#D81B60", "#6D4C41", "#757575", "#26A69A", "#FF7043"]

HEADER = """# ORDEN_CANCIONES.txt - DDRMAX ULTIMATE (base US SLUS_204.37 + 30 canciones JP)
# Formato: pos;internal;base;origen;color;titulo
# Las 71 canciones US conservan sus ids internos 1..71; las 30 de JP ocupan 72..101.
# El color es un valor de referencia (paleta ciclica) para personalizacion visual.
# Para reordenar las canciones JP anadidas: cambia el orden de sus lineas y
# reconstruye con:  python tools/build_ddrmax.py --order-file ORDEN_CANCIONES.txt
"""


def build_rows() -> list[dict]:
    u = json.loads(UNION.read_text(encoding="utf-8"))
    info = json.loads(INFO.read_text(encoding="utf-8"))
    rows = []
    us = []
    for e in u["us_only_list"]:
        us.append(dict(internal=e["internal"], base=e["base"], origin="US", title=e.get("title") or e["base"]))
    for e in u["common_list"]:
        us.append(dict(internal=e["us"]["internal"], base=e["base"], origin="US+JP", title=e["us"].get("title") or e["base"]))
    us.sort(key=lambda r: r["internal"])
    assert len(us) == 71 and [r["internal"] for r in us] == list(range(1, 72))
    rows.extend(us)
    for s in info["songs"]:
        rows.append(dict(internal=s["internal"], base=s["base"], origin="JP", title=s["title"]))
    for i, r in enumerate(rows):
        r["pos"] = i + 1
        r["color"] = PALETTE[i % len(PALETTE)]
    return rows


def render(rows: list[dict]) -> str:
    lines = [HEADER.rstrip("\n")]
    for r in rows:
        lines.append(f"{r['pos']:03d};{r['internal']:03d};{r['base']};{r['origin']};{r['color']};{r['title']}")
    return "\n".join(lines) + "\n"


def parse(path: Path) -> list[dict]:
    out = []
    for ln in path.read_text(encoding="utf-8-sig").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        p = [x.strip() for x in ln.split(";")]
        if len(p) >= 6:
            out.append(dict(pos=int(p[0]), internal=int(p[1]), base=p[2], origin=p[3], color=p[4], title=";".join(p[5:])))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    rows = build_rows()
    txt = render(rows)
    if args.check:
        cur = parse(OUT)
        ok = len(cur) == len(rows) and all(
            (a["pos"], a["internal"], a["base"], a["origin"], a["color"], a["title"])
            == (b["pos"], b["internal"], b["base"], b["origin"], b["color"], b["title"])
            for a, b in zip(cur, rows))
        print("ORDEN_CANCIONES.txt:", "TODO OK" if ok else "DESACTUALIZADO")
        raise SystemExit(0 if ok else 1)
    OUT.write_text(txt, encoding="utf-8")
    print(f"escrito {OUT} ({len(rows)} canciones)")


if __name__ == "__main__":
    main()
