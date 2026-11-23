"""Codificación y decodificación J1939 para el banco del tablero Freightliner M2.

Módulo sin interfaz gráfica: convierte valores en unidades reales (rpm, km/h, °F, psi, %)
en tramas J1939 de 8 bytes y decodifica lo que transmite el tablero (DM1, BAM).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

PSI_A_KPA = 6.894757


# ----------------------------------------------------------------------------- conversiones
def f_a_c(f: float) -> float:
    return (f - 32.0) * 5.0 / 9.0


def _entero(valor: float, resolucion: float, desplazamiento: float, maximo: int) -> int:
    crudo = round((valor - desplazamiento) / resolucion)
    return max(0, min(maximo, crudo))


def u8(valor: float, resolucion: float, desplazamiento: float = 0.0) -> int:
    return _entero(valor, resolucion, desplazamiento, 0xFA)  # 0xFB–0xFF reservados


def u16(valor: float, resolucion: float, desplazamiento: float = 0.0) -> bytes:
    return _entero(valor, resolucion, desplazamiento, 0xFAFF).to_bytes(2, "little")


# ----------------------------------------------------------------------------- identificadores
def id_j1939(prioridad: int, pgn: int, sa: int, da: int = 0xFF) -> int:
    pf = (pgn >> 8) & 0xFF
    if pf < 240:  # PDU1: el byte bajo es la dirección destino
        pgn = (pgn & 0x3FF00) | da
    return (prioridad & 7) << 26 | (pgn & 0x3FFFF) << 8 | (sa & 0xFF)


def pgn_de_id(can_id: int) -> int:
    pgn = (can_id >> 8) & 0x3FFFF
    if ((pgn >> 8) & 0xFF) < 240:
        pgn &= 0x3FF00
    return pgn


def sa_de_id(can_id: int) -> int:
    return can_id & 0xFF


# ----------------------------------------------------------------------------- estado
@dataclass
class Estado:
    """Valores que se envían al tablero, en las unidades de las agujas."""
    rpm: float = 650.0
    velocidad_kmh: float = 0.0
    agua_f: float = 190.0
    aceite_psi: float = 40.0
    temp_aceite_f: float = 200.0
    combustible_pct: float = 75.0
    def_pct: float = 75.0
    aire1_psi: float = 120.0
    aire2_psi: float = 120.0
    freno_estacionamiento: bool = False
    crucero: bool = False
    lampara_stop: bool = False
    lampara_check: bool = False
    lampara_mil: bool = False
    lampara_protect: bool = False


VALORES_NORMALES = Estado()


# ----------------------------------------------------------------------------- mensajes
def datos_eec1(e: Estado) -> bytes:
    return bytes([0xF0, 0xFF, 0x7D]) + u16(e.rpm, 0.125) + bytes([0x00, 0xFF, 0xFF])


def datos_ccvs(e: Estado) -> bytes:
    b1 = 0xF0 | ((1 if e.freno_estacionamiento else 0) << 2)  # SPN 70 en bits 3–4
    cr = 1 if e.crucero else 0
    b4 = (cr << 2) | cr  # SPN 595 activo (bits 1–2), 596 habilitado (bits 3–4); freno/embrague = 00
    fijada = u8(e.velocidad_kmh, 1.0) if e.crucero else 0xFF  # SPN 86
    return bytes([b1]) + u16(e.velocidad_kmh, 1 / 256) + bytes([b4, 0xFF, fijada, 0xFF, 0xFF])


def datos_et1(e: Estado) -> bytes:
    agua = u8(f_a_c(e.agua_f), 1.0, -40.0)
    aceite = u16(f_a_c(e.temp_aceite_f), 0.03125, -273.0)
    return bytes([agua, 0xFF]) + aceite + bytes([0xFF, 0xFF, 0xFF, 0xFF])


def datos_eflp1(e: Estado) -> bytes:
    return bytes([0xFF, 0xFF, 0xFF, u8(e.aceite_psi * PSI_A_KPA, 4.0), 0xFF, 0xFF, 0xFF, 0xFF])


def datos_dd(e: Estado) -> bytes:
    return bytes([0xFF, u8(e.combustible_pct, 0.4), 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF])


def datos_at1t1i(e: Estado) -> bytes:
    return bytes([u8(e.def_pct, 0.4), 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF])


def datos_air1(e: Estado) -> bytes:
    return bytes([0xFF, 0xFF, u8(e.aire1_psi * PSI_A_KPA, 8.0), u8(e.aire2_psi * PSI_A_KPA, 8.0),
                  0xFF, 0xFF, 0xFF, 0xFF])


def byte_lamparas(mil: bool, stop: bool, check: bool, protect: bool) -> int:
    return (int(mil) << 6) | (int(stop) << 4) | (int(check) << 2) | int(protect)


def datos_dm1(e: Estado) -> bytes:
    lamp = byte_lamparas(e.lampara_mil, e.lampara_stop, e.lampara_check, e.lampara_protect)
    if lamp:
        dtc = codificar_dtc(100, 1, 1)  # presión de aceite baja, para que el tablero tenga una falla que mostrar
    else:
        dtc = bytes(4)  # SPN 0 FMI 0 = sin fallas
    return bytes([lamp, 0xFF]) + dtc + bytes([0xFF, 0xFF])


def datos_tco1(e: Estado) -> bytes:
    return bytes([0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF]) + u16(e.velocidad_kmh, 1 / 256)


@dataclass
class Mensaje:
    clave: str
    nombre: str
    pgn: int
    sa: int
    periodo_ms: int
    prioridad: int
    construir: Callable[[Estado], bytes]
    activo: bool = True
    descripcion: str = ""

    def can_id(self) -> int:
        return id_j1939(self.prioridad, self.pgn, self.sa)


def mensajes_por_defecto() -> list[Mensaje]:
    return [
        Mensaje("eec1", "EEC1", 0xF004, 0x00, 20, 3, datos_eec1, descripcion="RPM (SPN 190)"),
        Mensaje("ccvs", "CCVS", 0xFEF1, 0x00, 100, 6, datos_ccvs,
                descripcion="Velocidad (SPN 84), freno estac. (70), crucero (595)"),
        Mensaje("et1", "ET1", 0xFEEE, 0x00, 1000, 6, datos_et1,
                descripcion="Agua (SPN 110), temp. aceite (175)"),
        Mensaje("eflp1", "EFL/P1", 0xFEEF, 0x00, 500, 6, datos_eflp1, descripcion="Presión aceite (SPN 100)"),
        Mensaje("dd", "DD", 0xFEFC, 0x21, 1000, 6, datos_dd, descripcion="Combustible (SPN 96)"),
        Mensaje("at1t1i", "AT1T1I", 0xFE56, 0x3D, 1000, 6, datos_at1t1i, descripcion="Nivel DEF (SPN 1761)"),
        Mensaje("air1", "AIR1", 0xFEAE, 0x0B, 1000, 6, datos_air1,
                descripcion="Aire primario/secundario (SPN 117/118)"),
        Mensaje("dm1", "DM1", 0xFECA, 0x00, 1000, 6, datos_dm1, descripcion="Lámparas del motor"),
        Mensaje("tco1", "TCO1", 0xFE6C, 0xEE, 50, 3, datos_tco1, activo=False,
                descripcion="Velocidad tacógrafo (SPN 1624), alternativa a CCVS"),
    ]


# ----------------------------------------------------------------------------- DM1 / DTC
def codificar_dtc(spn: int, fmi: int, ocurrencias: int = 1) -> bytes:
    return bytes([spn & 0xFF, (spn >> 8) & 0xFF, ((spn >> 11) & 0xE0) | (fmi & 0x1F), ocurrencias & 0x7F])


@dataclass
class Dm1:
    mil: int
    stop: int
    check: int
    protect: int
    dtcs: list[tuple[int, int, int]] = field(default_factory=list)  # (spn, fmi, ocurrencias)


def decodificar_dm1(datos: bytes) -> Dm1:
    b = datos[0] if datos else 0
    r = Dm1(mil=(b >> 6) & 3, stop=(b >> 4) & 3, check=(b >> 2) & 3, protect=b & 3)
    for i in range(2, len(datos) - 3, 4):
        d = datos[i:i + 4]
        spn = d[0] | (d[1] << 8) | ((d[2] & 0xE0) << 11)
        fmi = d[2] & 0x1F
        if spn == 0 and fmi == 0:
            continue
        if d == b"\xff\xff\xff\xff":
            continue
        r.dtcs.append((spn, fmi, d[3] & 0x7F))
    return r


KM_A_MI = 1 / 1.609344


def decodificar_vdhr(datos: bytes) -> tuple[float | None, float | None]:
    """PGN 0xFEC1 (VDHR): distancia total (SPN 917) y de viaje (SPN 918), 5 m/bit -> km.

    Devuelve None en cada campo que venga como «no disponible» (> 0xFAFFFFFF) o falte.
    """
    def campo(trozo: bytes) -> float | None:
        if len(trozo) < 4:
            return None
        crudo = int.from_bytes(trozo, "little")
        return None if crudo > 0xFAFFFFFF else crudo * 5 / 1000
    return campo(datos[0:4]), campo(datos[4:8])


class ReensambladorBam:
    """Reensambla mensajes multipaquete difundidos (TP.CM BAM 0xEC00 + TP.DT 0xEB00)."""

    def __init__(self) -> None:
        self._sesiones: dict[int, tuple[int, int, int, bytearray]] = {}  # sa -> (pgn, tamaño, paquetes, datos)

    def procesar(self, can_id: int, datos: bytes) -> tuple[int, int, bytes] | None:
        """Devuelve (pgn, sa, datos) cuando un mensaje se completa."""
        pgn, sa = pgn_de_id(can_id), sa_de_id(can_id)
        if pgn == 0xEC00 and len(datos) >= 8 and datos[0] == 0x20:  # BAM
            tam = datos[1] | (datos[2] << 8)
            self._sesiones[sa] = (datos[5] | (datos[6] << 8) | (datos[7] << 16), tam, datos[3], bytearray())
        elif pgn == 0xEB00 and sa in self._sesiones and datos:
            pgn_msg, tam, paquetes, buf = self._sesiones[sa]
            if datos[0] != len(buf) // 7 + 1:  # secuencia fuera de orden: se descarta
                del self._sesiones[sa]
                return None
            buf.extend(datos[1:8])
            if datos[0] >= paquetes:
                del self._sesiones[sa]
                return pgn_msg, sa, bytes(buf[:tam])
        return None


NOMBRES_PGN = {
    0xF004: "EEC1", 0xF003: "EEC2", 0xFEF1: "CCVS", 0xFEEE: "ET1", 0xFEEF: "EFL/P1", 0xFEFC: "DD",
    0xFE56: "AT1T1I", 0xFEAE: "AIR1", 0xFECA: "DM1", 0xFECB: "DM2", 0xFE6C: "TCO1", 0xEA00: "Request",
    0xEE00: "Address Claim", 0xEC00: "TP.CM", 0xEB00: "TP.DT", 0xE800: "ACK", 0xFEC1: "VDHR",
    0xFEE0: "VD", 0xFEE5: "HOURS", 0xFEF5: "AMB", 0xFEF7: "VEP1", 0xFEDA: "SOFT", 0xFEEB: "CI",
    0xFDC5: "ECUID", 0xFEE6: "TD", 0xFEF2: "LFE", 0xFE4E: "DC1", 0xFEF6: "IC1", 0xFF00: "Propietario",
}

NOMBRES_SA = {
    0x00: "Motor", 0x03: "Transmisión", 0x0B: "Frenos/ABS", 0x17: "Tablero (ICU)", 0x21: "Bulkhead/cabina",
    0x31: "Cabina", 0x3D: "Postratamiento", 0x47: "Bulkhead", 0xEE: "Tacógrafo", 0xF9: "Herramienta",
}


def nombre_pgn(pgn: int) -> str:
    if 0xFF00 <= pgn <= 0xFFFF:
        return "Propietario B"
    return NOMBRES_PGN.get(pgn, "")
