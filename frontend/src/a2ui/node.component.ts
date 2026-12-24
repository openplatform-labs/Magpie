import { Component, computed, inject, input, Signal } from '@angular/core';
import { ActionMessage, Data, Surface } from './surface';

/** What a surface needs from the page that hosts it. */
export abstract class SurfaceHost {
  abstract readonly busy: Signal<boolean>;
  abstract dispatch(message: ActionMessage): void;
}

/** Renders one component of a surface. Text is only ever interpolated, so markup in a value stays text. */
@Component({
  selector: 'a2ui-node',
  template: `
    @let item = component();
    @switch (item.component) {
      @case ('PlainText') {
        @switch (item['variant']) {
          @case ('title') { <h1 tabindex="-1">{{text(item['text'])}}</h1> }
          @case ('heading') { <h2>{{text(item['text'])}}</h2> }
          @default { <span [class]="'text ' + (item['variant'] ?? 'body')" [attr.role]="role()">{{text(item['text'])}}</span> }
        }
      }
      @case ('Column') { <div class="column">@for (child of children(); track child.id + child.scope) {<a2ui-node [surface]="surface()" [id]="child.id" [scope]="child.scope" />}</div> }
      @case ('Row') { <div class="row">@for (child of children(); track child.id + child.scope) {<a2ui-node [surface]="surface()" [id]="child.id" [scope]="child.scope" />}</div> }
      @case ('List') { <ul>@for (child of children(); track child.id + child.scope) {<li><a2ui-node [surface]="surface()" [id]="child.id" [scope]="child.scope" /></li>}</ul> }
      @case ('Card') { <div class="card"><a2ui-node [surface]="surface()" [id]="item['child']" [scope]="scope()" /></div> }
      @case ('Button') {
        <button type="button" [class.primary]="item['variant'] === 'primary'" [disabled]="host.busy() || problems().length > 0"
          [attr.aria-label]="text(item['@accessibility']?.label) || null" [attr.title]="problems().join(' ') || null" (click)="activate()">
          <a2ui-node [surface]="surface()" [id]="item['child']" [scope]="scope()" /></button>
      }
      @case ('TextField') {
        <label>{{text(item['label'])}}
          @if (item['variant'] === 'longText') { <textarea rows="3" [value]="text(item['value'])" (input)="change($event)"></textarea> }
          @else { <input type="text" autocomplete="off" [attr.inputmode]="item['variant'] === 'number' ? 'decimal' : null" [value]="text(item['value'])" (input)="change($event)"> }
        </label>
      }
      @case ('DateTimeInput') { <label>{{text(item['label'])}}<input type="datetime-local" [value]="text(item['value'])" (input)="change($event)"></label> }
      @case ('ChoicePicker') {
        @if (item['variant'] === 'multipleSelection') {
          <fieldset><legend>{{text(item['label'])}}</legend>
            @for (option of item['options']; track option.value) {
              <label class="option"><input type="checkbox" [checked]="selected().includes(option.value)" (change)="toggle(option.value)">{{text(option.label)}}</label>
            }
          </fieldset>
        } @else {
          <label>{{text(item['label'])}}
            <select (change)="choose($event)">
              @if (!hasSelection()) { <option value="" selected disabled>선택</option> }
              @for (option of item['options']; track option.value) { <option [value]="option.value" [selected]="selected().includes(option.value)">{{text(option.label)}}</option> }
            </select>
          </label>
        }
      }
      @default never;
    }`,
  styles: [`
    :host { display:contents; }
    h1 { margin:0; font-size:28px; letter-spacing:-.03em; overflow-wrap:anywhere; } h1:focus { outline:none; }
    h2 { margin:16px 0 0; font-size:18px; overflow-wrap:anywhere; }
    .text { overflow-wrap:anywhere; font-size:14px; line-height:1.5; color:#445766; }
    .strong { font-weight:700; color:#17233a; } .caption { font-size:12px; color:#536975; }
    .notice { padding:12px; background:#e8f2f0; color:#1f5c4c; } .error { padding:12px; background:#fbecec; color:#8f2f2f; }
    .column { display:flex; flex-direction:column; gap:12px; min-width:0; } .column:empty, .row:empty { display:none; }
    .row { display:flex; flex-wrap:wrap; gap:8px; }
    ul { list-style:none; margin:0; padding:0; display:grid; gap:10px; }
    .card { background:#fff; border:1px solid #dfe7ea; border-radius:8px; padding:16px; } .card .column { gap:4px; }
    button { min-height:38px; padding:0 14px; border:1px solid #9fb3bb; border-radius:6px; background:#fff; cursor:pointer; font:inherit; }
    button.primary { background:#1b655f; border-color:#1b655f; } button:disabled { opacity:.55; cursor:not-allowed; }
    :host-context(button) .text { color:#17403c; } :host-context(button.primary) .text { color:#fff; }
    label, legend { display:block; font-size:13px; color:#445766; }
    input:not([type=checkbox]), textarea, select { display:block; box-sizing:border-box; width:100%; max-width:460px; margin-top:6px; padding:9px; border:1px solid #9fb3bb; border-radius:4px; background:#fff; color:#17233a; font:inherit; }
    fieldset { border:1px solid #dfe7ea; border-radius:6px; margin:0; padding:10px 14px; max-height:280px; overflow:auto; min-width:0; }
    .option { display:flex; align-items:center; gap:8px; padding:6px 0; overflow-wrap:anywhere; }
  `]
})
export class NodeComponent {
  readonly surface = input.required<Surface>();
  readonly id = input.required<string>();
  readonly scope = input('');
  readonly host = inject(SurfaceHost);
  readonly component = computed(() => this.surface().component(this.id()));
  readonly children = computed(() => this.surface().children(this.component(), this.scope()));
  readonly problems = computed(() => this.surface().problems(this.component(), this.scope()));
  readonly selected = computed(() => { const value = this.surface().resolve(this.component()['value'], this.scope()); return Array.isArray(value) ? value.map(String) : []; });
  readonly hasSelection = computed(() => this.component()['options'].some((option: any) => this.selected().includes(option.value)));
  readonly role = computed(() => ({polite: 'status', assertive: 'alert'} as Record<string, string>)[this.component()['@accessibility']?.live] ?? null);

  text(value: unknown): string { return this.surface().text(value, this.scope()); }
  activate(): void { this.host.dispatch(this.surface().action(this.component(), this.scope())); }
  change(event: Event): void { this.save((event.target as HTMLInputElement).value); }
  choose(event: Event): void { this.save([(event.target as HTMLSelectElement).value]); }
  toggle(value: string): void { const now = this.selected(); this.save(now.includes(value) ? now.filter(item => item !== value) : [...now, value]); }
  private save(value: Data): void { this.surface().write(this.component()['value']['@path'], value, this.scope()); }
}
