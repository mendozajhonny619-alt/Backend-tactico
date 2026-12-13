"""Run the V3 acceptance suite in isolated DEMO state with networking blocked.

The optional JSON report records the exact test pattern and outcomes. It does
not claim predictive calibration or a LIVE installation. Local .env is skipped
by JE_OFFLINE_TEST and application databases use a temporary JE_DATA_DIR.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class OfflineIsolation:
    def __init__(self, data_directory):
        self.data_directory = Path(data_directory)
        self.blocked_attempts = []
        self.previous = {}
        self.stack = ExitStack()

    @staticmethod
    def controlled(name):
        return name.startswith('JE_') or name.upper().endswith('_PROXY')

    def _deny(self, operation):
        def blocked(*args, **kwargs):
            self.blocked_attempts.append(operation)
            raise OSError('OFFLINE_TEST_BLOCKED: '+operation)
        return blocked

    def __enter__(self):
        self.previous = {key: value for key, value in os.environ.items() if self.controlled(key)}
        for key in self.previous:
            os.environ.pop(key, None)
        self.data_directory.mkdir(parents=True, exist_ok=True)
        os.environ.update({
            'JE_OFFLINE_TEST': 'true', 'JE_MODE': 'demo', 'JE_DATA_DIR': str(self.data_directory),
            'JE_API_FOOTBALL_KEY': '', 'JE_OPENAI_KEY': '', 'JE_OPENAI_ENABLED': 'false',
            'JE_OFFICIAL_SIGNALS_ENABLED': 'false', 'JE_WEB_ENABLED': 'false',
        })
        try:
            for obj, name in ((socket, 'create_connection'), (socket, 'getaddrinfo'),
                              (socket.socket, 'connect'), (socket.socket, 'connect_ex'),
                              (socket.socket, 'sendto'), (socket.socket, 'sendmsg')):
                if hasattr(obj, name):
                    self.stack.enter_context(patch.object(obj, name, self._deny(name)))
        except Exception:
            self.__exit__(*sys.exc_info())
            raise
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.stack.close()
        for key in list(os.environ):
            if self.controlled(key):
                os.environ.pop(key, None)
        os.environ.update(self.previous)
        return False


def run_suite(pattern='test*.py', verbosity=2, stream=None):
    if not isinstance(pattern, str) or '/' in pattern or '\\' in pattern or '..' in pattern:
        raise ValueError('Use a test filename pattern, not a path')
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    started = datetime.now(timezone.utc)
    with tempfile.TemporaryDirectory(prefix='jhonny-next3-offline-') as temporary:
        with OfflineIsolation(Path(temporary)/'data') as isolation:
            loader = unittest.TestLoader()
            suite = loader.discover(str(ROOT/'tests'), pattern=pattern)
            result = unittest.TextTestRunner(verbosity=verbosity, stream=stream).run(suite)
    report = {
        'report_version': 'NEXT3_OFFLINE_TEST_V1', 'mode': 'DEMO_OFFLINE',
        'started_at': started.isoformat(), 'completed_at': datetime.now(timezone.utc).isoformat(),
        'test_pattern': pattern, 'tests_run': result.testsRun,
        'successful': bool(result.wasSuccessful() and result.testsRun > 0),
        'failures': [{'test': test.id(), 'traceback': error} for test, error in result.failures],
        'errors': [{'test': test.id(), 'traceback': error} for test, error in result.errors],
        'skipped': [{'test': test.id(), 'reason': reason} for test, reason in result.skipped],
        'expected_failures': [test.id() for test, _ in result.expectedFailures],
        'unexpected_successes': [test.id() for test in result.unexpectedSuccesses],
        'network_policy': 'PYTHON_SOCKETS_BLOCKED_LOCAL_NODE_UI_HARNESS_ALLOWED',
        'blocked_attempts_by_operation': dict(Counter(isolation.blocked_attempts)),
        'application_data': 'TEMPORARY_DIRECTORY_REMOVED',
        'local_env_read': False, 'live_calls_authorized': False,
        'predictive_calibration_proven': False,
    }
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description='Pruebas NEXT3 aisladas, sin API ni OpenAI.')
    parser.add_argument('--pattern', default='test*.py', help='Patron de archivos de pruebas; se registra en el informe')
    parser.add_argument('--report', type=Path, help='Guardar informe JSON sin modificar bases de la aplicacion')
    parser.add_argument('--quiet', action='store_true')
    args = parser.parse_args(argv)
    report = run_suite(args.pattern, verbosity=1 if args.quiet else 2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('NEXT3 OFFLINE: {tests_run} pruebas; resultado={status}; fallos={failures}; errores={errors}'.format(
        tests_run=report['tests_run'], status='OK' if report['successful'] else 'FAILED',
        failures=len(report['failures']), errors=len(report['errors'])))
    print('Datos temporales; sin llamadas LIVE; esta prueba no acredita calibracion predictiva.')
    return 0 if report['successful'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
