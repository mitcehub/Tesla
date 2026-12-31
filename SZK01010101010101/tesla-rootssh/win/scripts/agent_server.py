# -*- coding: utf-8 -*-
import os, time, threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOG = ROOT / 'agent_srv.log'
JOB = ROOT / 'job.txt'
RESD = ROOT / 'remote'
RESD.mkdir(parents=True, exist_ok=True)
if not JOB.exists():
    JOB.write_text('', encoding='utf-8')

_LOG_LOCK = threading.Lock()

def log(msg):
    with _LOG_LOCK:  # ThreadingHTTPServer：多线程并发写同一文件，必须串行
        with LOG.open('a', encoding='utf-8') as f:
            f.write(f"{datetime.now().strftime('%H:%M:%S')} {msg}\n")

class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def _ip(self):
        try:
            return self.client_address[0]
        except Exception:
            return '?'
    def _send(self, code, body=b'', ctype='text/plain'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        ip = self._ip()
        path = self.path.split('?', 1)[0]
        log(f'GET {self.path} <- {ip}')
        try:
            if path.startswith('/a.sh'):
                b = (ROOT / 'a.sh').read_bytes()
                self._send(200, b)
                log(f'  -> /a.sh {len(b)}B to {ip}')
            elif path.startswith('/fixip.sh'):
                fp = ROOT / 'fixip.sh'
                if not fp.exists():
                    msg = (f'fixip.sh 不存在：{fp}。先在界面点「一键制作 U 盘并启动 SSH」/「只启动 SSH 通道」'
                           f'（会用选定网卡 IP 生成 fixip.sh），或手动跑 make_fixip.py')
                    log('  -> 404 /fixip.sh ' + msg)
                    self._send(404, msg.encode('utf-8'))
                else:
                    b = fp.read_bytes()
                    self._send(200, b)
                    log(f'  -> /fixip.sh {len(b)}B to {ip}  (车机已拉到触发脚本)')
            elif path.startswith('/ping') or path.startswith('/health'):
                self._send(200, b'ok')
            else:
                self._send(404)
                log(f'  -> 404 {path} (来自 {ip})')
        except Exception as e:
            log(f'ERR GET {path} {e}')
            try: self._send(500, str(e).encode('utf-8'))
            except Exception: pass
    def do_POST(self):
        ip = self._ip()
        n = int(self.headers.get('Content-Length', '0') or 0)
        data = self.rfile.read(n) if n else b''
        path = self.path.split('?', 1)[0]
        if path.startswith('/poll'):
            j = ''
            try:
                if JOB.exists():
                    j = JOB.read_text(encoding='utf-8').strip()
                    if j:
                        JOB.write_text('', encoding='utf-8')
                        log(f'POLL <- {ip} -> JOB: ' + j)
            except Exception as e:
                log('ERR job ' + str(e))
            self._send(200, j.encode('utf-8'))
        elif path.startswith('/res'):
            f = RESD / f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:-3]}_res.txt"
            f.write_bytes(data)
            log(f'POST /res <- {ip} {len(data)}B saved={f.name}')
            self._send(200, b'ok')
        else:
            self._send(404)
            log(f'POST 404 {path} (来自 {ip})')
    def log_message(self, fmt, *args):
        pass

if __name__ == '__main__':
    log('READY port=8000 bind=0.0.0.0（等待车机来拉 fixip.sh）')
    try:
        ThreadingHTTPServer(('0.0.0.0', 8000), H).serve_forever()
    except Exception as e:
        log(f'FATAL 8000 端口启动失败：{e}（可能被占用/无权限）')
        raise