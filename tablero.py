"""Banco de pruebas del tablero Freightliner M2 por J1939 (PCAN-USB).

Envía las señales que normalmente mandan el motor y los demás módulos (RPM, velocidad,
agua, presión y temperatura de aceite, combustible, DEF, aire y lámparas) para comprobar
cada aguja, y muestra lo que transmite el propio tablero.

Uso (con el venv activo):
    python tablero.py
    python tablero.py --demo     # sin hardware: bus virtual + tablero simulado
O con doble clic en tablero.bat.
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import can
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSlider, QSpinBox, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import senales as s  # noqa: E402

CANAL_DEMO = "tablero-freightliner-demo"
SA_TABLERO = 0x17


# ============================================================================= enlace CAN
@dataclass
class EstadisticaRx:
    cantidad: int = 0
    primera: float = 0.0
    ultima: float = 0.0
    datos: bytes = b""


class Enlace:
    """Abre el bus, transmite los mensajes periódicos y registra lo recibido."""

    def __init__(self, bus: can.BusABC, estado: s.Estado, mensajes: list[s.Mensaje], transmitiendo: bool = True):
        self.bus = bus
        self.estado = estado
        self.mensajes = mensajes
        self.transmitiendo = transmitiendo
        self.enviadas = 0
        self.errores_tx = 0
        self.ultimo_error = ""
        self.recibidas = 0
        self.rx: dict[tuple, EstadisticaRx] = {}
        self.dm1: dict[int, tuple[float, s.Dm1]] = {}
        self.odometro: tuple[float | None, float | None, int] | None = None  # (total km, viaje km, SA)
        self._bam = s.ReensambladorBam()
        self._candado = threading.Lock()
        self._parar = threading.Event()
        self._hilos = [threading.Thread(target=self._bucle_tx, daemon=True),
                       threading.Thread(target=self._bucle_rx, daemon=True)]
        for h in self._hilos:
            h.start()

    # ---------------------------------------------------------------- transmisión
    def _bucle_tx(self) -> None:
        proximo: dict[str, float] = {}
        while not self._parar.is_set():
            ahora = time.monotonic()
            if self.transmitiendo:
                for m in self.mensajes:
                    if not m.activo or ahora < proximo.get(m.clave, 0.0):
                        continue
                    t = proximo.get(m.clave, ahora) + m.periodo_ms / 1000
                    proximo[m.clave] = t if t > ahora else ahora + m.periodo_ms / 1000
                    msg = can.Message(arbitration_id=m.can_id(), is_extended_id=True,
                                      data=m.construir(self.estado))
                    try:
                        self.bus.send(msg, timeout=0.05)
                        self.enviadas += 1
                    except can.CanError as e:
                        self.errores_tx += 1
                        self.ultimo_error = str(e)
            time.sleep(0.002)

    # ---------------------------------------------------------------- recepción
    def _propios(self) -> set[tuple[int, int]]:
        return {(m.pgn, m.sa) for m in self.mensajes}

    def _bucle_rx(self) -> None:
        while not self._parar.is_set():
            try:
                m = self.bus.recv(timeout=0.1)
            except can.CanError as e:
                self.ultimo_error = f"lectura: {e}"
                time.sleep(0.2)
                continue
            if m is None or m.is_error_frame:
                continue
            datos = bytes(m.data)
            if m.is_extended_id:
                pgn, sa = s.pgn_de_id(m.arbitration_id), s.sa_de_id(m.arbitration_id)
                if (pgn, sa) in self._propios():
                    continue  # eco de nuestras tramas
                clave: tuple = (pgn, sa)
                completo = self._bam.procesar(m.arbitration_id, datos)
                if pgn == 0xFEC1:
                    self.odometro = (*s.decodificar_vdhr(datos), sa)
                if pgn == 0xFECA:
                    self.dm1[sa] = (time.monotonic(), s.decodificar_dm1(datos))
                if completo and completo[0] == 0xFECA:
                    self.dm1[completo[1]] = (time.monotonic(), s.decodificar_dm1(completo[2]))
            else:
                clave = ("11b", m.arbitration_id)
            ahora = time.monotonic()
            with self._candado:
                e = self.rx.setdefault(clave, EstadisticaRx(primera=ahora))
                e.cantidad += 1
                e.ultima = ahora
                e.datos = datos
                self.recibidas += 1

    def instantanea(self) -> dict[tuple, EstadisticaRx]:
        with self._candado:
            return {k: EstadisticaRx(v.cantidad, v.primera, v.ultima, v.datos) for k, v in self.rx.items()}

    def limpiar_escucha(self) -> None:
        with self._candado:
            self.rx.clear()
            self.dm1.clear()

    def estado_adaptador(self) -> str:
        f = getattr(self.bus, "status_string", None)
        if f:
            try:
                return f() or ""
            except Exception:  # noqa: BLE001
                return ""
        return ""

    def cerrar(self) -> None:
        self._parar.set()
        for h in self._hilos:
            h.join(timeout=1)
        try:
            self.bus.shutdown()
        except Exception:  # noqa: BLE001
            pass


# ============================================================================= tablero simulado (demo)
class TableroSimulado:
    """Imita al ICU: envía su DM1 cada segundo; si no recibe EEC1 reporta pérdida de comunicación."""

    def __init__(self) -> None:
        self.bus = can.Bus(interface="virtual", channel=CANAL_DEMO)
        self._parar = threading.Event()
        self._ultimo_eec1 = 0.0
        self._hilo = threading.Thread(target=self._bucle, daemon=True)
        self._hilo.start()

    def _enviar(self, pgn: int, datos: bytes, prioridad: int = 6) -> None:
        self.bus.send(can.Message(arbitration_id=s.id_j1939(prioridad, pgn, SA_TABLERO),
                                  is_extended_id=True, data=datos))

    def _dm1(self) -> None:
        if time.monotonic() - self._ultimo_eec1 < 1.5:
            self._enviar(0xFECA, bytes([0x00, 0xFF, 0, 0, 0, 0, 0xFF, 0xFF]))
            return
        # Sin motor: dos fallas -> mensaje multipaquete (BAM) como haría un ICU real.
        datos = bytes([0x04, 0xFF]) + s.codificar_dtc(639, 14) + s.codificar_dtc(1231, 19)
        tam = len(datos)
        paquetes = (tam + 6) // 7
        self._enviar(0xEC00, bytes([0x20, tam & 0xFF, tam >> 8, paquetes, 0xFF, 0xCA, 0xFE, 0x00]), 7)
        for i in range(paquetes):
            trozo = datos[i * 7:(i + 1) * 7].ljust(7, b"\xff")
            time.sleep(0.05)
            self._enviar(0xEB00, bytes([i + 1]) + trozo, 7)

    def _bucle(self) -> None:
        siguiente_dm1 = siguiente_odo = 0.0
        km = 123456.0
        while not self._parar.is_set():
            m = self.bus.recv(timeout=0.05)
            if m is not None and m.is_extended_id and s.pgn_de_id(m.arbitration_id) == 0xF004:
                self._ultimo_eec1 = time.monotonic()
            ahora = time.monotonic()
            if ahora >= siguiente_dm1:
                siguiente_dm1 = ahora + 1.0
                self._dm1()
            if ahora >= siguiente_odo:
                siguiente_odo = ahora + 1.0
                km += 0.01
                self._enviar(0xFEC1, int(km * 200).to_bytes(4, "little") + bytes(4))

    def cerrar(self) -> None:
        self._parar.set()
        self._hilo.join(timeout=1)
        self.bus.shutdown()


# ============================================================================= interfaz
FILAS = [
    # atributo, etiqueta, unidad, mínimo, máximo, puntos fijos
    ("rpm", "Tacómetro", "rpm", 0, 3000, [0, 500, 1000, 1500, 2000, 2500, 3000]),
    ("velocidad_kmh", "Velocímetro", "km/h", 0, 140, [0, 20, 40, 60, 80, 100, 120, 140]),
    ("agua_f", "Temperatura de agua", "°F", 32, 260, [100, 130, 160, 200, 230, 250]),
    ("aceite_psi", "Presión de aceite", "psi", 0, 100, [0, 25, 50, 75, 100]),
    ("temp_aceite_f", "Temperatura de aceite (LCD)", "°F", 32, 300, [100, 150, 200, 250]),
    ("combustible_pct", "Combustible", "%", 0, 100, [0, 25, 50, 75, 100]),
    ("def_pct", "DEF", "%", 0, 100, [0, 25, 50, 75, 100]),
    ("aire1_psi", "Aire primario", "psi", 0, 150, [0, 50, 100, 150]),
    ("aire2_psi", "Aire secundario", "psi", 0, 150, [0, 50, 100, 150]),
]

TESTIGOS = [
    ("lampara_stop", "Stop rojo (DM1)"),
    ("lampara_check", "Check ámbar (DM1)"),
    ("lampara_mil", "MIL (DM1)"),
    ("lampara_protect", "Protect (DM1)"),
    ("freno_estacionamiento", "Freno de estacionamiento (CCVS, SPN 70)"),
    ("crucero", "Control de crucero activo (CCVS, SPN 595)"),
]

DURACION_BARRIDO_S = 8.0


class FilaAguja:
    """Deslizador + caja numérica + puntos fijos + barrido para una aguja."""

    def __init__(self, ventana: "Ventana", rejilla: QGridLayout, fila: int, atributo: str, etiqueta: str,
                 unidad: str, minimo: int, maximo: int, puntos: list[int]):
        self.ventana, self.atributo, self.minimo, self.maximo = ventana, atributo, minimo, maximo
        self.deslizador = QSlider(Qt.Horizontal)
        self.deslizador.setRange(minimo, maximo)
        self.caja = QSpinBox()
        self.caja.setRange(minimo, maximo)
        self.caja.setSuffix(f" {unidad}")
        self.caja.setMinimumWidth(95)
        self.extra = QLabel()
        self.extra.setMinimumWidth(70)
        self.deslizador.valueChanged.connect(self.caja.setValue)
        self.caja.valueChanged.connect(self.deslizador.setValue)
        self.caja.valueChanged.connect(self._cambio)

        botones = QHBoxLayout()
        botones.setSpacing(2)
        for p in puntos:
            b = QPushButton(str(p))
            b.setFixedWidth(46)
            b.clicked.connect(lambda _=False, v=p: self.fijar(v))
            botones.addWidget(b)
        botones.addStretch()
        self.boton_barrido = QPushButton("Barrido")
        self.boton_barrido.setCheckable(True)
        self.boton_barrido.toggled.connect(self._barrido)

        rejilla.addWidget(QLabel(etiqueta), fila, 0)
        rejilla.addWidget(self.deslizador, fila, 1)
        rejilla.addWidget(self.caja, fila, 2)
        rejilla.addWidget(self.extra, fila, 3)
        rejilla.addLayout(botones, fila, 4)
        rejilla.addWidget(self.boton_barrido, fila, 5)

        self._temporizador = QTimer()
        self._temporizador.setInterval(50)
        self._temporizador.timeout.connect(self._paso)
        self._sentido = 1
        self._pos = float(minimo)
        self.fijar(int(getattr(ventana.estado, atributo)))

    def fijar(self, valor: int) -> None:
        self.caja.setValue(valor)
        self._cambio(valor)

    def _cambio(self, valor: int) -> None:
        setattr(self.ventana.estado, self.atributo, float(valor))
        if self.atributo == "velocidad_kmh":
            self.extra.setText(f"{valor / 1.609344:.0f} mph")
        elif self.atributo in ("agua_f", "temp_aceite_f"):
            self.extra.setText(f"{s.f_a_c(valor):.0f} °C")
        elif self.atributo.endswith("psi"):
            self.extra.setText(f"{valor * s.PSI_A_KPA:.0f} kPa")

    def _barrido(self, activo: bool) -> None:
        if activo:
            self._pos, self._sentido = float(self.minimo), 1
            self._temporizador.start()
        else:
            self._temporizador.stop()

    def _paso(self) -> None:
        paso = (self.maximo - self.minimo) / (DURACION_BARRIDO_S / 2 / 0.05)
        self._pos += paso * self._sentido
        if self._pos >= self.maximo:
            self._pos, self._sentido = float(self.maximo), -1
        elif self._pos <= self.minimo:
            self._pos = float(self.minimo)
            self.boton_barrido.setChecked(False)
        self.fijar(round(self._pos))


class Ventana(QMainWindow):
    def __init__(self, demo: bool):
        super().__init__()
        self.setWindowTitle("Banco tablero Freightliner M2 – J1939")
        self.resize(1100, 640)
        self.estado = s.Estado()
        self.mensajes = s.mensajes_por_defecto()
        self.enlace: Enlace | None = None
        self.simulador: TableroSimulado | None = None
        self._ultimo_conteo = (time.monotonic(), 0)

        central = QWidget()
        raiz = QVBoxLayout(central)
        raiz.addLayout(self._barra_conexion(demo))
        pestanas = QTabWidget()
        pestanas.addTab(self._pestana_agujas(), "Agujas")
        pestanas.addTab(self._pestana_testigos(), "Testigos")
        pestanas.addTab(self._pestana_mensajes(), "Mensajes")
        pestanas.addTab(self._pestana_escucha(), "Escucha")
        raiz.addWidget(pestanas)
        self.estado_barra = QLabel("Desconectado")
        raiz.addWidget(self.estado_barra)
        self.setCentralWidget(central)

        self._refresco = QTimer(self)
        self._refresco.setInterval(500)
        self._refresco.timeout.connect(self._refrescar)
        self._refresco.start()

    # ---------------------------------------------------------------- construcción
    def _barra_conexion(self, demo: bool) -> QHBoxLayout:
        h = QHBoxLayout()
        self.canal = QComboBox()
        self.canal.setEditable(True)
        self.canal.addItems([f"PCAN_USBBUS{i}" for i in range(1, 5)])
        self.bitrate = QComboBox()
        self.bitrate.addItems(["500000", "250000"])  # este ICU3S (2021) habla a 500 kbit/s
        self.demo = QCheckBox("Demo (sin hardware)")
        self.demo.setChecked(demo)
        self.boton_conectar = QPushButton("Conectar")
        self.boton_conectar.clicked.connect(self._conectar_o_desconectar)
        self.transmitir = QCheckBox("Transmitir")
        self.transmitir.setChecked(True)
        self.transmitir.setToolTip("Desmárquelo para simular que el motor y los módulos dejan de hablar")
        self.transmitir.toggled.connect(self._cambiar_transmision)
        normales = QPushButton("Valores normales")
        normales.setToolTip("Ralentí: 650 rpm, 0 km/h, 190 °F, 40 psi, tanques al 75 %, aire 120 psi, sin lámparas")
        normales.clicked.connect(self._valores_normales)
        for w in (QLabel("Canal:"), self.canal, QLabel("Velocidad:"), self.bitrate, self.demo,
                  self.boton_conectar, self.transmitir):
            h.addWidget(w)
        h.addStretch()
        self.odometro = QLabel("Odómetro: –")
        self.odometro.setToolTip("Distancia total que guarda el tablero (PGN 0xFEC1 VDHR, SPN 917, 5 m/bit). Solo lectura.")
        self.odometro.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fuente = self.odometro.font()
        fuente.setBold(True)
        self.odometro.setFont(fuente)
        h.addWidget(self.odometro)
        h.addSpacing(12)
        h.addWidget(normales)
        return h

    def _mostrar_odometro(self, e: Enlace) -> None:
        if not e.odometro:
            self.odometro.setText("Odómetro: esperando 0xFEC1…")
            return
        def fmt(x: float) -> str:  # 25127.68 -> "25 127,7"
            return f"{x:,.1f}".replace(",", " ").replace(".", ",")
        total, viaje, sa = e.odometro
        if total is None:
            texto = "Odómetro: no disponible"
        else:
            texto = f"Odómetro: {fmt(total)} km ({fmt(total * s.KM_A_MI)} mi)"
        if viaje is not None:
            texto += f"  ·  viaje {fmt(viaje)} km"
        if sa != SA_TABLERO:
            texto += f"  [SA 0x{sa:02X}]"
        self.odometro.setText(texto)

    def _pestana_agujas(self) -> QWidget:
        w = QWidget()
        rejilla = QGridLayout(w)
        rejilla.setColumnStretch(1, 1)
        self.filas = [FilaAguja(self, rejilla, i, *f) for i, f in enumerate(FILAS)]
        rejilla.setRowStretch(len(FILAS), 1)
        return w

    def _pestana_testigos(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.casillas: dict[str, QCheckBox] = {}
        for atributo, texto in TESTIGOS:
            c = QCheckBox(texto)
            c.toggled.connect(lambda on, a=atributo: setattr(self.estado, a, on))
            v.addWidget(c)
            self.casillas[atributo] = c
        nota = QLabel("Con cualquier lámpara DM1 encendida se envía también la falla SPN 100 FMI 1 "
                      "(presión de aceite baja) para que el tablero tenga un código que mostrar.\n"
                      "Las alarmas de agua caliente y aceite bajo las genera el propio tablero: "
                      "pruébelas llevando esas agujas a la zona roja.")
        nota.setWordWrap(True)
        v.addWidget(nota)
        v.addStretch()
        return w

    def _pestana_mensajes(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        tabla = QTableWidget(len(self.mensajes), 6)
        tabla.setHorizontalHeaderLabels(["Enviar", "Nombre", "PGN", "SA (hex)", "Periodo (ms)", "Señales"])
        tabla.verticalHeader().setVisible(False)
        for i, m in enumerate(self.mensajes):
            c = QCheckBox()
            c.setChecked(m.activo)
            c.toggled.connect(lambda on, m=m: setattr(m, "activo", on))
            tabla.setCellWidget(i, 0, c)
            tabla.setItem(i, 1, QTableWidgetItem(m.nombre))
            tabla.setItem(i, 2, QTableWidgetItem(f"0x{m.pgn:04X} ({m.pgn})"))
            sa = QSpinBox()
            sa.setRange(0, 0xFD)
            sa.setDisplayIntegerBase(16)
            sa.setPrefix("0x")
            sa.setValue(m.sa)
            sa.valueChanged.connect(lambda val, m=m: setattr(m, "sa", val))
            tabla.setCellWidget(i, 3, sa)
            per = QSpinBox()
            per.setRange(10, 5000)
            per.setValue(m.periodo_ms)
            per.valueChanged.connect(lambda val, m=m: setattr(m, "periodo_ms", val))
            tabla.setCellWidget(i, 4, per)
            tabla.setItem(i, 5, QTableWidgetItem(m.descripcion))
            for col in (1, 2, 5):
                tabla.item(i, col).setFlags(Qt.ItemIsEnabled)
        tabla.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        v.addWidget(tabla)
        nota = QLabel("Si una aguja no responde, pruebe otra SA (dirección de origen): por ejemplo combustible "
                      "desde 0x00, 0x21 o 0x47, DEF desde 0x00 o 0x3D. Velocidad: active TCO1 si CCVS no basta.")
        nota.setWordWrap(True)
        v.addWidget(nota)
        return w

    def _pestana_escucha(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        fila = QHBoxLayout()
        fila.addWidget(QLabel("Tramas recibidas que NO envía este programa (las del tablero):"))
        fila.addStretch()
        limpiar = QPushButton("Limpiar")
        limpiar.clicked.connect(lambda: self.enlace and self.enlace.limpiar_escucha())
        fila.addWidget(limpiar)
        v.addLayout(fila)
        self.tabla_rx = QTableWidget(0, 6)
        self.tabla_rx.setHorizontalHeaderLabels(["PGN / ID", "Nombre", "Origen (SA)", "Cantidad", "Hz", "Datos"])
        self.tabla_rx.verticalHeader().setVisible(False)
        self.tabla_rx.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        v.addWidget(self.tabla_rx, 3)
        caja = QGroupBox("DM1 recibido (fallas activas que reporta cada módulo)")
        cv = QVBoxLayout(caja)
        self.texto_dm1 = QPlainTextEdit()
        self.texto_dm1.setReadOnly(True)
        cv.addWidget(self.texto_dm1)
        v.addWidget(caja, 2)
        return w

    # ---------------------------------------------------------------- acciones
    def _valores_normales(self) -> None:
        for f in self.filas:
            f.boton_barrido.setChecked(False)
            f.fijar(int(getattr(s.VALORES_NORMALES, f.atributo)))
        for atributo, c in self.casillas.items():
            c.setChecked(getattr(s.VALORES_NORMALES, atributo))

    def _cambiar_transmision(self, on: bool) -> None:
        if self.enlace:
            self.enlace.transmitiendo = on

    def _conectar_o_desconectar(self) -> None:
        if self.enlace:
            self._desconectar()
            return
        try:
            if self.demo.isChecked():
                self.simulador = TableroSimulado()
                bus = can.Bus(interface="virtual", channel=CANAL_DEMO)
            else:
                bus = can.Bus(interface="pcan", channel=self.canal.currentText(),
                              bitrate=int(self.bitrate.currentText()),
                              auto_reset=True)  # recupera solo el bus-off en vez de quedar mudo
        except Exception as e:  # noqa: BLE001
            if self.simulador:
                self.simulador.cerrar()
                self.simulador = None
            QMessageBox.critical(self, "No se pudo abrir el adaptador",
                                 f"{e}\n\n¿Está conectado el PCAN-USB y cerrado PCAN-View u otro programa?")
            return
        estado_inicial = getattr(bus, "status_string", lambda: "")() or ""
        if "BUSOFF" in estado_inicial.upper().replace("-", "").replace(" ", ""):
            QMessageBox.warning(
                self, "PCAN en bus-off",
                "El adaptador ya viene en estado bus-off (quedó así de una prueba anterior, por ejemplo "
                "a una velocidad distinta de la del tablero) y no podrá transmitir.\n\n"
                "Desconecte el PCAN-USB del USB unos segundos (o conéctelo una vez con PCAN-View) "
                "y vuelva a pulsar Conectar.")
        self.enlace = Enlace(bus, self.estado, self.mensajes, self.transmitir.isChecked())
        self._ultimo_conteo = (time.monotonic(), 0)
        self.boton_conectar.setText("Desconectar")
        for w in (self.canal, self.bitrate, self.demo):
            w.setEnabled(False)
        self.setWindowTitle("Banco tablero Freightliner M2 – J1939" + ("  [MODO DEMO]" if self.simulador else ""))

    def _desconectar(self) -> None:
        if self.enlace:
            self.enlace.cerrar()
            self.enlace = None
        if self.simulador:
            self.simulador.cerrar()
            self.simulador = None
        self.boton_conectar.setText("Conectar")
        for w in (self.canal, self.bitrate, self.demo):
            w.setEnabled(True)
        self.estado_barra.setText("Desconectado")
        self.odometro.setText("Odómetro: –")

    # ---------------------------------------------------------------- refresco
    def _refrescar(self) -> None:
        e = self.enlace
        if not e:
            return
        ahora = time.monotonic()
        t0, n0 = self._ultimo_conteo
        tasa = (e.enviadas - n0) / max(ahora - t0, 1e-3)
        self._ultimo_conteo = (ahora, e.enviadas)
        partes = [f"Enviadas: {e.enviadas} ({tasa:.0f}/s)", f"Recibidas del tablero: {e.recibidas}"]
        if self.simulador:
            partes.insert(0, "⚠ MODO DEMO: tablero SIMULADO, no se envía nada al PCAN")
        if e.errores_tx:
            partes.append(f"Errores de envío: {e.errores_tx} ({e.ultimo_error})")
        adaptador = e.estado_adaptador()
        if adaptador and "OK" not in adaptador.upper():
            partes.append(f"Adaptador: {adaptador}")
        if e.enviadas > 50 and e.recibidas == 0:
            partes.append("⚠ el tablero no transmite nada: revise alimentación/encendido, CAN-H/L invertidos y "
                          "resistencia de 120 Ω")
        self.estado_barra.setText("   |   ".join(partes))
        self._mostrar_odometro(e)
        self._refrescar_escucha(e)

    def _refrescar_escucha(self, e: Enlace) -> None:
        datos = sorted(e.instantanea().items(), key=lambda kv: (str(kv[0][0]), kv[0]))
        self.tabla_rx.setRowCount(len(datos))
        for i, (clave, est) in enumerate(datos):
            if clave[0] == "11b":
                celdas = [f"ID 0x{clave[1]:03X}", "11 bits", "-"]
            else:
                pgn, sa = clave
                celdas = [f"0x{pgn:04X} ({pgn})", s.nombre_pgn(pgn), f"0x{sa:02X} {s.NOMBRES_SA.get(sa, '')}"]
            dur = est.ultima - est.primera
            hz = f"{(est.cantidad - 1) / dur:.1f}" if dur > 0.2 else "-"
            celdas += [str(est.cantidad), hz, est.datos.hex(" ").upper()]
            for col, texto in enumerate(celdas):
                item = self.tabla_rx.item(i, col)
                if item is None:
                    item = QTableWidgetItem()
                    self.tabla_rx.setItem(i, col, item)
                item.setText(texto)

        lineas = []
        nombres_lamp = {0: "apagada", 1: "ENCENDIDA", 2: "reservado", 3: "n/d"}
        for sa, (t, dm1) in sorted(e.dm1.items()):
            edad = time.monotonic() - t
            origen = "TABLERO SIMULADO (demo)" if self.simulador and sa == SA_TABLERO else s.NOMBRES_SA.get(sa, "")
            lineas.append(f"SA 0x{sa:02X} {origen}  (hace {edad:.1f} s)  "
                          f"MIL {nombres_lamp[dm1.mil]}, Stop {nombres_lamp[dm1.stop]}, "
                          f"Check {nombres_lamp[dm1.check]}, Protect {nombres_lamp[dm1.protect]}")
            if not dm1.dtcs:
                lineas.append("    sin fallas activas")
            for spn, fmi, oc in dm1.dtcs:
                lineas.append(f"    SPN {spn}  FMI {fmi}  ocurrencias {oc}")
        texto = "\n".join(lineas) or "Todavía no se ha recibido ningún DM1."
        if self.texto_dm1.toPlainText() != texto:
            self.texto_dm1.setPlainText(texto)

    def closeEvent(self, evento) -> None:  # noqa: N802
        self._desconectar()
        super().closeEvent(evento)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--demo", action="store_true", help="bus virtual con tablero simulado (sin hardware)")
    args = p.parse_args()
    app = QApplication(sys.argv)
    v = Ventana(args.demo)
    v.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
