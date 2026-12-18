"""Client for the central database daemon (python/lean/dbd.py).

The cleanup, rewrite and opening-sentence tools (cleanup.py, negatives.py, whatitdoes.py) call `call(tool, op, *args)`: when the daemon is running
(python/lean/dbd.sock exists and answers) the request goes to it, so one process does every claim and every database write; otherwise `call` raises
Unavailable and the tool runs the operation itself, as it did before the daemon existed.
"""
import json
import socket
import sys
from pathlib import Path

SOCK = Path(__file__).resolve().parent / 'dbd.sock'


class Unavailable(Exception):
    pass


def call(tool, op, *args, timeout=900):
    if not SOCK.exists():
        raise Unavailable('no daemon')
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(str(SOCK))
    except OSError as error:
        s.close()
        raise Unavailable(str(error))
    try:
        s.sendall((json.dumps({'tool': tool, 'op': op, 'args': list(args)}) + '\n').encode())
        buf = b''
        while not buf.endswith(b'\n'):
            chunk = s.recv(1 << 16)
            if not chunk:
                break
            buf += chunk
    finally:
        s.close()
    if not buf:
        raise Unavailable('daemon closed the connection')
    reply = json.loads(buf)
    if reply.get('warning'):
        print(reply['warning'], file=sys.stderr, flush=True)       # the daemon's random nag (dbd.py green_warning)
    if 'error' in reply:
        raise RuntimeError(reply['error'])
    return reply['result']
