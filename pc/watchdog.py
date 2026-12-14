"""Keep the panel available while the Windows user is logged in."""
import socket
import subprocess
import sys
import time
from pathlib import Path


def supervise():
    with socket.socket() as guard:
        guard.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            guard.bind(('127.0.0.1', 18765))
        except OSError:
            return
        script=Path(__file__).with_name('engine.py')
        while True:
            try:
                with socket.create_connection(('127.0.0.1',8765),timeout=3):
                    pass
            except OSError:
                try:
                    subprocess.run([sys.executable,'-B',str(script)],cwd=script.parent,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
                except OSError:
                    pass
            time.sleep(30)


if __name__=='__main__':
    supervise()
