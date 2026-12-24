"""A2UI admin surfaces: official schema validation, allowlist, authorization and secrets."""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from a2ui.core.catalog import Catalog
from a2ui.core.processing.message_processor import MessageProcessor, MessageProcessorOptions
from a2ui.core.validation.payload_validator import STRICT_VALIDATION
from sqlalchemy.orm import Session

from app import a2ui
from app.models import AuditLog, ClientKey, ModelPrice, ProviderConnection, UsageRecord
from test_api import admin, context
from test_trusted_proxy import signing

ROOT = Path(__file__).resolve().parents[2]
CATALOG = json.loads((ROOT / 'docs/a2ui-catalog.json').read_text())
FIXTURE = ROOT / 'frontend/tests/a2ui-surfaces.json'
# Would be markup, a binding, an expression or a second line in a careless renderer.
HOSTILE = '<img src=x onerror=alert(1)> **b** [x](javascript:1) ${/form/name} {"@path":"/form"}'
NOW = '2026-01-02T03:04:05Z'


def render(messages):
    """Apply messages with the official A2UI processor, which rejects any schema error."""
    errors = []
    processor = MessageProcessor([Catalog.from_json(CATALOG)], options=MessageProcessorOptions(
        validation_config=STRICT_VALIDATION, error_handler=errors.append))
    processor.process_messages(messages)
    assert errors == []
    created = [message['createSurface'] for message in messages if 'createSurface' in message]
    assert len(created) == 1
    return created[0]


def show(client, surface_name, /, headers=None, **params):
    response = client.get(f'/admin/a2ui/surfaces/{surface_name}', params=params, headers=headers or admin())
    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'no-store'
    return render(response.json()['messages'])


def event(action_name, surface='confirm', /, **values):
    return {'version': '1.0', 'action': {'name': action_name, 'surfaceId': f'magpie_{surface}', 'sourceComponentId': 'c1',
                                         'timestamp': NOW, 'context': values}}


def send(client, action_name, surface='confirm', /, headers=None, **values):
    return client.post('/admin/a2ui/actions', headers={**admin(), **(headers or {})}, json=event(action_name, surface, **values))


def done(response):
    assert response.status_code == 200, response.text
    return render(response.json()['messages'])


def titles(surface, key='rows'):
    return [item['title'] for item in surface['dataModel'].get(key, [])]


def lines(surface, index=0, key='rows'):
    return [item['text'] for item in surface['dataModel'][key][index]['lines']]


def seed(client, name='Test provider', alias='chat'):
    """One provider with a generated key and one generation model."""
    provider = client.post('/admin/providers', headers=admin(), json={'name': name, 'provider_type': 'openai', 'api_key': 'generated-provider-secret'}).json()['id']
    model = client.post('/admin/models', headers=admin(), json={'alias': alias, 'upstream_model': 'vendor/chat', 'provider_id': provider, 'operations': ['generation']}).json()['id']
    return provider, model


def add_usage(db, **changes):
    values = dict(request_id='11111111-1111-4111-8111-111111111111', root_request_id='11111111-1111-4111-8111-111111111111', attempt_number=1,
                  operation='generation', status='success', started_at=datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc))
    with Session(db) as session:
        session.add(UsageRecord(**{**values, **changes}))
        session.commit()


def test_catalog_is_the_one_surfaces_name():
    assert CATALOG['catalogId'] == a2ui.CATALOG_ID
    assert 'obscured' not in json.dumps(CATALOG['components']['TextField']['allOf'][1]['properties']['variant']['enum'])


def test_every_surface_is_valid_and_keeps_stored_values_out_of_the_component_tree(context):
    client, db = context
    provider, model = seed(client, HOSTILE)
    client.put(f'/admin/models/{model}', headers=admin(), json={'alias': 'chat', 'upstream_model': 'vendor/chat', 'provider_id': provider,
                                                              'operations': ['generation'], 'description': HOSTILE})
    client.post('/admin/prices', headers=admin(), json={'model_id': model, 'currency': 'USD', 'basis': 'tokens', 'input_per_million': '0.00000001', 'output_per_million': '10'})
    key = client.post('/admin/api-keys', headers=admin(), json={'name': HOSTILE, 'model_ids': [model]}).json()
    started = '22222222-2222-4222-8222-222222222222'
    add_usage(db, model_id=model, client_key_id=key['id'], provider_name_snapshot=HOSTILE, upstream_model_snapshot=HOSTILE)
    add_usage(db, request_id=started, root_request_id=started, model_id=model, status='started')
    surfaces = {
        'models': {}, 'model_new': {}, 'model_form': {'model_id': model}, 'prices': {'model_id': model},
        'providers': {}, 'provider_new': {}, 'provider_form': {'provider_type': 'exaone', 'model_group': 'embedding'},
        'provider_name': {'provider_id': provider}, 'provider_group': {'provider_id': provider},
        'keys': {}, 'key_form': {'key_id': key['id']}, 'usage': {}, 'requests': {}, 'request_resolve': {'request_id': started},
        'audit': {}, 'retention': {}, 'retention_confirm': {'usage_days': 1, 'audit_days': 1},
        'confirm': {'action': 'provider_key_remove', 'id': provider}}
    routes = {path.rsplit('/', 1)[1] for path in client.app.openapi()['paths'] if '/a2ui/surfaces/' in path}
    assert set(surfaces) == routes
    seen = 0
    for name, params in surfaces.items():
        surface = show(client, name, **params)
        assert surface['surfaceId'] == f'magpie_{name}'
        tree, data = json.dumps(surface['components']), json.dumps(surface['dataModel'])
        assert 'onerror' not in tree and 'vendor/chat' not in tree
        assert 'generated-provider-secret' not in data and key['key'] not in data
        seen += 'onerror' in data
        # Only a button may act, and only with a known event.
        for component in surface['components']:
            if component['component'] == 'Button':
                assert component['action']['event']['name'] in {'open', *a2ui.ACTIONS}
    assert seen >= 10


def test_links_point_to_existing_surfaces(context):
    client, _ = context
    seed(client)
    client.post('/admin/api-keys', headers=admin(), json={'name': 'app', 'model_ids': [1]})
    checked = 0
    for name in ('models', 'model_new', 'providers', 'provider_new', 'keys'):
        for item in show(client, name)['dataModel']['rows']:
            for link in item['actions']:
                assert link['hint'].startswith(item['title'])
                show(client, link['surface'], **link['params'])
                checked += 1
    assert checked > 60


def test_model_and_price_slice(context):
    client, db = context
    provider, _ = seed(client)
    created = done(send(client, 'model_create', 'model_form', provider_id=[str(provider)], operations=['decision'], alias='judge',
                        upstream_model='vendor/judge', description='', max_input_tokens='4096', supports_streaming=['false'], supports_tools=[''], supports_reasoning=[]))
    assert created['surfaceId'] == 'magpie_models' and created['dataModel']['notices'] == [{'text': 'judge 모델을 등록했습니다.'}]
    model = next(item for item in client.get('/admin/models', headers=admin()).json() if item['alias'] == 'judge')
    assert (model['max_input_tokens'], model['supports_streaming'], model['supports_tools'], model['description']) == (4096, False, None, None)

    form = show(client, 'prices', model_id=model['id'], basis='question')
    assert form['dataModel']['form'] == {'model_id': model['id'], 'operation': 'decision', 'basis': 'question', 'currency': '', 'per_question': ''}
    priced = done(send(client, 'price_create', 'prices', **{**form['dataModel']['form'], 'currency': 'USD', 'per_question': '0.02000000'}))
    assert titles(priced) == ['현재 적용'] and lines(priced)[1] == '질문당 0.02 USD'
    tokens = done(send(client, 'price_create', 'prices', model_id=model['id'], operation='decision', basis='tokens', currency='USD',
                       input_per_million='0.00000001', output_per_million='10', cached_input_per_million='', cache_write_per_million=''))
    assert titles(tokens) == ['현재 적용', '이전 가격']
    assert lines(tokens)[1] == '입력 0.00000001 · 출력 10 USD (100만 토큰당)'

    done(send(client, 'model_update', 'model_form', model_id=model['id'], provider_id=[str(provider)], operations=['decision'], alias='judge',
              upstream_model='vendor/other', description='', max_input_tokens=''))
    assert titles(show(client, 'prices', model_id=model['id'])) == ['적용 안 함 (공급자 또는 모델 ID 변경 전)'] * 2
    assert titles(show(client, 'models', operation='generation')) == ['chat']
    off = done(send(client, 'model_set_active', model_id=model['id'], active=False, confirm=True))
    assert '판단형 · 비활성' in lines(off, 1)
    with Session(db) as session:
        assert session.query(ModelPrice).count() == 2
        actions = [item.action for item in session.query(AuditLog).order_by(AuditLog.id)]
    # The same audit entries as the ordinary endpoints write, and nothing else.
    assert actions == ['provider.create', 'model.create', 'model.create', 'price.create', 'price.create', 'model.update', 'model.deactivate']


def test_model_form_offers_only_what_the_provider_supports(context):
    client, _ = context
    provider, model = seed(client)
    client.post('/admin/providers', headers=admin(), json={'name': 'Judge', 'provider_type': 'typesafe'})
    client.post('/admin/providers', headers=admin(), json={'name': 'Code', 'provider_type': 'zai_coding'})
    offered = {item['title']: [link['label'] for link in item['actions']] for item in show(client, 'model_new')['dataModel']['rows']}
    assert offered == {'Test provider': ['생성형', '임베딩', '판단형'], 'Judge': ['판단형'], 'Code': ['생성형']}
    form = show(client, 'model_form', model_id=model)['dataModel']
    assert form['options']['provider_id'] == ['Test provider', 'Code'] and form['form']['provider_id'] == [str(provider)]
    assert 'embedding_space' not in form['form']
    assert 'embedding_space' in show(client, 'model_form', provider_id=provider, operation='embedding')['dataModel']['form']


def test_provider_actions_never_accept_a_secret(context, monkeypatch):
    client, db = context
    made = done(send(client, 'provider_create', 'provider_form', provider_type='exaone', model_group='general', name='EXA'))
    assert lines(made) == ['EXAONE · 범용', '활성 · 키 없음', 'https://api.exaone.ai/v1']
    refused = send(client, 'provider_create', 'provider_form', provider_type='exaone', model_group='general', name='Other', api_key='generated-secret')
    assert refused.status_code == 422 and 'generated-secret' not in refused.text
    assert 'openai_compatible' in json.dumps(show(client, 'provider_new')['dataModel'])
    assert 'base_url' not in show(client, 'provider_form', provider_type='openai_compatible', model_group='general')['dataModel']['form']
    monkeypatch.setenv('MAGPIE_ALLOWED_PROVIDER_BASES', 'https://models.example.com/v1, http://insecure.example.com')
    assert show(client, 'provider_form', provider_type='openai_compatible', model_group='general')['dataModel']['options']['base_url'] == ['https://models.example.com/v1']
    assert send(client, 'provider_create', 'provider_form', provider_type='openai_compatible', model_group='general', name='Own', base_url=['https://other.example.com']).status_code == 422
    done(send(client, 'provider_create', 'provider_form', provider_type='openai_compatible', model_group='general', name='Own', base_url=['https://models.example.com/v1']))

    provider, _ = seed(client)
    assert '키 제거' in [link['label'] for link in show(client, 'providers')['dataModel']['rows'][2]['actions']]
    done(send(client, 'provider_rename', 'provider_name', provider_id=provider, name=' Renamed '))
    conflict = send(client, 'provider_set_group', 'provider_group', provider_id=provider, model_group=['embedding'])
    assert conflict.status_code == 409
    done(send(client, 'provider_set_active', provider_id=provider, active=False, confirm=True))
    removed = done(send(client, 'provider_key_remove', provider_id=provider, confirm=True))
    assert titles(removed)[2] == 'Renamed' and '비활성 · 키 없음' in lines(removed, 2)
    with Session(db) as session:
        assert session.get(ProviderConnection, provider).encrypted_api_key is None


def test_client_key_is_returned_once_beside_the_messages(context):
    client, db = context
    _, model = seed(client)
    values = {'name': 'app', 'model_ids': [str(model)], 'requests_per_minute': '60', 'expires_at': '2030-01-02T09:00'}
    missing = send(client, 'key_issue', 'key_form', **values)
    assert missing.status_code == 422
    headers = {**admin(), 'Idempotency-Key': 'generated-request-0001'}
    issued = client.post('/admin/a2ui/actions?tz=Asia/Seoul', headers=headers, json=event('key_issue', 'key_form', **values))
    listed = done(issued)
    raw = issued.json()['issued_key']
    assert raw.startswith('mgp_') and raw not in json.dumps(issued.json()['messages'])
    assert '분당 60 · 만료 2030-01-02:0900' in lines(listed)
    # A retry of the same request neither issues a second key nor shows the first again.
    repeated = client.post('/admin/a2ui/actions?tz=Asia/Seoul', headers=headers, json=event('key_issue', 'key_form', **values))
    assert repeated.status_code == 409 and raw not in repeated.text and '이미 처리된 발급 요청' in repeated.text
    assert raw not in client.get('/admin/a2ui/surfaces/keys', headers=admin()).text
    with Session(db) as session:
        key = session.query(ClientKey).one()
        assert key.expires_at.replace(tzinfo=timezone.utc) == datetime(2030, 1, 2, tzinfo=timezone.utc)
        key.expires_at = datetime(2030, 1, 2, 0, 0, 42)
        session.commit()
        assert raw not in json.dumps([[item.action, item.target_type, item.target_id, item.actor] for item in session.query(AuditLog)])

    form = show(client, 'key_form', key_id=1, tz='Asia/Seoul')['dataModel']['form']
    assert form['expires_at'] == '2030-01-02T09:00' and form['model_ids'] == [str(model)]
    changed = client.post('/admin/a2ui/actions?tz=Asia/Seoul', headers=admin(), json=event('key_update', 'key_form', **{**form, 'name': 'renamed'}))
    assert titles(done(changed)) == ['renamed']
    with Session(db) as session:
        assert session.get(ClientKey, 1).expires_at == datetime(2030, 1, 2, 0, 0, 42)  # untouched, so not rounded
    revoked = done(send(client, 'key_revoke', key_id=1, confirm=True))
    assert '폐기' in lines(revoked)[0] and revoked['dataModel']['rows'][0]['actions'] == []
    assert client.get('/admin/a2ui/surfaces/key_form?key_id=1', headers=admin()).status_code == 409


def test_usage_audit_and_cleanup(context):
    client, db = context
    _, model = seed(client)
    old, started = datetime.now(timezone.utc) - timedelta(days=40), '33333333-3333-4333-8333-333333333333'
    for index in range(a2ui.PAGE + 1):
        name = f'44444444-4444-4444-8444-{index:012d}'
        add_usage(db, request_id=name, root_request_id=name, model_id=model, started_at=old + timedelta(seconds=index), finished_at=old + timedelta(seconds=index + 1),
                  input_tokens=1000, output_tokens=5, estimated_cost='0.0000000100', currency='USD', duration_ms=1500)
    add_usage(db, request_id=started, root_request_id=started, model_id=model, status='started', started_at=old - timedelta(days=1))
    report = show(client, 'usage', status='success', start='2020-01-01T00:00', tz='Asia/Seoul')
    assert titles(report, 'metrics') == ['51 / 51', '51 / 0', '1,500 ms']
    assert '입력 51,000 (51건) · 출력 255 (51건)' in lines(report) and any('추정 비용 0.00000051 USD (51건)' in line for line in lines(report))
    assert report['dataModel']['form']['status'] == ['success'] and report['dataModel']['form']['start'] == '2020-01-01T00:00'

    first = show(client, 'requests', status='success')
    following = first['dataModel']['params'][-1]
    assert len(first['dataModel']['rows']) == a2ui.PAGE and following['status'] == 'success'
    second = show(client, 'requests', **following)
    assert titles(second) == ['44444444-4444-4444-8444-000000000000']
    assert titles(show(client, 'requests', root_request_id=started)) == [started]
    resolved = done(send(client, 'usage_resolve', 'request_resolve', request_id=started, note='checked', confirm=True))
    assert resolved['surfaceId'] == 'magpie_requests'
    assert send(client, 'usage_resolve', 'request_resolve', request_id=started, note='again', confirm=True).status_code == 409
    assert titles(show(client, 'audit'))[:2] == ['admin.request.failed', 'usage.resolve_unknown']

    preview = show(client, 'retention_confirm', usage_days=30, audit_days=30)
    assert titles(preview) == ['요청 이력 51건', '감사 이력 0건']
    assert send(client, 'retention_apply', 'retention_confirm', usage_days=30, audit_days=30).status_code == 422
    cleaned = done(send(client, 'retention_apply', 'retention_confirm', usage_days=30, audit_days=30, confirm=True))
    assert cleaned['dataModel']['notices'] == [{'text': '요청 이력 51건과 감사 이력 0건을 삭제했습니다.'}]
    nothing = show(client, 'retention_confirm', usage_days=30, audit_days=30)
    assert not any(component.get('action', {}).get('event', {}).get('name') == 'retention_apply' for component in nothing['components'])


@pytest.mark.parametrize('body', [
    event('open', 'models', surface='models'), event('create_admin'), event('__class__'), event('model_create '.upper()),
    {**event('key_revoke', key_id=1, confirm=True), 'version': '0.9'},
    {**event('key_revoke', key_id=1, confirm=True), 'extra': 1},
    {'version': '1.0', 'action': {**event('key_revoke', key_id=1, confirm=True)['action'], 'surfaceId': 'other'}},
    {'version': '1.0', 'action': {**event('key_revoke', key_id=1, confirm=True)['action'], 'extra': 1}},
    event('key_revoke', key_id=1), event('key_revoke', key_id=1, confirm=False), event('key_revoke', key_id=1, confirm='true'),
    event('key_revoke', key_id=0, confirm=True), event('key_revoke', key_id=1, confirm=True, name='x'),
    event('model_set_active', model_id=1, active=False), event('provider_set_active', provider_id=1, active=False),
    event('provider_key_remove', provider_id=1), event('retention_apply', usage_days=1, audit_days=1),
    event('usage_resolve', request_id='1', note='x', confirm=True),
])
def test_unknown_malformed_and_unconfirmed_actions_change_nothing(context, body):
    client, db = context
    _, model = seed(client)
    client.post('/admin/api-keys', headers=admin(), json={'name': 'app', 'model_ids': [model]})
    assert client.post('/admin/a2ui/actions', headers=admin(), json=body).status_code == 422
    with Session(db) as session:
        assert session.get(ClientKey, 1).active and session.get(ProviderConnection, 1).active
        assert session.get(ProviderConnection, 1).encrypted_api_key
        failure = session.query(AuditLog).order_by(AuditLog.id.desc()).first()
        assert failure.action == 'admin.request.failed'
        allowed = body['action']['name'] in a2ui.ACTIONS and body['version'] == '1.0' and not 'extra' in json.dumps(body) and body['action']['surfaceId'] != 'other'
        assert failure.target_id == ('POST /admin/a2ui/actions ' + (f'{body["action"]["name"]} ' if allowed else '') + '422')


def test_rejected_input_is_explained_in_the_surface_without_echoing_it(context):
    client, _ = context
    _, model = seed(client)
    form = show(client, 'prices', model_id=model)
    response = send(client, 'price_create', 'prices', model_id=model, operation='generation', basis='tokens', currency='us-secret', input_per_million='-1', output_per_million='')
    assert response.status_code == 422 and 'us-secret' not in response.text
    body = response.json()
    assert ['body', 'action', 'context', 'currency'] in [item['loc'] for item in body['detail']]
    assert body['messages'] == [{'version': '1.0', 'updateDataModel': {'surfaceId': 'magpie_prices', 'path': '/errors', 'value': [
        {'text': '가격을 등록하지 못했습니다. 모델 용도와 입력한 가격을 확인하세요. 확인할 항목: 통화, 입력 100만 토큰당 가격'}]}}]
    processor = MessageProcessor([Catalog.from_json(CATALOG)], options=MessageProcessorOptions(validation_config=STRICT_VALIDATION))
    processor.process_messages([{'version': '1.0', 'createSurface': form}, *body['messages']])
    missing = send(client, 'model_set_active', model_id=999, active=False, confirm=True)
    assert missing.status_code == 404 and missing.json()['messages'][0]['updateDataModel']['surfaceId'] == 'magpie_confirm'
    assert 'messages' not in client.get('/admin/a2ui/surfaces/prices?model_id=999', headers=admin()).json()


def test_local_times_follow_the_named_zone(context):
    client, db = context
    _, model = seed(client)
    def issue(expires_at, tz, number):
        return client.post('/admin/a2ui/actions', params={'tz': tz}, headers={**admin(), 'Idempotency-Key': f'generated-request-{number:04d}'},
                           json=event('key_issue', 'key_form', name=f'app {number}', model_ids=[str(model)], expires_at=expires_at))
    skipped = issue('2030-03-10T02:30', 'America/New_York', 1)
    assert skipped.status_code == 422 and '만료 시각' in skipped.json()['messages'][0]['updateDataModel']['value'][0]['text']
    assert issue('tomorrow', 'UTC', 2).status_code == 422
    done(issue('2030-07-01T00:00', 'America/New_York', 3))
    done(issue('2030-07-01T00:00+09:00', 'America/New_York', 4))
    with Session(db) as session:
        assert [key.expires_at for key in session.query(ClientKey).order_by(ClientKey.id)] == [datetime(2030, 7, 1, 4), datetime(2030, 6, 30, 15)]
    for zone in ('No/Where', '../../etc/passwd', '/etc/localtime', 'America'):
        assert 'UTC 기준' in json.dumps(show(client, 'keys', tz=zone), ensure_ascii=False)
    assert client.get('/admin/a2ui/surfaces/usage?start=never', headers=admin()).status_code == 422
    assert client.get('/admin/a2ui/surfaces/usage?start=2026-01-02T00:00&end=2026-01-01T00:00', headers=admin()).status_code == 422


def test_authorization_matches_the_other_admin_endpoints(context, signing):
    client, db = context
    issue, _ = signing
    _, model = seed(client)
    key = client.post('/admin/api-keys', headers=admin(), json={'name': 'app', 'model_ids': [model]}).json()['key']
    revoke = json.dumps(event('key_revoke', key_id=1, confirm=True)).encode()
    for headers in ({}, {'Authorization': f'Bearer {key}'}, {'Authorization': 'Bearer mga_unknown'}):
        assert client.get('/admin/a2ui/surfaces/models', headers=headers).status_code == 401
        assert client.post('/admin/a2ui/actions', headers=headers, content=revoke).status_code == 401

    target = '/admin/a2ui/surfaces/prices?model_id=1&tz=Asia%2FSeoul'
    assert client.get(target, headers=issue(target=target)[0]).status_code == 200
    agent = {'actor_kind': 'agent', 'agent_id': '55555555-5555-4555-8555-555555555555'}
    assert client.get(target, headers=issue(target=target, changes=agent)[0]).status_code == 200
    assert client.get(target.replace('=1', '=2'), headers=issue(target=target)[0]).status_code == 401
    actions = '/admin/a2ui/actions'
    assert client.post(actions, content=revoke, headers=issue('POST', actions, revoke, changes=agent)[0]).status_code in (401, 403)
    assert client.post(actions, content=revoke, headers=issue('POST', actions, revoke, changes={'scope': 'magpie:admin:read'})[0]).status_code in (401, 403)
    assert client.post(actions, content=revoke + b' ', headers=issue('POST', actions, revoke)[0]).status_code == 401
    with Session(db) as session:
        assert session.get(ClientKey, 1).active
    signed, claims = issue('POST', actions, revoke)
    done(client.post(actions, content=revoke, headers=signed))
    assert client.post(actions, content=revoke, headers=signed).status_code == 409
    with Session(db) as session:
        entry = session.query(AuditLog).filter_by(action='api_key.revoke').one()
        assert entry.actor.startswith('px:') and entry.proxy_request_id == claims['jti']


def test_local_administrators_can_use_surfaces_but_never_manage_accounts_there(context):
    client, _ = context
    password = 'generated test password'
    client.post('/admin/users', headers=admin(), json={'username': 'local-admin', 'password': password})
    token = client.post('/admin/sessions', json={'username': 'local-admin', 'password': password}).json()['token']
    show(client, 'providers', headers={'Authorization': f'Bearer {token}'})
    assert not [name for name in a2ui.ACTIONS if re.search('user|admin|password|session|secret|rotate|discover|test', name)]


def test_frontend_fixture_is_what_the_backend_sends(context):
    client, _ = context
    provider, model = seed(client, HOSTILE)
    client.post('/admin/prices', headers=admin(), json={'model_id': model, 'currency': 'USD', 'basis': 'tokens', 'input_per_million': '1.5', 'output_per_million': '10'})
    responses = {name: client.get(f'/admin/a2ui/surfaces/{name}', params=params, headers=admin()).json() for name, params in {
        'models': {}, 'prices': {'model_id': model}, 'key_form': {}, 'usage': {}, 'confirm': {'action': 'provider_key_remove', 'id': provider}}.items()}
    responses['rejected'] = send(client, 'price_create', 'prices', model_id=model, operation='generation', basis='tokens', currency='x').json()
    current = json.loads(re.sub(r'\d{4}-\d{2}-\d{2}:\d{4}', '2026-01-02:0304', json.dumps(responses, ensure_ascii=False)))
    if os.environ.get('UPDATE_A2UI_FIXTURE'):
        FIXTURE.write_text(json.dumps(current, ensure_ascii=False, indent=1) + '\n')
    assert current == json.loads(FIXTURE.read_text())
