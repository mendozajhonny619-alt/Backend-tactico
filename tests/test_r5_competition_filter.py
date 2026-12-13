import asyncio
import copy
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

from elite_next.competition_registry import classify_competition
from elite_next.config import Settings
from elite_next.engine import EliteEngine
from elite_next.storage import Store


def fixture(fid, league_id, league_name, country='England', home='Home FC', away='Away FC'):
    return {
        'fixture': {'id': fid, 'date': '2026-12-05T18:00:00+00:00',
                    'status': {'short': '2H', 'elapsed': 65}},
        'league': {'id': league_id, 'name': league_name, 'country': country, 'season': 2026},
        'teams': {'home': {'id': fid*2, 'name': home}, 'away': {'id': fid*2+1, 'name': away}},
        'goals': {'home': 0, 'away': 0},
    }


class R5CompetitionPolicy(unittest.TestCase):
    def test_liga_ii_is_not_mistaken_for_lower_tier_or_reserve(self):
        f = fixture(1, 999, 'Liga II', 'Romania')
        catalog = {'999': {'name': 'Liga II', 'country': 'Romania', 'tier': 'SECOND',
            'enabled': True, 'identity_status': 'MANUAL_IDENTITY_REVIEWED',
            'gender': 'MEN', 'category': 'SENIOR', 'seasons': [2026]}}
        result = classify_competition(f, catalog)
        self.assertTrue(result['eligible'], result)
        self.assertEqual(result['tier'], 'SECOND')

    def test_reserve_team_suffix_is_excluded_but_placeholder_b_is_not(self):
        allowed = fixture(2, 39, 'Premier League', 'England', 'A', 'B')
        reserve = fixture(3, 39, 'Premier League', 'England', 'A', 'Club II')
        self.assertTrue(classify_competition(allowed)['eligible'])
        self.assertEqual(classify_competition(reserve)['reason'], 'AGE_OR_RESERVE')


    def test_country_specific_league_one_does_not_reject_china_second_tier(self):
        from elite_next.competition_registry import verification_candidate
        china = fixture(9, 9999, 'League One', 'China')
        england = fixture(10, 9998, 'League One', 'England')
        self.assertEqual(classify_competition(china)['reason'], 'UNVERIFIED_COMPETITION')
        self.assertTrue(verification_candidate(china))
        self.assertEqual(classify_competition(england)['reason'], 'COUNTRY_SPECIFIC_LOWER_TIER')


    def test_catalog_cannot_enable_an_explicit_third_division(self):
        f=fixture(11,998,'Division 3','Country X')
        catalog={'998':{'name':'Division 3','country':'Country X','tier':'THIRD',
            'enabled':True,'identity_status':'MANUAL_IDENTITY_REVIEWED',
            'gender':'MEN','category':'SENIOR','seasons':[2026]}}
        result=classify_competition(f,catalog)
        self.assertFalse(result['eligible'])
        self.assertEqual(result['reason'],'LOWER_DIVISION')

    def test_friendlies_are_excluded_even_if_legacy_catalog_enabled(self):
        f = fixture(4, 10, 'Friendlies', 'World')
        result = classify_competition(f)
        self.assertFalse(result['eligible'])
        self.assertEqual(result['reason'], 'FRIENDLY_EXCLUDED_BY_POLICY')

    def test_discovery_filters_before_fixture_persistence(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                store = Store(f'{tmp}/live.sqlite')
                cfg = Settings(mode='live',api_key='TEST_KEY',discovery_ttl=60,
                               stats_per_tick=3,coverage_verifications_daily=0)
                engine = EliteEngine(cfg, store)
                eligible = fixture(101, 39, 'Premier League', 'England')
                lower = fixture(102, 183, 'League One', 'England')
                unknown = fixture(103, 99999, 'Unknown Competition', 'Unknownland')
                engine.provider.get = AsyncMock(return_value=[eligible, lower, unknown])
                await engine.discover(force=True)
                self.assertIsNotNone(store.fixture(101))
                self.assertIsNone(store.fixture(102))
                self.assertIsNone(store.fixture(103))
                self.assertEqual(engine.discovery_filter['eligible'], 1)
                self.assertEqual(engine.discovery_filter['excluded'].get('COUNTRY_SPECIFIC_LOWER_TIER'), 1)
                self.assertEqual(engine.discovery_filter['unknown'], 1)
                self.assertTrue(engine.discovery_filter['filtered_before_storage'])
        asyncio.run(run())

    def test_allowlisted_unknown_first_second_waits_metadata_only_for_verification(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                store = Store(f'{tmp}/live.sqlite')
                cfg = Settings(mode='live',api_key='TEST_KEY',discovery_ttl=60,
                               stats_per_tick=3,coverage_verifications_daily=0)
                engine = EliteEngine(cfg, store)
                candidate = fixture(201, 9240, 'Primera B', 'Colombia')
                lower = fixture(202, 183, 'League One', 'England')
                engine.provider.get = AsyncMock(return_value=[candidate, lower])
                await engine.discover(force=True)
                self.assertIsNone(store.fixture(201))
                self.assertIsNone(store.fixture(202))
                self.assertIn((9240, 2026), engine._pending_competition_verifications)
                self.assertEqual(engine.discovery_filter['pending_verification'], 1)
        asyncio.run(run())


    def test_startup_builds_active_set_only_from_eligible_live_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(f'{tmp}/live.sqlite')
            allowed=fixture(401,39,'Premier League','England')
            lower=fixture(402,183,'League One','England')
            for item in (allowed,lower):
                item['_next_seen_at']=datetime.now(timezone.utc).isoformat()
                store.save_fixture(item)
            cfg=Settings(mode='demo')
            engine=EliteEngine(cfg,store)
            async def run():
                try:
                    await engine.start()
                    self.assertIn(401,engine.analyses)
                    self.assertNotIn(402,engine.analyses)
                finally:
                    await engine.stop()
            asyncio.run(run())

    def test_tick_does_not_analyze_legacy_excluded_fixture(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                store = Store(f'{tmp}/live.sqlite')
                cfg = Settings(mode='demo')
                engine = EliteEngine(cfg, store)
                lower = fixture(301, 183, 'League One', 'England')
                lower['_next_seen_at'] = '2026-12-05T18:00:00+00:00'
                store.save_fixture(lower)
                engine.analyze_fixture = Mock(side_effect=AssertionError('excluded fixture analyzed'))
                await engine.tick()
                engine.analyze_fixture.assert_not_called()
                self.assertNotIn(301, engine.analyses)
        asyncio.run(run())
