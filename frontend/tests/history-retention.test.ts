import '@angular/compiler';
import { strict as assert } from 'node:assert';
import { ChangeDetectorRef, Injector, runInInjectionContext } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Subject } from 'rxjs';
import { AppComponent } from '../src/app/app.component';
import { SessionLifecycle } from '../src/app/session-lifecycle';

const posts: {url:string; body:any; result:Subject<any>}[] = [];
const http = {post: (url:string, body:any) => {const result = new Subject<any>(); posts.push({url, body, result}); return result.asObservable();}};
const injector = Injector.create({providers:[SessionLifecycle, {provide:HttpClient, useValue:http}, {provide:ChangeDetectorRef, useValue:{markForCheck(){}}}]});
const component = runInInjectionContext(injector, () => new AppComponent());
(globalThis as any).requestAnimationFrame = () => 0;
let refreshes = 0; component.refreshObservability = () => { refreshes++; };
const questions: string[] = []; let answer = false;
(globalThis as any).confirm = (text:string) => { questions.push(text); return answer; };
const preview = (usage:number, audit:number) => ({usage_records:usage, audit_records:audit, usage_cutoff:'2026-09-25T00:00:00Z', audit_cutoff:'2025-12-24T00:00:00Z'});

component.openRetention(); component.previewRetention(); component.applyRetention();
assert.equal(posts.length, 0); // No default periods, and nothing to apply without a preview.
component.retentionUsageDays = 90; component.retentionAuditDays = 365; component.previewRetention(); component.previewRetention();
assert.equal(posts.length, 1); assert.equal(posts[0].url, '/admin/retention/preview'); assert.deepEqual(posts[0].body, {usage_days:90, audit_days:365});
component.applyRetention(); assert.equal(posts.length, 1);

// Changing a period discards the preview, including one that is still on its way.
component.retentionUsageDays = 30; component.retentionChanged(); posts[0].result.next(preview(5, 1)); assert.equal(component.retentionPreview, null);
component.previewRetention(); posts[1].result.next(preview(0, 0)); assert(!component.retentionHasTargets); component.applyRetention(); assert.equal(questions.length, 0);
component.previewRetention(); posts[2].result.next(preview(12, 3)); assert(component.retentionHasTargets);

component.applyRetention(); assert.equal(questions.length, 1); assert.match(questions[0], /요청 이력 12건과 감사 이력 3건.*복구할 수 없습니다/); assert.equal(posts.length, 3);
answer = true; component.applyRetention(); component.applyRetention(); component.closeDrawer();
assert.equal(posts.length, 4); assert.equal(posts[3].url, '/admin/retention/apply'); assert.deepEqual(posts[3].body, {usage_days:30, audit_days:365}); assert.equal(component.drawer, 'retention');
posts[3].result.next({usage_records_deleted:13, audit_records_deleted:3});
assert.equal(component.drawer, null); assert.match(component.message, /요청 이력 13건과 감사 이력 3건을 삭제/); assert.equal(refreshes, 1); assert.equal(component.retentionUsageDays, null);

// A failed deletion requires a new preview.
component.openRetention(); component.retentionUsageDays = 1; component.retentionAuditDays = 1; component.previewRetention(); posts[4].result.next(preview(1, 1)); component.applyRetention();
posts[5].result.error({status:0}); assert.match(component.error, /retention\.apply/); assert.equal(component.retentionPreview, null); assert.equal(refreshes, 2);
component.applyRetention(); assert.equal(posts.length, 6);
component.previewRetention(); posts[6].result.error({status:422}); assert.match(component.error, /삭제 대상을 확인하지 못했습니다/); assert(!component.retentionLoading);
component.previewRetention(); posts[7].result.next(preview(1, 1)); component.token = 'mgx_old'; component.applyRetention(); component.logout();
assert(!component.retentionApplying && component.retentionPreview === null && component.drawer === null);
posts[8].result.next({usage_records_deleted:1, audit_records_deleted:1}); assert.equal(component.message, ''); assert.equal(refreshes, 2);
console.log('History deletion requires a matching preview and confirmation, and reports uncertain results.');
