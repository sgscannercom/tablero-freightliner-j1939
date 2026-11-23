# Diseño – Banco de pruebas del tablero Freightliner M2 (J1939)

Entrevista cerrada el 2026-11-20. Probado con el tablero real el 2026-11-23.

## Equipo bajo prueba

- Tablero (ICU) Freightliner M2, etiqueta *A22-742?8-117*, versión 2.0, fabricado el 2021-08-02.
  El número más cercano en catálogo es **A22-74208-xxx "ICU 3S, M2, US, 2 Air Gauge"**.
- Agujas: tacómetro (×100 rpm, 0–3000), velocímetro (km/h 0–140 / mph), agua (°F, 100–250),
  presión de aceite (psi, 0–100), dos manómetros de aire (psi, 0–150, primario/secundario),
  combustible/DEF. Pantalla LCD.
- Los manómetros de aire tienen tomas neumáticas físicas (verde = primario, rojo = secundario):
  **probablemente son mecánicos**. Se envía igual la PGN de presión de aire para comprobarlo.
- Pinout (del esquema ICU3, manual M2 54.11; a confirmar en el ICU3S): D14 batería, D15 encendido,
  D16 wakeup, D13 tierra, D5 CAN-H, D9 CAN-L; combustible cableado en D1/D2 (ver README).

## Decisiones

| Tema | Decisión |
|---|---|
| Alcance de señales | Todas las agujas + lámparas del motor (DM1) + freno de estacionamiento + crucero |
| Interfaz | Ventana PySide6 independiente con deslizadores en unidades reales |
| Modo de prueba | Deslizadores + botones de puntos fijos + barrido automático mín→máx→mín |
| Escucha | Panel con lo que transmite el tablero (PGN, SA, frecuencia) y su DM1 decodificado |
| Testigos | Lámparas DM1 del motor (Stop, Check, MIL, Protect), freno de estacionamiento y crucero (CCVS) |
| Hardware | PCAN-USB, **500 kbit/s** (confirmado en banco; el diseño inicial suponía 250k), fuente de laboratorio de 12–14 V con límite de corriente |
| Ubicación | Carpeta `tablero_freightliner/`, usa el `.venv` del proyecto, se lanza con `.bat` |
| Sin hardware | Modo demo con bus virtual y un tablero simulado |

## Mensajes transmitidos (valores por defecto, editables en la pestaña «Mensajes»)

| PGN | Nombre | SA | Periodo | Señales (SPN) |
|---|---|---|---|---|
| 0xF004 (61444) | EEC1 | 0x00 motor | 20 ms | 190 rpm (0.125 rpm/bit, bytes 4–5) |
| 0xFEF1 (65265) | CCVS | 0x00 | 100 ms | 84 velocidad (1/256 km/h, bytes 2–3), 70 freno estac., 595/596 crucero |
| 0xFEEE (65262) | ET1 | 0x00 | 1000 ms | 110 agua (1 °C/bit −40, byte 1), 175 temp. aceite (0.03125 °C/bit −273, bytes 3–4) |
| 0xFEEF (65263) | EFL/P1 | 0x00 | 500 ms | 100 presión aceite (4 kPa/bit, byte 4) |
| 0xFEFC (65276) | DD | 0x21 | 1000 ms | 96 nivel combustible (0.4 %/bit, byte 2) |
| 0xFE56 (65110) | AT1T1I | 0x3D | 1000 ms | 1761 nivel DEF (0.4 %/bit, byte 1) |
| 0xFEAE (65198) | AIR1 | 0x0B | 1000 ms | 117/118 aire primario/secundario (8 kPa/bit, bytes 3–4) |
| 0xFECA (65226) | DM1 | 0x00 | 1000 ms | Lámparas (byte 1); con alguna encendida lleva DTC SPN 100 FMI 1 |
| 0xFE6C (65132) | TCO1 | 0xEE | 50 ms | 1624 velocidad tacógrafo (desactivado por defecto) |

Los bytes no usados van en 0xFF («no disponible»).

## Incertidumbres que se resuelven en el banco

1. **Origen del combustible**: en algunos M2 el flotador va cableado al tablero o al módulo
   bulkhead, que lo publican en DD (0xFEFC). Si el panel de escucha muestra que el tablero envía
   0xFEFC, la aguja de combustible no se mueve por CAN.
2. **SA esperada** para combustible, DEF, aire y velocidad: se puede cambiar en «Mensajes» sin tocar código.
3. **Aire**: si la aguja no se mueve con AIR1, es mecánica (se prueba con aire comprimido).

## Fuera de alcance

Escrituras de configuración del tablero, borrado de fallas, protocolo J1587/J1708 y modo exploración de PGN arbitrarios.
