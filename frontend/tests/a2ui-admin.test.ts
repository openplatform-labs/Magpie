import '@angular/compiler';
import { strict as assert } from 'node:assert';
import { ElementRef, Injector, runInInjectionContext } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Subject } from 'rxjs';
import { AdminSurfacesComponent } from '../src/a2ui/admin.component';
import { SessionLifecycle } from '../src/app/session-lifecycle';
import { ActionMessage } from '../src/a2ui/surface';
import answers from './a2ui-surfaces.json';

interface Sent { method: string; url: string; body?: any; headers: Record<string, string>; params?: any; result: Subject<any> }
const sent: Sent[] = [];
const record = (method: string, url: string, body: any, options: any = {}) => { const result = new Subject<any>(); sent.push({method, url, body, headers: options.headers ?? {}, params: options.params, result}); return result.asObservable(); };
const http = {get: (url: string, options: any) => record('GET', url, undefined, options), post: (url: string, body: any, options: any) => record('POST', url, body, options), delete: (url: string, options: any) => record('DELETE', url, undefined, options)};
const injector = Injector.create({providers: [SessionLifecycle, {provide: HttpClient, useValue: http}, {provide: ElementRef, useValue: {nativeElement: {}}}]});
const page = runInInjectionContext(injector, () => new AdminSurfacesComponent());
(page as any).focusTitle = () => {};
const last = () => sent[sent.length - 1];
const answer = (name: 'models' | 'prices' | 'usage' | 'confirm') => structuredClone(answers[name]);
const query = () => (last().params as HttpParams).toString();
const act = (name: string, context: any = {}): ActionMessage => ({version: '1.0', action: {name, surfaceId: 'magpie_prices', sourceComponentId: 'c1', timestamp: '2026-01-02T03:04:05Z', context}});
const texts = () => JSON.stringify(Object.values(page).map(value => typeof value === 'function' ? (value as any)() : value).filter(value => typeof value === 'string'));
const signIn = () => { page.login({preventDefault() {}} as Event, 'admin', 'generated-password'); last().result.next({token: 'mga_generated'}); };

signIn();
assert.deepEqual(sent[0].body, {username: 'admin', password: 'generated-password'}); assert(!texts().includes('generated-password'));
assert.equal(last().url, '/admin/a2ui/surfaces/models'); assert.equal(last().headers['Authorization'], 'Bearer mga_generated');
assert.equal(new URLSearchParams(query()).get('tz'), Intl.DateTimeFormat().resolvedOptions().timeZone);
last().result.next(answer('models')); assert.equal(page.surface()?.id, 'magpie_models'); assert.equal(page.section(), 'models');

// "open" only reads. Selections repeat their name and empty inputs are left out.
page.dispatch(act('open', {surface: 'usage', params: {status: ['error'], operation: [''], start: '', model_id: null, active: false, name: 'a&b', end: '2026-01-02T03:04:05+00:00'}}));
assert.equal(last().method, 'GET'); assert.equal(query().replace(/^tz=[^&]*&/, ''), 'status=error&active=false&name=a%26b&end=2026-01-02T03:04:05%2B00:00');
const slow = last(); const count = sent.length;
page.dispatch(act('open', {surface: '../users', params: {}})); assert.equal(sent.length, count);
page.dispatch(act('open', {surface: 'prices', params: {model_id: 1}})); last().result.next(answer('prices'));
slow.result.next(answer('usage')); assert.equal(page.surface()?.id, 'magpie_prices'); // The replaced request cannot come back.

// One write at a time, and no navigation away from it.
page.dispatch(act('price_create', {currency: 'USD'})); page.dispatch(act('price_create', {currency: 'USD'})); page.open('models');
assert.equal(last().method, 'POST'); assert.equal(last().url, '/admin/a2ui/actions'); assert.equal(sent.filter(item => item.method === 'POST').length, 2); // Sign-in and one action.
assert(page.busy()); assert.deepEqual(last().body, act('price_create', {currency: 'USD'})); assert.equal(last().headers['Idempotency-Key'], undefined);
const form = page.surface(); last().result.error({status: 422, error: structuredClone(answers.rejected)});
assert(!page.busy()); assert.equal(page.surface(), form); assert.equal(page.warning(), ''); assert.match(JSON.stringify(form!.resolve({'@path': '/errors'}, '')), /확인할 항목: 통화/);
for (const failure of [{status: 0}, {status: 408}, {status: 503}, {name: 'TimeoutError'}]) {
  page.dispatch(act('price_create')); assert.equal(page.warning(), ''); last().result.error(failure);
  assert.match(page.warning(), /이미 처리되었을 수 있으므로/); assert.equal(page.surface(), form); // What was typed stays.
}

// An unconfirmed key request keeps its ID; the key is shown outside the surface until closed.
const issue = (name: string) => { page.dispatch(act('key_issue', {name})); return last().headers['Idempotency-Key']; };
const first = issue('app'); assert.match(first, /^[a-zA-Z0-9_-]{16,128}$/); last().result.error({status: 0});
assert.equal(issue('app'), first); last().result.error({status: 0});
assert.notEqual(issue('other'), first); last().result.error({status: 409, error: {}}); assert.match(page.warning(), /처리하지 못했습니다/);
const second = issue('app'); assert.notEqual(second, first); last().result.next({...answer('models'), issued_key: 'mgp_generated'});
assert.equal(page.issuedKey(), 'mgp_generated'); assert(!JSON.stringify(page.surface()!.resolve({'@path': '/rows'}, '')).includes('mgp_generated'));
page.issuedKey.set(''); assert.notEqual(issue('app'), second); last().result.next({...answer('models'), issued_key: 'mgp_generated'});

// Ending the session clears everything it showed and ignores late answers.
page.dispatch(act('price_create')); const late = last(); page.logout();
assert.equal(last().method, 'DELETE'); assert.equal(last().url, '/admin/sessions/current'); assert.equal(last().headers['Authorization'], 'Bearer mga_generated');
assert(!page.connected() && !page.busy() && page.surface() === null && page.issuedKey() === ''); assert(!texts().includes('mga_')); assert(!late.result.observed);
last().result.error({status: 0}); assert.match(page.warning(), /서버 세션 폐기를 확인하지 못했습니다/);
signIn(); last().result.error({status: 401}); assert(!page.connected()); assert.match(page.warning(), /다시 로그인하세요/);
signIn(); last().result.next({messages: [{version: '1.0', createSurface: {surfaceId: 'x', catalogId: 'other', components: []}}]});
assert.equal(page.surface(), null); assert.match(page.warning(), /표시할 수 없습니다/);
console.log('The A2UI page sends reads and single writes, reports uncertain results and clears secrets.');
