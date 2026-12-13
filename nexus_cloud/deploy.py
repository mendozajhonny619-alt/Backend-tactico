"""Render entrypoint. Validates configuration before instantiating the legacy engine."""
from functools import partial
import os
from pathlib import Path

from .public_status import read_status
from .security import PortalConfig
from .server import Portal


def assert_persistent():
    disk = Path('/var/data')
    # Linux mountinfo works with bind mounts as well as mounted volumes.
    info = Path('/proc/self/mountinfo').read_text(encoding='utf-8').splitlines()
    if not any(line.split()[4] == str(disk) for line in info if len(line.split()) > 4):
        raise ValueError('No se detectó el disco persistente /var/data. No se abrirá una base temporal.')
    for key in ('JE_DATA_DIR', 'JE_RESEARCH_DIR'):
        dest = os.environ.get(key)
        if not dest or not Path(dest).resolve().is_relative_to(disk):
            raise ValueError(f'{key} debe estar dentro del disco persistente /var/data.')


config = PortalConfig.env()
if os.getenv('NEXUS_REQUIRE_DISK', 'true') == 'true':
    assert_persistent()
elif os.getenv('JE_MODE', 'demo') != 'demo':
    raise ValueError('LIVE en NEXUS CLOUD requiere almacenamiento persistente.')
if os.getenv('JE_MODE') == 'live' and not os.getenv('JE_API_FOOTBALL_KEY', '').strip():
    raise ValueError('LIVE requiere JE_API_FOOTBALL_KEY en los secretos de Render.')

from elite_next.app import app as core, engine, BASE

app = Portal(core, config, partial(read_status, engine, config.publish_matches),
             BASE / 'templates' / 'index.html')
