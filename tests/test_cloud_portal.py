"""Offline verification of the public/owner boundary and genuine local DEMO engine."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from nexus_cloud.public_status import read_status
from nexus_cloud.security import COOKIE, LoginBudget, PortalConfig, Password, Sessions, password_hash
from nexus_cloud.server import Portal
from tools.offline_test import OfflineIsolation

ORIGIN = 'https://nexus.test'
KEY = 'synthetic-credential-never-used-in-live'
PASS = Password(password_hash(KEY))


class CloudPortalTests(unittest.TestCase):
    def test_real_demo_private_and_readonly_public(self):
        with TemporaryDirectory() as td, OfflineIsolation(Path(td)/'demo') as isolation:
            from elite_next import app as local
            portal = Portal(local.app, PortalConfig(ORIGIN, PASS),
                            partial(read_status,local.engine,False),local.BASE/'templates'/'index.html')
            with TestClient(portal, base_url=ORIGIN) as c:
                self.assertEqual(c.get('/healthz').status_code,200)
                r = c.get('/')
                self.assertEqual(r.status_code,200)
                self.assertIn('Monitor de partidos',r.text)
                self.assertEqual(r.headers['cache-control'],'no-store')
                self.assertEqual(c.get('/api/public/status').json()['status'],'DEMO')
                self.assertEqual(c.get('/api/public/status').json()['matches'],[])
                for endpoint in ('/api/dashboard','/api/replay/900001','/api/results','/api/event-ledger',
                                 '/api/diagnostic/download','/api/health','/assets/panel.js','/app.webmanifest'):
                    self.assertEqual(c.get(endpoint).status_code,401,endpoint)
                for endpoint in ('/api/refresh','/api/diagnostic'):
                    self.assertEqual(c.post(endpoint,headers={'Origin':ORIGIN,'X-Jhonny-Report':'local'}).status_code,401,endpoint)
                self.assertEqual(c.post('/api/public/status').status_code,405)
                self.assertEqual(c.get('/panel',follow_redirects=False).headers['location'],'/entrar')
                self.assertEqual(c.post('/entrar',data={'password':KEY}).status_code,403)
                self.assertEqual(c.post('/entrar',data={'password':'wrong-test-password-123'},headers={'Origin':ORIGIN}).status_code,401)
                r=c.post('/entrar',data={'password':KEY},headers={'Origin':ORIGIN},follow_redirects=False)
                self.assertEqual(r.status_code,303)
                self.assertEqual(r.headers['location'],'/panel')
                for text in (COOKIE,'HttpOnly','Secure','SameSite=strict','Path=/'):
                    self.assertIn(text,r.headers['set-cookie'])
                panel=c.get('/panel')
                self.assertEqual(panel.status_code,200)
                self.assertIn('rel="manifest"',panel.text)
                self.assertEqual(c.get('/app.webmanifest').json()['start_url'],'/panel')
                self.assertEqual(c.get('/owner-app-192.png').status_code,200)
                self.assertFalse(c.get('/api/status').json()['official_signals_enabled'])
                self.assertEqual(c.get('/api/dashboard').status_code,200)
                self.assertEqual(c.post('/api/refresh',headers={'Origin':'https://wrong.test'}).status_code,403)
                self.assertEqual(c.post('/api/refresh',headers={'Origin':ORIGIN}).status_code,200)
                self.assertEqual(c.post('/api/diagnostic',headers={'Origin':ORIGIN}).status_code,403)
                with patch.object(local,'run_diagnostic',new_callable=AsyncMock) as task:
                    self.assertEqual(c.post('/api/diagnostic',headers={'Origin':ORIGIN,'X-Jhonny-Report':'local'}).status_code,202)
                    task.assert_awaited_once_with('all',cloud=True)
                self.assertEqual(c.post('/salir',headers={'Origin':ORIGIN},follow_redirects=False).status_code,303)
                self.assertEqual(c.get('/api/status').status_code,401)
                self.assertEqual(c.get('/',headers={'Host':'wrong.test'}).status_code,400)
            self.assertEqual(isolation.blocked_attempts,[])

    def test_public_data_allowlist_and_staleness(self):
        now=datetime.now(timezone.utc); stamp=now.isoformat()
        match={'fixture':{'home':'Equipo A','away':'Equipo B','league':'Liga experimental','minute':42,
                           'period':'1H','score':{'home':0,'away':1},'seen_at':stamp,
                           'history':'secret-marker','home_logo':'hidden'},
               'coverage':{'eligible':True},'brains':{'GOLES':{'state':'CANDIDATE','probability':.74}},
               'raw_provider':'hidden','odds':{'data':'hidden'}}
        fake=SimpleNamespace(active=True,last_scan=stamp,discovery_observed_at=stamp,analyses={123:match},
                             settings=SimpleNamespace(mode='live',live_ready=True,tick_sec=30))
        self.assertEqual(read_status(fake,False,now=now)['matches'],[])
        view=read_status(fake,True,now=now)
        self.assertEqual(view['status'],'LIVE')
        self.assertEqual(view['candidates'],{'GOLES':1,'FT':0,'CORNERS':0})
        self.assertEqual(view['matches'],[{'home':'Equipo A','away':'Equipo B','league':'Liga experimental',
                            'home_score':0,'away_score':1,'period':'1H','minute':42}])
        fake.discovery_observed_at=(now-timedelta(minutes=3)).isoformat()
        self.assertEqual(read_status(fake,True,now=now)['status'],'STALE')
        self.assertEqual(read_status(fake,True,now=now)['matches'],[])

    def test_sessions_and_rate_cap(self):
        moment=[100.]
        clock=lambda:moment[0]
        s=Sessions(clock)
        token=s.issue()
        self.assertTrue(s.valid(token))
        s.revoke(token)
        self.assertFalse(s.valid(token))
        token=s.issue(); moment[0]+=13*3600
        self.assertFalse(s.valid(token))
        budget=LoginBudget(clock)
        self.assertTrue(all(budget.allow('local') for _ in range(6)))
        self.assertFalse(budget.allow('local'))
        self.assertTrue(budget.allow('other'))
        moment[0]+=61
        self.assertTrue(budget.allow('local'))
