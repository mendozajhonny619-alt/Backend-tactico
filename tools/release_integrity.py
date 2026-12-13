"""One manifest for the full distribution and its future offline updates."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile

PACKAGE = 'JHONNY_ELITE_FINAL'
MANIFEST = 'MANIFIESTO.json'
ROOT_FILES = {
    '.env.example', 'README.md', 'VERSION.json', 'requirements.txt', 'requirements-test.txt',
    'coverage_catalog.json', 'run.py', 'INICIAR_WINDOWS.bat', 'DETENER_WINDOWS.bat',
    'ACTUALIZAR_WINDOWS.bat', 'GENERAR_INFORME.bat', 'VERIFICAR_SISTEMA.bat',
    'INSTALAR_Y_INICIAR_WINDOWS.bat',
}
TREE_TYPES = {
    'elite_next': {'.py', '.html', '.css', '.js', '.png', '.jpg'},
    'tools': {'.py'},
    'tests': {'.py'},
    'docs': {'.md'},
    'models': {'.txt'},
}
REQUIRED = ROOT_FILES | {
    'elite_next/app.py', 'elite_next/version.py', 'elite_next/engine.py', 'elite_next/templates/index.html',
    'tools/manage.py', 'tools/release_integrity.py', 'tools/local_runtime.py',
    'docs/INFORME_TECNICO.md', 'models/README.txt',
}
DIGEST = re.compile(r'[a-f0-9]{64}')
VERSION = re.compile(r'(\d+)\.(\d+)\.(\d+)-[A-Z0-9-]+')
DEVICE = re.compile(r'(?i)^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?$')


def allowed(name):
    if not isinstance(name, str) or '\\' in name or ':' in name or '\0' in name:
        return False
    path = PurePosixPath(name)
    if str(path) != name or path.is_absolute():
        return False
    if name in ROOT_FILES:
        return True
    if any(part in {'.', '..', '__pycache__'} or part.startswith('.') or part.endswith((' ','.'))
           or DEVICE.fullmatch(part) for part in path.parts):
        return False
    return len(path.parts)>1 and path.suffix in TREE_TYPES.get(path.parts[0], set())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_manifest(document):
    if not isinstance(document, dict) or document.get('format') != 1 or document.get('package') != PACKAGE:
        raise ValueError('Manifiesto de distribución inválido')
    if not VERSION.fullmatch(str(document.get('version') or '')):
        raise ValueError('Versión del manifiesto inválida')
    files = document.get('files')
    if not isinstance(files, dict) or not REQUIRED.issubset(files):
        raise ValueError('El manifiesto no contiene todos los archivos necesarios')
    if len({name.casefold() for name in files}) != len(files):
        raise ValueError('El manifiesto contiene rutas duplicadas en Windows')
    if any(not allowed(name) or not isinstance(value, str) or not DIGEST.fullmatch(value)
           for name,value in files.items()):
        raise ValueError('Manifiesto con rutas o hashes inválidos')
    return document


def manifest_at(root):
    return validate_manifest(json.loads((root/MANIFEST).read_text(encoding='utf-8')))


def safe_local(root, name):
    path = root / name
    if path.resolve() != path.absolute() or root not in path.resolve().parents:
        raise ValueError(f'Ruta de software insegura: {name}')
    return path


def verify(root, manifest=None):
    root = Path(root).resolve()
    record = manifest_at(root) if manifest is None else validate_manifest(manifest)
    for name, expected in sorted(record['files'].items()):
        path = safe_local(root,name)
        if not path.is_file() or digest(path.read_bytes()) != expected:
            raise ValueError(f'Archivo ausente o alterado: {name}')
    metadata = json.loads((root/'VERSION.json').read_text(encoding='utf-8'))
    if metadata.get('version') != record['version'] or metadata.get('official_signals') is not False:
        raise ValueError('La versión o el modo de la distribución son inconsistentes')
    return record


def unpack_release(path, target):
    with zipfile.ZipFile(path) as z:
        members={}
        total=0
        for member in z.infolist():
            name = member.filename.removeprefix(PACKAGE+'/')
            if not member.filename.startswith(PACKAGE+'/') or not (name==MANIFEST or allowed(name)):
                raise ValueError('El ZIP contiene rutas ajenas a la distribución')
            if member.is_dir() or stat.S_IFMT(member.external_attr >> 16) not in (0,stat.S_IFREG) or member.flag_bits&1:
                raise ValueError('Tipo de archivo inválido en el ZIP')
            if name.casefold() in members:
                raise ValueError('El ZIP contiene rutas repetidas')
            total+=member.file_size
            if total>128*1024*1024 or member.file_size>24*1024*1024:
                raise ValueError('El ZIP supera el tamaño permitido de software')
            members[name.casefold()]=(name,member)
        if MANIFEST.casefold() not in members:
            raise ValueError('Falta el manifiesto del ZIP')
        manifest = validate_manifest(json.loads(z.read(members[MANIFEST.casefold()][1])))
        if {name for name,_ in members.values()} != set(manifest['files']) | {MANIFEST}:
            raise ValueError('El contenido del ZIP y el manifiesto difieren')
        for name,member in members.values():
            blob=z.read(member)
            if name!=MANIFEST and digest(blob)!=manifest['files'][name]:
                raise ValueError(f'Hash incorrecto en el ZIP: {name}')
            destination=target/name
            destination.parent.mkdir(parents=True,exist_ok=True)
            destination.write_bytes(blob)
    return verify(target,manifest)


def build(root, output):
    root, output = Path(root).resolve(), Path(output).resolve()
    inputs = {name: root/name for name in ROOT_FILES if (root/name).is_file()}
    for directory in TREE_TYPES:
        inputs.update({p.relative_to(root).as_posix():p for p in (root/directory).rglob('*')
                       if p.is_file() and allowed(p.relative_to(root).as_posix())})
    files = {name:safe_local(root,name).read_bytes() for name in sorted(inputs)}
    meta=json.loads(files['VERSION.json'])
    for line in files['.env.example'].decode().splitlines():
        if line.startswith(('JE_API_FOOTBALL_KEY=','JE_OPENAI_KEY=')) and line.split('=',1)[1].strip():
            raise ValueError('La plantilla pública contiene una credencial')
    manifest=validate_manifest({'format':1,'package':PACKAGE,'version':meta['version'],
                                'files':{name:digest(body) for name,body in files.items()}})
    blob=(json.dumps(manifest,indent=2,sort_keys=True)+'\n').encode()
    (root/MANIFEST).write_bytes(blob)
    verify(root,manifest)
    scratch=output.with_suffix('.tmp')
    try:
        with zipfile.ZipFile(scratch,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=8) as app_zip:
            for name,body in sorted({**files,MANIFEST:blob}.items()):
                info=zipfile.ZipInfo(PACKAGE+'/'+name)
                info.compress_type=zipfile.ZIP_DEFLATED
                info.external_attr=(stat.S_IFREG|0o644)<<16
                app_zip.writestr(info,body)
        scratch.replace(output)
    finally:
        if scratch.exists():
            scratch.unlink()
    return manifest
