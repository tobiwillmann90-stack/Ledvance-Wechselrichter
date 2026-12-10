"""Schlanker asynchroner Modbus-Client: Modbus TCP, RTU über TCP (Waveshare-Gateway, Modbus-Proxy) oder seriell.

Seriell (USB-RS485-Stick, /dev/ttyUSB0, /dev/serial/by-id/…) wird direkt über termios angesprochen (8N1).

Bewusst ohne pymodbus. Alle Zugriffe laufen über ein Lock, damit sich Anfragen nie überschneiden.
Funktionscodes: 03 (Holding), 04 (Input), 06 und 16 (Schreiben).
"""

from __future__ import annotations

import asyncio
import glob
import logging
import os
import struct

_LOGGER = logging.getLogger(__name__)

PROTO_TCP = "tcp"
PROTO_RTU_OVER_TCP = "rtuovertcp"
PROTO_SERIAL = "rtuserial"
GAP = 0.03          # s Pause nach jeder Anfrage (Netzwerk)
GAP_SERIAL = 0.1    # s Pause nach jeder Anfrage (USB-Stick)
BAUDRATES = [2400, 4800, 9600, 19200, 38400, 57600, 115200]
DEFAULT_BAUDRATE = 9600
DRAIN_MAX = 0.5     # s: höchstens so lange Reste verwerfen – kommt länger ununterbrochen etwas, stimmt etwas nicht
FREMD_MAX = 8       # Antworten mit falscher Transaktionsnummer, die höchstens übersprungen werden


class ModbusError(Exception):
    """Fehler bei der Kommunikation."""


def serial_ports() -> list[str]:
    """Vorhandene serielle Schnittstellen, stabile Namen (/dev/serial/by-id) zuerst. Blockiert kurz (Executor)."""
    by_id = sorted(glob.glob("/dev/serial/by-id/*"))
    linked = {os.path.realpath(p) for p in by_id}
    raw = sorted(p for pat in ("/dev/ttyUSB*", "/dev/ttyACM*", "/dev/ttyAMA*", "/dev/ttyS[0-9]*",
                               "/dev/cu.usbserial*", "/dev/cu.usbmodem*")
                 for p in glob.glob(pat) if os.path.realpath(p) not in linked)
    return by_id + raw


class _SerialPort:
    """Serielle Schnittstelle als (StreamReader, Writer) – Writer mit write/drain/close wie asyncio.StreamWriter."""

    def __init__(self, fd: int, reader: asyncio.StreamReader, loop: asyncio.AbstractEventLoop) -> None:
        self._fd, self._reader, self._loop = fd, reader, loop
        self._buf = bytearray()
        self._closing = False
        loop.add_reader(fd, self._on_readable)

    @classmethod
    def open(cls, device: str, baudrate: int) -> tuple[asyncio.StreamReader, "_SerialPort"]:
        import fcntl
        import termios

        speed = getattr(termios, f"B{baudrate}", None)
        if speed is None:
            raise ModbusError(f"Baudrate {baudrate} wird nicht unterstützt")
        fd = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # kein zweites Programm auf demselben Bus
            except OSError as err:
                raise ModbusError(f"{device} ist von einem anderen Programm belegt") from err
            attrs = termios.tcgetattr(fd)
            attrs[0] = 0  # iflag: roh, kein XON/XOFF, keine CR/NL-Umsetzung
            attrs[1] = 0  # oflag: roh
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL  # 8N1, keine Modemleitungen
            attrs[3] = 0  # lflag: kein Echo, nicht kanonisch
            attrs[4] = attrs[5] = speed
            attrs[6][termios.VMIN] = 0
            attrs[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            termios.tcflush(fd, termios.TCIOFLUSH)
        except BaseException:
            os.close(fd)
            raise
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(loop=loop)
        return reader, cls(fd, reader, loop)

    def _on_readable(self) -> None:
        try:
            data = os.read(self._fd, 512)
        except BlockingIOError:
            return
        except OSError as err:  # z. B. Stick abgezogen
            self._reader.set_exception(ModbusError(f"Serielle Schnittstelle: {err!r}"))
            self.close()
            return
        if data:
            self._reader.feed_data(data)

    def _flush(self) -> None:
        while self._buf:
            try:
                n = os.write(self._fd, self._buf)
            except BlockingIOError:
                return
            del self._buf[:n]

    def write(self, data: bytes) -> None:
        if self._closing:
            raise ModbusError("Serielle Schnittstelle geschlossen")
        self._buf += data
        self._flush()

    async def drain(self) -> None:
        while self._buf:
            if self._closing:
                raise ModbusError("Serielle Schnittstelle geschlossen")
            fut = self._loop.create_future()
            self._loop.add_writer(self._fd, lambda: fut.done() or fut.set_result(None))
            try:
                await fut
            finally:
                self._loop.remove_writer(self._fd)
            self._flush()

    def is_closing(self) -> bool:
        return self._closing

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._loop.remove_reader(self._fd)
        self._loop.remove_writer(self._fd)
        try:
            os.close(self._fd)  # gibt auch den flock frei
        except OSError:
            pass

    async def wait_closed(self) -> None:
        return None


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


class SolisModbus:
    def __init__(self, host: str, port: int, slave: int, protocol: str = PROTO_TCP, timeout: float = 3.0,
                 baudrate: int = DEFAULT_BAUDRATE) -> None:
        """host = IP des Gateways bzw. bei PROTO_SERIAL der Gerätepfad (port wird dann nicht benutzt)."""
        self.host, self.port, self.slave, self.protocol = host, int(port or 0), int(slave), protocol
        self.timeout = timeout
        self.baudrate = int(baudrate)
        self._gap = GAP_SERIAL if protocol == PROTO_SERIAL else GAP
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | _SerialPort | None = None
        self._lock = asyncio.Lock()
        self._tid = 0

    async def _connect(self) -> None:
        if self._writer is not None and not self._writer.is_closing():
            return
        if self.protocol == PROTO_SERIAL:
            try:
                self._reader, self._writer = _SerialPort.open(self.host, self.baudrate)
            except OSError as err:
                raise ModbusError(f"{self.host} lässt sich nicht öffnen: {err.strerror or err!r}") from err
            return
        self._reader, self._writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), self.timeout)

    async def close(self) -> None:
        """Verbindung sofort abbauen (TCP: abort statt sanftem Schließen) – darf nie hängen bleiben."""
        w, self._writer, self._reader = self._writer, None, None
        if w is not None:
            tr = getattr(w, "transport", None)
            if tr is not None:
                tr.abort()  # RST: Gateway gibt den Platz sofort frei, nichts wartet auf ausstehende Daten
            else:
                w.close()
            try:
                await asyncio.wait_for(w.wait_closed(), 1.0)
            except Exception:  # noqa: BLE001
                pass

    async def _drain_input(self) -> None:
        """Reste einer abgebrochenen Antwort verwerfen – begrenzt, falls das Gateway ununterbrochen sendet."""
        assert self._reader is not None
        loop = asyncio.get_running_loop()
        ende, n = loop.time() + DRAIN_MAX, 0
        while True:
            rest = ende - loop.time()
            if rest <= 0:
                raise ModbusError(f"Gateway sendet ununterbrochen Daten ({n} Byte in {DRAIN_MAX:g} s verworfen)")
            try:
                data = await asyncio.wait_for(self._reader.read(512), min(0.02, rest))
            except asyncio.TimeoutError:
                if n:
                    _LOGGER.debug("%s Byte Reste verworfen", n)
                return
            if not data:
                raise ModbusError("Verbindung geschlossen")
            n += len(data)
            _LOGGER.debug("verworfen %s", data.hex(" "))

    async def _transact(self, pdu: bytes) -> bytes:
        """PDU senden, Antwort-PDU (ab Funktionscode) zurückgeben."""
        await self._connect()
        assert self._reader is not None and self._writer is not None
        await self._drain_input()
        fc = pdu[0]
        if self.protocol == PROTO_TCP:
            self._tid = (self._tid + 1) & 0xFFFF
            frame = struct.pack(">HHHB", self._tid, 0, len(pdu) + 1, self.slave) + pdu
            _LOGGER.debug("TX %s", frame.hex(" "))
            self._writer.write(frame)
            await self._writer.drain()
            fremd = 0
            while True:
                head = await asyncio.wait_for(self._reader.readexactly(7), self.timeout)
                tid, _pid, length, _unit = struct.unpack(">HHHB", head)
                body = await asyncio.wait_for(self._reader.readexactly(length - 1), self.timeout)
                _LOGGER.debug("RX %s", (head + body).hex(" "))
                if tid == self._tid:
                    break  # ältere, verspätete Antworten überspringen
                fremd += 1
                if fremd > FREMD_MAX:
                    raise ModbusError(f"{fremd} fremde Antworten (Transaktionsnummer passt nicht)")
            resp = body
        else:
            frame = bytes([self.slave]) + pdu
            frame += struct.pack("<H", crc16(frame))
            _LOGGER.debug("TX %s", frame.hex(" "))
            self._writer.write(frame)
            await self._writer.drain()
            head = await asyncio.wait_for(self._read_rtu_head(fc), self.timeout)
            if head[1] & 0x80:
                rest = await asyncio.wait_for(self._reader.readexactly(2), self.timeout)
                full = head + rest
            elif head[1] in (3, 4):
                rest = await asyncio.wait_for(self._reader.readexactly(head[2] + 2), self.timeout)
                full = head + rest
            else:
                rest = await asyncio.wait_for(self._reader.readexactly(5), self.timeout)
                full = head + rest
            _LOGGER.debug("RX %s", full.hex(" "))
            if crc16(full[:-2]) != struct.unpack("<H", full[-2:])[0]:
                raise ModbusError("CRC-Fehler")
            resp = full[1:-2]
        if resp[0] == (fc | 0x80):
            raise ModbusError(f"Modbus-Fehlercode {resp[1]}")
        if resp[0] != fc:
            raise ModbusError(f"Unerwarteter Funktionscode {resp[0]}")
        return resp

    async def _read_rtu_head(self, fc: int) -> bytes:
        """Adresse, Funktionscode, drittes Byte – Störbytes davor überspringen."""
        assert self._reader is not None
        ok_fc = (fc, fc | 0x80)
        buf = bytearray(await self._reader.readexactly(2))
        skipped = 0
        while not (buf[0] == self.slave and buf[1] in ok_fc):
            buf.pop(0)
            skipped += 1
            if skipped > 32:
                raise ModbusError("Kein gültiger Antwortanfang")
            buf += await self._reader.readexactly(1)
        return bytes(buf) + await self._reader.readexactly(1)

    async def _call(self, pdu: bytes, what: str) -> bytes:
        async with self._lock:
            try:
                # Gesamtzeitlimit: keine Schleife (Reste, fremde Antworten, Senden) darf länger dauern
                return await asyncio.wait_for(self._transact(pdu), 2 * self.timeout + 2)
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, ModbusError, struct.error) as err:
                await self.close()
                raise ModbusError(f"{what}: {err!r}") from err
            finally:
                await asyncio.sleep(self._gap)

    async def _read(self, fc: int, address: int, count: int) -> list[int]:
        resp = await self._call(struct.pack(">BHH", fc, address, count), f"Lesen {address}+{count}")
        n = resp[1]
        if n != 2 * count or len(resp) < 2 + n:
            raise ModbusError(f"Lesen {address}+{count}: Länge {n}")
        return list(struct.unpack(f">{count}H", resp[2:2 + n]))

    async def read_input(self, address: int, count: int) -> list[int]:
        return await self._read(4, address, count)

    async def read_holding(self, address: int, count: int) -> list[int]:
        return await self._read(3, address, count)

    async def write_register(self, address: int, value: int) -> None:
        await self._call(struct.pack(">BHH", 6, address, value & 0xFFFF), f"Schreiben {address}={value}")
