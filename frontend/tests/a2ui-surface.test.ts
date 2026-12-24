import '@angular/compiler';
import { strict as assert } from 'node:assert';
import { applyMessages, CATALOG_ID, COMPONENTS, Surface } from '../src/a2ui/surface';
import catalog from '../../docs/a2ui-catalog.json';
import answers from './a2ui-surfaces.json';

// The backend test compares this file with its real output.
const show = (name: 'models' | 'prices' | 'key_form' | 'usage' | 'confirm') => applyMessages(null, structuredClone(answers[name].messages))!;
const find = (surface: Surface, kind: string, match: (item: any) => boolean = () => true) => {
  const found: {item: any; scope: string}[] = [];
  const walk = (id: string, scope: string) => {
    const item = surface.component(id);
    if (item.component === kind && match(item)) found.push({item, scope});
    if (item['child']) walk(item['child'], scope);
    if (item['children']) surface.children(item, scope).forEach(child => walk(child.id, child.scope));
  };
  walk('root', '');
  return found;
};
const button = (surface: Surface, name: string) => find(surface, 'Button', item => item.action.event.name === name)[0];

assert.equal(CATALOG_ID, catalog.catalogId);
assert.deepEqual([...COMPONENTS].sort(), Object.keys(catalog.components).sort());

// Every answer of the real backend can be shown.
for (const name of ['models', 'prices', 'key_form', 'usage', 'confirm'] as const) assert.equal(show(name).id, `magpie_${name}`);

// A stored value stays text: bindings and expressions inside it are not interpreted.
const confirmation = show('confirm'), title = find(confirmation, 'PlainText', item => item.variant === 'title')[0];
assert.equal(confirmation.text(title.item.text, title.scope), '<img src=x onerror=alert(1)> **b** [x](javascript:1) ${/form/name} {"@path":"/form"}: 공급자 키 제거');
assert.deepEqual(confirmation.action(button(confirmation, 'provider_key_remove').item, '').action.context, {provider_id: 1, confirm: true});

// Row buttons resolve their target from the row they belong to.
const models = show('models'), links = find(models, 'Button', item => item['@accessibility']);
assert.equal(links.length, 3); assert.equal(links[1].scope, '/rows/0/actions/1');
assert.deepEqual(models.action(links[1].item, links[1].scope).action.context, {surface: 'prices', params: {model_id: 1}});

// Required inputs block the button; typed values stay strings.
const prices = show('prices'), save = button(prices, 'price_create').item;
assert.equal(prices.problems(save, '').length, 3);
prices.write('/form/currency', 'USD'); prices.write('/form/input_per_million', '0.10'); prices.write('/form/output_per_million', '1');
assert.deepEqual(prices.problems(save, ''), []);
const message = prices.action(save, '');
assert.deepEqual(Object.keys(message), ['version', 'action']); assert.equal(message.version, '1.0');
assert.equal(message.action.surfaceId, 'magpie_prices'); assert.equal(message.action.context['input_per_million'], '0.10');
assert(!Number.isNaN(Date.parse(message.action.timestamp)));

// A rejected action explains itself and keeps the input.
assert.equal(applyMessages(prices, structuredClone(answers.rejected.messages)), prices);
const [problem] = find(prices, 'PlainText', item => item.variant === 'error');
assert.match(prices.text(problem.item.text, problem.scope), /확인할 항목: 통화/); assert.equal(prices.text({'@path': '/form/currency'}, ''), 'USD');
assert.equal(applyMessages(models, structuredClone(answers.rejected.messages)), models); // For a surface no longer shown.
assert.equal(applyMessages(null, []), null);

// Paths reach own data only.
for (const path of ['/constructor', '/__proto__/x', '/form/toString', '/rows/length/x']) assert.equal(prices.resolve({'@path': path}, ''), null);
assert.throws(() => prices.write('/__proto__/polluted', true)); assert.equal(({} as any).polluted, undefined);
assert.throws(() => prices.write('/rows/9', 'x'));
prices.write('/a~1b/~0c', 1); assert.equal(prices.resolve({'@path': '/a~1b/~0c'}, ''), 1);
prices.write('/form/currency', null); assert.equal(prices.resolve({'@path': '/form/currency'}, ''), null);

// Anything outside the supported subset is refused.
const text = {id: 'root', component: 'PlainText', text: 'x'};
const create = (components: unknown, changes = {}) => [{version: '1.0', createSurface: {surfaceId: 's', catalogId: CATALOG_ID, components, dataModel: {}, ...changes}}];
assert.equal(applyMessages(null, create([text]))?.id, 's');
for (const messages of [
  {}, [null], [{version: '0.9', deleteSurface: {surfaceId: 's'}}], [{version: '1.0', deleteSurface: {surfaceId: 's'}, extra: 1}],
  [{version: '1.0', callRendererFunction: {}}], create([text], {catalogId: 'other'}), create([text, text]), create([]), create([{...text, component: 'Html'}]),
  create([{...text, id: 'other'}]), create([{id: 'root', component: 'Card', child: 'gone'}]), create([{id: 'root', component: 'Card', child: 'root'}]),
  create([{id: 'root', component: 'List', children: {componentId: 'root', path: '/x'}}]), create([text], {dataModel: []}),
]) assert.throws(() => applyMessages(null, messages), JSON.stringify(messages));
assert.throws(() => applyMessages(show('prices'), structuredClone(answers.prices.messages.slice(1)))); // Same surface without deleteSurface.
assert.throws(() => prices.resolve({'@call': 'openUrl', args: {url: 'https://example.com'}}, ''));
console.log('A2UI surfaces of the backend resolve as data, and unsupported content is refused.');
