import { afterNextRender, Component, ElementRef, inject, Injector, signal } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Subscription, timeout } from 'rxjs';
import { revokeSession, SessionLifecycle } from '../app/session-lifecycle';
import { NodeComponent, SurfaceHost } from './node.component';
import { ActionMessage, applyMessages, Data, Surface } from './surface';

interface Answer { messages: unknown; issued_key?: string }

const UNCERTAIN = '처리 결과를 확인하지 못했습니다. 이미 처리되었을 수 있으므로 목록이나 감사 이력을 확인한 뒤 다시 시도하세요.';

/** A page that shows Magpie's A2UI surfaces the way an embedding product would. */
@Component({
  selector: 'app-root',
  imports: [NodeComponent],
  providers: [{provide: SurfaceHost, useExisting: AdminSurfacesComponent}],
  template: `
    <header><strong>MAGPIE</strong><span>A2UI</span><a href="/">기존 관리 화면</a>
      @if (connected()) { <button type="button" (click)="logout()">로그아웃</button> }
    </header>
    <main>
      @if (warning()) { <p class="problem" role="alert">{{warning()}}</p> }
      @if (!connected()) {
        <form (submit)="login($event, username.value, password.value); password.value = ''">
          <h1>관리자 로그인</h1>
          <p>Magpie 서버가 만든 A2UI 화면을 표시합니다. 관리자 계정 생성과 비밀번호 변경은 기존 관리 화면에서 합니다.</p>
          <label>계정 이름<input #username name="username" autocomplete="username" required></label>
          <label>비밀번호<input #password type="password" name="password" autocomplete="current-password" required></label>
          <button type="submit" [disabled]="busy()">로그인</button>
        </form>
      } @else {
        <nav aria-label="관리 메뉴">
          @for (page of pages; track page.surface) { <button type="button" [disabled]="busy()" [attr.aria-current]="section() === page.surface ? 'page' : null" (click)="open(page.surface)">{{page.label}}</button> }
        </nav>
        @if (issuedKey()) {
          <section class="issued" aria-labelledby="issued-title">
            <strong id="issued-title" role="alert">키가 발급되었습니다. 닫기 전에 복사하세요. 다시 확인할 수 없습니다.</strong>
            <code tabindex="0">{{issuedKey()}}</code>
            <button type="button" (click)="issuedKey.set('')">닫기</button>
          </section>
        }
        <p class="progress" role="status">{{busy() ? '처리 중입니다.' : loading() ? '불러오는 중입니다.' : ''}}</p>
        @if (surface(); as current) { <section [attr.aria-busy]="busy()" [inert]="busy()"><a2ui-node [surface]="current" id="root" /></section> }
      }
    </main>`,
  styles: [`
    header { display:flex; align-items:center; gap:14px; min-height:56px; padding:0 20px; background:#10273a; color:#fff; } header strong { letter-spacing:.12em; }
    header span { color:#aac0cd; font-size:12px; } header a { margin-left:auto; color:#cfe6e2; font-size:13px; }
    main { max-width:880px; margin:0 auto; padding:24px 16px 48px; box-sizing:border-box; }
    header button, nav button, form button, .issued button { min-height:38px; padding:0 14px; border:1px solid #9fb3bb; border-radius:6px; background:#fff; color:#17403c; font:inherit; cursor:pointer; }
    nav { display:flex; flex-wrap:wrap; gap:8px; margin-bottom:16px; } nav button[aria-current] { background:#e3f2ef; border-color:#1b655f; font-weight:700; } button:disabled { opacity:.55; }
    form { display:grid; gap:14px; max-width:420px; background:#fff; border:1px solid #dfe7ea; border-radius:8px; padding:24px; } form h1 { font-size:24px; } form p { margin:0; font-size:13px; color:#536975; }
    form label { font-size:13px; color:#445766; } form input { display:block; box-sizing:border-box; width:100%; margin-top:6px; padding:9px; border:1px solid #9fb3bb; border-radius:4px; font:inherit; }
    /* Visible beside the button that was used, however far down the page it is. */
    .problem { position:sticky; top:8px; z-index:1; padding:12px; background:#fbecec; color:#8f2f2f; font-size:14px; } section[inert] { opacity:.6; } .progress { min-height:20px; margin:0 0 8px; font-size:13px; color:#536975; }
    .issued { display:grid; gap:10px; justify-items:start; margin-bottom:16px; padding:16px; background:#fff7e0; border:1px solid #d9b64c; border-radius:8px; font-size:14px; } .issued code { overflow-wrap:anywhere; }
  `]
})
export class AdminSurfacesComponent extends SurfaceHost {
  private readonly http = inject(HttpClient);
  private readonly lifecycle = inject(SessionLifecycle);
  private readonly element = inject(ElementRef);
  private readonly injector = inject(Injector);
  readonly timeoutMs = 60000;
  readonly pages = [{surface: 'models', label: '모델'}, {surface: 'providers', label: '공급자'}, {surface: 'keys', label: '클라이언트 키'},
    {surface: 'usage', label: '사용량'}, {surface: 'audit', label: '감사 이력'}];
  readonly connected = signal(false);
  readonly busy = signal(false);
  readonly loading = signal(false);
  readonly surface = signal<Surface | null>(null);
  readonly section = signal('');
  readonly warning = signal('');
  readonly issuedKey = signal('');
  private token = '';
  private reading: Subscription | null = null;
  private writing: Subscription | null = null;
  private unconfirmedKey: {signature: string; id: string} | null = null;

  private headers(): Record<string, string> { return {Authorization: `Bearer ${this.token}`}; }
  private get zone(): string { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'; }

  login(event: Event, username: string, password: string): void {
    event.preventDefault();
    if (this.busy()) return;
    this.busy.set(true); this.warning.set('');
    this.http.post<{token: string}>('/admin/sessions', {username, password}).pipe(timeout({first: this.timeoutMs})).subscribe({
      next: session => { this.busy.set(false); this.token = session.token; this.connected.set(true); this.open('models'); },
      error: () => { this.busy.set(false); this.warning.set('계정 로그인에 실패했습니다.'); }
    });
  }

  logout(message = ''): void {
    // No late answer of this session may show its data.
    this.lifecycle.end(); this.reading?.unsubscribe(); this.writing?.unsubscribe();
    if (this.token) revokeSession(this.http.delete('/admin/sessions/current', {headers: this.headers()}), () =>
      this.warning.set('서버 세션 폐기를 확인하지 못했습니다. 다시 로그인해 계정 비밀번호를 변경하거나 관리자에게 세션 폐기를 요청하세요.'));
    this.token = ''; this.reading = this.writing = this.unconfirmedKey = null;
    this.connected.set(false); this.busy.set(false); this.loading.set(false); this.surface.set(null); this.section.set('');
    this.issuedKey.set(''); this.warning.set(message);
  }

  dispatch(message: ActionMessage): void {
    const {name, context} = message.action;
    if (name === 'open') this.open(String(context['surface']), context['params'] as Record<string, Data>);
    else this.act(message);
  }

  /** Show a surface. Only reads, so a newer request simply replaces an older one. */
  open(name: string, params: Record<string, Data> = {}): void {
    if (this.busy() || !/^[a-z_]{1,40}$/.test(name)) return;
    let query = new HttpParams().set('tz', this.zone);
    for (const [key, value] of Object.entries(params))
      for (const item of Array.isArray(value) ? value : [value]) if (item !== null && item !== '') query = query.append(key, String(item));
    this.reading?.unsubscribe();
    this.loading.set(true); this.warning.set('');
    this.reading = this.http.get<Answer>(`/admin/a2ui/surfaces/${name}`, {headers: this.headers(), params: query}).pipe(timeout({first: this.timeoutMs})).subscribe({
      next: answer => { this.loading.set(false); this.apply(answer); },
      error: failure => {
        this.loading.set(false);
        if (failure?.status === 401) this.logout('인증이 만료되었습니다. 다시 로그인하세요.');
        else this.warning.set(failure?.status === 422 ? '입력한 조건을 확인하세요.' : '화면을 불러오지 못했습니다. 다시 시도하세요.');
      }
    });
  }

  private act(message: ActionMessage): void {
    if (this.busy()) return;
    this.reading?.unsubscribe(); this.loading.set(false);
    this.busy.set(true); this.warning.set('');
    const headers = this.headers(), issuing = message.action.name === 'key_issue';
    if (issuing) {
      // Repeating an unconfirmed request keeps its ID, so the server cannot issue a second key.
      const signature = JSON.stringify(message.action.context);
      if (this.unconfirmedKey?.signature !== signature) this.unconfirmedKey = {signature, id: crypto.randomUUID()};
      headers['Idempotency-Key'] = this.unconfirmedKey.id;
    }
    this.writing = this.http.post<Answer>('/admin/a2ui/actions', message, {headers, params: {tz: this.zone}}).pipe(timeout({first: this.timeoutMs})).subscribe({
      next: answer => {
        this.busy.set(false);
        if (issuing) this.unconfirmedKey = null;
        this.issuedKey.set(answer.issued_key ?? '');
        this.apply(answer);
      },
      error: failure => {
        this.busy.set(false);
        if (failure?.status === 401) return this.logout('인증이 만료되었습니다. 다시 로그인하세요.');
        if (!failure?.status || failure.status === 408 || failure.status >= 500) return this.warning.set(UNCERTAIN);
        this.unconfirmedKey = null;
        if (failure.error?.messages) this.apply(failure.error);
        else this.warning.set('요청을 처리하지 못했습니다. 입력 내용을 확인하세요.');
      }
    });
  }

  private apply(answer: Answer): void {
    let next: Surface | null;
    try { next = applyMessages(this.surface(), answer.messages); }
    catch {
      this.surface.set(null);
      this.warning.set('서버가 보낸 화면을 표시할 수 없습니다. 기존 관리 화면을 사용하세요.');
      return;
    }
    // A rejected action only changes data of the surface that is already shown.
    if (next === this.surface()) return;
    const page = this.pages.find(item => next?.id === `magpie_${item.surface}`);
    if (page) this.section.set(page.surface);
    this.surface.set(next);
    this.focusTitle();
  }

  private focusTitle(): void {
    afterNextRender(() => { window.scrollTo(0, 0); this.element.nativeElement.querySelector('h1')?.focus({preventScroll: true}); }, {injector: this.injector});
  }
}
