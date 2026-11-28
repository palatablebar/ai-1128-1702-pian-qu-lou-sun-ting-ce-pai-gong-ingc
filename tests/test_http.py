import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from meterdistrict.api import create_app
from meterdistrict.listening_register.storage import AcousticLog
from meterdistrict.settings import DEFAULT_BUDGET


@pytest.fixture
def client(listening_route_desk, tmp_path):
    return TestClient(create_app(listening_route_desk, AcousticLog(tmp_path / 'integration.sqlite3')))


def test_health_and_model_backcheck(client, listening_route_desk):
    health = client.get('/healthz').json()
    assert health['status'] == 'ok' and health['live'] == len(listening_route_desk.active_district_watchs)
    validation = client.get('/api/model/backcheck').json()
    assert validation['usable']
    assert validation['overall']['count'] == len(listening_route_desk.district_watch_population.acoustic_recheck_holdout)
    assert client.get('/docs').status_code == 200


def test_http_publish_replay_and_csv_readback(client):
    result = client.get('/api/plan').json()
    payload = {'document': result['document'], 'expected_version': result['version'],
               'budget': result['plan']['budget'], 'operator': '接口回归验证'}
    published = client.post('/api/releases', json=payload)
    assert published.status_code == 200
    retry = client.post('/api/releases', json=payload)
    assert retry.json()['replay']
    frozen = client.get('/api/releases/1').json()
    assert frozen['plan'] == result['plan']
    sheet = client.get('/api/plan.csv')
    assert sheet.status_code == 200
    assert 'attachment' in sheet.headers['content-disposition']
    records = list(csv.reader(io.StringIO(sheet.text.lstrip('\ufeff'))))
    assert len(records) == len(frozen['plan']['rows']) + 1


def test_conflict_and_not_found_have_explicit_codes(client):
    result = client.get('/api/plan').json()
    payload = {'document': result['document'], 'expected_version': 2,
               'budget': result['plan']['budget'], 'operator': '未刷新台账'}
    assert client.post('/api/releases', json=payload).status_code == 409
    assert client.get('/api/releases/99').status_code == 404
    assert client.get('/api/tickets/missing').status_code == 404


def test_http_rejects_invalid_capacity_and_streams_sample_intake(client):
    assert client.get('/api/plan?budget=151').status_code == 422
    assert client.post('/api/inbox/check', content=b'wrong').status_code == 422
    assert client.post('/api/inbox/check', content=b'ab' * (128*1024 + 1)).status_code == 413
    count = client.get('/api/inbox').json()['counts']['training']
    assert count > 200


def test_root_ui_public_surface_matches_delivery(client):
    has_page = (Path(__file__).resolve().parents[1] / 'frontend' / 'index.html').is_file()
    root = client.get('/')
    assert root.status_code == (200 if has_page else 404)
    if has_page:
        assert '<html lang="zh-CN">' in root.text
        assert client.get('/assets/workbench.js').status_code == 200


def test_secondary_workflow_routes_read_actual_observations(client, listening_route_eligible, listening_route_desk):
    logger_revision = client.get(f'/api/tickets/{listening_route_eligible.key}/observations').json()
    assert logger_revision['key'] == listening_route_eligible.key
    assert any(event['selected'] for event in logger_revision['events'])
    water_loss_estimate_sensitivity = client.get(f'/api/tickets/{listening_route_eligible.key}/sensitivity').json()
    assert len(water_loss_estimate_sensitivity['signals']) == 3
    population = client.get('/api/model/population').json()
    assert all(sum(row['current']) == len(listening_route_desk.active_district_watchs) for row in population['population'])
    delta = client.get('/api/plan/compare?before=0&after=30').json()
    assert delta['after_scheduled'] >= len(delta['in']) and delta['after_scheduled'] > delta['before_scheduled']
    assert client.get('/api/release-compare?before=1&after=2').status_code == 404


def test_release_comparison_only_reads_immutable_issued_versions(client):
    for number, budget in enumerate((DEFAULT_BUDGET, DEFAULT_BUDGET + 1)):
        gauge_edition_snapshot = client.get('/api/plan', params={'budget': budget}).json()
        payload = {'document': gauge_edition_snapshot['document'], 'expected_version': number,
                   'budget': budget, 'operator': '当班登记人'}
        assert client.post('/api/releases', json=payload).json()['version'] == number + 1
    over = client.get('/api/release-compare?before=1&after=2').json()
    assert over['from']['version'] == 1
    assert over['to']['version'] == 2
    assert all(item['fields'] for item in over['changed'])
    same = client.get('/api/release-compare?before=1&after=1').json()
    assert same['from'] == same['to']
    assert not same['changed']


def test_audit_endpoints_read_existing_plan_and_model_reports(client):
    from meterdistrict.settings import DEFAULT_BUDGET
    acoustic_log_history = client.get('/api/dispatch-history',params={'area':'东区-1'})
    assert acoustic_log_history.status_code == 200 and 'rows' in acoustic_log_history.json()
    for path in ['/api/model/dispersion','/api/model/worst-cases?limit=3','/api/model/release-gate','/api/budget-curve?maximum=15&step=5']:
        response = client.get(path)
        assert response.status_code == 200, (path,response.text)
    listening_route_unmet = client.get('/api/plan/unmet').json()
    assert isinstance(listening_route_unmet['rows'],list)
    assert client.get('/api/dispatch-history?area=',).status_code == 422
    assert client.get('/api/model/worst-cases?limit=21').status_code == 422
    gauge_edition_snapshot = client.get('/api/plan').json()
    client.post('/api/releases',json={'document':gauge_edition_snapshot['document'],'expected_version':0,'budget':DEFAULT_BUDGET,'operator':'核验员'})
    summarize_acoustic_log = client.get('/api/releases/1/summary')
    assert summarize_acoustic_log.status_code == 200
    assert summarize_acoustic_log.json()['issued_at'] and summarize_acoustic_log.json()['document'] == gauge_edition_snapshot['document']
    assert client.get('/api/releases/0/summary').status_code == 404


def test_night_dispatch_checklist_and_csv_endpoints(client, listening_route_desk):
    payload = client.get('/api/night-dispatch').json()
    assert payload['frozen_at']
    assert set(payload['counts']) == {'formal_leak_survey', 'evidence_topup', 'backup_queue', 'held'}
    assert payload['capacity_guard']['ok']
    # 学校正式查漏必须带备用班组，补证不消耗资源。
    for row in payload['dispositions']:
        if row['disposition'] == 'formal_leak_survey' and row['is_school']:
            assert row['backup_team_attached']
        if row['disposition'] == 'evidence_topup':
            assert row['resource_units'] == [0, 0, 0]
    # 裁决存在且两种策略后果可见；策略可切换。
    assert payload['arbitration']['policy'] == 'risk_first'
    switched = client.get('/api/night-dispatch', params={'policy': 'evidence_first'}).json()
    assert switched['arbitration']['policy'] == 'evidence_first'
    assert client.get('/api/night-dispatch', params={'policy': 'bad'}).status_code == 422
    # 漂移重跑保持一致去向和版本。
    assert payload['drift']['same_dispositions'] and payload['drift']['same_version']
    # 迟到修订留痕。
    assert any(e['kind'] == 'revision' for e in payload['late_registry'])

    sheet = client.get('/api/night-dispatch.csv')
    assert sheet.status_code == 200 and 'attachment' in sheet.headers['content-disposition']
    records = list(csv.reader(io.StringIO(sheet.text.lstrip('﻿'))))
    assert len(records) == len(payload['dispositions']) + 1


def test_operations_audit_routes_have_real_payloads(client, listening_route_desk):
    listening_route_channels = client.get('/api/plan/channels')
    assert listening_route_channels.status_code == 200
    assert [item['opening'] for item in listening_route_channels.json()['channels']] == list(listening_route_desk.listening_route_capacity(listening_route_desk.listening_route()['budget']).listening_route_channels)
    logger_revision = client.get('/api/vintages')
    assert logger_revision.status_code == 200
    assert logger_revision.json()['to'] > logger_revision.json()['from']
    assert len(logger_revision.json()['changes']) >= 1


def test_native_evidence_survives_export_and_immutable_release(client):
    listening_route = client.get('/api/plan').json()
    rows = listening_route['plan']['rows']
    scheduled = next(row for row in rows if row['status'] == 'scheduled')
    live_flow_test = next(row for row in rows if row['status'] == 'held')
    proof = scheduled['operational_evidence']
    assert len(proof['quantities']) == 4
    assert all(isinstance(amount, (int, float)) and amount >= 0 for amount in proof['quantities'].values())
    assert not live_flow_test['operational_evidence']['quantities']
    details = client.get('/api/tickets/' + scheduled['key']).json()
    assert len(details['indicators']) == 2
    assert all({'signal', 'label', 'value', 'uses_imputation'} <= item.keys() for item in details['indicators'])
    district_watch_columns = next(csv.reader(io.StringIO(client.get('/api/plan.csv').text.lstrip('\ufeff'))))
    assert proof['name'] == district_watch_columns[-1]
    request = {'budget': listening_route['plan']['budget'], 'document': listening_route['document'],
               'expected_version': listening_route['version'], 'operator': '原始表字段验收'}
    assert client.post('/api/releases', json=request).status_code == 200
    issued = client.get('/api/releases/1').json()['plan']['rows']
    assert next(row for row in issued if row['key'] == scheduled['key'])['operational_evidence'] == proof
