import { signal } from '@angular/core';

/**
 * The part of A2UI v1.0 that Magpie admin surfaces use (docs/a2ui.md).
 *
 * This is not a general renderer: it accepts the Magpie catalog and three
 * messages only, and rejects everything else instead of guessing.
 */
export const CATALOG_ID = 'https://github.com/openplatform-labs/Magpie/a2ui/admin/v1';
export const COMPONENTS = ['PlainText', 'Row', 'Column', 'List', 'Card', 'Button', 'TextField', 'ChoicePicker', 'DateTimeInput'];

export type Data = null | boolean | number | string | Data[] | {[key: string]: Data};
export interface SurfaceComponent { id: string; component: string; [property: string]: any }
export interface Child { id: string; scope: string }
export interface ActionMessage {
  version: '1.0';
  action: {name: string; surfaceId: string; sourceComponentId: string; timestamp: string; context: {[key: string]: Data}};
}

const MAX_DEPTH = 40;
const isObject = (value: unknown): value is Record<string, any> => typeof value === 'object' && value !== null && !Array.isArray(value);

function segments(path: string): string[] {
  return path.split('/').slice(1).map(part => part.replace(/~1/g, '/').replace(/~0/g, '~'));
}

function read(data: Data, keys: string[]): Data {
  let value: any = data;
  for (const key of keys) {
    // Own properties only: "/constructor" is a missing value, not a function.
    if (typeof value !== 'object' || value === null || !Object.hasOwn(value, key)) return null;
    value = value[key];
  }
  return value ?? null;
}

function write(data: Data, keys: string[], value: Data): Data {
  if (keys.length === 0) return value;
  const [key, ...rest] = keys;
  if (key === '__proto__') throw new Error('Invalid path');
  if (Array.isArray(data)) {
    if (!/^\d+$/.test(key) || Number(key) > data.length) throw new Error('Invalid path');
    return Object.assign([...data], {[key]: write(data[Number(key)] ?? null, rest, value)});
  }
  if (data !== null && !isObject(data)) throw new Error('Invalid path');
  const copy: {[key: string]: Data} = {...data};
  if (rest.length === 0 && value === null) delete copy[key];
  else copy[key] = write(copy[key] ?? null, rest, value);
  return copy;
}

export class Surface {
  private readonly components = new Map<string, SurfaceComponent>();
  private readonly data = signal<Data>({});

  constructor(readonly id: string, components: unknown, data: unknown) {
    if (!Array.isArray(components) || !isObject(data)) throw new Error('Invalid surface');
    for (const item of components) {
      if (!isObject(item) || typeof item['id'] !== 'string' || !/^[A-Za-z_][A-Za-z0-9_]*$/.test(item['id']) || this.components.has(item['id'])) throw new Error('Invalid component');
      if (!COMPONENTS.includes(item['component'])) throw new Error('Unknown component');
      this.components.set(item['id'], item as SurfaceComponent);
    }
    this.check('root', 0);
    this.data.set(data as Data);
  }

  /** Every reference must resolve, without cycles, before anything is shown. */
  private check(id: string, depth: number): void {
    if (depth > MAX_DEPTH) throw new Error('Surface is too deep');
    const {child, children} = this.component(id);
    if (child !== undefined) this.check(child, depth + 1);
    if (Array.isArray(children)) children.forEach(item => this.check(item, depth + 1));
    else if (children !== undefined) this.check(children.componentId, depth + 1);
  }

  component(id: string): SurfaceComponent {
    const found = this.components.get(id);
    if (!found) throw new Error('Missing component');
    return found;
  }

  private pointer(path: string, scope: string): string { return path.startsWith('/') ? path : `${scope}/${path}`; }

  write(path: string, value: Data, scope = ''): void {
    const keys = path === '/' || path === '' ? [] : segments(this.pointer(path, scope));
    this.data.set(write(this.data(), keys, value));
  }

  /** Resolve bindings in a component property. Values from the data model are never interpreted again. */
  resolve(value: any, scope: string): Data {
    if (Array.isArray(value)) return value.map(item => this.resolve(item, scope));
    if (!isObject(value)) return value ?? null;
    if (typeof value['@path'] === 'string') return read(this.data(), segments(this.pointer(value['@path'], scope)));
    if ('@call' in value) throw new Error('Unsupported function');
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, this.resolve(item, scope)]));
  }

  text(value: any, scope: string): string {
    const resolved = this.resolve(value, scope);
    return resolved === null || typeof resolved === 'object' ? '' : String(resolved);
  }

  children(component: SurfaceComponent, scope: string): Child[] {
    const children = component['children'];
    if (Array.isArray(children)) return children.map(id => ({id, scope}));
    const path = this.pointer(children.path, scope), items = read(this.data(), segments(path));
    return Array.isArray(items) ? items.map((_, index) => ({id: children.componentId, scope: `${path}/${index}`})) : [];
  }

  /** Messages of the checks that fail. The catalog has one check function: required. */
  problems(component: SurfaceComponent, scope: string): string[] {
    return (component['@checks'] ?? []).filter((check: any) => {
      if (check.condition?.['@call'] !== 'required') throw new Error('Unsupported function');
      const value = this.resolve(check.condition.args.value, scope);
      return value === null || value === '' || (Array.isArray(value) && value.length === 0);
    }).map((check: any) => String(check.message ?? ''));
  }

  action(component: SurfaceComponent, scope: string): ActionMessage {
    const {name, context} = component['action'].event;
    return {version: '1.0', action: {name, surfaceId: this.id, sourceComponentId: component.id,
      timestamp: new Date().toISOString(), context: this.resolve(context ?? {}, scope) as {[key: string]: Data}}};
  }
}

/** Apply a server response and return the surface to show. One surface is on screen at a time. */
export function applyMessages(current: Surface | null, messages: unknown): Surface | null {
  if (!Array.isArray(messages)) throw new Error('Invalid messages');
  let surface = current;
  for (const message of messages) {
    if (!isObject(message) || message['version'] !== '1.0' || Object.keys(message).length !== 2) throw new Error('Unsupported message');
    const {createSurface, updateDataModel, deleteSurface} = message;
    if (deleteSurface) {
      if (surface?.id === deleteSurface.surfaceId) surface = null;
    } else if (createSurface) {
      if (createSurface.catalogId !== CATALOG_ID || surface?.id === createSurface.surfaceId) throw new Error('Unsupported surface');
      surface = new Surface(createSurface.surfaceId, createSurface.components, createSurface.dataModel);
    } else if (updateDataModel) {
      // An answer for a surface that is no longer shown has nothing to update.
      if (surface?.id === updateDataModel.surfaceId) surface!.write(updateDataModel.path ?? '/', updateDataModel.value);
    } else throw new Error('Unsupported message');
  }
  return surface;
}
