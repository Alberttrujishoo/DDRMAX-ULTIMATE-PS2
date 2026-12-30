# DDRMAX ULTIMATE

Proyecto independiente en `D:\DDRMAX ULTIMATE`: une en una ISO jugable de PS2
las **71 canciones de DDRMAX US** (`SLUS_204.37`) y las **30 canciones exclusivas
de DDRMAX JP** (`SLPM_621.54`) = **101 canciones**.

## Entregables

| Elemento | Ruta |
|---|---|
| ISO final | `out\DDRMAX_ULTIMATE.iso` |
| Script para crear la ISO | `CREAR_ISO_DDRMAX_ULTIMATE.bat` / `tools\crear_iso_ultimate.py` |
| Builder distribuible | `DDRMAX_ULTIMATE_BUILDER\` |
| Lista editable (orden y color) | `LISTA_CANCIONES.txt` |
| Auditoría | `tools\audit_ddrmax.py` → `work\reports\audit_ddrmax.log` |
| Informe técnico | `work\reports\DDRMAX_ULTIMATE_informe.md` |
| Datos de build | `work\reports\build_ddrmax_info.json` |

## Crear la ISO con tus discos DDRMAX US y JP

Requisitos: Python 3.11+ y tus propias ISOs legales de DDRMAX US
(`SLUS_204.37`) y DDRMAX JP (`SLPM_621.54`).

Doble clic en:

```
CREAR_ISO_DDRMAX_ULTIMATE.bat
```

O por consola:

```
python tools\crear_iso_ultimate.py --us-iso "D:\ruta\DDRMAX US.iso" --jp-iso "D:\ruta\DDRMAX JP.iso"
```

El script valida las dos ISOs, construye `out\DDRMAX_ULTIMATE.iso`, ejecuta la
auditoría y muestra el SHA-256 final. También puedes usar el paquete
`DDRMAX_ULTIMATE_BUILDER\` (incluye su propio lanzador
`CREAR_ISO_DDRMAX_ULTIMATE.bat` y no contiene ISOs/BIOS/assets propietarios).

## Orden y colores

Edita `LISTA_CANCIONES.txt`: el orden de las líneas es el orden de la rueda y la
columna `COLOR` acepta `VERDE`, `AZUL`, `AMARILLO`, `MORADO` o `ROJO`. El builder
valida los 101 IDs y los colores. Vuelve a ejecutar el script para reconstruir.

## Estado de la build actual

- ISO: `out\DDRMAX_ULTIMATE.iso` — `1.414.350.848` bytes (690.601 sectores)
- SHA-256: `f01023e5beb0175fc4e48a90fc7018982b7d96621e49704bce1d84a673f18930`
- Auditoría: `AUDITORIA DDRMAX ULTIMATE: TODO OK (1223 comprobaciones)`
- 101 canciones visibles desde el arranque, con orden/colores personalizados,
  fondos reales de las canciones JP y radar/dificultad corregidos.
- No probada en hardware PS2 físico (solo PCSX2/Watson); no firmada como DVD
  original (usar OPL/HDD/USB, MX4SIO, modchip, etc.).

# DDRMAX-ULTIMATE-PS2
