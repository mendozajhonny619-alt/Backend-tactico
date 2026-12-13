import asyncio
import tempfile
from unittest.mock import AsyncMock
from elite_next.config import Settings
from elite_next.engine import EliteEngine
from elite_next.storage import Store


def test_manual_refresh_starts_one_forced_discovery_and_cooldown():
    async def run():
        with tempfile.TemporaryDirectory() as tmp:
            cfg=Settings(mode='live',api_key='TEST_KEY')
            engine=EliteEngine(cfg,Store(f'{tmp}/live.sqlite'))
            engine._refresh_live_network=AsyncMock()
            first=await engine.request_manual_refresh()
            assert first['status']=='STARTED'
            await engine._network_task
            engine._refresh_live_network.assert_awaited_once_with(force_discovery=True)
            second=await engine.request_manual_refresh()
            assert second['status']=='COOLDOWN'
            assert second['retry_after_seconds']>0
    asyncio.run(run())


def test_manual_refresh_does_not_duplicate_running_network_task():
    async def run():
        with tempfile.TemporaryDirectory() as tmp:
            cfg=Settings(mode='live',api_key='TEST_KEY')
            engine=EliteEngine(cfg,Store(f'{tmp}/live.sqlite'))
            gate=asyncio.Event()
            async def pending(**kwargs):
                await gate.wait()
            engine._refresh_live_network=pending
            engine._network_task=asyncio.create_task(pending(force_discovery=False))
            result=await engine.request_manual_refresh()
            assert result['status']=='ALREADY_RUNNING'
            gate.set();await engine._network_task
    asyncio.run(run())


def test_demo_refresh_does_not_call_external_provider():
    async def run():
        with tempfile.TemporaryDirectory() as tmp:
            cfg=Settings(mode='demo')
            engine=EliteEngine(cfg,Store(f'{tmp}/live.sqlite'))
            engine.provider.get=AsyncMock(side_effect=AssertionError('no provider call in demo'))
            result=await engine.request_manual_refresh()
            assert result['status']=='LOCAL_REFRESHED'
            engine.provider.get.assert_not_called()
    asyncio.run(run())

def test_manual_refresh_endpoint_is_registered():
    from elite_next.app import app
    routes=[(route.path,getattr(route,'methods',set())) for route in app.routes]
    assert any(path=='/api/refresh' and 'POST' in methods for path,methods in routes)
