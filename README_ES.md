# DDRMAX ULTIMATE

Language: [Español](README_ES.md) | [English](README.md)

If you want to donate, you can buy me a coffee here [https://ko-fi.com/alberttrujishoo](https://ko-fi.com/alberttrujishoo)

Builder reproducible para crear `DDRMAX_ULTIMATE.iso`: una ISO jugable de PS2
con **101 canciones** = 71 de **DDRMAX US** (`SLUS_204.37`, base) + 30 exclusivas
de **DDRMAX JP** (`SLPM_621.54`, donante). Orden y colores personalizables desde
`LISTA_CANCIONES.txt`.

Este repositorio **no incluye ISOs, BIOS ni assets propietarios**: el usuario
aporta sus propias copias legales de las dos ISOs originales. Los datos ELF,
audio, tablas `SD_CALL.IRX` y gráficos se leen siempre de esas ISOs de entrada
(solo lectura).

## Crear la ISO (modo fácil)

Requisitos: Windows y Python 3.11 o superior (probado con Python 3.14); el build
usa solo la biblioteca estándar. Aprox. 12 GB libres para ISO + temporales.

1. Clona o descarga este repositorio.
2. Haz doble clic en:

   ```
   CREAR_ISO_DDRMAX_ULTIMATE.bat
   ```

3. Cuando lo pida, escribe o arrastra la ruta de:
   - ISO de **DDRMAX US** (`SLUS_204.37`)
   - ISO de **DDRMAX JP** (`SLPM_621.54`)
4. El script valida las dos ISOs, construye la ISO, ejecuta la auditoría
   automática y muestra tamaño + SHA-256.

Salida por defecto: `out\DDRMAX_ULTIMATE.iso`.

## Crear la ISO por línea de comandos

```
python tools\crear_iso_ultimate.py --us-iso "D:\ruta\SLUS_204.37.DDRMAX US.iso" --jp-iso "D:\ruta\SLPM_621.54.DDRMAX JP.iso"
```

Opciones útiles:

```
--out RUTA        ISO de salida (por defecto out\DDRMAX_ULTIMATE.iso)
--force           sobrescribir la salida sin preguntar
```

También se puede usar el builder directamente:

```
python tools\build_ddrmax.py --us-iso "..." --jp-iso "..." --out out\DDRMAX_ULTIMATE.iso
python tools\audit_ddrmax.py --iso out\DDRMAX_ULTIMATE.iso --us-iso "..." --jp-iso "..."
```

## Orden y colores (`LISTA_CANCIONES.txt`)

`LISTA_CANCIONES.txt` es la fuente del orden y del color de las 101 canciones.
Cada línea de canción tiene el formato:

```
POS | CATEGORIA | COLOR | ID | ORIGEN | TITULO
```

- El **orden de las líneas** es el orden exacto de la rueda de Select Music.
- La columna **COLOR** acepta: `VERDE`, `AZUL`, `AMARILLO`, `MORADO`, `ROJO`.
- No cambies el campo `ID`. Deben estar las 101 canciones, sin duplicados ni
  faltas (el builder lo valida y aborta si hay errores).
- Las líneas que empiezan por `#` se ignoran y `POS` se renumera al reconstruir.

Ejemplo: mueve las líneas en Notepad, guarda y vuelve a ejecutar
`CREAR_ISO_DDRMAX_ULTIMATE.bat` o `python tools\crear_iso_ultimate.py`.

## Contenido

```
DDRMAX-ULTIMATE-PS2\
  CREAR_ISO_DDRMAX_ULTIMATE.bat   lanzador interactivo para Windows
  README.md                       versión en inglés de este documento (por defecto)
  README_ES.md                    este documento (README en español)
  requirements.txt                requisitos (solo biblioteca estándar)
  LISTA_CANCIONES.txt             orden y color editables de las 101 canciones
  ORDEN_CANCIONES.txt             documento de orden/color (formato histórico)
  tools\crear_iso_ultimate.py     script que pide las dos ISOs y construye+audita
  tools\build_ddrmax.py           builder principal
  tools\audit_ddrmax.py           auditoría automática (imprime TODO OK)
  tools\ddrmax_common.py          tablas/constantes de las ISOs originales
  tools\make_order_doc.py         utilidad para ORDEN_CANCIONES.txt
  ddrultimate\                    LZ Konami + lector ISO9660
  work\extract\                   union.json, audio_map_JP.json (datos derivados)
  work\reports\                   informe técnico y datos de build de referencia
```

## Referencia de la build actual

- ISO: `out\DDRMAX_ULTIMATE.iso` — `1.414.350.848` bytes (690.601 sectores)
- SHA-256 de referencia: `f01023e5beb0175fc4e48a90fc7018982b7d96621e49704bce1d84a673f18930`
- Auditoría: `AUDITORIA DDRMAX ULTIMATE: TODO OK (1223 comprobaciones)`
- La build es determinista: con las mismas ISOs y `LISTA_CANCIONES.txt` produce
  el mismo SHA-256 (verificado desde una copia limpia del repositorio).

Incluye: 101 canciones visibles desde el arranque (desbloqueo por parche
`0x177E50` conservando el color de cada categoría), orden y color
personalizados desde `LISTA_CANCIONES.txt`, fondos `s0` reales de las 30
canciones JP, radar de dificultad corregido y niveles de pies.

## Notas

- No está firmada como DVD original de PS2; para hardware real usa un método de
  carga homebrew/modchip (OPL por HDD/USB, MX4SIO, FreeMcBoot+HDL, etc.).
  No se ha probado en hardware PS2 físico, solo en PCSX2/Watson.
- No se distribuye ningún archivo propietario de los juegos originales.
- El informe técnico completo está en
  `work\reports\DDRMAX_ULTIMATE_informe.md`.

# DDRMAX-ULTIMATE-PS2
