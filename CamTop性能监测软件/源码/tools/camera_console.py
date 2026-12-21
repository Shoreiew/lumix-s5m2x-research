#!/usr/bin/env python3
"""Read-only serial helper: send one shell frame using CamTop's CTB/CTE marker protocol.
Usage: camera_console.py <port> --body '<shell command>' [--timeout 20] [--out file]
No camera memory writes; only reads serial output. Ensure CamTop is not connected."""
import argparse, fcntl, os, select, sys, termios, time

def run(port, body, timeout):
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            fcntl.ioctl(fd, termios.TIOCEXCL)
        except Exception:
            pass
        old = termios.tcgetattr(fd)
        raw = termios.tcgetattr(fd)
        # cfmakeraw-equivalent
        raw[0] &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP | termios.INLCR | termios.IGNCR | termios.ICRNL | termios.IXON)
        raw[1] &= ~termios.OPOST
        raw[2] &= ~(termios.CSIZE | termios.PARENB)
        raw[2] |= termios.CS8
        raw[3] &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG | termios.IEXTEN)
        raw[6][termios.VMIN] = 1
        raw[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, raw)
        key = '%x' % (int.from_bytes(os.urandom(8), 'big') or 1)
        # Split marker literal so shell echo cannot match a frame (same as Console.runFrame).
        cmd = "echo; echo CT'B'%s; %s; echo CT'E'%s\r" % (key, body, key)
        os.write(fd, cmd.encode())
        data = bytearray()
        deadline = time.time() + timeout
        start = end = None
        while time.time() < deadline:
            r, _, _ = select.select([fd], [], [], 0.1)
            if not r:
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                raise RuntimeError('serial EOF/disconnected')
            data += chunk
            text = data.decode('utf-8', 'replace').replace('\r', '')
            lines = text.split('\n')[:-1]
            if 'CTB' + key in lines:
                start = lines.index('CTB' + key)
            if 'CTE' + key in lines:
                end = lines.index('CTE' + key)
            if start is not None and end is not None and end > start:
                return lines[start + 1:end], bytes(data)
        raise TimeoutError('timeout: no CTE marker (got %d bytes)' % len(data))
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSANOW, old)
        except Exception:
            pass
        os.close(fd)

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('port'); ap.add_argument('--body', required=True)
    ap.add_argument('--timeout', type=float, default=20.0); ap.add_argument('--out', default=None)
    a = ap.parse_args()
    try:
        lines, raw = run(a.port, a.body, a.timeout)
    except Exception as e:
        print('ERROR:', e, file=sys.stderr); sys.exit(1)
    if a.out:
        open(a.out, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))
