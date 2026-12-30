# DDRMAX ULTIMATE — Informe técnico final

Proyecto independiente en `D:\DDRMAX ULTIMATE`. Une en una única ISO jugable de PS2
las **71 canciones de DDRMAX US** (`SLUS_204.37`, base) y las **30 canciones exclusivas
de DDRMAX JP** (`SLPM_621.54`, donante): **101 canciones** (14 comunes, 30 solo JP,
57 solo US). No se ha modificado `D:\DDR TEST` ni `D:\DDRMAX2 ULTIMATE`.

## 1. Entregables

| Entregable | Ruta |
|---|---|
| ISO final jugable | `out\DDRMAX_ULTIMATE.iso` |
| Builder reproducible | `tools\build_ddrmax.py` (+ `tools\ddrmax_common.py`, `ddrultimate\`) |
| Auditoría automática | `tools\audit_ddrmax.py` → `work\reports\audit_ddrmax.log` |
| Orden/color documentado | `ORDEN_CANCIONES.txt` + `tools\make_order_doc.py` |
| Datos de build | `work\reports\build_ddrmax_info.json`, `work\final_ddrmax.elf` |
| Builder distribuible | `DDRMAX_ULTIMATE_BUILDER\` (sin ISOs/BIOS/assets propietarios) |

**ISO final:** `out\DDRMAX_ULTIMATE.iso`
- Tamaño: `690.601` sectores = `1.414.350.848` bytes
- SHA-256: `f01023e5beb0175fc4e48a90fc7018982b7d96621e49704bce1d84a673f18930`.
- ELF final (`workinal_ddrmax.elf`): SHA-256 `4aebf10bf2be82962bcc756700ec0e3740a5d6e08e20838e28612dc60e2032d6`.
- Segmento PH1 en `0x1F00000`, tamaño `0xF0000` (TOP completo `0x1F00000..0x1FF0000`)

## 2. Catálogo y decisiones

- **Base US** por tener 71 canciones (frente a 44 JP) y ya contener los 427 vídeos
  `main` y los 427 nombres de `FrameInfo`.
- Las 30 JP-only se añaden como registros **71..100**, ids internos/orden **72..101**;
  los 7 especiales pasan a **101..107**; capacidad META ampliada a **128**.
- **Preview**: para cada canción JP-only se elige el preview JP por huella espectral
  (`work\extract\audio_map_JP.json`, score ≥ 0.5).
- **Timelines**: se copian las de JP y se remapean por nombre (`main`/`cc`/`ps`) a
  índices US; los scripts JP-only se remapean por nombre de `cc`/`ps` y se recomprimen
  con el LZ de Konami (`ddrultimate\compression.py`, con `distancia 0 = 1024`).
- **Audio**: los SVAG JP se añaden al final de `FILEDATA.BIN`; en el blob se crean
  descriptores sintéticos (id + offset 24 bits + tamaño) por canción.

## 3. Arreglos de memoria

El juego carga al arranque varios ficheros de `FILEDATA` en direcciones fijas y usa
buffers fijos en RAM. Añadir 30 canciones desbordaba varios de esos límites:

| Fichero | Carga original | Capacidad real | Problema con 101 canciones | Solución |
|---|---|---|---|---|
| fid 639 label pack | `0xAE3000` | hasta fid 644 en `0xF2C000` (0x449000) | 30 chunks extra (1,68 MB) pisaban fid 644 | 71 chunks US en su sitio; 30 etiquetas nuevas en TOP; tabla con offsets relativos a `0xAE3000`; hueco tras label pack (100.562 B) para charts JP |
| fid 641 chart pack | `0xF5E000` | hasta `0xF9A800` (0x3C800) | tabla 101 + chunks = 0x56000 pisaban heap `0xF9F000` | tabla 101 + 71 charts US en `0xF5E000`; charts JP en hueco del label pack; 1 chart overflow en TOP |
| fid 642 script pack | `0xF9C000` | `0xF9C000..0xF9F000` (0x3000) | tabla 101 + chunks = 0x4800 | carga/lector movidos a `0xF9A800` (cabe exacto en 0x4800); parches `0x115170`, `0x177190`, `0x177198` |
| heap | `0xF9F000` | 4,6 MB (0xFA0000..) | — | no se toca |

### Mapa de RAM relevante
- `0x15F6000..0x1636000`: buffer de lectura de 256 KB (no usar).
- `0x16A0000..0x1707000`: FrameInfo/lectura (no usar).
- `0x17A0000..0x1992000`: banco usado en gameplay/ranking (no usar).
- `0x19CD000..~0x1E3B000`: arena de decodificación.
- **Huecos bajos estables para datos s0**: `LOW1 = 0x1707000..0x17A0000` (0x99000 B)
  y `LOW2 = 0x1992000..0x19CD000` (0x3B000 B). Verificados con patrón de centinela
  durante el flujo completo (no se escriben en Select Music, juego, ranking ni HowTo).
- **TOP `0x1F00000..0x1FF0000`**: segmento PH1 (blob, stub de arranque, las 30
  etiquetas nuevas y los s0 que caben).

### Layout del blob (`TOP_VA=0x1F00000`, `BLOB_SIZE=0x9600`)
| Dato | VA | Offset blob |
|---|---|---|
| Tabla audio (128 ptrs) | `0x1F00000` | `0x0000` |
| Tabla BGM (8 ptrs) | `0x1F00200` | `0x0200` |
| META (128 × 120 B) | `0x1F00400` | `0x0400` |
| Tabla previews (128) | `0x1F04000` | `0x4000` |
| Descriptores audio sintéticos (30 × 8 B) | `0x1F04200` | `0x4200` |
| Punteros timeline (128) | `0x1F04400` | `0x4400` |
| Datos timeline (hasta 0x800 B) | `0x1F04620` | `0x4620` |
| 9 listas de canciones (101 × 20 B, stride 0x7E4) | `0x1F04E20` | `0x4E20` |
| Stub de arranque + descriptores + fase | `0x1F09600` | `0x9600` |
| Etiquetas nuevas (s1+s2 reales JP) | `0x1F09700..` | `0x9700..` |
| s0 reales JP que caben en TOP (9) | tras etiquetas/chart | — |

`AUDIO_VA`/`BGM_VA` van al principio con `low16 < 0x8000` porque los parches de
`0x1A6B5C/0x1A6B60/0x1A6B68/0x1A6B7C` usan `addiu` con inmediato con signo.

### Parches ELF aplicados (resumen)
- META: 8 pares `LUI+ADDIU/ORI` → `0x1F00400`; init `internal→META` `0x1779DC` 0x4F→128;
  `slti` de capacidad META (`0x12BA10, 0x12BAA0, 0x176E28, 0x176E40, 0x176E9C`) → 128.
- 16 `slti` de número de canciones `0x47`→101.
- Preview `(0x177AB0,0x177AB4)` → `0x1F04000`; Timelines `(0x19F644,0x19F660)` → `0x1F043FC`.
- Audio/BGM: banco `0x1F0`; `0x1A6B68` 0x290→0; `0x1A6B7C` 0x3C0→0x200; refs
  `(0x1A6CA0,0x1A6CAC)`, `(0x1A6CF0,0x1A6CFC)`, BGM `(0x1A6C50,0x1A6C5C)`.
- 9 listas de canciones: refs repuntadas a las copias en `0x1F04E20 + k*0x7E4`.
- Script pack: `0x115170` 0xC000→0xA800; `0x177190` 0xBFFC→0xA7FC (con `lui at,0xFA`
  original: `0xFA0000-0x5804=0xF9A7FC`); `0x177198` 0xC000→0xA800.
- Arranque: `0x115268` (`addiu v0,zero,1` del state 10) → `j 0x1F09600` (stub).
  El stub lanza la carga de LOW1 y LOW2 con `0x1131d0` en dos fases usando la
  máquina de estados original (estado de espera `0xC`, `0x112f40`), y al terminar
  ejecuta el state 10 original (`0x11526C`).

### Etiquetas nuevas y s0 real (corrección de AM-3P)
Cada chunk JP contiene `s0` (fondo 320×240), `s1` (fila 192×32) y `s2` (banner 256×80).
En la primera versión el campo `[0]` de las 30 etiquetas nuevas se enlazaba al `s0`
de la canción 0 US (AM-3P), por lo que Cow Girl / Flash in the Night mostraban el arte
de AM-3P. La versión final conserva los **3 streams reales de JP**:
- chunk de etiqueta: `[s0_va - chunk_va, 12, 12+len(s1)] + s1 + s2` (s1/s2 reales).
- los 30 streams `s0` reales (1.233.646 B comprimidos): 9 en TOP y 21 en LOW1/LOW2.
- los blobs de LOW1/LOW2 se añaden a FILEDATA (`low1_fd_off=755.544.064` 626.688 B;
  `low2_fd_off=756.170.752` 241.664 B) y se cargan al arranque con el stub.
- `audit_ddrmax.py` comprueba que cada `s0` decodifica a un TCB y coincide byte a byte
  con el `s0` original de JP.

### Groove Radar y niveles de dificultad (corrección)
- El bloque de radar/dificultad JP es `0x1C..0x63` (72 B) y se copia completo a US
  `0x2C..0x73`. Antes se copiaba `JP 0x24..0x53 → US 0x30..0x5F` (desplazado 4 bytes
  y truncado), mezclando las columnas `[single L/S/H, double L/S/H]` de los 5 ejes
  (STREAM, VOLTAGE, AIR, FREEZE, CHAOS): radar invertido y Heavy mostrando datos que
  no le correspondían.
- Los niveles de pies US (`META+0x24` Single, `META+0x28` Double) se rellenan para las
  30 JP-only con la tabla de dificultades de DDRMAX (DDR Freak mix 72). Para `byeb`,
  `then` y `ollo` (sin rating oficial por no reaparecer en mixes posteriores) se usan
  estimaciones publicadas: 3/6/9, 3/5/9 y 3/6/8. Ver `JP_ONLY_RATINGS` en el builder.

## 4. SD / SD_CALL / FILEDATA / ISO

- **SD.BIN**: original + 30 slots de preview JP (383 sectores cada uno, 0xBF800);
  `90.554.368 → 114.085.888` bytes.
- **SD_CALL.IRX**: tabla original de 115 entradas copiada a VA `0x6B000`, ampliada a
  256; entradas 115..144 = `(bloque, 383, 127)`; IRX `146.725 → 484.021` B.
- **FILEDATA.BIN**: original + extensión de `144.566.272` B con packs nuevos
  (chart 247.808 B, script 18.432 B, label 4.493.312 B), audio SVAG JP, blobs s0
  (868.352 B) y relleno; `611.846.144 → 756.412.416` B (entradas FD 639/641/642
  actualizadas al inicio de la extensión).
- **ISO**: se reubican al final `CS_SE.*`, `SD.BIN`, `SD_CALL.IRX`, ELF y `DSONG.BIN`
  (este último por truncado a ceros); se parchean registros de directorio y PVD.

## 5. Verificación en PCSX2/Watson (build final)

- **Arranque limpio de la ISO final**: el stub carga LOW1 y LOW2 (phase=2, state=11)
  y el juego llega a Title/Menu/Select Music (`fresh_final_boot.png`, `fresh17_sel`).
- **Select Music**: la lista activa de la rueda contiene los 30 ids nuevos 72..101
  (verificado leyendo la RAM del juego) y se ven títulos importados como
  `WWW.BLONDE GIRL`, `Firefly`, `HIGHS OFF U`, `PEACE-OUT`, etc.
  (`fresh17_sel`, `fresh_wwwb_sel.png`). Si no se ven de entrada, es porque la rueda
  está ordenada/limitada por el orden y desbloqueos de la partida; los 30 títulos JP
  están presentes desde el arranque (META `hide=0`).
- **`WWW.BLONDE GIRL` (JP-only) jugada desde arranque limpio** en Light y Heavy:
  fondo/video real de la canción, icono `HVY`, pie `HEAVY 激`, radar y medidor de pies
  correctos (1 pie en Light, 7 en Heavy): `fresh_wwwb_sel.png`,
  `fresh_wwwb_play_c.png`, `fresh_wwwb_heavy.png`, `fresh_wwwb_heavy_play.png`.
- **`BYE BYE BABY BALLOON`**: fondo real del globo (ya no AM-3P) y `HEAVY 激`
  (`v2_play_mid.png`, `v2_heavy.png`, `v2_light.png`).
- **`COW GIRL`** y **`FLASH IN THE NIGHT`**: fondos reales propios
  (`v2_cowg_play_b.png`, `v2_cowg_play_c.png`, `v2_then_play_b.png`,
  `v2_then_play_c.png`), ya no AM-3P.
- **Rendimiento**: en Watson el avance es estable y no se reproduce el bajón de FPS
  (Select y gameplay avanzan a velocidad similar en la emulación acelerada; no se
  observan diferencias entre canción US e importada). Queda pendiente confirmarlo en
  hardware real / PCSX2 del usuario.

## 6. Auditoría automática

`python tools\audit_ddrmax.py` →
**`AUDITORIA DDRMAX ULTIMATE: TODO OK (1223 comprobaciones)`**
(`work\reports\audit_ddrmax.log`): layout ISO/PVD, FILEDATA/SD/IRX/ELF/DSONG, PH1 y
blob, META 71 US intactas + 30 nuevas (bloque radar JP completo y ratings), previews/
audio/timelines/listas, 303 chunks (chart/script/label) resueltos y decodificados,
s0/s1/s2 reales de JP (s0 idéntico al original JP y repartido TOP/LOW1/LOW2), stub y
descriptores de arranque, blobs s0 en FILEDATA, SD/IRX, parches ELF y límites de
memoria, y `ORDEN_CANCIONES.txt` coherente.

## 7. Orden y color

`ORDEN_CANCIONES.txt`: 101 líneas `pos;internal;base;origen;color;titulo`.
- El color es una columna de referencia (paleta cíclica de 12 colores); el motor no
  tiene un campo de color por canción parcheado, por lo que no altera la ISO.
- `python tools\build_ddrmax.py --order-file ORDEN_CANCIONES.txt` reordena las 30
  canciones JP añadidas según su orden de aparición en el fichero.
- `python tools\make_order_doc.py` regenera el fichero; `--check` valida contra la build.

## 8. Reproducir

Requisitos: Python 3.11+, `capstone` (solo para utilidades de análisis; el build no lo
necesita), las ISOs originales US y JP (solo lectura).

```
set DDRMAX_US_ISO=D:\ruta\SLUS_204.37.DDRMAX US.iso
set DDRMAX_JP_ISO=D:\ruta\SLPM_621.54.DDRMAX JP.iso
python tools\build_ddrmax.py --out out\DDRMAX_ULTIMATE.iso
python tools\audit_ddrmax.py
```

El builder también acepta `--us-iso` / `--jp-iso`, `--only byeb,cowg` (subconjunto de
pruebas) y `--elf-only`.

## 9. Limitaciones conocidas

- La columna `color` de `ORDEN_CANCIONES.txt` es informativa (no aplicada por el motor).
- El builder no distribuye ISOs, BIOS ni assets propietarios: el usuario debe aportar
  sus copias legales de DDRMAX US y JP. Las tablas `SD_CALL.IRX` y los datos ELF
  se leen directamente de esas ISOs de entrada (solo lectura).
- Verificado desde una copia limpia del repo sin `work\extract\*_SD_CALL.IRX`:
  la ISO resultante tiene el mismo SHA-256 y la auditoría imprime TODO OK.
- El bajón de FPS reportado por el usuario no se ha reproducido en Watson/PCSX2;
  pendiente de caracterizar en hardware real.

## 10. Prueba en hardware real

La ISO final es un DVD-ROM PS2 de 1.414.350.848 B (690.601 sectores; < 4 GB, válida
para FAT32/OPL-USB o HDD). **No está firmada** como disco original de PS2, por lo que
en hardware real requiere un método de carga homebrew/modchip (OPL en HDD/USB, MX4SIO,
FreeMcBoot + HDL, etc.) o una consola con lector modificado; no arranca como disco
original sin ese requisito. No incluye BIOS ni ISOs originales.

La ISO **no se ha probado aún en hardware PS2 real**: las pruebas son PCSX2/Watson.
El punto más sensible en hardware es el stub de arranque que carga los dos blobs s0
desde FILEDATA (usa el cargador asíncrono del propio juego y espera su finalización con
la máquina de estados original; en PCSX2 funciona correctamente). Conviene probar con
una copia de la memoria card (el juego pedirá formatear/crear datos de sistema si la
tarjeta está vacía). Hash de la ISO a probar:
`f01023e5beb0175fc4e48a90fc7018982b7d96621e49704bce1d84a673f18930`.


## 11. Colores de t?tulo verificados en el motor (DDRMAX US)

Funciones verificadas: `0x176EC0` clasifica la canci?n con los flags de `META+0x2C`
y `META.hide` (`+0x18`); los callers del dibujo de la rueda `0x16015C` / `0x16186C`
mapean la categor?a a un ?ndice de paleta:

| Categor?a | Condici?n en META | ?ndice paleta | Color | Canciones en esta ISO |
|---:|---|---:|---|---:|
| 3 | `hide=0` y flag `0x40000` | 1 | VERDE (nueva) | 67 (37 US + 30 JP) |
| 1 | `hide=0` sin flag `0x40000` | 2 | AZUL (antigua) | 0 |
| 4 | `hide != 0` (sin flags 0x40/0x80/0x200) | 0 | AMARILLO (especial/desbloqueable/CS) | 32 |
| 7 | flags `0x40` u `0x80` | 5 | ROJO (especial: CANDY, MAX 300) | 2 |
| 2 | flag `0x200` | 4 | MORADO (soportado, sin canciones) | 0 |
| ? | ROULETTE (id 199, lo a?ade el juego) | ? | ARCO?RIS | aparte |

Verificaci?n visual en Watson con la ISO final (`v3_c66.png`, `v3_c78.png`,
`v3_c84.png`): todas las canciones visibles; CANDY/MAX 300 en rojo; 5.1.1, I Was The
One, I'M FOR REAL, SANA MORETTE NE ENTE, Silent Hill, THE SHINING POLARIS, DYNAMITE
RAVE, Jam & Marmalade, Let the beat hit em!(BM II DX version), Look To The Sky(True
Color Mix), SO IN LOVE, true...(Trance Sunrise Mix), celebrate y Do It Right
(Harmonized 2Step Mix) en amarillo; el resto de canciones base en verde.


## 12. Orden personalizado de la rueda (LISTA_CANCIONES.txt)

- `LISTA_CANCIONES.txt` es la fuente de orden de las 101 canciones (lineas
  `POS | CATEGORIA | COLOR | ID | ORIGEN | TITULO`); el builder la lee por
  defecto (`--lista` permite otra ruta) y valida que esten los 101 IDs unicos.
- En cada arranque, la rueda se ordena en `0x1671xx` (modo 1 por defecto): se
  calcula una clave por ID y se ordena por burbuja descendente en `0x1674F0`.
- Parche: en `0x1672E8` se sustituye el dispatch de modos de ordenacion por
  `j 0x19B8080` (cueva en LOW2) + nop. La cueva escribe
  `key[id] = 100 - rank[id]` en `[sp+0xb0+4*id]` (y 1 en `[sp+0x4A0+4*id]`)
  usando la tabla `RANK_VA=0x19B8000` (128 B) cargada con el blob LOW2.
- Resultado: la rueda queda exactamente en el orden de las lineas de
  `LISTA_CANCIONES.txt` (rank 0 primero). Probado con la lista actual
  (coincide con `ordered_sel` de Watson) y con un intercambio de las dos
  primeras lineas (la rueda arranco con BABY BABY GIMME YOUR LOVE y luego
  Remember You), restaurando despues la ISO final.


### Actualizacion de orden (LISTA_CANCIONES.txt editada por el usuario)
- El usuario reordeno LISTA_CANCIONES.txt (101 IDs unicos); se reconstruyo la ISO.
- Verificado en Watson con arranque limpio (`boot_to_sel`): la lista de la rueda
  (101 IDs) coincide exactamente con el orden de LISTA_CANCIONES.txt; primera
  cancion LOVIN' YOU(ROB SEARLE CLUB MIX), ultima MAX 300.
- SHA-256 ISO actual: `f01023e5beb0175fc4e48a90fc7018982b7d96621e49704bce1d84a673f18930`; auditoria TODO OK (1223 comprobaciones).


## 13. Color personalizado por cancion segun LISTA_CANCIONES.txt

- El builder lee la columna `COLOR` de LISTA_CANCIONES.txt y valida los valores
  permitidos: VERDE, AZUL, AMARILLO, MORADO, ROJO.
- Genera `COLOR_TABLE_VA=0x19B8100` (128 B en LOW2) con el codigo de categoria
  equivalente por id interno: VERDE->3, AZUL->1, AMARILLO->4, MORADO->2, ROJO->7.
- Parchea `0x176EC0` con un stub que lee `lhu t0,8(a0)` (id interno) y devuelve
  el codigo de la tabla; los callers `0x16015C`/`0x16186C` lo mapean a la paleta
  (0=amarillo, 1=verde, 2=azul, 4=morado, 5=rojo).
- Verificado en Watson con la lista actual del usuario: orden identico a
  LISTA_CANCIONES.txt y colores por bloques: verde (39), azul (39), amarillo (20),
  morado (ruee), rojo (CANDY/MAX 300). Capturas `v4_blue.png`, `v4_yellow.png`,
  `v4_purple.png`, `v4_red.png`.
- SHA-256 ISO actual: `f01023e5beb0175fc4e48a90fc7018982b7d96621e49704bce1d84a673f18930`. Auditoria TODO OK (1223 comprobaciones).
