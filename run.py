"""Start the sole JHONNY ELITE application on loopback."""
import argparse
import asyncio
from pathlib import Path
import socket
import sys
import webbrowser

from elite_next.config import Settings
from tools.local_runtime import InstanceBusy, instance_lock, server_control

ROOT=Path(__file__).resolve().parent


async def serve(sock, stop, reveal):
    import uvicorn
    server=uvicorn.Server(uvicorn.Config('elite_next.app:app',access_log=False,timeout_graceful_shutdown=18))

    async def watch():
        opened=False
        while not server.should_exit:
            if stop.is_file():
                server.should_exit=True
            if reveal and server.started and not opened:
                opened=True
                await asyncio.to_thread(webbrowser.open,f'http://127.0.0.1:{sock.getsockname()[1]}/panel')
            await asyncio.sleep(.25)

    monitor=asyncio.create_task(watch())
    try:
        await server.serve(sockets=[sock])
    finally:
        monitor.cancel()
        await asyncio.gather(monitor,return_exceptions=True)
    return 0 if server.started else 1


def main():
    flags=argparse.ArgumentParser()
    flags.add_argument('--no-browser',action='store_true')
    args=flags.parse_args()
    settings=Settings.load()
    try:
        with instance_lock(ROOT) as runtime:
            if (runtime/'pending-update.json').is_file():
                raise ValueError('Actualización incompleta. Ejecuta ACTUALIZAR_WINDOWS.bat para recuperar el respaldo.')
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',settings.port))
                sock.listen(128)
                sock.setblocking(False)
                print(f'JHONNY ELITE | {settings.mode.upper()} SHADOW | http://127.0.0.1:{settings.port}/panel',flush=True)
                with server_control(runtime) as stop:
                    return asyncio.run(serve(sock,stop,sys.platform=='win32' and not args.no_browser))
    except (InstanceBusy, OSError, ValueError) as exc:
        print(f'Inicio detenido. {exc}',file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
