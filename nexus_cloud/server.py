"""HTTPS boundary for the desktop FastAPI app, with an explicit public surface."""
import asyncio
from pathlib import Path
import time
from urllib.parse import parse_qs

from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse

from .security import COOKIE, SESSION_SECONDS, LoginBudget, Sessions

STATIC = Path(__file__).resolve().parent / 'static'
PUBLIC_FILES = {
    '/public/nexus.css': 'nexus.css',
    '/public/nexus.js': 'nexus.js',
}
OWNER_FILES = {
    '/app.webmanifest': 'owner.webmanifest',
    '/owner-app-192.png': 'owner-192.png',
    '/owner-app-512.png': 'owner-512.png',
}
CSP = ("default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; "
       "form-action 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: https:; connect-src 'self'; manifest-src 'self'")


class Portal:
    def __init__(self, core, config, snapshot, panel_template):
        self.core, self.config, self.snapshot = core, config, snapshot
        self.sessions, self.login_budget = Sessions(), LoginBudget()
        self.hash_slot = asyncio.Lock()
        self.cached_at, self.cached = 0., None
        self.private_html = Path(panel_template).read_text(encoding='utf-8').replace(
            '</head>', '<link rel="manifest" href="/app.webmanifest">'
                       '<link rel="apple-touch-icon" href="/owner-app-192.png"></head>', 1).replace(
            '<div class="header-actions">', '<div class="header-actions">'
            '<form method="post" action="/salir"><button class="soft-button" type="submit">Salir</button></form>', 1)

    def response_status(self):
        now = time.monotonic()
        if self.cached is None or now - self.cached_at >= 8:
            self.cached, self.cached_at = self.snapshot(), now
        return JSONResponse(self.cached)

    def login_page(self, note='', status=200):
        # All notes are fixed strings owned by the application.
        page = (STATIC / 'login.html').read_text(encoding='utf-8')
        return HTMLResponse(page.replace('<!--RESULT-->', f'<p class="feedback" role="status">{note}</p>' if note else ''),
                            status_code=status)

    async def login(self, r):
        if self.hash_slot.locked() or not self.login_budget.allow(r.client.host if r.client else 'unknown'):
            return self.login_page('Espera un minuto antes de volver a intentar.', 429)
        if r.headers.get('content-type', '').split(';', 1)[0] != 'application/x-www-form-urlencoded':
            return self.login_page('Usa el formulario de acceso.', 415)
        body = bytearray()
        async for part in r.stream():
            if len(body) + len(part) > 512:
                return self.login_page('Solicitud demasiado larga.', 413)
            body.extend(part)
        try:
            fields = parse_qs(body.decode('utf-8'), max_num_fields=2, strict_parsing=True)
            word = fields.get('password', [''])[0]
        except (UnicodeError, ValueError):
            return self.login_page('No se pudo leer la solicitud.', 400)
        if not 16 <= len(word) <= 128:
            return self.login_page('No se pudo verificar la contraseña.', 401)
        # Refuse extra expensive work rather than creating an unbounded queue.
        if self.hash_slot.locked():
            return self.login_page('Espera antes de volver a intentar.', 429)
        async with self.hash_slot:
            correct = await asyncio.to_thread(self.config.password.matches, word)
        if not correct:
            return self.login_page('No se pudo verificar la contraseña.', 401)
        self.sessions.revoke(r.cookies.get(COOKIE))
        response = RedirectResponse('/panel', 303)
        response.set_cookie(COOKIE, self.sessions.issue(), max_age=SESSION_SECONDS, path='/',
                            secure=True, httponly=True, samesite='strict')
        return response

    async def dispatch(self, r):
        path, method = r.url.path, r.method
        safe = method in ('GET', 'HEAD')
        # The service probe returns no operational or account data.
        if path == '/healthz':
            return PlainTextResponse('ok') if safe else PlainTextResponse('Method not allowed', 405)
        if r.headers.get('host', '').lower() != self.config.host:
            return PlainTextResponse('Host no configurado.', 400)
        owner = self.sessions.valid(r.cookies.get(COOKIE))
        if path in {'/', '/api/public/status', '/robots.txt', *PUBLIC_FILES}:
            if not safe:
                return PlainTextResponse('Vista de solo lectura.', 405)
            if path == '/':
                return FileResponse(STATIC / 'public.html', media_type='text/html')
            if path == '/api/public/status':
                return self.response_status()
            if path == '/robots.txt':
                return PlainTextResponse('User-agent: *\nDisallow: /\n')
            return FileResponse(STATIC / PUBLIC_FILES[path])
        if path == '/entrar' and safe:
            return RedirectResponse('/panel', 303) if owner else self.login_page()
        if not owner and path != '/entrar':
            if path == '/panel' and safe:
                return RedirectResponse('/entrar', 303)
            return JSONResponse({'detail': 'OWNER_ACCESS_REQUIRED'}, 401)
        if not safe and (method != 'POST' or r.headers.get('origin') != self.config.origin):
            return JSONResponse({'detail': 'SAME_ORIGIN_POST_REQUIRED'}, 403)
        if path == '/entrar':
            return await self.login(r)
        if path == '/salir':
            if method != 'POST':
                return PlainTextResponse('Method not allowed', 405)
            self.sessions.revoke(r.cookies.get(COOKIE))
            response = RedirectResponse('/', 303)
            response.delete_cookie(COOKIE, secure=True, httponly=True, samesite='strict')
            return response
        if path == '/panel' and safe:
            return HTMLResponse(self.private_html)
        if path in OWNER_FILES:
            if not safe:
                return PlainTextResponse('Method not allowed', 405)
            media = 'application/manifest+json' if path.endswith('webmanifest') else 'image/png'
            return FileResponse(STATIC / OWNER_FILES[path], media_type=media)
        if not safe and path not in ('/api/refresh', '/api/diagnostic'):
            return PlainTextResponse('Method not allowed', 405)
        return None

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            await self.core(scope, receive, send)
            return
        if scope['type'] == 'websocket':
            await send({'type':'websocket.close','code':1008})
            return
        r = Request(scope, receive)
        response = await self.dispatch(r)
        async def guarded_send(m):
            if m['type'] == 'http.response.start':
                protected = {
                    b'cache-control': b'no-store',
                    b'content-security-policy': CSP.encode('ascii'),
                    b'x-content-type-options': b'nosniff',
                    b'x-frame-options': b'DENY',
                    b'referrer-policy': b'same-origin',
                    b'x-robots-tag': b'noindex, nofollow',
                    b'strict-transport-security': b'max-age=86400',
                }
                m['headers'] = [(k,v) for k,v in m.get('headers',[]) if k.lower() not in protected]
                m['headers'].extend(protected.items())
            await send(m)
        if response is not None:
            await response(scope, receive, guarded_send)
            return
        # Only trusted ASGI state is used by diagnostics. HTTP headers are not proof.
        scope.setdefault('state', {})['nexus_cloud_owner'] = True
        await self.core(scope, receive, guarded_send)
