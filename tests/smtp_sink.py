"""A tiny local SMTP receiver for tests (no network, no third-party code).
Speaks just enough SMTP for smtplib: EHLO/HELO, MAIL, RCPT, DATA, RSET,
NOOP, QUIT.  `down = True` makes it drop every connection (mail server
unreachable); `messages` holds (to, raw text) of what it accepted."""
import socketserver
import threading


class _Handler(socketserver.StreamRequestHandler):
    def line(self, text):
        self.wfile.write((text + "\r\n").encode())

    def handle(self):
        sink = self.server.sink
        if sink.down:
            return                                  # connection dropped
        self.line("220 sink ready")
        rcpt, data_mode, buf = [], False, []
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            text = raw.decode("utf-8", "replace").rstrip("\r\n")
            if data_mode:
                if text == ".":
                    data_mode = False
                    with sink.lock:
                        for to in rcpt:
                            sink.messages.append((to, "\n".join(buf)))
                    rcpt, buf = [], []
                    self.line("250 queued")
                else:
                    buf.append(text[1:] if text.startswith("..") else text)
                continue
            cmd = text[:4].upper()
            if cmd in ("EHLO", "HELO"):
                self.line("250 sink")
            elif cmd == "MAIL":
                self.line("250 ok")
            elif cmd == "RCPT":
                addr = text.split(":", 1)[1].strip().strip("<>")
                if addr in sink.refuse:
                    self.line("550 no such user")
                else:
                    rcpt.append(addr)
                    self.line("250 ok")
            elif cmd == "DATA":
                data_mode = True
                self.line("354 go on")
            elif cmd in ("RSET", "NOOP"):
                self.line("250 ok")
            elif cmd == "QUIT":
                self.line("221 bye")
                return
            else:
                self.line("502 not here")


class SmtpSink:
    def __init__(self):
        self.messages, self.down, self.refuse = [], False, set()
        self.lock = threading.Lock()
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0),
                                                      _Handler)
        self.server.daemon_threads = True
        self.server.sink = self
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()

    def to(self, addr):
        return [m for a, m in self.messages if a == addr]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
