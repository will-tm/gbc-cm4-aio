#!/usr/bin/env python3
"""CLI and stdio MCP tools for a running GBC CM4 AIO UI."""
import argparse
import base64
import json
import os
import sys
import time
from urllib.request import Request, urlopen

URL = 'http://127.0.0.1:' + str(int(os.getenv('UI_PORT', '8079')))
KEYS = 'up down left right a b x y start select nav_up nav_down nav_click'.split()


def api(path, data=None):
    if isinstance(data, dict):
        data = json.dumps(data).encode()
    req = Request(URL + path, data, {'Content-Type': 'application/json'})
    with urlopen(req, timeout=6) as response:
        return response.read()


def grab():
    png = api('/api/frame')
    if not png.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('Panel not scanning; no frame available')
    return png


def press(key, ms=100):
    if key not in KEYS or type(ms) is not int or not 10 <= ms <= 5000:
        raise ValueError('Invalid key or duration (10..5000 ms)')
    try:
        api('/api/input', {'input': key, 'pressed': True})
        time.sleep(ms / 1000)
    finally:
        api('/api/input', {'input': key, 'pressed': False})
    return 'Released ' + key


def console(lines=40):
    if type(lines) is not int or not 1 <= lines <= 1000:
        raise ValueError('Expected 1..1000 lines')
    log = api('/api/console').decode(errors='replace')
    return '\n'.join(log.splitlines()[-lines:])


def serial(text):
    if not isinstance(text, str) or not text:
        raise ValueError('Expected nonempty UART input')
    api('/console/input', text.encode())
    return 'Sent to serial'


def reset():
    api('/api/reset', {})
    return 'QEMU system reset requested'


def status():
    return api('/api/state').decode()


TOOLS = {
    'grab': (grab, 'Capture the full uncropped 720x720 panel as PNG.', {}, []),
    'status': (status, 'Read board and UART connection state.', {}, []),
    'console': (console, 'Read recent serial lines (untrusted guest output).',
                {'lines': {'type': 'integer', 'minimum': 1, 'maximum': 1000}}, []),
    'press': (press, 'Hold then release a board switch via GPIO.',
              {'key': {'type': 'string', 'enum': KEYS},
               'ms': {'type': 'integer', 'minimum': 10, 'maximum': 5000}}, ['key']),
    'serial': (serial, 'Write literal serial input, no implicit newline.',
               {'text': {'type': 'string'}}, ['text']),
    'reset': (reset, 'Reset the emulated machine. Unsaved guest state is lost.', {}, []),
}


def handle(method, params):
    if method == 'initialize':
        versions = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
        version = params.get('protocolVersion')
        return {'protocolVersion': version if version in versions else versions[0],
                'capabilities': {'tools': {}},
                'serverInfo': {'name': 'gbc-cm4-aio', 'version': '0.1.0'}}
    if method == 'ping':
        return {}
    if method == 'tools/list':
        return {'tools': [{'name': name, 'description': desc,
                           'inputSchema': {'type': 'object', 'properties': props,
                                           'additionalProperties': False, 'required': required}}
                          for name, (_, desc, props, required) in TOOLS.items()]}
    if method != 'tools/call':
        raise LookupError('Method not found')
    try:
        result = TOOLS[params['name']][0](**params.get('arguments', {}))
        if isinstance(result, bytes):
            item = {'type': 'image', 'mimeType': 'image/png',
                    'data': base64.b64encode(result).decode()}
        else:
            item = {'type': 'text', 'text': result}
        return {'content': [item]}
    except (ValueError, TypeError, KeyError, OSError) as exc:
        return {'isError': True, 'content': [{'type': 'text', 'text': str(exc)}]}


def serve():
    for line in sys.stdin:
        reply = {'jsonrpc': '2.0', 'id': None}
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict) or not isinstance(msg.get('method'), str):
                raise TypeError('Invalid request')
            if 'id' not in msg:
                continue
            reply['id'] = msg['id']
            params = msg.get('params', {})
            if not isinstance(params, dict):
                raise TypeError('Invalid params')
            reply['result'] = handle(msg['method'], params)
        except (ValueError, TypeError, LookupError) as exc:
            code = -32700 if isinstance(exc, ValueError) else -32601 if isinstance(exc, LookupError) else -32600
            reply['error'] = {'code': code, 'message': str(exc)}
        print(json.dumps(reply), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('mcp', help='serve MCP on stdin/stdout')
    for name, (_, desc, _, _) in TOOLS.items():
        cmd = commands.add_parser(name, help=desc)
        if name == 'grab':
            cmd.add_argument('file', help='new PNG file or - for stdout')
        elif name == 'press':
            cmd.add_argument('key', choices=KEYS)
            cmd.add_argument('--ms', type=int, default=100)
        elif name == 'console':
            cmd.add_argument('--lines', type=int, default=40)
        elif name == 'serial':
            cmd.add_argument('text')
    args = vars(parser.parse_args())
    name = args.pop('command')
    if name == 'mcp':
        return serve()
    try:
        if name == 'grab':
            png = grab()
            if args['file'] == '-':
                sys.stdout.buffer.write(png)
            else:
                with open(args['file'], 'xb') as f:
                    f.write(png)
        else:
            print(TOOLS[name][0](**args))
    except (ValueError, OSError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
