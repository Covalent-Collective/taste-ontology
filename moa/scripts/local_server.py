#!/usr/bin/env python3
"""Manage a login-session launchd service, independent of terminal/tool lifetime."""
import argparse
import os
from pathlib import Path
from html import escape
import subprocess
import sys
import socket

ROOT = Path(__file__).resolve().parents[1]
LABEL = 'local.reels-review.server'
DOMAIN = f'gui/{os.getuid()}'
TARGET = f'{DOMAIN}/{LABEL}'
PLIST = ROOT / 'data' / 'local-server.plist'


def run(*args):
    return subprocess.run(['launchctl', *args], text=True, capture_output=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'stop', 'status'])
    args = parser.parse_args()
    if args.action == 'start':
        if run('print', TARGET).returncode:
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    probe.bind(('127.0.0.1', 43891))
                except OSError:
                    sys.exit('Port 43891 is already in use. Keep the existing server or stop it explicitly first.')
            PLIST.parent.mkdir(exist_ok=True)
            config = {
                'Label': LABEL,
                'ProgramArguments': [sys.executable, str(ROOT / 'server.py'), '--port', '43891'],
                'WorkingDirectory': str(ROOT),
                'RunAtLoad': True,
                'KeepAlive': True,
                'ThrottleInterval': 5,
                'StandardOutPath': str(ROOT / 'server.log'),
                'StandardErrorPath': str(ROOT / 'server.log'),
                'EnvironmentVariables': {'PATH': '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'},
            }
            def value_xml(value):
                if isinstance(value, bool):
                    return '<true/>' if value else '<false/>'
                if isinstance(value, int):
                    return f'<integer>{value}</integer>'
                if isinstance(value, list):
                    return '<array>' + ''.join(value_xml(v) for v in value) + '</array>'
                if isinstance(value, dict):
                    return '<dict>' + ''.join(f'<key>{escape(k)}</key>{value_xml(v)}' for k, v in value.items()) + '</dict>'
                return f'<string>{escape(value)}</string>'
            PLIST.write_text('<?xml version="1.0" encoding="UTF-8"?><plist version="1.0">' + value_xml(config) + '</plist>')
            result = run('bootstrap', DOMAIN, str(PLIST))
            if result.returncode:
                sys.exit(result.stderr.strip() or 'Could not start local server.')
        print('Reel Studio: http://localhost:43891/ (managed by launchd for this login session)')
    elif args.action == 'stop':
        result = run('bootout', TARGET)
        if result.returncode:
            sys.exit(result.stderr.strip() or 'Local server is not loaded.')
        print('Local server stopped. Project data is unchanged.')
    else:
        result = run('print', TARGET)
        print(result.stdout or result.stderr, end='')
        sys.exit(result.returncode)


if __name__ == '__main__':
    main()
