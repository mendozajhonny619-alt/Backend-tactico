"""Copy local NEXT state into a separate complete V3 installation.

The source is opened read-only. Existing destination state is never replaced.
SQLite's backup API takes a consistent snapshot, including a live WAL when
present. No credentials are parsed, printed, uploaded, or included in reports.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
MIGRATOR_VERSION = 'NEXT3_MIGRATION_V1'
STATE_FILES = (Path('data/next_live.sqlite'), Path('data/next_demo.sqlite'))


class MigrationError(RuntimeError):
    """An actionable refusal, without revealing configuration contents."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024*1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _root(path, label):
    candidate = Path(path).expanduser()
    if '..' in candidate.parts:
        raise MigrationError(label+': no se permiten segmentos de ruta ..')
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as error:
        raise MigrationError(label+': la carpeta no existe o no es accesible') from error
    if not resolved.is_dir():
        raise MigrationError(label+': se requiere una carpeta')
    if not (resolved/'elite_next'/'version.py').is_file() or not (resolved/'run.py').is_file():
        raise MigrationError(label+': selecciona la raiz del sistema que contiene run.py y elite_next')
    return resolved


def _safe_member(root: Path, relative: Path) -> Path:
    if relative.is_absolute() or '..' in relative.parts:
        raise MigrationError('Ruta de estado no permitida')
    target = root
    for part in relative.parts:
        target = target/part
        if target.is_symlink():
            raise MigrationError('No se migran enlaces simbolicos: '+str(relative))
    if not target.resolve(strict=False).is_relative_to(root):
        raise MigrationError('La ruta de estado sale de la carpeta seleccionada')
    return target


def _version(root):
    path = _safe_member(root, Path('elite_next/version.py'))
    text = path.read_text(encoding='utf-8-sig', errors='replace')[:16384]
    match = re.search(r"^\s*VERSION\s*=\s*['\"]([^'\"\r\n]+)['\"]", text, re.MULTILINE)
    return match.group(1) if match else 'UNDECLARED'


def _quote_identifier(name):
    return '"'+name.replace('"', '""')+'"'


def _counts(connection):
    tables = [row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {table: connection.execute('SELECT COUNT(*) FROM '+_quote_identifier(table)).fetchone()[0]
            for table in tables}


def _sqlite_backup(source: Path, backup: Path) -> dict:
    """Hold one read snapshot for independent counts and the backup operation."""
    backup.parent.mkdir(parents=True, exist_ok=True)
    if backup.exists():
        raise MigrationError('El archivo de respaldo ya existe')
    source_hash = _sha256(source)
    uri = source.as_uri()+'?mode=ro'
    with sqlite3.connect(uri, uri=True, timeout=15) as original:
        original.execute('PRAGMA query_only=ON')
        original.execute('BEGIN')
        source_counts = _counts(original)
        source_user_version = original.execute('PRAGMA user_version').fetchone()[0]
        with sqlite3.connect(backup) as target:
            original.backup(target, pages=256)
            target.commit()
            check = [row[0] for row in target.execute('PRAGMA integrity_check')]
            copied_counts = _counts(target)
            copied_version = target.execute('PRAGMA user_version').fetchone()[0]
        original.rollback()
    if check != ['ok'] or copied_counts != source_counts or copied_version != source_user_version:
        raise MigrationError('La copia SQLite no supero integridad o recuento; no se instalara')
    return {'kind': 'sqlite_consistent_backup', 'source_size_bytes': source.stat().st_size,
            'source_file_sha256_before': source_hash,
            'source_file_sha256_after': _sha256(source),
            'backup_sha256': _sha256(backup), 'backup_size_bytes': backup.stat().st_size,
            'source_snapshot_table_counts': source_counts, 'backup_table_counts': copied_counts,
            'user_version_before': source_user_version, 'user_version_copied': copied_version,
            'integrity_check': 'ok',
            'schema_upgrade': 'ADDITIVE_APPLICATION_UPGRADE_ON_FIRST_START'}


def _copy_exclusive(source: Path, destination: Path):
    """Exclusive creation closes the race between preflight and copying."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    created = os.fstat(descriptor)
    try:
        with os.fdopen(descriptor, 'wb') as writer, source.open('rb') as reader:
            shutil.copyfileobj(reader, writer, length=1024*1024)
            writer.flush()
            os.fsync(writer.fileno())
    except Exception:
        # Remove only the incomplete file created by this call. An externally
        # replaced path is not ours to remove.
        if destination.exists() and not destination.is_symlink():
            current = destination.stat()
            if (current.st_dev, current.st_ino) == (created.st_dev, created.st_ino):
                destination.unlink()
        raise
    try:
        os.chmod(destination, 0o600)
    except OSError:
        pass


def migrate(source, destination=ROOT, *, copy_config=True):
    source = _root(source, 'Origen')
    destination = _root(destination, 'Destino')
    if source == destination or source in destination.parents or destination in source.parents:
        raise MigrationError('Origen y destino deben ser instalaciones separadas, sin anidarse')
    files = []
    skipped = []
    relative_files = ((Path('.env'),) if copy_config else ()) + STATE_FILES
    for relative in relative_files:
        src = _safe_member(source, relative)
        target = _safe_member(destination, relative)
        if not src.is_file():
            skipped.append({'relative_path': relative.as_posix(), 'reason': 'SOURCE_MISSING'})
            continue
        if target.exists() or target.is_symlink():
            raise MigrationError('El destino ya contiene '+relative.as_posix()+
                                 '. Usa una copia nueva del paquete; no se reemplaza ningun dato.')
        files.append((relative, src, target))
    if not files:
        raise MigrationError('No se encontraron bases SQLite ni configuracion local para migrar')
    source_version, destination_version = _version(source), _version(destination)
    _safe_member(destination, Path('migration_backups'))
    # A local lock prevents competing migrations; it is not a request to stop a
    # user process. The user-facing launcher asks that both applications close.
    lock_path = _safe_member(destination, Path('.next3_migration.lock'))
    identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:10]
    backup_relative = Path('migration_backups')/identifier
    backup_root = _safe_member(destination, backup_relative)
    manifest_path = backup_root/'manifest.json'
    manifest = {'migrator_version': MIGRATOR_VERSION, 'migration_id': identifier,
                'started_at': datetime.now(timezone.utc).isoformat(),
                'source_version': source_version, 'destination_version': destination_version,
                'source_directory': str(source), 'destination_directory': str(destination),
                'status': 'PREPARING', 'source_modified_by_migrator': False,
                'credentials_in_report': False, 'files': [], 'skipped': skipped}
    committed = []
    try:
        lock_handle = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise MigrationError('Existe una migracion pendiente; revisa el manifiesto antes de continuar') from error
    os.close(lock_handle)
    try:
        backup_root.mkdir(parents=True, exist_ok=False)
        for relative, src, target in files:
            backup = backup_root/'original_state'/relative
            backup.parent.mkdir(parents=True, exist_ok=True)
            if relative.suffix == '.sqlite':
                details = _sqlite_backup(src, backup)
            else:
                _copy_exclusive(src, backup)
                details = {'kind': 'opaque_local_configuration', 'source_size_bytes': src.stat().st_size,
                           'backup_size_bytes': backup.stat().st_size, 'backup_sha256': _sha256(backup)}
            manifest['files'].append({'relative_path': relative.as_posix(),
                                      'backup_relative_path': backup.relative_to(destination).as_posix(),
                                      **details})
        manifest['status'] = 'BACKUPS_VERIFIED'
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        for (relative, src, target), entry in zip(files, manifest['files']):
            # Revalidate ancestry and collisions immediately before committing.
            target = _safe_member(destination, relative)
            _copy_exclusive(destination/entry['backup_relative_path'], target)
            installed_hash = _sha256(target)
            committed.append((target, installed_hash))
            entry['installed_sha256'] = installed_hash
            if installed_hash != entry['backup_sha256']:
                raise MigrationError('Fallo la verificacion de la copia instalada')
        manifest['status'] = 'COMPLETED'
        manifest['completed_at'] = datetime.now(timezone.utc).isoformat()
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        return {'status': 'COMPLETED', 'manifest_path': str(manifest_path),
                'backup_directory': str(backup_root), 'source_version': manifest['source_version'],
                'destination_version': manifest['destination_version'],
                'copied_files': [entry['relative_path'] for entry in manifest['files']],
                'skipped': skipped, 'original_preserved': True}
    except Exception as error:
        rollback = []
        for target, expected_hash in reversed(committed):
            if target.is_file() and not target.is_symlink() and _sha256(target) == expected_hash:
                target.unlink()
                rollback.append({'path': str(target), 'removed_our_copy': True})
            else:
                rollback.append({'path': str(target), 'removed_our_copy': False,
                                 'reason': 'CHANGED_EXTERNALLY_PRESERVED'})
        manifest['status'] = 'FAILED_NEW_COPIES_ROLLED_BACK'
        manifest['error_type'] = type(error).__name__
        manifest['rollback'] = rollback
        if backup_root.is_dir():
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        if isinstance(error, MigrationError):
            raise
        raise MigrationError('Migracion interrumpida; el origen se conserva y el manifiesto indica el estado') from error
    finally:
        lock_path.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Migracion local a una carpeta NEXT3 nueva, sin sobrescribir datos.')
    parser.add_argument('--source', required=True, type=Path, help='Carpeta actual con run.py y elite_next')
    parser.add_argument('--destination', default=ROOT, type=Path, help='Raiz del paquete NEXT3 completo')
    parser.add_argument('--skip-config', action='store_true', help='No copiar .env; las bases se conservan igualmente')
    args = parser.parse_args(argv)
    try:
        result = migrate(args.source, args.destination, copy_config=not args.skip_config)
    except MigrationError as error:
        print('MIGRACION NO REALIZADA: '+str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print('La carpeta original permanece intacta. El manifiesto no contiene valores de credenciales.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
