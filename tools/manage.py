"""Install, verify, report, stop, and update the same local distribution."""
from __future__ import annotations

import argparse
from contextlib import closing
import getpass
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from uuid import uuid4
import zipfile

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from elite_next.config import Settings
from elite_next.recovery_runtime_v31 import folder_for
from tools.local_runtime import InstanceBusy, instance_lock, stop_server
from tools.release_integrity import MANIFEST, VERSION, digest, manifest_at, safe_local, unpack_release, verify

DB_NAMES=('next_live.sqlite','next_demo.sqlite')
LAB_NAMES={'sample_1b.sqlite','policy_1c.sqlite','temporal_v32.sqlite'}
LOCAL_EVIDENCE={'coverage_verified_next2.json','news_evidence.json'}


def replace_bytes(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        f.write(data)
    try:
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def private_config(path, values):
    if path.exists():
        raise FileExistsError('Ya existe configuración privada')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as out:
        out.write(values)


def read_setting(path, key):
    if not path.is_file():
        return None
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        name,sep,value=line.partition('=')
        if sep and name.strip()==key:
            return value.strip().strip('"').strip("'")
    return None


def backup_sqlite(source, target):
    deadline=time.monotonic()+60

    def check_progress(_status, _remaining, _total):
        if time.monotonic()>deadline:
            raise TimeoutError(f'No se pudo obtener una copia estable de {source.name}')

    with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True,timeout=4)) as src:
        with closing(sqlite3.connect(target,timeout=4)) as dest:
            src.backup(dest,pages=512,progress=check_progress,sleep=.05)
            dest.execute('PRAGMA journal_mode=DELETE')
            if dest.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
                raise ValueError(f'La copia SQLite de {source.name} contiene errores')


def extract_old_data(archive, dest):
    with zipfile.ZipFile(archive) as z:
        members={}
        for member in z.infolist():
            name=member.filename.removeprefix('data/')
            if name not in set(DB_NAMES)|LOCAL_EVIDENCE|{db+ext for db in DB_NAMES for ext in ('-wal','-shm')}:
                continue
            if name in members or member.is_dir():
                raise ValueError('El ZIP de datos contiene entradas duplicadas')
            members[name]=member
        if any(db+ext in members and db not in members for db in DB_NAMES for ext in ('-wal','-shm')):
            raise ValueError('Al WAL o SHM le falta su base SQLite principal')
        for name,member in members.items():
            with z.open(member) as src, (dest/name).open('xb') as out:
                shutil.copyfileobj(src,out)


def research_databases(data_dir, research_dir=None):
    """Keep original cohort bindings. A copied main DB has a new path identity."""
    for name in DB_NAMES:
        source=data_dir/name
        if not source.is_file():
            continue
        lab=folder_for(source,research_dir=research_dir)
        if not lab.is_dir():
            continue
        for path in sorted(lab.rglob('*.sqlite')):
            if path.name in LAB_NAMES and path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(lab.resolve()):
                yield Path(lab.name)/path.relative_to(lab),path


def import_state(source, root):
    source=Path(source).resolve(strict=True)
    if source==root or source in root.parents or root in source.parents:
        raise ValueError('Selecciona una carpeta original separada')
    if not (source/'elite_next').is_dir() and not (source/'data').is_dir() and not (source/'data.zip').is_file():
        raise ValueError('La carpeta no contiene una instalación o respaldo de JHONNY ELITE')
    env=source/'.env'
    data_dir=source/(read_setting(env,'JE_DATA_DIR') or 'data')
    configured_lab=read_setting(env,'JE_RESEARCH_DIR')
    configured_lab=source/configured_lab if configured_lab else ''
    exported=source/'data.zip'
    existing_data=root/'data'
    if (root/'.env').exists() or any((existing_data/n).exists() for n in DB_NAMES):
        raise ValueError('El destino ya tiene configuración o bases. Usa su instalación existente.')
    with tempfile.TemporaryDirectory(prefix='.import-',dir=root) as tmp:
        temp=Path(tmp)
        if not data_dir.is_dir() and exported.is_file():
            data_dir=temp/'raw'
            data_dir.mkdir()
            extract_old_data(exported,data_dir)
        if data_dir.is_dir() and any((data_dir/(db+ext)).exists() and not (data_dir/db).is_file()
                                    for db in DB_NAMES for ext in ('-wal','-shm')):
            raise ValueError('La copia de origen contiene WAL o SHM sin la base principal')
        to_copy={}
        for name in DB_NAMES:
            current=data_dir/name
            if current.is_file():
                backup_sqlite(current,temp/name)
                to_copy[temp/name]=existing_data/name
        for name in sorted(LOCAL_EVIDENCE):
            evidence=data_dir/name
            if evidence.is_file():
                if name=='coverage_verified_next2.json' and not isinstance(json.loads(evidence.read_text(encoding='utf-8-sig')),dict):
                    raise ValueError('Catálogo importado inválido')
                to_copy[evidence]=existing_data/name
        for relative,lab in research_databases(data_dir,configured_lab):
            target=temp/'research-history'/relative
            target.parent.mkdir(parents=True,exist_ok=True)
            backup_sqlite(lab,target)
            to_copy[target]=existing_data/'research-history'/relative
        old_research_archive=data_dir/'research-history'
        if old_research_archive.is_dir():
            destinations=set(to_copy.values())
            for lab in sorted(old_research_archive.rglob('*.sqlite')):
                if lab.name not in LAB_NAMES or lab.is_symlink() or not lab.resolve().is_relative_to(old_research_archive.resolve()):
                    continue
                relative=lab.relative_to(old_research_archive)
                target=existing_data/'research-history'/relative
                if target not in destinations:
                    backup=temp/'prior-research-history'/relative
                    backup.parent.mkdir(parents=True,exist_ok=True)
                    backup_sqlite(lab,backup)
                    to_copy[backup]=target
        old_models=source/'models'
        if old_models.is_dir():
            for artifact in old_models.rglob('*.json'):
                if artifact.is_file() and not artifact.is_symlink():
                    destination=root/'models'/artifact.relative_to(old_models)
                    if not destination.exists():
                        to_copy[artifact]=safe_local(root,destination.relative_to(root).as_posix())
        installed=[]
        try:
            for current,destination in to_copy.items():
                destination.parent.mkdir(parents=True,exist_ok=True)
                with current.open('rb') as src, destination.open('xb') as out:
                    installed.append(destination)
                    shutil.copyfileobj(src,out)
            if env.is_file():
                lines=[line for line in env.read_text(encoding='utf-8-sig').splitlines()
                       if line.partition('=')[0].strip() not in ('JE_DATA_DIR','JE_RESEARCH_DIR')]
                private_config(root/'.env','\n'.join([*lines,'JE_DATA_DIR=data','']))
        except Exception:
            for destination in reversed(installed):
                destination.unlink()
            raise
    return sum((existing_data/name).is_file() for name in DB_NAMES)


def env_python(root):
    return root/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')


def prepare_venv(root):
    stamp=digest((root/'requirements.txt').read_bytes())
    directory=root/'.venv'
    exe=env_python(root)
    marker=directory/'dependency-hash'
    imports='import fastapi, httpx, uvicorn'
    if marker.is_file() and marker.read_text().strip()==stamp and exe.is_file():
        if subprocess.run([str(exe),'-c',imports],cwd=root,capture_output=True,timeout=30).returncode==0:
            return exe
    previous=None
    if directory.exists():
        previous=directory.with_name('.venv-prev-'+uuid4().hex)
        directory.rename(previous)
    try:
        base=getattr(sys,'_base_executable',sys.executable)
        subprocess.run([base,'-m','venv',str(directory)],check=True,cwd=root,timeout=120)
        subprocess.run([str(exe),'-m','pip','install','--disable-pip-version-check',
                        '-r',str(root/'requirements.txt')],check=True,cwd=root,timeout=300)
        subprocess.run([str(exe),'-c',imports],check=True,cwd=root,timeout=30)
        marker.write_text(stamp+'\n',encoding='utf-8')
    except BaseException:
        shutil.rmtree(directory,ignore_errors=True)
        if previous:
            previous.rename(directory)
        raise
    if previous:
        shutil.rmtree(previous,ignore_errors=True)
    return exe


def interactive_config(root,demo=False):
    if demo:
        private_config(root/'.env','JE_MODE=demo\nJE_OPENAI_ENABLED=false\n')
        return
    mode=input('Modo LIVE o DEMO [demo]: ').strip().lower() or 'demo'
    if mode not in ('live','demo'):
        raise ValueError('Selecciona LIVE o DEMO')
    lines=['JE_MODE='+mode]
    if mode=='live':
        key=getpass.getpass('Clave API-Football (entrada oculta): ').strip()
        if not key:
            raise ValueError('Configura la clave API-Football o elige DEMO')
        llm=getpass.getpass('Clave OpenAI opcional (entrada oculta): ').strip()
        lines+=['JE_API_FOOTBALL_KEY='+key,'JE_OPENAI_ENABLED='+str(bool(llm)).lower()]
        if llm:
            lines.append('JE_OPENAI_KEY='+llm)
    private_config(root/'.env','\n'.join(lines)+'\n')


def sqlite_check(root):
    settings=Settings.load()
    dbs=[]
    for name in DB_NAMES:
        path=settings.db_path.parent/name
        if path.is_file():
            with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=4)) as db:
                if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
                    raise ValueError(f'Error de integridad SQLite en {name}')
            dbs.append(name)
    return dbs


def install(args,root=ROOT):
    with instance_lock(root) as runtime:
        if (runtime/'pending-update.json').exists():
            raise ValueError('Recupera la actualización pendiente antes de instalar')
        manifest=verify(root)
        exe=prepare_venv(root)
        source=args.source
        if not (root/'.env').exists():
            if not source and not args.demo:
                source=input('Ruta de la instalación a importar con autorización (Intro para instalar desde cero): ').strip().strip('"')
            if source:
                print(f'Bases importadas: {import_state(Path(source),root)}',flush=True)
            if not (root/'.env').exists():
                interactive_config(root,args.demo)
        dbs=sqlite_check(root)
        print(f"JHONNY ELITE {manifest['version']} verificado. Bases existentes: {len(dbs)}.",flush=True)
    if args.start:
        return subprocess.call([str(exe),str(root/'run.py')],cwd=root)
    return 0


def recover_update(root, journal):
    record=json.loads(journal.read_text(encoding='utf-8'))
    backup=Path(record['backup']).resolve()
    if backup.parent!=(root/'backups'/'software').resolve():
        raise ValueError('Ruta del respaldo de actualización inválida')
    before=manifest_at(backup)
    after=record['next']
    from tools.release_integrity import validate_manifest
    validate_manifest(after)
    for name in sorted(set(before['files'])|set(after['files'])):
        target=safe_local(root,name)
        saved=backup/name
        if saved.is_file():
            target.parent.mkdir(parents=True,exist_ok=True)
            replace_bytes(target,saved.read_bytes())
        elif name not in before['files']:
            target.unlink(missing_ok=True)
        else:
            raise ValueError(f'El respaldo no contiene {name}')
    replace_bytes(root/MANIFEST,(backup/MANIFEST).read_bytes())
    verify(root,before)
    journal.unlink()


def update(root, archive):
    with instance_lock(root) as runtime:
        journal=runtime/'pending-update.json'
        if journal.exists():
            recover_update(root,journal)
            print('Se recuperó la versión anterior.')
            return
        if archive is None:
            raise ValueError('Indica el ZIP completo de la nueva versión')
        before=verify(root)
        with tempfile.TemporaryDirectory(prefix='.update-',dir=root) as work:
            stage=Path(work)
            after=unpack_release(archive,stage)
            number=lambda m: tuple(int(v) for v in VERSION.fullmatch(m['version']).groups())
            if number(after)<number(before):
                raise ValueError('El ZIP corresponde a una versión anterior')
            for name in set(after['files'])-set(before['files']):
                if safe_local(root,name).exists():
                    raise ValueError(f'Archivo local en conflicto: {name}')
            backup=root/'backups'/'software'/uuid4().hex
            backup.mkdir(parents=True)
            for name in (*before['files'],MANIFEST):
                original=safe_local(root,name)
                saved=backup/name
                saved.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(original,saved)
            db_dir=Settings.load().db_path.parent
            for name in DB_NAMES:
                if (db_dir/name).is_file():
                    (backup/'sqlite').mkdir(exist_ok=True)
                    backup_sqlite(db_dir/name,backup/'sqlite'/name)
            for relative,lab in research_databases(db_dir):
                target=backup/'research-history'/relative
                target.parent.mkdir(parents=True,exist_ok=True)
                backup_sqlite(lab,target)
            replace_bytes(journal,json.dumps({'backup':str(backup),'next':after}).encode())
            try:
                for name in sorted(after['files']):
                    path=safe_local(root,name)
                    path.parent.mkdir(parents=True,exist_ok=True)
                    replace_bytes(path,(stage/name).read_bytes())
                for name in set(before['files'])-set(after['files']):
                    safe_local(root,name).unlink()
                replace_bytes(root/MANIFEST,(stage/MANIFEST).read_bytes())
                verify(root,after)
                if (root/'.venv').exists():
                    prepare_venv(root)
                journal.unlink()
            except BaseException:
                recover_update(root,journal)
                print('Actualización revertida a la versión anterior.',file=sys.stderr)
                raise
            print(f"Actualización a {after['version']} verificada. Respaldo en {backup}.",flush=True)


def report(root,offline,fixture=None,period='all',analysis_version=None):
    settings=Settings.load()
    exe=env_python(root)
    python=str(exe) if exe.is_file() else sys.executable
    cmd=[python,'-B','-m','tools.diagnostic_core_r5','--db',str(settings.db_path),
         '--base-url',f'http://127.0.0.1:{settings.port}','--period',period]
    if offline:
        cmd.append('--no-runtime')
    if fixture is not None:
        cmd.extend(('--fixture',str(fixture)))
    if analysis_version is not None:
        cmd.extend(('--analysis-version',analysis_version))
    subprocess.run(cmd,cwd=root,check=True)


def main(argv=None):
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='action',required=True)
    installation=sub.add_parser('install')
    installation.add_argument('--source',type=Path)
    installation.add_argument('--demo',action='store_true')
    installation.add_argument('--start',action='store_true')
    up=sub.add_parser('update')
    up.add_argument('archive',nargs='?',type=Path)
    sub.add_parser('stop')
    sub.add_parser('verify')
    sub.add_parser('start')
    reporting=sub.add_parser('report')
    reporting.add_argument('--offline',action='store_true')
    reporting.add_argument('--fixture',type=int,help='ID para el expediente reconstruido')
    reporting.add_argument('--period', '--periodo',default='all')
    reporting.add_argument('--analysis-version','--version-analizada')
    args=parser.parse_args(argv)
    try:
        if args.action=='install':
            return install(args)
        if args.action=='start':
            exe=env_python(ROOT)
            if not exe.is_file():
                raise ValueError('Ejecuta INSTALAR_Y_INICIAR_WINDOWS.bat primero')
            return subprocess.call([str(exe),str(ROOT/'run.py')],cwd=ROOT)
        if args.action=='stop':
            print('Servidor detenido.' if stop_server(ROOT) else 'El servidor está detenido.')
        elif args.action=='update':
            archive=args.archive
            if not archive and not (ROOT/'.runtime'/'pending-update.json').exists():
                selected=input('Ruta del ZIP completo de actualización: ').strip().strip('"')
                archive=Path(selected) if selected else None
            update(ROOT,archive)
        elif args.action=='verify':
            manifest=verify(ROOT)
            print(f"{manifest['version']} | {len(manifest['files'])} archivos verificados | bases: {sqlite_check(ROOT)}")
        else:
            report(ROOT,args.offline,args.fixture,args.period,args.analysis_version)
        return 0
    except (InstanceBusy, EOFError, OSError, ValueError, sqlite3.Error, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        print(f'Operación detenida. {exc}',file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
