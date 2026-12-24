import '@angular/compiler';
import { strict as assert } from 'node:assert';
import { ChangeDetectorRef, Injector, runInInjectionContext } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Subject } from 'rxjs';
import { AppComponent } from '../src/app/app.component';
import { SessionLifecycle } from '../src/app/session-lifecycle';

const gets: {url:string; result:Subject<any>}[] = [];
const puts: {url:string; body:any; result:Subject<any>}[] = [];
let sessionResult = new Subject<any>(); let revocations = 0;
const http = {
  get: (url:string) => {const result = new Subject<any>(); gets.push({url, result}); return result.asObservable();},
  put: (url:string, body:any) => {const result = new Subject<any>(); puts.push({url, body, result}); return result.asObservable();},
  post: () => { sessionResult = new Subject<any>(); return sessionResult.asObservable(); },
  delete: () => { revocations++; return new Subject<any>().asObservable(); },
};
const injector = Injector.create({providers:[SessionLifecycle, {provide:HttpClient, useValue:http}, {provide:ChangeDetectorRef, useValue:{markForCheck(){}}}]});
const component = runInInjectionContext(injector, () => new AppComponent());
(globalThis as any).requestAnimationFrame = () => 0;
component.refreshObservability = () => {};
const signIn = () => {
  component.loginUsername = 'main-admin'; component.loginPassword = 'old secure password'; component.loginAccount();
  sessionResult.next({token:'mga_test', expires_at:''}); component.loggedIn = true;
};
signIn(); assert.equal(component.currentUsername, 'main-admin');
component.openAdmins(); assert.equal(component.activePage, 'admins');
gets.at(-1)!.result.next([{id:1, username:'main-admin', active:true}, {id:2, username:'other-admin', active:true}]);
const [own, other] = component.admins;

// Another account: the current session continues.
component.editAdminPassword(other);
component.accountPassword = 'new secure password'; component.accountPasswordConfirm = 'new secure passwore'; component.saveAdminPassword();
assert.equal(puts.length, 0); assert.match(component.error, /서로 다릅니다/);
component.accountPasswordConfirm = 'new secure password'; component.saveAdminPassword(); component.saveAdminPassword(); component.closeDrawer();
assert.equal(puts.length, 1); assert.equal(component.drawer, 'password');
assert.equal(puts[0].url, '/admin/users/2/password'); assert.deepEqual(puts[0].body, {password:'new secure password'});
puts[0].result.next({id:2, sessions_revoked:true});
assert.equal(component.drawer, null); assert.equal(component.token, 'mga_test'); assert.match(component.message, /other-admin/);
assert.equal(component.accountPassword + component.accountPasswordConfirm, '');

// Closing the drawer removes the typed password from memory.
component.editAdminPassword(other); component.accountPassword = component.accountPasswordConfirm = 'typed but not saved'; component.closeDrawer();
assert.equal(component.accountPassword + component.accountPasswordConfirm, ''); assert.equal(component.passwordAccount, null);

// The current account: the server revoked this session, so only sign out locally.
component.editAdminPassword(own); component.accountPassword = component.accountPasswordConfirm = 'new secure password'; component.saveAdminPassword();
puts[1].result.next({id:1, sessions_revoked:true});
assert(!component.loggedIn && component.token === '' && component.currentUsername === '' && component.admins.length === 0);
assert.equal(revocations, 0); assert.equal(component.logoutWarning, ''); assert.match(component.message, /새 비밀번호로 로그인/);
assert.equal(component.activePage, 'overview');

signIn(); assert.equal(component.message, '');
component.editAdminPassword(own); component.accountPassword = component.accountPasswordConfirm = 'new secure password'; component.saveAdminPassword();
puts[2].result.error({status:503}); assert.match(component.error, /로그아웃한 뒤 새 비밀번호/); assert.equal(component.accountPassword, ''); assert.equal(component.drawer, 'password');
component.accountPassword = component.accountPasswordConfirm = 'new secure password'; component.saveAdminPassword();
puts[3].result.error({status:422}); assert.match(component.error, /변경하지 못했습니다/);
component.accountPassword = component.accountPasswordConfirm = 'new secure password'; component.saveAdminPassword(); component.logout();
assert.equal(revocations, 1); assert.equal(component.accountPassword, ''); assert(!component.passwordSaving);
puts[4].result.next({id:1}); assert.equal(component.message, '');
console.log('Password changes confirm the input, clear secrets and sign out only the affected account.');

async function timeoutReleasesPasswordDrawer(): Promise<void> {
  signIn(); (component as any).managementTimeoutMs = 10;
  component.editAdminPassword(other); component.accountPassword = component.accountPasswordConfirm = 'new secure password'; component.saveAdminPassword();
  await new Promise(resolve => setTimeout(resolve, 40));
  assert(!component.passwordSaving); assert.match(component.error, /감사 이력을 확인/);
  component.closeDrawer(); assert.equal(component.drawer, null);
  console.log('Timed-out password changes release the drawer and report an uncertain outcome.');
}
timeoutReleasesPasswordDrawer().catch(error => { console.error(error); process.exitCode = 1; });
