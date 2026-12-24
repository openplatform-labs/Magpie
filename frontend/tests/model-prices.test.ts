import '@angular/compiler';
import { strict as assert } from 'node:assert';
import { ChangeDetectorRef, Injector, runInInjectionContext } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Subject } from 'rxjs';
import { AppComponent } from '../src/app/app.component';
import { SessionLifecycle } from '../src/app/session-lifecycle';

// Each history load asks for the prices of one model and for the current model list.
const gets: {url:string; model:string | null; result:{next(value:any):void; error(value:any):void}}[] = [];
const posts: {url:string; body:any; result:Subject<any>}[] = [];
const modelRequests: ((value:any) => void)[] = []; let serverModels: any[] = [];
const http = {
  get: (url:string, options:any) => {
    const result = new Subject<any>(); const finish = (value:any) => {result.next(value); result.complete();};
    if (url === '/admin/models') modelRequests.push(finish);
    else {const models = modelRequests.at(-1)!; gets.push({url, model:options.params.get('model_id'), result:{next: value => {models(serverModels); finish(value);}, error: value => result.error(value)}});}
    return result.asObservable();
  },
  post: (url:string, body:any) => {const result = new Subject<any>(); posts.push({url, body, result}); return result.asObservable();},
};
const injector = Injector.create({providers:[SessionLifecycle, {provide:HttpClient, useValue:http}, {provide:ChangeDetectorRef, useValue:{markForCheck(){}}}]});
const component = runInInjectionContext(injector, () => new AppComponent());
(globalThis as any).requestAnimationFrame = () => 0;
let refreshes = 0; component.refreshObservability = () => { refreshes++; };
const chat: any = {id:1, alias:'chat', operations:['generation'], pricing_version:2};
const judge: any = {id:2, alias:'judge', operations:['decision'], pricing_version:1};
const embed: any = {id:3, alias:'embed', operations:['embedding'], pricing_version:1};
serverModels = [chat, judge, embed];
const row = (id:number, changes:any = {}) => ({id, model_id:1, operation:'generation', effective_from:'2026-12-24T00:00:00Z', currency:'USD', basis:'tokens', pricing_version:2,
  input_per_million:'1.50000000', output_per_million:'10.00000000', cached_input_per_million:null, cache_write_per_million:null, per_question:null, ...changes});

// Only the newest price that matches the operation and model version is applied.
component.openPrices(chat);
assert.equal(gets[0].url, '/admin/prices'); assert.equal(gets[0].model, '1'); assert(component.pricesLoading);
const rows = [row(5, {operation:null}), row(4, {pricing_version:1}), row(3), row(2), row(1, {operation:'decision', basis:'question', per_question:'0.02000000', input_per_million:null, output_per_million:null})];
gets[0].result.next(rows);
assert.deepEqual(component.prices.map(p => component.priceState(p)), ['적용 안 함', '적용 안 함 (공급자 또는 모델 ID 변경 전)', '현재 적용', '이전 가격', '적용 안 함']);
assert.equal(component.priceRates(rows[2] as any), '입력 1.5 · 출력 10 USD (100만 토큰당)');
assert.equal(component.priceRates(rows[4] as any), '질문당 0.02 USD');
assert.equal(component.priceRates(row(6, {input_per_million:'1E-8', cached_input_per_million:'0E-8', output_per_million:'100'}) as any), '입력 0.00000001 · 출력 100 · 캐시 읽기 0 USD (100만 토큰당)');

// Rates are sent as the typed decimals, and empty optional rates as null.
component.priceCurrency = 'USD'; component.priceInput = '0.12345678'; component.priceOutput = '10'; component.priceCached = '0.1';
component.savePrice(); component.savePrice(); component.closeDrawer();
assert.equal(posts.length, 1); assert.equal(component.drawer, 'price');
assert.deepEqual(posts[0].body, {model_id:1, operation:'generation', currency:'USD', basis:'tokens', input_per_million:'0.12345678', output_per_million:'10', cached_input_per_million:'0.1', cache_write_per_million:null});
posts[0].result.next({id:7});
assert.equal(component.drawer, null); assert.equal(component.priceInput, ''); assert.equal(refreshes, 1); assert.match(component.message, /chat 모델의 가격/);

component.openPrices(embed); component.priceCurrency = 'KRW'; component.priceInput = '1'; component.priceOutput = '0'; component.savePrice();
assert.deepEqual(posts[1].body, {model_id:3, operation:'embedding', currency:'KRW', basis:'tokens', input_per_million:'1', output_per_million:'0'});
posts[1].result.error({status:422}); assert.match(component.error, /등록하지 못했습니다/); assert.equal(component.drawer, 'price'); assert.equal(component.priceInput, '1');
component.closeDrawer();

component.openPrices(judge); component.priceBasis = 'question'; component.priceCurrency = 'USD'; component.priceInput = '9'; component.priceQuestion = '0.02'; component.savePrice();
assert.deepEqual(posts[2].body, {model_id:2, operation:'decision', currency:'USD', basis:'question', per_question:'0.02'});
// An uncertain result keeps the form and reloads the history for checking.
const before = gets.length; posts[2].result.error({status:0});
assert.match(component.error, /결과를 확인하지 못했습니다/); assert.equal(gets.length, before + 1); assert.equal(component.priceQuestion, '0.02');
component.priceOperation = 'generation'; component.priceOperationChanged(); assert.equal(component.priceBasis, 'tokens');

// The current model decides which price applies, even if this page still has an older copy.
component.closeDrawer(); serverModels = [{...chat, pricing_version:3, operations:['decision']}, judge, embed];
component.openPrices(chat); gets.at(-1)!.result.next([row(9, {pricing_version:3, operation:'decision'}), row(3)]);
assert.deepEqual(component.prices.map(p => component.priceState(p)), ['현재 적용', '적용 안 함']); assert.equal(component.priceOperation, 'decision');
serverModels = [chat, judge, embed];

// Late responses of another model or an ended session are ignored.
component.closeDrawer(); component.openPrices(chat); const late = gets.at(-1)!; component.closeDrawer(); component.openPrices(embed);
late.result.next(rows); assert.equal(component.prices.length, 0); assert(component.pricesLoading);
gets.at(-1)!.result.error({status:500}); assert(component.priceListError && !component.pricesLoading);
component.token = 'mga_old'; component.savePrice(); component.token = ''; component.logout();
assert(!component.priceSaving && component.drawer === null && component.priceModel === null);
posts.at(-1)!.result.next({id:8}); assert.equal(component.message, ''); assert.equal(refreshes, 1);
console.log('Model prices show which entry applies, keep exact decimals and handle uncertain results.');
