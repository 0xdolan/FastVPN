"""A stand-in for OpenVPN that speaks enough of the management protocol.

FAKE_OPENVPN_RECORD names a folder that receives what the process was given.
"""

import json
import os
import socket
import sys
from pathlib import Path

if "--version" in sys.argv:
    print("OpenVPN 2.7.0 fake")
    sys.exit(0)

record = Path(os.environ["FAKE_OPENVPN_RECORD"])
config = sys.stdin.read()
(record / "start.json").write_text(json.dumps({"argv": sys.argv, "config": config, "env": sorted(os.environ)}))
if "fail-to-start" in config:
    print("Options error: something is wrong")
    sys.exit(1)

path = sys.argv[sys.argv.index("--management") + 1]
server = socket.socket(socket.AF_UNIX)
server.bind(path)
server.listen(1)
if os.fork():
    os._exit(0)
os.setsid()
for fd in (0, 1, 2):
    os.dup2(os.open(os.devnull, os.O_RDWR), fd)

while True:
    client, _ = server.accept()

    def say(line: str) -> None:
        client.sendall(f"{line}\r\n".encode())

    say(">INFO:OpenVPN Management Interface Version 5")
    answers = {}
    for line in client.makefile("r"):
        line = line.rstrip("\r\n")
        if line == "pid":
            say(f"SUCCESS: pid={os.getpid()}")
        elif line == "hold release":
            say("SUCCESS: hold release succeeded")
            say(">PASSWORD:Need 'Auth' username/password")
        elif line.startswith(("username ", "password ")):
            kind, _, value = line.partition(' "Auth" ')
            answers[kind] = value
            say("SUCCESS: ok")
            if len(answers) == 2:
                (record / "login.json").write_text(json.dumps(answers))
                say(f">LOG:1,D,MANAGEMENT: CMD '{line}'")
                if "reject" in value:
                    say(">PASSWORD:Verification Failed: 'Auth'")
                    say(">STATE:1,EXITING,auth-failure,,,,,")
                    os.unlink(path)
                    os._exit(0)
                say(">STATE:1,CONNECTED,SUCCESS,10.8.0.2,192.0.2.1,443,,")
                say(">BYTECOUNT:2048,1024")
        elif line == "signal SIGTERM":
            say("SUCCESS: signal SIGTERM thrown")
            say(">STATE:1,EXITING,SIGTERM,,,,,")
            os.unlink(path)
            os._exit(0)
        else:
            say("SUCCESS: ok")
