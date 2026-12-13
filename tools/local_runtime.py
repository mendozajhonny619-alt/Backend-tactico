"""Local single-instance lock and a token-scoped graceful stop request."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
import time
import uuid


class InstanceBusy(RuntimeError):
    pass


@contextmanager
def instance_lock(root):
    runtime=Path(root)/'.runtime'
    runtime.mkdir(exist_ok=True)
    with (runtime/'instance.lock').open('a+b') as lock:
        if lock.seek(0, os.SEEK_END)==0:
            lock.write(b'0')
            lock.flush()
        lock.seek(0)
        if os.name=='nt':
            import msvcrt
            try:
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError as exc:
                raise InstanceBusy('JHONNY ELITE ya está activo o se está instalando') from exc
        else:
            import fcntl
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise InstanceBusy('JHONNY ELITE ya está activo o se está instalando') from exc
        yield runtime


@contextmanager
def server_control(runtime):
    token = uuid.uuid4().hex
    published=runtime/'server.json'
    pending=runtime/('server-'+token+'.tmp')
    stop=runtime/('stop-'+token)
    pending.write_text(json.dumps({'token':token,'pid':os.getpid()}),encoding='utf-8')
    pending.replace(published)
    try:
        yield stop
    finally:
        published.unlink(missing_ok=True)
        stop.unlink(missing_ok=True)


def stop_server(root,wait=20):
    root=Path(root)
    try:
        with instance_lock(root):
            return False
    except InstanceBusy:
        pass
    runtime=root/'.runtime'
    try:
        token=json.loads((runtime/'server.json').read_text(encoding='utf-8'))['token']
        if uuid.UUID(hex=token).hex!=token:
            raise ValueError('token')
    except (OSError, TypeError, ValueError, KeyError) as exc:
        raise InstanceBusy('La instalación está ocupada o el servidor aún está arrancando') from exc
    (runtime/('stop-'+token)).touch()
    until=time.monotonic()+wait
    while time.monotonic()<until:
        try:
            with instance_lock(root):
                return True
        except InstanceBusy:
            time.sleep(.2)
    raise InstanceBusy('El servidor sigue cerrando sus operaciones')
