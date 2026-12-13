"""R5.4 OpenAI-Master integration tests; no network calls or credentials."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile

from elite_next.ai_audit_r54 import build_daily_impact
from elite_next.brains import master
from elite_next.coordination import candidate_stage
from elite_next.openai_review import current_review_for_digest, validate_review_references
from elite_next.storage import Store

STRONG = {
    'GOLES': {
        'state': 'CANDIDATE', 'strength': 'STRONG', 'line': 2.5,
        'probability': 0.61,
        'model_validation': {'prospective_validated': False},
    }
}


def age(ts):
    if not ts:
        return float('inf')
    dt = datetime.fromisoformat(ts)
    return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())


def review(status='CONSISTENT', check='NONE'):
    return {
        'status': status, 'focus_brain': 'GOLES',
        'explanation': 'Revision de evidencia recibida.',
        'evidence_refs': ['quality.state'], 'contradictions': [],
        'check': check, 'uncertainties': [],
    }


def test_reference_catalog_is_enforced_and_bounded():
    document = {'quality': {'state': 'HIGH'}, 'reference_catalog': ['quality.state']}
    result = validate_review_references(review(), document)
    assert result['valid'] is True
    assert result['reference_catalog_enforced'] is True
    outside = review()
    outside['evidence_refs'] = ['quality.state', 'fixture.minute']
    result = validate_review_references(outside, document)
    assert result['valid'] is False
    assert 'REFERENCE_NOT_IN_REVIEW_CATALOG' in result['errors']
    too_many = review()
    too_many['evidence_refs'] = ['quality.state', 'quality.state', 'quality.state', 'quality.state', 'quality.state']
    result = validate_review_references(too_many, document)
    assert result['valid'] is False
    assert 'TOO_MANY_EVIDENCE_REFERENCES' in result['errors']
    assert 'DUPLICATE_EVIDENCE_REFERENCES' in result['errors']


def test_current_review_selector_skips_newer_stale_hash():
    now = datetime.now(timezone.utc).isoformat()
    rows = [
        {'status': 'SUCCESS', 'at': now, 'detail': {'snapshot_hash': 'newer-stale'}},
        {'status': 'SUCCESS', 'at': now, 'detail': {'snapshot_hash': 'current-hash'}},
        {'status': 'ERROR', 'at': now, 'detail': {'snapshot_hash': 'current-hash'}},
    ]
    selected = current_review_for_digest(rows, 'current-hash', age, max_age_seconds=180)
    assert selected is rows[1]
    assert current_review_for_digest(rows, 'missing-hash', age) is None


def test_master_maps_openai_verdict_to_action_without_authorizing_signal():
    cases = [
        ('CONSISTENT', 'NONE', 'REVIEWED_NO_OVERRIDE', 'AI_CONSISTENT_REVIEWED'),
        ('CONSISTENT', 'REFRESH_STATS', 'VERIFY_BEFORE_ADVANCE', 'AI_CONSISTENT_CHECK_PENDING'),
        ('REASSESS', 'VERIFY_SCORE', 'HOLD_AND_VERIFY', 'AI_REASSESSMENT_ON_HOLD'),
        ('BLOCK_RECOMMENDED', 'NONE', 'BLOCK_RECOMMENDED_PENDING_MASTER_REVIEW', 'AI_CRITICAL_RISK_ON_HOLD'),
        ('INSUFFICIENT_EVIDENCE', 'NONE', 'HOLD_INSUFFICIENT_EVIDENCE', 'AI_INSUFFICIENT_EVIDENCE_ON_HOLD'),
    ]
    for verdict, check, action, stage in cases:
        decision = master(
            {'eligible': True}, {'state': 'HIGH'}, STRONG, 'live', review(verdict, check)
        )
        assert decision['official_status'] == 'NO_BET'
        assert decision['can_publish'] is False
        assert decision['candidate_review']['master_action'] == action
        assert decision['candidate_review']['status'] == stage
        assert decision['candidate_review']['officially_authorized'] is False


def test_insufficient_evidence_is_visible_in_master_reason_codes():
    decision = master(
        {'eligible': True}, {'state': 'HIGH'}, STRONG, 'live',
        review('INSUFFICIENT_EVIDENCE', 'NONE')
    )
    assert 'OPENAI_EVIDENCE_INSUFFICIENT' in decision['reason_codes']


def test_daily_impact_distinguishes_official_and_candidate_changes():
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / 'r54.sqlite')
        day = datetime.now(timezone.utc).date().isoformat()
        store.collaboration_event(
            123, 'REVIEW_CONSIDERED_BY_MASTER', verdict='CONSISTENT', check='NONE',
            master_before='NO_BET', master_after='NO_BET',
            details={'changed_candidate_stage': True, 'master_action': 'REVIEWED_NO_OVERRIDE'}
        )
        store.collaboration_event(
            123, 'MASTER_REVIEW_DECISION', verdict='CONSISTENT', check='NONE',
            master_before='NO_BET', master_after='NO_BET',
            details={'master_action': 'REVIEWED_NO_OVERRIDE'}
        )
        store.log_ai_dispatch(123, 'STRONG_AUDIT', 'OPENAI_REVIEW_READY', {'quality': 'HIGH'})
        impact = build_daily_impact(store, day=day)
        assert impact['official_master_status_changes'] == 0
        assert impact['candidate_review_state_changes'] == 1
        assert impact['master_actions']['REVIEWED_NO_OVERRIDE'] == 1
        assert impact['openai_dispatch_reasons']['OPENAI_REVIEW_READY'] == 1
        assert impact['genuine_improvement_proven'] is False


def test_openai_review_metadata_is_recorded_without_network():
    import asyncio
    import json
    from unittest.mock import patch
    from elite_next.config import Settings
    from elite_next.openai_review import Reviewer

    answer = review('CONSISTENT', 'NONE')

    class Response:
        status_code = 200
        headers = {}
        def json(self):
            return {
                'status': 'completed', 'model': 'gpt-6-luna',
                'output': [{'type': 'message', 'content': [
                    {'type': 'output_text', 'text': json.dumps(answer)}]}],
                'usage': {'input_tokens': 100, 'output_tokens': 30},
            }
        def raise_for_status(self): return None

    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return False
        async def post(self, *args, **kwargs): return Response()

    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / 'openai.sqlite')
        settings = Settings(mode='live', api_key='fake', openai_key='fake', openai_enabled=True,
                            openai_calls_day=24, openai_daily_budget_usd=.10)
        reviewer = Reviewer(settings, store)
        reviewer.next32_protocol = True
        payload = {
            'fixture_id': 1001,
            'fixture': {'minute': 70, 'score': {'home': 1, 'away': 0}, 'period': '2H'},
            'quality': {'state': 'HIGH'}, 'brains': STRONG,
            'snapshot_fingerprint': 'snap-1001',
        }
        async def run():
            with patch('elite_next.openai_review.httpx.AsyncClient', return_value=Client()):
                return await reviewer.review(1001, payload)
        result = asyncio.run(run())
        assert result['status'] == 'SUCCESS'
        assert result['dossier_bytes'] > 0
        assert result['dossier_bytes'] <= result['dossier_limit_bytes']
        assert result['response_latency_ms'] >= 0
        assert result['reference_validation']['valid'] is True
        assert result['reviewed_at']
