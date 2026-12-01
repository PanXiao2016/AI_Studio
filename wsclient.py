# -*- coding: utf-8 -*-
import socket, base64, os, json, struct

class WS:
    def __init__(self, host="127.0.0.1", port=8188, path="/ws?clientId=workbuddy"):
        self.s = socket.create_connection((host, port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(4096)
        self.s.settimeout(0.5)
        self.buf = b""
    def _recv(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk: raise ConnectionError("closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out
    def _send_frame(self, data, op):
        mask = os.urandom(4)
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        h = bytes([0x80 | op]); n = len(payload)
        if n < 126: h += bytes([0x80 | n])
        elif n < 65536: h += bytes([0x80 | 126]) + struct.pack(">H", n)
        else: h += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.s.sendall(h + mask + payload)
    def recv(self):
        """return text payload or None; raises socket.timeout when idle"""
        b1, b2 = self._recv(2)
        fin = b1 & 0x80; op = b1 & 0x0f
        ln = b2 & 0x7f
        if ln == 126: ln = struct.unpack(">H", self._recv(2))[0]
        elif ln == 127: ln = struct.unpack(">Q", self._recv(8))[0]
        data = self._recv(ln) if ln else b""
        if op == 0x8: raise ConnectionError("close")
        if op == 0x9:
            self._send_frame(data, 0xA); return None
        if op == 0xA: return None
        if op == 0x0 and not fin:
            while not fin:
                b1, b2 = self._recv(2); fin = b1 & 0x80
                ln = b2 & 0x7f
                if ln == 126: ln = struct.unpack(">H", self._recv(2))[0]
                elif ln == 127: ln = struct.unpack(">Q", self._recv(8))[0]
                data += self._recv(ln) if ln else b""
        return data
    def close(self):
        try: self._send_frame(b"", 0x8); self.s.close()
        except Exception: pass
