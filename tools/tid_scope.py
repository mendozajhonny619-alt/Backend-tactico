"""Report periods and read-only SQLite snapshots for Total Intelligence Diagnostic."""
from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic

from elite_next.daily_results import metadata, bounds
from tools.audit_evidence import UNKNOWN, sqlite_cut, timestamp

PERIOD_ALIASES = {
    'hoy': 'today', 'today': 'today', 'ayer': 'yesterday', 'yesterday': 'yesterday',
    '3d': '3d', '7d': '7d', '30d': '30d', 'all': 'all', 'historico': 'all', 'histórico': 'all',
}
PERIOD_CHOICES = tuple(PERIOD_ALIASES)


@dataclass(frozen=True)
class Scope:
    period: str
    installed: str
    version: str
    requested_at: datetime
    fixture_id: int | None = None
    source_label: str = 'Base SQLite local'

    @classmethod
    def build(cls, period, installed, version=None, *, requested_at=None, fixture_id=None,
              source_label=None):
        if period not in PERIOD_ALIASES:
            raise ValueError('Periodo de diagnóstico desconocido')
        chosen = version or installed
        if chosen != 'todas' and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,95}', chosen):
            raise ValueError('Versión de análisis inválida')
        return cls(PERIOD_ALIASES[period], installed, chosen,
                   requested_at or datetime.now(timezone.utc), fixture_id,
                   source_label or 'Base SQLite local')

    def description(self):
        return {
            **metadata(self.period, self.requested_at),
            'version_instalada': self.installed, 'version_evaluada': self.version,
            'fixture_id': self.fixture_id, 'origen_de_evidencia': self.source_label,
            'pedido_utc': self.requested_at.isoformat(),
            'alcance_del_cierre': 'Resultados conocidos al capturar SQLite',
            'alcance_operativo': 'Inventario presente y métricas globales de almacenamiento por separado',
        }

    def includes_time(self, value):
        instant = timestamp(value)
        start, stop = bounds(self.period, self.requested_at)
        if instant is None:
            return False
        return instant <= self.requested_at and (start is None or start <= instant < stop)

    def includes(self, row):
        return (self.version in ('todas', row.get('engine_version') or UNKNOWN)
                and self.includes_time(row.get('entry_at'))
                and (self.fixture_id is None or row.get('fixture_id') == self.fixture_id))


@contextmanager
def private_report_copy(path):
    """Release the live read transaction before parsing or compressing reports."""
    with TemporaryDirectory(prefix='jhonny-tid-cut-') as scratch:
        target = Path(scratch) / 'cut.sqlite'
        until = monotonic() + 25

        def progress(_status, _remaining, _total):
            if monotonic() > until:
                raise sqlite3.OperationalError('AUDIT_COPY_TIMEOUT')

        with sqlite_cut(path) as (original, info), closing(sqlite3.connect(target)) as dest:
            original.backup(dest, pages=1024, progress=progress, sleep=.04)
        with closing(sqlite3.connect(target.as_uri() + '?mode=ro', uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA query_only=ON')
            yield conn, {**info, 'method': 'RESPALDO_PRIVADO_SQLITE_DE_SOLO_LECTURA',
                         'source_read_method': info['method'], 'source_released_before_analysis': True}
