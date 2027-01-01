"""GlassPad USB receiver for a-Shell on iPad. Local sockets only."""
import os
import queue
import select
import socket
import struct
import sys
import threading
import time

URL = "http://127.0.0.1:8130/"
requests = queue.Queue(32)
pending = {}
lock = threading.Lock()
connected = threading.Event()
sequence = 0


def read_exact(s, n):
    data = bytearray()
    while len(data) < n:
        part = s.recv(n - len(data))
        if not part:
            raise EOFError
        data.extend(part)
    return bytes(data)


def browser(client):
    """Match one local browser connection to a dedicated USB stream."""
    global sequence
    with lock:
        sequence += 1
        tag = struct.pack("!I", sequence)
        reply = pending[tag] = queue.Queue(1)
    try:
        requests.put_nowait(tag)
        usb = reply.get(timeout=9)
    except (queue.Full, queue.Empty):
        client.sendall(b"HTTP/1.1 503 Unavailable\r\nConnection: close\r\nContent-Type: text/html\r\n\r\n<meta http-equiv=refresh content=2>Waiting for GlassPad USB...")
        return
    finally:
        with lock:
            pending.pop(tag, None)
    with usb:
        usb.settimeout(15)
        client.settimeout(15)
        while True:
            for src in select.select([client, usb], [], [], 30)[0]:
                block = src.recv(65536)
                if not block:
                    return
                (usb if src is client else client).sendall(block)


def handle(s, is_usb):
    handed_off = False
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if not is_usb:
            browser(s)
            return
        s.settimeout(6)
        if read_exact(s, 4) != b"GP01":
            return
        tag = read_exact(s, 4)
        if tag != bytes(4):
            with lock:
                reply = pending.get(tag)
                if reply is not None:
                    reply.put_nowait(s)
                    handed_off = True
            return
        s.sendall(b"OK")
        connected.set()
        print("USB connected  " + URL, flush=True)
        while True:
            try:
                tag = requests.get(timeout=1)
            except queue.Empty:
                tag = bytes(4)
            try:
                s.sendall(tag)
                if read_exact(s, 1) != b"P":
                    raise EOFError
                s.sendall(b"Q")
            except (EOFError, OSError):
                # An old control socket may still be waiting on the queue at reconnect.
                with lock:
                    if tag in pending and pending[tag].empty():
                        requests.put_nowait(tag)
                raise
    except (OSError, EOFError, queue.Full):
        pass
    finally:
        if not handed_off:
            s.close()


def listen(port, is_usb):
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", port))
    listener.listen(32)
    def run():
        while True:
            s, _ = listener.accept()
            threading.Thread(target=handle, args=(s, is_usb), daemon=True).start()
    threading.Thread(target=run, daemon=True).start()


if __name__ == "__main__":
    listen(48130, True)
    listen(8130, False)
    print("GlassPad | Waiting for USB ...", flush=True)
    try:
        while not connected.wait(1):
            pass
        if "--manual" not in sys.argv:
            os.system("internalbrowser " + URL)
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Closed")
