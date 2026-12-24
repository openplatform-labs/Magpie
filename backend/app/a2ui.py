"""A2UI v1.0 surfaces for the admin screens (docs/a2ui.md).

A surface is built from what the existing /admin endpoints return, and an action
calls the existing endpoint function. Validation, audit and authorization
therefore stay where they are; this module only translates.

Two rules keep stored values inert in any renderer:
- Component trees hold constants and numeric option ids. Names, aliases and other
  stored values live in the data model only and are bound with "@path".
- They are shown with PlainText, never with a component that parses Markdown.
"""
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, ValidationError, field_validator

from . import main as api, providers
from .main import DB, Admin, StrictModel

CATALOG_ID = 'https://github.com/openplatform-labs/Magpie/a2ui/admin/v1'
PAGE = 50
router = APIRouter(prefix='/admin/a2ui')

Id = Annotated[int, Field(gt=0)]
Operation = Literal['generation', 'embedding', 'decision']
Group = Literal['general', 'decision', 'embedding']
Status = Literal['started', 'success', 'error', 'interrupted', 'unknown']

OPERATIONS = {'generation': '생성형', 'embedding': '임베딩', 'decision': '판단형'}
GROUPS = {'general': '범용', 'decision': '판단 전용', 'embedding': '임베딩 전용'}
STATUSES = {'success': '성공', 'error': '실패', 'interrupted': '중단', 'started': '진행 중 또는 미확인', 'unknown': '결과 미확인으로 정리'}
SUPPORT = [('', '미확인'), ('true', '지원'), ('false', '미지원')]
FIELDS = {
    'alias': '모델 별칭', 'upstream_model': '공급자 모델 ID', 'provider_id': '공급자', 'description': '설명',
    'max_input_tokens': '최대 입력 토큰', 'embedding_space': '임베딩 공간 ID', 'embedding_dimensions': '임베딩 차원',
    'supports_embedding_batch': '임베딩 배치 지원', 'embedding_max_batch_size': '최대 배치 항목 수',
    'supports_streaming': '스트리밍', 'supports_tools': '함수 호출', 'supports_reasoning': '추론 설정',
    'currency': '통화', 'input_per_million': '입력 100만 토큰당 가격', 'output_per_million': '출력 100만 토큰당 가격',
    'cached_input_per_million': '캐시 읽기 100만 토큰당 가격', 'cache_write_per_million': '캐시 쓰기 100만 토큰당 가격',
    'per_question': '질문 1건당 가격', 'name': '이름', 'base_url': '허용된 API 주소', 'model_group': '공급자 그룹',
    'model_ids': '허용 모델', 'requests_per_minute': '분당 요청 제한', 'expires_at': '만료 시각', 'note': '확인 내용',
    'usage_days': '요청 이력 보존 기간', 'audit_days': '감사 이력 보존 기간',
}


# --- Time -------------------------------------------------------------------

class InvalidTime(ValueError):
    pass


@dataclass
class View:
    """What one response depends on besides stored data."""
    zone: Any = timezone.utc
    zone_name: str = 'UTC'
    notice: str = ''

    def local(self, value: datetime) -> datetime:
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(self.zone)

    def show(self, value: datetime | None) -> str:
        return f'{self.local(value):%Y-%m-%d:%H%M}' if value else ''

    def picker(self, value: datetime | None) -> str:
        return f'{self.local(value):%Y-%m-%dT%H:%M}' if value else ''

    def parse(self, value: str | None) -> datetime | None:
        """Read an ISO time as UTC; without an offset it is a wall-clock time in this zone."""
        if not value:
            return None
        try:
            moment = datetime.fromisoformat(value)
            if moment.tzinfo is not None:
                return moment.astimezone(timezone.utc)
            local = moment.replace(tzinfo=self.zone)
            if local.astimezone(timezone.utc).astimezone(self.zone).replace(tzinfo=None) == moment:
                return local.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            pass
        # Not a time, or skipped by a daylight saving transition.
        raise InvalidTime


def view(tz: Annotated[str, Query(max_length=64)] = 'UTC') -> View:
    try:
        return View(ZoneInfo(tz), tz)
    except (LookupError, ValueError, OSError):
        # Zone databases differ between hosts. Every surface names its zone.
        return View()


CurrentView = Annotated[View, Depends(view)]


# --- Surface builder ----------------------------------------------------------

def path(pointer: str) -> dict:
    return {'@path': pointer}


def link(label: str, surface: str, **params) -> dict:
    return {'label': label, 'surface': surface, 'params': params}


def row(title: str, lines: list[str | None], *links: dict) -> dict:
    return {'title': title, 'lines': [{'text': line} for line in lines if line],
            'actions': [{**item, 'hint': f'{title} {item["label"]}'} for item in links]}


class Surface:
    def __init__(self, view: View, name: str, title: str):
        self.name = name
        self.view = view
        self.components: list[dict] = []
        self.children: list[str] = []
        self.data: dict[str, Any] = {'texts': [], 'options': {}, 'form': {}, 'errors': [],
                                     'notices': [{'text': view.notice}] if view.notice else []}
        self.show(title, 'title')
        self.messages('/notices', 'notice', 'polite')

    def add(self, component: str, **properties) -> str:
        name = f'c{len(self.components)}'
        self.components.append({'id': name, 'component': component, **properties})
        return name

    def place(self, *names: str) -> None:
        self.children.extend(names)

    def text(self, value: str | dict, variant: str = 'body', **properties) -> str:
        return self.add('PlainText', text=value, variant=variant, **properties)

    def say(self, constant: str, variant: str = 'body') -> None:
        self.place(self.text(constant, variant))

    def show(self, value: str, variant: str = 'body') -> None:
        """Place a text that contains stored values: it goes to the data model."""
        self.data['texts'].append(value)
        self.place(self.text(path(f'/texts/{len(self.data["texts"]) - 1}'), variant))

    def messages(self, pointer: str, variant: str, live: str) -> None:
        line = self.text(path('text'), variant, **{'@accessibility': {'live': live}})
        self.place(self.add('Column', children={'componentId': line, 'path': pointer}))

    def button(self, label: str, event: str, context: dict, primary=False, required=()) -> str:
        checks = {'@checks': [{'condition': {'@call': 'required', 'args': {'value': path(f'/form/{key}')}},
                               'message': f'{FIELDS[key]}: 필수 항목입니다.'} for key in required]} if required else {}
        return self.add('Button', child=self.text(label), variant='primary' if primary else 'default',
                        action={'event': {'name': event, 'context': context}}, **checks)

    def open(self, label: str, surface: str, params: dict | None = None, primary=False, required=()) -> str:
        return self.button(label, 'open', {'surface': surface, 'params': params or {}}, primary, required)

    def bar(self, *names: str) -> None:
        self.place(self.add('Row', children=list(names)))

    def field(self, key: str, value: Any = None, label: str | None = None, variant: str = 'shortText') -> None:
        self.data['form'][key] = '' if value is None else str(value)
        self.place(self.add('TextField', label=label or FIELDS[key], value=path(f'/form/{key}'), variant=variant))

    def time(self, key: str, value: str, label: str) -> None:
        self.data['form'][key] = value
        self.place(self.add('DateTimeInput', label=label, value=path(f'/form/{key}'), enableDate=True, enableTime=True))

    def choice(self, key: str, options: list[tuple[str, str]], value: list[str], label: str | None = None, multiple=False) -> None:
        self.data['form'][key] = value
        self.data['options'][key] = [text for _, text in options]
        self.place(self.add('ChoicePicker', label=label or FIELDS[key], value=path(f'/form/{key}'),
                            variant='multipleSelection' if multiple else 'mutuallyExclusive',
                            options=[{'value': item, 'label': path(f'/options/{key}/{index}')} for index, (item, _) in enumerate(options)]))

    def form(self) -> dict:
        return {key: path(f'/form/{key}') for key in self.data['form']}

    def submit(self, label: str, action: str, back: str, required=(), confirm=False, back_label='취소') -> None:
        """End a form: rejected input is reported here and what was typed stays."""
        self.messages('/errors', 'error', 'assertive')
        context = {**self.form(), **({'confirm': True} if confirm else {})}
        self.bar(self.button(label, action, context, True, required), self.open(back_label, back))

    def rows(self, key: str, rows: list[dict], empty: str) -> None:
        if not rows:
            return self.say(empty)
        self.data[key] = rows
        label = self.text(path('label'))
        button = self.add('Button', child=label, variant='default', action={'event': {'name': 'open', 'context': {
            'surface': path('surface'), 'params': path('params')}}}, **{'@accessibility': {'label': path('hint')}})
        body = self.add('Column', children=[
            self.text(path('title'), 'strong'),
            self.add('Column', children={'componentId': self.text(path('text')), 'path': 'lines'}),
            self.add('Row', children={'componentId': button, 'path': 'actions'})])
        self.place(self.add('List', children={'componentId': self.add('Card', child=body), 'path': f'/{key}'}))

    def response(self) -> dict:
        surface_id = f'magpie_{self.name}'
        return {'messages': [
            {'version': '1.0', 'deleteSurface': {'surfaceId': surface_id}},
            {'version': '1.0', 'createSurface': {
                'surfaceId': surface_id, 'catalogId': CATALOG_ID,
                'components': [{'id': 'root', 'component': 'Column', 'children': self.children}, *self.components],
                'dataModel': self.data}}]}


def find(rows: list[dict], item_id: int, detail: str) -> dict:
    for item in rows:
        if item['id'] == item_id:
            return item
    raise HTTPException(404, detail)


def one(value: Any) -> list[str]:
    """The ChoicePicker value for a single, possibly missing, selection."""
    return ['' if value is None else str(value).lower() if isinstance(value, bool) else str(value)]


def labels(values: list[str], names: dict[str, str]) -> str:
    return ' / '.join(names.get(value, value) for value in values)


# --- Models and prices --------------------------------------------------------

def operations_of(provider: dict) -> list[str]:
    if provider['model_group'] != 'general':
        return [provider['model_group']]
    return [item for item in OPERATIONS if api.valid_provider_group(provider['provider_type'], 'general' if item == 'generation' else item)]


@router.get('/surfaces/models')
def models(db: DB, actor: Admin, view: CurrentView, operation: Operation | None = None) -> dict:
    rows = [item for item in api.list_models(db, actor) if operation is None or operation in item['operations']]
    page = Surface(view, 'models', '모델')
    page.say('생성형, 판단형, 임베딩 모델을 등록하고 관리합니다.')
    page.bar(page.open('모델 등록', 'model_new', primary=True), page.open('전체', 'models'),
             *(page.open(label, 'models', {'operation': key}) for key, label in OPERATIONS.items()))
    page.say(f'{OPERATIONS[operation] if operation else "전체"} 모델', 'heading')
    page.rows('rows', [row(item['alias'], [
        f'{item["provider"]} · {item["upstream_model"]}',
        f'{labels(item["operations"], OPERATIONS)} · {"활성" if item["active"] else "비활성"}', item['description']],
        link('수정', 'model_form', model_id=item['id']), link('가격', 'prices', model_id=item['id']),
        link('비활성화' if item['active'] else '활성화', 'confirm', action='model_set_active', id=item['id'], active=not item['active']))
        for item in rows], '등록된 모델이 없습니다.')
    return page.response()


@router.get('/surfaces/model_new')
def model_new(db: DB, actor: Admin, view: CurrentView) -> dict:
    page = Surface(view, 'model_new', '모델 등록')
    page.say('모델을 연결할 공급자와 모델 용도를 선택하세요. 해당 모델이 실제 제공하는 용도를 선택해야 합니다.')
    page.rows('rows', [row(item['name'], [f'{item["provider_type"]} · {GROUPS[item["model_group"]]}'],
                           *(link(OPERATIONS[key], 'model_form', provider_id=item['id'], operation=key) for key in operations_of(item)))
                       for item in api.list_providers(db, actor) if item['active']], '활성 공급자가 없습니다. 공급자를 먼저 연결하세요.')
    page.bar(page.open('취소', 'models'))
    return page.response()


@router.get('/surfaces/model_form')
def model_form(db: DB, actor: Admin, view: CurrentView, model_id: Id | None = None,
               provider_id: Id | None = None, operation: Operation | None = None) -> dict:
    model: dict = {}
    if model_id is not None:
        model = find(api.list_models(db, actor), model_id, 'Model not found')
        operations, provider_id = model['operations'], model['provider_id']
    elif provider_id is None or operation is None:
        raise HTTPException(422, 'Select a provider and an operation')
    else:
        operations = [operation]
    connections = api.list_providers(db, actor)
    find(connections, provider_id, 'Provider not found')
    page = Surface(view, 'model_form', '모델 수정' if model else '모델 등록')
    page.show(f'모델 용도: {labels(operations, OPERATIONS)}')
    if model:
        page.data['form']['model_id'] = model_id
    page.data['form']['operations'] = operations
    page.choice('provider_id', [(str(item['id']), item['name'] + ('' if item['active'] else ' (비활성)')) for item in connections
                                if item['id'] == provider_id or item['active'] and set(operations) <= set(operations_of(item))], one(provider_id))
    page.field('alias', model.get('alias'))
    page.field('upstream_model', model.get('upstream_model'))
    page.say('모델 별칭에는 영문, 숫자, 점, 하이픈, 밑줄을 사용하세요. 공급자 모델 ID에는 슬래시와 콜론도 사용할 수 있습니다.', 'caption')
    page.say('추가 설정 (선택)', 'heading')
    page.field('description', model.get('description'))
    page.field('max_input_tokens', model.get('max_input_tokens'), variant='number')
    if 'embedding' in operations:
        page.field('embedding_space', model.get('embedding_space'))
        page.field('embedding_dimensions', model.get('embedding_dimensions'), variant='number')
        page.choice('supports_embedding_batch', SUPPORT, one(model.get('supports_embedding_batch')))
        page.field('embedding_max_batch_size', model.get('embedding_max_batch_size'), variant='number')
    for key in ('supports_streaming', 'supports_tools', 'supports_reasoning'):
        page.choice(key, SUPPORT, one(model.get(key)))
    if 'decision' in operations:
        page.say('모델별 판단 API 지원 여부는 등록자가 확인해야 합니다.', 'caption')
    page.submit('수정 저장' if model else '모델 등록', 'model_update' if model else 'model_create', 'models', ('alias', 'upstream_model'))
    return page.response()


def plain(value: str) -> str:
    """Decimal digits without an exponent or trailing zeros."""
    digits = f'{Decimal(value):f}'
    return digits.rstrip('0').rstrip('.') if '.' in digits else digits


def price_state(price: dict, model: dict, rows: list[dict]) -> str:
    if not price['operation'] or price['operation'] not in model['operations']:
        return '적용 안 함'
    if price['pricing_version'] != model['pricing_version']:
        return '적용 안 함 (공급자 또는 모델 ID 변경 전)'
    # Newest first: the gateway applies the first price that matches.
    current = next(item for item in rows if item['operation'] == price['operation'] and item['pricing_version'] == model['pricing_version'])
    return '현재 적용' if current is price else '이전 가격'


def price_rates(price: dict) -> str:
    names = {'per_question': '질문당', 'input_per_million': '입력', 'output_per_million': '출력',
             'cached_input_per_million': '캐시 읽기', 'cache_write_per_million': '캐시 쓰기'}
    rates = ' · '.join(f'{label} {plain(price[key])}' for key, label in names.items() if price[key] is not None)
    return f'{rates} {price["currency"]}' + (' (100만 토큰당)' if price['basis'] == 'tokens' else '')


@router.get('/surfaces/prices')
def prices(db: DB, actor: Admin, view: CurrentView, model_id: Id, operation: Operation | None = None,
           basis: Literal['tokens', 'question'] = 'tokens') -> dict:
    model = find(api.list_models(db, actor), model_id, 'Model not found')
    if operation not in model['operations']:
        operation = model['operations'][0]
    if operation != 'decision':
        basis = 'tokens'
    page = Surface(view, 'prices', f'{model["alias"]} 가격')
    page.say('등록한 가격은 이후 요청의 추정 비용에만 적용됩니다. 가격은 수정하거나 삭제할 수 없으며, 새 가격을 등록하면 이전 가격을 대신합니다.')
    page.say('새 가격', 'heading')
    if len(model['operations']) > 1:
        page.say('작업', 'caption')
        page.bar(*(page.open(OPERATIONS[key], 'prices', {'model_id': model_id, 'operation': key}, key == operation) for key in model['operations']))
    if operation == 'decision':
        page.say('계산 기준', 'caption')
        page.bar(*(page.open(label, 'prices', {'model_id': model_id, 'operation': operation, 'basis': key}, key == basis)
                   for key, label in (('tokens', '토큰'), ('question', '질문 수'))))
    page.data['form'].update(model_id=model_id, operation=operation, basis=basis)
    page.field('currency', label='통화 (영문 대문자 3자, 예: USD)')
    required = ['currency']
    if basis == 'question':
        required.append('per_question')
        page.field('per_question', variant='number')
    else:
        required += ['input_per_million', 'output_per_million']
        page.field('input_per_million', variant='number')
        page.field('output_per_million', variant='number')
        if operation != 'embedding':
            page.field('cached_input_per_million', label=FIELDS['cached_input_per_million'] + ' (선택)', variant='number')
            page.field('cache_write_per_million', label=FIELDS['cache_write_per_million'] + ' (선택)', variant='number')
            page.say('캐시 읽기 가격이 없으면 입력 가격으로 계산합니다. 캐시 쓰기 가격이 없으면 캐시를 쓴 요청의 비용은 미확인으로 남습니다.', 'caption')
    page.submit('가격 등록', 'price_create', 'models', required, back_label='모델 목록')
    rows = api.list_prices(db, actor, model_id)
    page.say('가격 이력', 'heading')
    page.say(f'시각은 {view.zone_name} 기준입니다.' + (' 최근 500건만 표시합니다.' if len(rows) == 500 else ''), 'caption')
    page.rows('rows', [row(price_state(item, model, rows), [
        f'{OPERATIONS.get(item["operation"], "작업 미지정")} · {view.show(item["effective_from"])}', price_rates(item)]) for item in rows],
        '등록된 가격이 없습니다. 비용은 미확인으로 기록됩니다.')
    return page.response()


# --- Providers ----------------------------------------------------------------

@router.get('/surfaces/providers')
def provider_list(db: DB, actor: Admin, view: CurrentView) -> dict:
    page = Surface(view, 'providers', '공급자')
    page.say('모델 공급자 연결을 관리합니다. 공급자 API 키 등록과 교체, 모델 조회는 기존 관리 화면에서 합니다.')
    page.bar(page.open('공급자 연결', 'provider_new', primary=True))
    rows = []
    for item in api.list_providers(db, actor):
        links = [link('이름 수정', 'provider_name', provider_id=item['id'])]
        if len(groups_of(item['provider_type'])) > 1:
            links.append(link('그룹 변경', 'provider_group', provider_id=item['id']))
        links.append(link('비활성화' if item['active'] else '활성화', 'confirm', action='provider_set_active', id=item['id'], active=not item['active']))
        if item['configured']:
            links.append(link('키 제거', 'confirm', action='provider_key_remove', id=item['id']))
        rows.append(row(item['name'], [
            f'{providers.PROVIDERS.get(item["provider_type"], {}).get("name", item["provider_type"])} · {GROUPS[item["model_group"]]}',
            f'{"활성" if item["active"] else "비활성"} · {"키 등록됨" if item["configured"] else "키 없음"}', item['base_url']], *links))
    page.rows('rows', rows, '연결된 공급자가 없습니다.')
    return page.response()


def groups_of(provider_type: str) -> list[str]:
    return [group for group in GROUPS if api.valid_provider_group(provider_type, group)]


def allowed_bases() -> list[str]:
    allowed = []
    for item in os.environ.get('MAGPIE_ALLOWED_PROVIDER_BASES', '').split(','):
        try:
            allowed.append(providers.validate_custom_base(item.strip()))
        except ValueError:
            continue
    return sorted(set(allowed))


@router.get('/surfaces/provider_new')
def provider_new(actor: Admin, view: CurrentView) -> dict:
    page = Surface(view, 'provider_new', '공급자 연결')
    page.say('연결할 공급자와 용도를 선택하세요.')
    page.rows('rows', [row(item['name'], [], *(link(GROUPS[group], 'provider_form', provider_type=key, model_group=group) for group in groups_of(key)))
                       for key, item in providers.PROVIDERS.items()], '')
    page.bar(page.open('취소', 'providers'))
    return page.response()


@router.get('/surfaces/provider_form')
def provider_form(actor: Admin, view: CurrentView, provider_type: Annotated[str, Query(max_length=50)], model_group: Group) -> dict:
    if provider_type not in providers.PROVIDERS or not api.valid_provider_group(provider_type, model_group):
        raise HTTPException(422, 'The provider does not support this group')
    page = Surface(view, 'provider_form', '공급자 연결')
    page.show(f'{providers.PROVIDERS[provider_type]["name"]} · {GROUPS[model_group]}')
    page.data['form'].update(provider_type=provider_type, model_group=model_group)
    page.field('name', label='연결 이름')
    if provider_type == 'openai_compatible':
        bases = allowed_bases()
        if not bases:
            page.say('허용된 API 주소가 없습니다. 서버의 MAGPIE_ALLOWED_PROVIDER_BASES에 주소를 먼저 등록하세요.')
            page.bar(page.open('취소', 'providers'))
            return page.response()
        page.choice('base_url', [(item, item) for item in bases], [bases[0]])
    page.say('API 키는 이 화면에서 받지 않습니다. 연결을 만든 뒤 기존 관리 화면의 공급자 메뉴에서 키를 등록하세요.')
    page.submit('공급자 연결', 'provider_create', 'providers', ('name',))
    return page.response()


@router.get('/surfaces/provider_name')
def provider_name(db: DB, actor: Admin, view: CurrentView, provider_id: Id) -> dict:
    item = find(api.list_providers(db, actor), provider_id, 'Provider not found')
    page = Surface(view, 'provider_name', '공급자 이름 수정')
    page.data['form']['provider_id'] = provider_id
    page.field('name', item['name'], '연결 이름')
    page.submit('이름 저장', 'provider_rename', 'providers', ('name',))
    return page.response()


@router.get('/surfaces/provider_group')
def provider_group(db: DB, actor: Admin, view: CurrentView, provider_id: Id) -> dict:
    item = find(api.list_providers(db, actor), provider_id, 'Provider not found')
    page = Surface(view, 'provider_group', f'{item["name"]} 그룹 변경')
    page.say('전용 그룹에는 같은 용도의 모델만 둘 수 있습니다.')
    page.data['form']['provider_id'] = provider_id
    page.choice('model_group', [(group, GROUPS[group]) for group in groups_of(item['provider_type'])], [item['model_group']])
    page.submit('그룹 저장', 'provider_set_group', 'providers')
    return page.response()


# --- Client keys --------------------------------------------------------------

@router.get('/surfaces/keys')
def keys(db: DB, actor: Admin, view: CurrentView) -> dict:
    names = {item['id']: item['alias'] for item in api.list_models(db, actor)}
    page = Surface(view, 'keys', '클라이언트 키')
    page.say(f'추론 API를 호출하는 키를 발급하고 권한을 관리합니다. 시각은 {view.zone_name} 기준입니다.')
    page.bar(page.open('키 발급', 'key_form', primary=True))
    def show(item: dict) -> dict:
        state = '폐기' if not item['active'] else '교체 필요' if item['legacy_budget'] else '만료' if item['expired'] else '활성'
        return row(item['name'], [
            f'{item["prefix"]}… · {state}',
            '기존 예산 제한이 있어 사용할 수 없습니다. 새 키를 발급하세요.' if item['active'] and item['legacy_budget'] else None,
            '허용 모델: ' + ', '.join(names.get(model, f'#{model}') for model in sorted(item['model_ids'])),
            f'분당 {item["requests_per_minute"] or "제한 없음"} · 만료 {view.show(item["expires_at"]) or "없음"}'],
            *((link('권한 수정', 'key_form', key_id=item['id']), link('폐기', 'confirm', action='key_revoke', id=item['id'])) if item['active'] else ()))
    page.rows('rows', [show(item) for item in api.list_keys(db, actor)], '발급된 클라이언트 키가 없습니다.')
    return page.response()


@router.get('/surfaces/key_form')
def key_form(db: DB, actor: Admin, view: CurrentView, key_id: Id | None = None) -> dict:
    key = find(api.list_keys(db, actor), key_id, 'API key not found') if key_id is not None else {}
    if key and not key['active']:
        raise HTTPException(409, 'Revoked API keys cannot be updated')
    active = {str(item['id']): item['alias'] for item in api.list_models(db, actor) if item['active']}
    granted = [str(item) for item in sorted(key.get('model_ids', []))]
    page = Surface(view, 'key_form', '키 권한 수정' if key else '클라이언트 키 발급')
    if not active:
        page.say('활성 모델이 없습니다. 모델을 먼저 등록하거나 활성화하세요.')
        page.bar(page.open('취소', 'keys'))
        return page.response()
    if key:
        page.data['form']['key_id'] = key_id
    page.field('name', key.get('name'), '키 이름')
    page.choice('model_ids', list(active.items()), [item for item in granted if item in active], '허용 모델 (여러 개 선택 가능)', multiple=True)
    if any(item not in active for item in granted):
        page.say('비활성 모델이 허용 목록에 있습니다. 저장하면 비활성 모델은 이 키의 허용 목록에서 빠집니다.')
    page.field('requests_per_minute', key.get('requests_per_minute'), '분당 요청 제한 (선택)', 'number')
    page.time('expires_at', view.picker(key.get('expires_at')), f'만료 시각 (선택, {view.zone_name} 기준)')
    if not key:
        page.say('발급된 키는 한 번만 표시됩니다.')
    page.submit('권한 저장' if key else '키 발급', 'key_update' if key else 'key_issue', 'keys', ('name', 'model_ids'))
    return page.response()


# --- Usage and audit ----------------------------------------------------------

@dataclass
class Filters:
    params: dict[str, Any] = field(default_factory=dict)
    query: dict[str, Any] = field(default_factory=lambda: dict.fromkeys(('start', 'end', 'model_id', 'key_id', 'operation', 'status')))


TimeText = Annotated[str, Field(max_length=40)]


def parse_time(view: View, value: str | None) -> datetime | None:
    try:
        return view.parse(value)
    except InvalidTime:
        raise HTTPException(422, 'Invalid time') from None


def filters(view: CurrentView, start: TimeText | None = None, end: TimeText | None = None, model_id: Id | None = None,
            key_id: Id | None = None, operation: Operation | None = None, status: Status | None = None) -> Filters:
    params = {key: value for key, value in dict(start=start, end=end, model_id=model_id, key_id=key_id,
                                                operation=operation, status=status).items() if value is not None}
    return Filters(params, dict(start=parse_time(view, start), end=parse_time(view, end), model_id=model_id,
                                key_id=key_id, operation=operation, status=status))


CurrentFilters = Annotated[Filters, Depends(filters)]


def names_of(db, actor) -> tuple[dict[int, str], dict[int, str]]:
    return ({item['id']: item['alias'] for item in api.list_models(db, actor)}, {item['id']: item['name'] for item in api.list_keys(db, actor)})


def source(item: dict, model_names: dict, key_names: dict) -> str:
    key = item['client_key_id']
    return (f'모델 {model_names.get(item["model_id"], "")} #{item["model_id"]} · '
            + ('관리자 테스트' if key is None else f'키 {key_names.get(key, "")} #{key}'))


def known(value: Any) -> str:
    return '미확인' if value is None else f'{value:,}' if isinstance(value, int) else str(value)


def cost(value: str | None, currency: str | None) -> str:
    return '추정 비용 ' + ('미확인' if value is None else f'{plain(value)} {currency or ""}'.strip())


def filter_form(page: Surface, chosen: Filters, model_names: dict, key_names: dict, target: str) -> None:
    everything = [('', '전체')]
    page.time('start', chosen.params.get('start', ''), '시작 시간')
    page.time('end', chosen.params.get('end', ''), '종료 시간 (미포함)')
    page.choice('operation', everything + list(OPERATIONS.items()), one(chosen.params.get('operation')), '작업')
    page.choice('model_id', everything + [(str(key), name) for key, name in model_names.items()], one(chosen.params.get('model_id')), '모델')
    page.choice('key_id', everything + [(str(key), name) for key, name in key_names.items()], one(chosen.params.get('key_id')), '키')
    page.choice('status', everything + list(STATUSES.items()), one(chosen.params.get('status')), '상태')
    page.bar(page.open('조회', target, page.form(), True), page.open('조건 지우기', target))


@router.get('/surfaces/usage')
def usage(db: DB, actor: Admin, view: CurrentView, chosen: CurrentFilters) -> dict:
    model_names, key_names = names_of(db, actor)
    metrics = api.usage_metrics(db, actor, **chosen.query)
    rows = api.usage_summary(db, actor, **chosen.query)
    page = Surface(view, 'usage', '사용량')
    page.say(f'시각은 {view.zone_name} 기준입니다.')
    page.bar(page.open('요청 시도 보기', 'requests', page_params(page, chosen)), page.open('감사 이력', 'audit'), page.open('이력 정리', 'retention'))
    filter_form(page, chosen, model_names, key_names, 'usage')
    page.say('요청 현황', 'heading')
    duration = metrics['average_duration_ms']
    page.rows('metrics', [
        row(f'{metrics["unique_requests"]:,} / {metrics["attempts"]:,}', [f'고유 요청 / 공급자 시도 · 재시도 {metrics["retry_attempts"]:,}']),
        row(f'{metrics["success"]:,} / {metrics["errors"]:,}', ['성공 / 실패', f'중단 {metrics["interrupted"]:,} · 미완료 {metrics["started"]:,} · 결과 미확인 {metrics["unknown"]:,}']),
        row('—' if duration is None else f'{duration:,.0f} ms', ['시도별 평균 소요 시간'])], '')
    page.say('상태와 모델 필터는 개별 시도에 적용됩니다. 고유 요청 수는 필터에 일치하는 시도의 요청 ID를 중복 제거한 값입니다.', 'caption')
    page.say('작업별 사용량', 'heading')
    page.say('토큰 또는 비용이 미확인인 요청은 해당 합계에 포함되지 않습니다. 비용은 등록한 가격을 기준으로 한 추정치입니다.', 'caption')
    page.rows('rows', [row(f'{OPERATIONS.get(item["operation"], item["operation"])} · {STATUSES.get(item["status"], item["status"])}', [
        f'{source(item, model_names, key_names)} · 공급자 시도 {item["requests"]:,}건',
        f'입력 {known(item["input_tokens"])} ({item["input_token_records"]:,}건) · 출력 {known(item["output_tokens"])} ({item["output_token_records"]:,}건)',
        f'입력 중 캐시 읽기 {known(item["cached_input_tokens"])} · 캐시 쓰기 {known(item["cache_write_tokens"])}' if item['cached_input_tokens'] or item['cache_write_tokens'] else None,
        f'질문 {item["question_count"]:,}건' if item['question_count'] is not None else None,
        f'{cost(item["estimated_cost"], item["currency"])} ({item["cost_records"]:,}건)']) for item in rows], '기록된 요청이 없습니다.')
    return page.response()


def page_params(page: Surface, chosen: Filters, **extra) -> dict:
    """Parameters for a paging or detail button. Values stay in the data model."""
    page.data.setdefault('params', []).append({**chosen.params, **extra})
    return path(f'/params/{len(page.data["params"]) - 1}')


@router.get('/surfaces/requests')
def requests(db: DB, actor: Admin, view: CurrentView, chosen: CurrentFilters,
             root_request_id: Annotated[str, Field(pattern=r'^[0-9a-fA-F-]{36}$')] | None = None,
             before_started_at: TimeText | None = None,
             before_request_id: Annotated[str, Field(min_length=1, max_length=36)] | None = None) -> dict:
    model_names, key_names = names_of(db, actor)
    found = api.usage_requests(db, actor, limit=PAGE + 1, **chosen.query, before_started_at=parse_time(view, before_started_at),
                               before_request_id=before_request_id, root_request_id=root_request_id)
    rows = found[:PAGE]
    root = {} if root_request_id is None else {'root_request_id': root_request_id}
    page = Surface(view, 'requests', '요청 시도')
    page.say(f'시각은 {view.zone_name} 기준입니다.')
    active = [name for key, name in (('start', '시작'), ('end', '종료'), ('operation', '작업'), ('model_id', '모델'), ('key_id', '키'), ('status', '상태')) if key in chosen.params]
    page.show(f'적용한 조건: {", ".join(active) or "없음"}' + (f' · 요청 {root_request_id}' if root else ''), 'caption')
    page.field('root_request_id', root_request_id, '전체 요청 ID (선택)')
    page.bar(page.open('시도 조회', 'requests', page.form(), True), page.open('사용량으로 돌아가기', 'usage', page_params(page, chosen)))
    page.rows('rows', [row(item['request_id'], [
        f'요청 {item["root_request_id"]} · 시도 {item["attempt_number"]}',
        f'{OPERATIONS.get(item["operation"], item["operation"])} · {STATUSES.get(item["status"], item["status"])} · {source(item, model_names, key_names)}',
        f'요청 당시 공급자 {item["provider_name_snapshot"] or "미기록"} ({item["provider_type_snapshot"] or "미기록"}) · 실제 모델 {item["upstream_model_snapshot"] or "미기록"}',
        f'{view.show(item["started_at"])} · {cost(item["estimated_cost"], item["currency"])}',
        f'결과 미확인 기록: {item["resolution_note"]} · {item["resolution_actor"]} · {view.show(item["resolved_at"])}' if item['resolved_at'] else None],
        *((link('결과 미확인으로 정리', 'request_resolve', request_id=item['request_id']),) if item['status'] == 'started' else ()))
        for item in rows], '조건에 맞는 요청이 없습니다.')
    if len(found) > PAGE:
        last = rows[-1]
        started = last['started_at'] if last['started_at'].tzinfo else last['started_at'].replace(tzinfo=timezone.utc)
        page.bar(page.open('이전 요청 보기', 'requests', page_params(page, chosen, **root, before_started_at=started.isoformat(), before_request_id=last['request_id'])))
    return page.response()


@router.get('/surfaces/request_resolve')
def request_resolve(actor: Admin, view: CurrentView, request_id: Annotated[str, Query(pattern=r'^[0-9a-fA-F-]{36}$')]) -> dict:
    page = Surface(view, 'request_resolve', '결과 미확인으로 정리')
    page.show(f'요청 {request_id}')
    page.say('공급자에서 처리 여부를 확인할 수 없는 요청을 정리합니다. 되돌릴 수 없으며 사용량과 비용은 미확인으로 남습니다.')
    page.data['form']['request_id'] = request_id
    page.field('note', label='확인 내용', variant='longText')
    page.submit('결과 미확인으로 정리', 'usage_resolve', 'requests', ('note',), confirm=True)
    return page.response()


@router.get('/surfaces/audit')
def audit(db: DB, actor: Admin, view: CurrentView, before_id: Id | None = None) -> dict:
    found = api.audit_logs(db, actor, limit=PAGE + 1, before_id=before_id)
    page = Surface(view, 'audit', '감사 이력')
    page.say(f'관리 작업 기록입니다. 시각은 {view.zone_name} 기준입니다.')
    page.bar(page.open('최신 이력', 'audit'), page.open('사용량', 'usage'), page.open('이력 정리', 'retention'))
    page.rows('rows', [row(item['action'], [f'{item["target_type"]} #{item["target_id"]}', view.show(item['created_at']), item['actor']])
                       for item in found[:PAGE]], '기록된 관리 작업이 없습니다.')
    if len(found) > PAGE:
        page.bar(page.open('이전 감사 이력 보기', 'audit', {'before_id': found[PAGE - 1]['id']}))
    return page.response()


# --- History cleanup ----------------------------------------------------------

@router.get('/surfaces/retention')
def retention(actor: Admin, view: CurrentView) -> dict:
    page = Surface(view, 'retention', '이력 정리')
    page.say('지정한 기간보다 오래된 요청 이력과 감사 이력을 영구 삭제합니다. 자동으로 삭제하지는 않습니다. 삭제한 이력은 복구할 수 없으므로 보관 정책과 백업을 먼저 확인하세요.')
    page.say('진행 중이거나 완료 시각이 없는 요청과 과거 예산 원장에 연결된 요청은 삭제하지 않습니다.')
    page.field('usage_days', label='요청 이력 보존 기간 (일)', variant='number')
    page.field('audit_days', label='감사 이력 보존 기간 (일)', variant='number')
    page.bar(page.open('삭제 대상 확인', 'retention_confirm', page.form(), True, ('usage_days', 'audit_days')), page.open('취소', 'audit'))
    return page.response()


Days = Annotated[int, Query(ge=1, le=36500)]


@router.get('/surfaces/retention_confirm')
def retention_confirm(db: DB, actor: Admin, view: CurrentView, usage_days: Days, audit_days: Days) -> dict:
    preview = api.retention_preview(api.RetentionIn(usage_days=usage_days, audit_days=audit_days), db, actor)
    page = Surface(view, 'retention_confirm', '삭제 대상')
    page.say(f'시각은 {view.zone_name} 기준입니다.')
    page.rows('rows', [
        row(f'요청 이력 {preview["usage_records"]:,}건', [f'최근 {usage_days:,}일 보존 · {view.show(preview["usage_cutoff"])} 이전에 완료']),
        row(f'감사 이력 {preview["audit_records"]:,}건', [f'최근 {audit_days:,}일 보존 · {view.show(preview["audit_cutoff"])} 이전에 기록'])], '')
    if not preview['usage_records'] and not preview['audit_records']:
        page.say('삭제할 이력이 없습니다.')
        page.bar(page.open('기간 다시 입력', 'retention'))
        return page.response()
    page.say('실제 삭제 건수는 실행 시각을 기준으로 다시 계산하므로 조금 달라질 수 있습니다. 삭제한 이력은 복구할 수 없습니다.')
    page.data['form'].update(usage_days=usage_days, audit_days=audit_days)
    page.submit('영구 삭제', 'retention_apply', 'retention', confirm=True)
    return page.response()


# --- Confirmation -------------------------------------------------------------

Confirmable = Literal['model_set_active', 'provider_set_active', 'provider_key_remove', 'key_revoke']


@router.get('/surfaces/confirm')
def confirm(db: DB, actor: Admin, view: CurrentView, action: Confirmable, id: Id, active: bool = False) -> dict:
    if action == 'model_set_active':
        name, form, back = find(api.list_models(db, actor), id, 'Model not found')['alias'], {'model_id': id, 'active': active}, 'models'
        effect = '이 모델을 허용한 키가 다시 호출할 수 있습니다.' if active else '이 모델을 호출하는 새 요청은 거부됩니다.'
    elif action == 'key_revoke':
        name, form, back = find(api.list_keys(db, actor), id, 'API key not found')['name'], {'key_id': id}, 'keys'
        effect = '이 키를 쓰는 새 요청은 거부됩니다. 폐기한 키는 다시 사용할 수 없습니다.'
    else:
        name, form, back = find(api.list_providers(db, actor), id, 'Provider not found')['name'], {'provider_id': id}, 'providers'
        if action == 'provider_set_active':
            form['active'] = active
            effect = '이 공급자의 활성 모델을 다시 호출할 수 있습니다.' if active else '이 공급자에 연결된 모델의 새 요청은 거부됩니다.'
        else:
            effect = '이 공급자에 연결된 모델을 호출할 수 없게 됩니다. 이미 진행 중인 요청은 계속될 수 있습니다. 키를 다시 등록하려면 기존 관리 화면에서 입력해야 합니다.'
    label = {'key_revoke': '키 폐기', 'provider_key_remove': '공급자 키 제거'}.get(action) or ('활성화' if active else '비활성화')
    page = Surface(view, 'confirm', f'{name}: {label}')
    page.say(effect)
    page.data['form'].update(form)
    page.submit(label, action, back, confirm=True)
    return page.response()


# --- Actions ------------------------------------------------------------------

@dataclass
class Call:
    db: Any
    actor: str
    view: View
    idempotency_key: str | None

    def then(self, notice: str, surface: Callable[..., dict], *args, **params) -> dict:
        self.view.notice = notice
        return surface(self.db, self.actor, self.view, *args, **params)


@dataclass(frozen=True)
class Action:
    model: type[BaseModel]
    run: Callable[[Any, Call], dict]
    rejected: str
    conflict: str


ACTIONS: dict[str, Action] = {}
LISTS = {'model_ids', 'operations'}


def action(model: type[BaseModel], rejected: str, conflict: str = ''):
    def register(run):
        ACTIONS[run.__name__] = Action(model, run, rejected, conflict or rejected)
        return run
    return register


class Confirmed(StrictModel):
    confirm: Literal[True]


class ModelUpdate(api.ModelIn):
    model_id: Id


class ModelActive(Confirmed, api.ActiveIn):
    model_id: Id


class ProviderRename(api.ProviderNameIn):
    provider_id: Id


class ProviderGroup(api.ProviderGroupIn):
    provider_id: Id


class ProviderActive(Confirmed, api.ActiveIn):
    provider_id: Id


class ProviderTarget(Confirmed):
    provider_id: Id


class ProviderCreate(StrictModel):
    """ProviderIn without its secret: a key must never pass through a surface."""
    name: str
    provider_type: str
    model_group: str
    base_url: str | None = None


class KeyForm(StrictModel):
    name: str
    model_ids: list[Id]
    requests_per_minute: int | None = None
    expires_at: Annotated[str, Field(max_length=40)] | None = None


class KeyChange(KeyForm):
    key_id: Id


class KeyTarget(Confirmed):
    key_id: Id


class Resolve(Confirmed, api.ResolveUsageIn):
    request_id: Annotated[str, Field(pattern=r'^[0-9a-fA-F-]{36}$')]


class RetentionApply(Confirmed, api.RetentionIn):
    pass


MODEL_REJECTED = '모델을 저장하지 못했습니다. 모델 설정, 별칭 중복, 공급자 상태를 확인하세요.'
KEY_REJECTED = '키를 저장하지 못했습니다. 허용 모델과 만료 시각을 확인하세요.'


@action(api.ModelIn, MODEL_REJECTED)
def model_create(body, call: Call) -> dict:
    api.create_model(body, call.db, call.actor)
    return call.then(f'{body.alias} 모델을 등록했습니다.', models)


@action(ModelUpdate, MODEL_REJECTED)
def model_update(body, call: Call) -> dict:
    api.update_model(body.model_id, body, call.db, call.actor)
    return call.then(f'{body.alias} 모델을 저장했습니다.', models)


@action(ModelActive, '모델 상태를 변경하지 못했습니다. 모델 목록을 확인하세요.')
def model_set_active(body, call: Call) -> dict:
    api.set_model_active(body.model_id, body, call.db, call.actor)
    return call.then(f'모델을 {"활성화" if body.active else "비활성화"}했습니다.', models)


@action(api.PriceIn, '가격을 등록하지 못했습니다. 모델 용도와 입력한 가격을 확인하세요.')
def price_create(body, call: Call) -> dict:
    api.create_price(body, call.db, call.actor)
    return call.then('가격을 등록했습니다. 이후 요청부터 적용됩니다.', prices, body.model_id, body.operation, body.basis)


@action(ProviderCreate, '공급자를 연결하지 못했습니다. 입력 내용과 이름 중복을 확인하세요.')
def provider_create(body, call: Call) -> dict:
    api.create_provider(api.ProviderIn(**body.model_dump()), call.db, call.actor)
    return call.then(f'{body.name} 공급자를 연결했습니다. 기존 관리 화면에서 API 키를 등록하세요.', provider_list)


@action(ProviderRename, '공급자 이름을 변경하지 못했습니다. 이름 중복을 확인하세요.')
def provider_rename(body, call: Call) -> dict:
    api.set_provider_name(body.provider_id, body, call.db, call.actor)
    return call.then(f'공급자 이름을 {body.name}(으)로 저장했습니다.', provider_list)


@action(ProviderGroup, '그룹을 변경하지 못했습니다. 이 그룹과 다른 용도의 모델이 있으면 먼저 다른 공급자 연결로 이동하세요.')
def provider_set_group(body, call: Call) -> dict:
    api.set_provider_model_group(body.provider_id, body, call.db, call.actor)
    return call.then('공급자 그룹을 저장했습니다.', provider_list)


@action(ProviderActive, '공급자 상태를 변경하지 못했습니다. 공급자 목록을 확인하세요.')
def provider_set_active(body, call: Call) -> dict:
    api.set_provider_active(body.provider_id, body, call.db, call.actor)
    return call.then(f'공급자를 {"활성화" if body.active else "비활성화"}했습니다.', provider_list)


@action(ProviderTarget, '공급자 키를 제거하지 못했습니다. 공급자 목록을 확인하세요.')
def provider_key_remove(body, call: Call) -> dict:
    api.remove_provider_key(body.provider_id, call.db, call.actor)
    return call.then('공급자 키를 제거했습니다.', provider_list)


@action(KeyForm, KEY_REJECTED, '이미 처리된 발급 요청입니다. 키 목록을 확인하세요. 키 값은 다시 표시할 수 없으므로 필요하면 폐기하고 새로 발급하세요.')
def key_issue(body, call: Call) -> dict:
    # Without this header a lost response could lead to a second, unnoticed key.
    if call.idempotency_key is None:
        raise HTTPException(422, 'Idempotency-Key is required to issue a key')
    issued = api.create_key(api.KeyIn(**{**body.model_dump(), 'expires_at': call.view.parse(body.expires_at)}), call.db, call.actor, call.idempotency_key)
    # The key travels beside the A2UI messages so that no data model ever holds it.
    return {**call.then(f'{body.name} 키를 발급했습니다.', keys), 'issued_key': issued['key']}


@action(KeyChange, KEY_REJECTED)
def key_update(body, call: Call) -> dict:
    stored = find(api.list_keys(call.db, call.actor), body.key_id, 'API key not found')['expires_at']
    # The picker shows minutes: an untouched value must not lose its seconds.
    expires = stored if stored and body.expires_at == call.view.picker(stored) else call.view.parse(body.expires_at)
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    api.update_key(body.key_id, api.KeyUpdate(**{**body.model_dump(exclude={'key_id'}), 'expires_at': expires}), call.db, call.actor)
    return call.then(f'{body.name} 키 권한을 저장했습니다.', keys)


@action(KeyTarget, '키를 폐기하지 못했습니다. 키 목록을 확인하세요.')
def key_revoke(body, call: Call) -> dict:
    api.revoke_key(body.key_id, call.db, call.actor)
    return call.then('키를 폐기했습니다.', keys)


@action(Resolve, '요청을 정리하지 못했습니다. 이미 완료되었거나 정리된 요청인지 확인하세요.')
def usage_resolve(body, call: Call) -> dict:
    api.resolve_usage(body.request_id, body, call.db, call.actor)
    return call.then('요청을 결과 미확인으로 정리했습니다.', requests, Filters())


@action(RetentionApply, '이력을 삭제하지 못했습니다. 삭제 대상을 다시 확인하세요.')
def retention_apply(body, call: Call) -> dict:
    result = api.retention_apply(body, call.db, call.actor)
    return call.then(f'요청 이력 {result["usage_records_deleted"]:,}건과 감사 이력 {result["audit_records_deleted"]:,}건을 삭제했습니다.', audit)


class ActionEvent(StrictModel):
    name: str = Field(max_length=64)
    surfaceId: str = Field(pattern=r'^magpie_[a-z_]{1,40}$')
    sourceComponentId: str = Field(max_length=64)
    timestamp: datetime
    context: dict[str, Any] = Field(max_length=40)
    catalogId: str | None = Field(default=None, max_length=200)
    userMessage: str | None = Field(default=None, max_length=500)
    metadata: dict[str, Any] | None = None

    @field_validator('name')
    @classmethod
    def allowlisted(cls, value):
        if value not in ACTIONS:
            raise ValueError('Unsupported action')
        return value


class Envelope(StrictModel):
    version: Literal['1.0']
    action: ActionEvent


def from_inputs(context: dict[str, Any]) -> dict[str, Any]:
    """Translate A2UI input values: selections are lists, an empty input is ''."""
    values = {}
    for key, value in context.items():
        if isinstance(value, list) and key not in LISTS and len(value) < 2:
            value = value[0] if value else None
        values[key] = None if isinstance(value, str) and not value.strip() else value
    return values


@router.post('/actions')
def act(body: Envelope, request: Request, db: DB, actor: Admin, view: CurrentView,
        idempotency_key: Annotated[str | None, Header(alias='Idempotency-Key', min_length=16, max_length=128, pattern=r'^[a-zA-Z0-9_-]+$')] = None) -> dict:
    event, chosen = body.action, ACTIONS[body.action.name]
    request.state.a2ui_action = event.name
    try:
        result = chosen.run(chosen.model.model_validate(from_inputs(event.context)), Call(db, actor, view, idempotency_key))
    except (ValidationError, HTTPException, InvalidTime) as error:
        text = chosen.rejected
        if isinstance(error, HTTPException):
            if error.status_code >= 500:
                raise
            if error.status_code == 409:
                text = chosen.conflict
        else:
            details = error.errors() if isinstance(error, ValidationError) else [{'loc': ('expires_at',), 'msg': 'Invalid time', 'type': 'value_error'}]
            named = dict.fromkeys(FIELDS[item['loc'][0]] for item in details if item['loc'] and item['loc'][0] in FIELDS)
            text += f' 확인할 항목: {", ".join(named)}' if named else ''
        # app.main adds these messages to the unchanged error response.
        request.state.a2ui_messages = [{'version': '1.0', 'updateDataModel': {
            'surfaceId': event.surfaceId, 'path': '/errors', 'value': [{'text': text}]}}]
        if isinstance(error, HTTPException):
            raise
        raise RequestValidationError([{**item, 'loc': ('body', 'action', 'context', *item['loc'])} for item in details]) from None
    if not any(message.get('deleteSurface', {}).get('surfaceId') == event.surfaceId for message in result['messages']):
        result['messages'].insert(0, {'version': '1.0', 'deleteSurface': {'surfaceId': event.surfaceId}})
    return result


# Here rather than in app.main, so that either module can be imported first.
api.app.include_router(router)
