"""Offline migration integrity with independent SQLite and source checks."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tools.migrate_v3 import MigrationError, main, migrate
from tools.offline_test import OfflineIsolation


def make_root(path, version):
    path.mkdir(parents=True)
    (path/'elite_next').mkdir()
    (path/'elite_next/version.py').write_text("VERSION='"+version+"'\n")
    (path/'run.py').write_text('# offline fixture only\n')
    (path/'data').mkdir()
    return path


def database(path, *, wal=False):
    connection = sqlite3.connect(path)
    if wal:
        connection.execute('PRAGMA journal_mode=WAL')
    connection.execute('CREATE TABLE fixture(id INTEGER PRIMARY KEY, name TEXT)')
    connection.execute('CREATE TABLE decision(id INTEGER PRIMARY KEY, fixture_id INTEGER, raw_json TEXT)')
    connection.execute('CREATE TABLE "odd""name"(id INTEGER)')
    connection.execute('PRAGMA user_version=17')
    connection.executemany('INSERT INTO fixture VALUES(?,?)', [(1, 'Home'), (2, 'Away')])
    connection.executemany('INSERT INTO decision VALUES(?,?,?)', [(1, 1, '{"p":0.4}'), (2, 1, '{"p":0.8}')])
    connection.execute('INSERT INTO "odd""name" VALUES(1)')
    connection.commit()
    return connection


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class FullMigration(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.source = make_root(self.root/'current', '2.2.0-ARCHIVED')
        self.destination = make_root(self.root/'renewed', '3.0.0-INTEGRATED')

    def tearDown(self):
        self.temporary.cleanup()

    def test_consistent_backup_preserves_rows_versions_and_configuration(self):
        config = 'JE_MODE=live\nJE_API_FOOTBALL_KEY=NOT_A_REAL_KEY\n'
        (self.source/'.env').write_text(config)
        connection = database(self.source/'data/next_live.sqlite')
        connection.close()
        before = digest(self.source/'data/next_live.sqlite')
        result = migrate(self.source, self.destination)
        manifest = json.loads(Path(result['manifest_path']).read_text())
        self.assertEqual(result['status'], 'COMPLETED')
        self.assertEqual((self.destination/'.env').read_text(), config)
        self.assertEqual(before, digest(self.source/'data/next_live.sqlite'))
        self.assertNotIn('NOT_A_REAL_KEY', json.dumps(manifest))
        db_entry = next(entry for entry in manifest['files'] if entry['relative_path'].endswith('.sqlite'))
        self.assertEqual(db_entry['source_snapshot_table_counts'], db_entry['backup_table_counts'])
        self.assertEqual(db_entry['backup_table_counts']['decision'], 2)
        self.assertEqual(db_entry['backup_table_counts']['odd"name'], 1)
        self.assertEqual(db_entry['user_version_before'], 17)
        self.assertEqual(db_entry['user_version_copied'], 17)
        self.assertEqual(db_entry['installed_sha256'], db_entry['backup_sha256'])
        with sqlite3.connect(self.destination/'data/next_live.sqlite') as copied:
            self.assertEqual(copied.execute('SELECT raw_json FROM decision WHERE id=2').fetchone()[0], '{"p":0.8}')
        self.assertFalse((self.destination/'.next3_migration.lock').exists())

    def test_wal_rows_are_included_in_backup(self):
        connection = database(self.source/'data/next_live.sqlite', wal=True)
        try:
            self.assertTrue(Path(str(self.source/'data/next_live.sqlite')+'-wal').exists())
            result = migrate(self.source, self.destination)
            with sqlite3.connect(self.destination/'data/next_live.sqlite') as copied:
                self.assertEqual(copied.execute('SELECT COUNT(*) FROM fixture').fetchone()[0], 2)
            manifest = json.loads(Path(result['manifest_path']).read_text())
            self.assertEqual(manifest['files'][0]['integrity_check'], 'ok')
        finally:
            connection.close()

    def test_missing_config_is_skipped(self):
        connection = database(self.source/'data/next_demo.sqlite')
        connection.close()
        result = migrate(self.source, self.destination)
        self.assertFalse((self.destination/'.env').exists())
        self.assertIn({'relative_path': '.env', 'reason': 'SOURCE_MISSING'}, result['skipped'])

    def test_skip_config_is_explicit(self):
        (self.source/'.env').write_text('JE_MODE=live\n')
        connection = database(self.source/'data/next_demo.sqlite')
        connection.close()
        migrate(self.source, self.destination, copy_config=False)
        self.assertFalse((self.destination/'.env').exists())

    def test_existing_destination_aborts_before_copying_any_file(self):
        (self.source/'.env').write_text('JE_MODE=live\n')
        connection = database(self.source/'data/next_live.sqlite')
        connection.close()
        (self.destination/'data/next_live.sqlite').write_bytes(b'EXISTING_USER_STATE')
        with self.assertRaises(MigrationError):
            migrate(self.source, self.destination)
        self.assertEqual((self.destination/'data/next_live.sqlite').read_bytes(), b'EXISTING_USER_STATE')
        self.assertFalse((self.destination/'.env').exists())
        self.assertFalse((self.destination/'migration_backups').exists())

    def test_same_and_nested_directories_are_refused(self):
        with self.assertRaises(MigrationError):
            migrate(self.source, self.source)
        nested = make_root(self.source/'nested', '3.0.0')
        with self.assertRaises(MigrationError):
            migrate(self.source, nested)

    def test_parent_traversal_is_refused(self):
        with self.assertRaises(MigrationError):
            migrate(self.root/'current'/'..'/'current', self.destination)

    def test_symlinked_state_cannot_escape_the_selected_folder(self):
        external = self.root/'external.env'
        external.write_text('DO_NOT_READ_OR_COPY')
        try:
            (self.source/'.env').symlink_to(external)
        except OSError:
            self.skipTest('Symbolic links not available for this account')
        with self.assertRaises(MigrationError):
            migrate(self.source, self.destination)
        self.assertFalse((self.destination/'.env').exists())

    def test_second_migration_cannot_overwrite_previous_state(self):
        connection = database(self.source/'data/next_live.sqlite')
        connection.close()
        first = migrate(self.source, self.destination)
        digest_before = digest(self.destination/'data/next_live.sqlite')
        with self.assertRaises(MigrationError):
            migrate(self.source, self.destination)
        self.assertEqual(digest_before, digest(self.destination/'data/next_live.sqlite'))
        self.assertTrue(Path(first['manifest_path']).is_file())

    def test_no_virtual_environment_or_code_is_copied(self):
        (self.source/'.venv').mkdir()
        (self.source/'.venv/secret_runtime').write_text('RUNTIME')
        (self.source/'.env').write_text('JE_MODE=demo\n')
        migrate(self.source, self.destination)
        self.assertFalse((self.destination/'.venv').exists())
        self.assertIn('3.0.0-INTEGRATED', (self.destination/'elite_next/version.py').read_text())

    def test_cli_output_never_contains_configuration_values(self):
        (self.source/'.env').write_text('JE_API_FOOTBALL_KEY=DO_NOT_PRINT_THIS\n')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = main(['--source', str(self.source), '--destination', str(self.destination)])
        self.assertEqual(status, 0)
        self.assertNotIn('DO_NOT_PRINT_THIS', output.getvalue())

    def test_offline_runner_blocks_connections_and_preserves_environment(self):
        with patch.dict(os.environ, {'JE_MODE': 'live', 'JE_OPENAI_KEY': 'CANARY',
                                     'HTTP_PROXY': 'http://invalid.example'}, clear=False):
            with OfflineIsolation(self.root/'offline-data') as isolation:
                self.assertEqual(os.environ['JE_MODE'], 'demo')
                self.assertEqual(os.environ['JE_OPENAI_KEY'], '')
                self.assertNotIn('HTTP_PROXY', os.environ)
                with self.assertRaises(OSError):
                    socket.getaddrinfo('invalid.example', 443)
                with socket.socket() as connection:
                    with self.assertRaises(OSError):
                        connection.connect(('127.0.0.1', 9))
                self.assertEqual(len(isolation.blocked_attempts), 2)
            self.assertEqual(os.environ['JE_MODE'], 'live')
            self.assertEqual(os.environ['JE_OPENAI_KEY'], 'CANARY')
            self.assertEqual(os.environ['HTTP_PROXY'], 'http://invalid.example')

    def test_offline_mode_skips_local_config_and_uses_temporary_database(self):
        from elite_next.config import Settings, read_local_env
        local_config = self.root/'should_not_be_read.env'
        local_config.write_text('JE_MODE=live\nJE_OPENAI_KEY=SHOULD_NOT_LOAD\n')
        temporary_data = self.root/'offline-data'
        with OfflineIsolation(temporary_data):
            with patch.object(Path, 'read_text', side_effect=AssertionError('local config was read')):
                read_local_env(local_config)
                settings = Settings.load()
            self.assertEqual(settings.mode, 'demo')
            self.assertEqual(settings.db_path, temporary_data/'next_demo.sqlite')
            self.assertFalse(settings.ai_ready)


if __name__ == '__main__':
    unittest.main()
