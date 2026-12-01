# Banco de pruebas – Tablero Freightliner M2 (J1939)

Programa para probar en banco el tablero de instrumentos (ICU 3S) de un camión **Freightliner M2**
con un **PEAK PCAN-USB**. Envía por CAN las señales que normalmente mandan el motor y los demás
módulos (RPM, velocidad, temperatura de agua, presión y temperatura de aceite, DEF, aire y
lámparas) y muestra lo que transmite el propio tablero.

## Resultado de la prueba (2026-11-23)

| Aguja | Resultado |
|---|---|
| Presión de aceite | ✅ OK |
| Temperatura de agua | ✅ OK |
| Tacómetro (RPM) | ✅ OK |
| Velocímetro | ✅ OK |
| Combustible | No va por CAN: flotador cableado al tablero (D1/D2) |
| Aire primario/secundario | Manómetros neumáticos (tomas físicas atrás) |

Tablero probado: etiqueta *A22-742?8-117* (probable A22-74208 «ICU 3S, M2, US, 2 Air Gauge»),
versión 2.0, fabricado en 2021. **Habla J1939 a 500 kbit/s** como SA 0x17.
Odómetro leído por CAN: **25 127,7 km (15 613,6 mi)**.

## Descarga rápida

En **Releases** está `TableroFreightliner.exe`: no necesita Python, solo los drivers de PEAK
(PCAN-USB) instalados. Doble clic y listo.

## Uso

1. Conecte el tablero (ver «Cableado») y el PCAN-USB.
2. Abra el programa → Canal `PCAN_USBBUS1`, Velocidad `500000` → **Conectar**.
3. **Agujas**: deslizadores en unidades reales, botones de valores fijos y **Barrido** (mín→máx→mín).
4. **Testigos**: lámparas DM1 del motor (Stop, Check, MIL, Protect), freno de estacionamiento, crucero.
5. **Mensajes**: activar/desactivar cada PGN y cambiar su dirección de origen (SA) o periodo.
6. **Escucha**: tramas que envía el tablero y su DM1 decodificado (incluye multipaquete BAM).
7. **Valores normales** devuelve todo a ralentí sin alarmas. Desmarcar **Transmitir** simula que el
   motor deja de comunicar (y sirve para solo escuchar al tablero).
8. **Odómetro** (arriba a la derecha): distancia total que guarda el tablero, en km y millas. Sale de la
   PGN 0xFEC1 (VDHR, SPN 917, 5 m/bit) que el tablero envía cada segundo. Es solo lectura. El tablero
   no informa distancia de viaje y no responde a la PGN 0xFEE0.

`--demo` (o la casilla «Demo») usa un bus virtual con un tablero simulado, sin hardware. La ventana
muestra **[MODO DEMO]** para no confundirlo con el tablero real.

## Cableado

Pines del conector de 56 vías del tablero (esquema ICU3, *Business Class M2 Workshop Manual* 54.11,
Fig. 1; el ICU3S usa el mismo conector). Conector 1 = A1–A12/B1–B12, conector 2 = C1–C16/D1–D16.

| Pin | Función | Banco |
|---|---|---|
| **D14** | Batería (+) | +12 V |
| **D15** | Encendido (+) | +12 V |
| **D16** | Wakeup (+) | +12 V |
| **D13** | Tierra placa (−) | − fuente y pin 3 del DB9 del PCAN |
| **D5** | J1939 CAN-H | pin 7 del DB9 |
| **D9** | J1939 CAN-L | pin 2 del DB9 |
| A1 / D3 | Iluminación panel (+) / (−) | opcional |
| D1 / D2 | Flotador de combustible (+) / (−) | cableado, no CAN |

<img width="2000" height="1126" alt="pines_conector" src="https://github.com/user-attachments/assets/ba142b71-139c-462d-a674-7db2df3b5f01" />



- **Resistencia de 120 Ω entre CAN-H y CAN-L**: ni el PCAN-USB ni el tablero la traen.
- Fuente de 12–14 V con límite de corriente (el tablero consume poco).
- Sin el flotador, el tablero reporta la falla **SPN 96 FMI 5** («FALLAS ACTIVAS 1» en la pantalla).

## Mensajes enviados

| PGN | Nombre | SA | Periodo | Señal |
|---|---|---|---|---|
| 0xF004 | EEC1 | 0x00 | 20 ms | RPM (SPN 190) |
| 0xFEF1 | CCVS | 0x00 | 100 ms | Velocidad (SPN 84), freno estac. (70), crucero (595) |
| 0xFEEE | ET1 | 0x00 | 1 s | Agua (SPN 110), temp. aceite (175) |
| 0xFEEF | EFL/P1 | 0x00 | 500 ms | Presión de aceite (SPN 100) |
| 0xFEFC | DD | 0x21 | 1 s | Combustible (SPN 96) |
| 0xFE56 | AT1T1I | 0x3D | 1 s | DEF (SPN 1761) |
| 0xFEAE | AIR1 | 0x0B | 1 s | Aire (SPN 117/118) |
| 0xFECA | DM1 | 0x00 | 1 s | Lámparas del motor |
| 0xFE6C | TCO1 | 0xEE | 50 ms | Velocidad tacógrafo (desactivado) |

Detalle de escalas y decisiones en [DISENO.md](DISENO.md).

## Problemas conocidos

- **PCAN en bus-off**: si se conecta a una velocidad distinta de la del tablero (p. ej. 250k), el
  PCAN-USB queda en bus-off y PCAN-Basic no lo limpia ni reinicializando: sigue recibiendo pero no
  transmite. Solución: desconectar el PCAN del USB unos segundos (o conectarlo una vez con PCAN-View).
  El programa avisa al conectar si detecta este estado.
- Cierre PCAN-View / SavvyCAN antes de conectar para no compartir el adaptador.

## Desde el código fuente

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python tablero.py
```

Pruebas: `.venv\Scripts\python -m pytest` · Compilar el .exe: `.\construir_exe.ps1`

| Archivo | Contenido |
|---|---|
| `tablero.py` | Ventana PySide6, transmisión periódica, escucha y tablero simulado |
| `senales.py` | Codificación/decodificación J1939 (sin interfaz) |
| `test_senales.py` | Pruebas de la codificación |
| `tablero.bat` | Lanzador con el Python del `.venv` |
| `construir_exe.ps1` | Genera `dist\TableroFreightliner.exe` con PyInstaller |
