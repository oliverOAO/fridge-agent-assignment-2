"""Forward only the course app's Ollama requests from the WSL adapter."""

import argparse
import http.client
import subprocess
import sys
from ipaddress import IPv4Address
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def request_local_model(method, path, data):
    upstream = http.client.HTTPConnection('127.0.0.1', 11434, timeout=65)
    try:
        upstream.request(method, path, body=data, headers={'Content-Type': 'application/json'})
        response = upstream.getresponse()
        return response.status, response.read()
    finally:
        upstream.close()


class Relay(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in ('/api/version', '/api/tags'):
            self.send_error(404)
            return
        self.forward()

    def do_POST(self):
        if self.path != '/api/chat':
            self.send_error(404)
            return
        self.forward()

    def forward(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            self.send_error(400)
            return
        if not 0 <= length <= 1_000_000:
            self.send_error(413)
            return
        data = self.rfile.read(length)
        try:
            status, data = self.server.request_model(self.command, self.path, data)
        except (OSError, http.client.HTTPException, subprocess.SubprocessError, ValueError):
            self.send_error(502)
            return
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('wsl_gateway', type=IPv4Address, nargs='?', default=IPv4Address('127.0.0.1'))
    parser.add_argument('--windows-python', help='From WSL, call this Windows python.exe over stdin/stdout')
    parser.add_argument('--bridge-request', nargs=2, metavar=('METHOD', 'PATH'), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.bridge_request:
        method, path = args.bridge_request
        if (method, path) not in {('GET', '/api/tags'), ('GET', '/api/version'), ('POST', '/api/chat')}:
            parser.error('Unsupported model endpoint')
        status, data = request_local_model(method, path, sys.stdin.buffer.read(1_000_001))
        sys.stdout.buffer.write(f'{status}\n'.encode('ascii') + data)
        return
    if args.wsl_gateway.is_unspecified or not args.wsl_gateway.is_private:
        parser.error('Bind to a verified private adapter or the local loopback address.')
    if args.windows_python:
        if not args.wsl_gateway.is_loopback:
            parser.error('The Windows process bridge must bind to WSL loopback.')
        script = subprocess.check_output(['wslpath', '-w', __file__], text=True).strip()

        def bridge(method, path, data):
            child = subprocess.run([args.windows_python, script, '--bridge-request', method, path], input=data,
                                   capture_output=True, timeout=70, check=True)
            status, response = child.stdout.split(b'\n', 1)
            return int(status), response

        request_model = bridge
    else:
        request_model = request_local_model
    with ThreadingHTTPServer((str(args.wsl_gateway), 11435), Relay) as server:
        server.request_model = request_model
        server.serve_forever()


if __name__ == '__main__':
    main()
