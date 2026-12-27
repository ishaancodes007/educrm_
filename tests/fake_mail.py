"""A mail server for tests, on this computer only: just enough SMTP and IMAP."""
import base64
import re
import socketserver
import threading


class FakeMail:
    def __init__(self):
        self.password, self.sent, self.inbox = "app-password", [], []  # inbox: raw bytes
        self.refuse_address, self.validity = False, 7
        outer = self

        class Smtp(socketserver.StreamRequestHandler):
            def handle(self):
                self.say("220 fake")
                to, authed = [], False
                while line := self.rfile.readline().decode().strip():
                    verb = line.split()[0].upper()
                    if verb == "EHLO":
                        self.say("250-fake\r\n250 AUTH PLAIN")
                    elif verb == "AUTH":
                        given = base64.b64decode(line.split()[2]).decode().split("\0")[2]
                        authed = given == outer.password
                        self.say("235 ok" if authed else "535 no")
                    elif verb == "RCPT":
                        to.append(re.search(r"<(.+)>", line)[1])
                        self.say("550 no such address" if outer.refuse_address else "250 ok")
                    elif verb == "DATA":
                        self.say("354 go on")
                        data = b""
                        while not data.endswith(b"\r\n.\r\n"):
                            data += self.rfile.readline()
                        outer.sent.append((to, data[:-3].replace(b"\r\n..", b"\r\n.")))
                        self.say("250 ok")
                    elif verb == "QUIT":
                        return self.say("221 bye")
                    else:
                        self.say("250 ok")

            def say(self, text):
                self.wfile.write(text.encode() + b"\r\n")

        class Imap(socketserver.StreamRequestHandler):
            def handle(self):
                self.say("* OK fake")
                while line := self.rfile.readline().decode().strip():
                    tag, verb, *rest = line.split()
                    if verb == "CAPABILITY":
                        self.say("* CAPABILITY IMAP4REV1")
                    elif verb == "LOGIN" and rest[1].strip('"') != outer.password:
                        self.say(f"{tag} NO wrong")
                        continue
                    elif verb == "EXAMINE":
                        self.say(f"* {len(outer.inbox)} EXISTS")
                        self.say(f"* OK [UIDVALIDITY {outer.validity}] ok")
                        self.say(f"* OK [UIDNEXT {len(outer.inbox) + 1}] ok")
                    elif verb == "UID" and rest[0].upper() == "SEARCH":
                        start = int(re.search(r"(\d+):", line)[1])
                        found = [n for n in range(1, len(outer.inbox) + 1) if n >= start]
                        self.say("* SEARCH " + " ".join(map(str, found or [len(outer.inbox)])))
                    elif verb == "UID":
                        raw = outer.inbox[int(rest[1]) - 1]
                        self.say(f"* {rest[1]} FETCH (UID {rest[1]} BODY[]<0> {{{len(raw)}}}")
                        self.wfile.write(raw)
                        self.say(")")
                    self.say(f"{tag} OK done")

            say = Smtp.say

        self.servers = []
        for handler in (Smtp, Imap):
            server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
            server.daemon_threads = True
            threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
            self.servers.append(server)
        self.smtp_port, self.imap_port = (s.server_address[1] for s in self.servers)

    def close(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()
