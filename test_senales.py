"""Pruebas de la codificación J1939 (python -m pytest)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import senales as s  # noqa: E402


def test_identificadores():
    assert s.id_j1939(3, 0xF004, 0x00) == 0x0CF00400
    assert s.id_j1939(6, 0xFEEE, 0x00) == 0x18FEEE00
    assert s.pgn_de_id(0x18FECA17) == 0xFECA
    assert s.pgn_de_id(0x1CEBFF17) == 0xEB00  # PDU1: se quita la dirección destino
    assert s.sa_de_id(0x18FECA17) == 0x17


def test_rpm():
    d = s.datos_eec1(s.Estado(rpm=1500))
    assert int.from_bytes(d[3:5], "little") == 12000  # 1500 / 0.125


def test_velocidad_y_freno():
    d = s.datos_ccvs(s.Estado(velocidad_kmh=100, freno_estacionamiento=True))
    assert int.from_bytes(d[1:3], "little") == 25600
    assert (d[0] >> 2) & 3 == 1


def test_agua_y_temp_aceite():
    d = s.datos_et1(s.Estado(agua_f=212, temp_aceite_f=212))  # 100 °C
    assert d[0] == 140
    assert int.from_bytes(d[2:4], "little") == round(373 / 0.03125)


def test_presion_aceite():
    d = s.datos_eflp1(s.Estado(aceite_psi=50))  # 344.7 kPa -> 86
    assert d[3] == 86
    assert s.datos_eflp1(s.Estado(aceite_psi=0))[3] == 0


def test_niveles_y_aire():
    assert s.datos_dd(s.Estado(combustible_pct=50))[1] == 125
    assert s.datos_at1t1i(s.Estado(def_pct=100))[0] == 250
    d = s.datos_air1(s.Estado(aire1_psi=150, aire2_psi=0))
    assert d[2] == 129 and d[3] == 0


def test_dm1_ida_y_vuelta():
    e = s.Estado(lampara_stop=True, lampara_mil=True)
    r = s.decodificar_dm1(s.datos_dm1(e))
    assert (r.mil, r.stop, r.check, r.protect) == (1, 1, 0, 0)
    assert r.dtcs == [(100, 1, 1)]
    assert s.decodificar_dm1(s.datos_dm1(s.Estado())).dtcs == []
    spn_grande = s.decodificar_dm1(bytes([0, 0xFF]) + s.codificar_dtc(520192, 31, 5) + b"\xff\xff")
    assert spn_grande.dtcs == [(520192, 31, 5)]


def test_bam():
    datos = bytes([0x04, 0xFF]) + s.codificar_dtc(639, 14) + s.codificar_dtc(1231, 19)
    r = s.ReensambladorBam()
    assert r.procesar(0x1CECFF17, bytes([0x20, 10, 0, 2, 0xFF, 0xCA, 0xFE, 0])) is None
    assert r.procesar(0x1CEBFF17, bytes([1]) + datos[:7]) is None
    pgn, sa, completo = r.procesar(0x1CEBFF17, bytes([2]) + datos[7:].ljust(7, b"\xff"))
    assert (pgn, sa, completo) == (0xFECA, 0x17, datos)
    assert s.decodificar_dm1(completo).dtcs == [(639, 14, 1), (1231, 19, 1)]


def test_odometro_vdhr():
    total, viaje = s.decodificar_vdhr(bytes.fromhex("00AF4C00FFFFFFFF"))  # lectura real del tablero
    assert abs(total - 25127.68) < 1e-6
    assert viaje is None
    assert s.decodificar_vdhr(b"\x01") == (None, None)


def test_valores_fuera_de_rango_se_recortan():
    assert s.datos_eflp1(s.Estado(aceite_psi=1000))[3] == 0xFA
    assert s.datos_et1(s.Estado(agua_f=-100))[0] == 0
