import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import initSqlJs from 'sql.js';
import { applyBootstrap } from './syncEngine';
import type { OfflineStore } from './sqlite';
import type { EntityRecord } from '../types';

function fakeStore(): OfflineStore & { data: Record<string, Map<string, EntityRecord>>; metaMap: Map<string, string> } {
  const data: Record<string, Map<string, EntityRecord>> = {};
  const metaMap = new Map<string, string>();
  return {
    mode: 'idb-sqlite-wasm', data, metaMap,
    read(entity) { return Array.from((data[entity] || new Map()).values()); },
    upsert(entity, record) { (data[entity] ||= new Map()).set(record.id, record); },
    softDelete(entity, id) { (data[entity] ||= new Map()).delete(id); },
    enqueue() {}, outbox() { return []; }, ack() {},
    meta(key) { return metaMap.get(key) ?? null; },
    setMeta(key, value) { metaMap.set(key, value); },
    clear: async () => { for (const m of Object.values(data)) m.clear(); metaMap.clear(); },
  };
}

describe('SQLite WASM (sql.js)', () => {
  it('executa SQL real com o binário WASM distribuído', async () => {
    const wasmPath = path.resolve(__dirname, '../../public/sql-wasm.wasm');
    expect(fs.existsSync(wasmPath)).toBe(true);
    const SQL = await initSqlJs({ locateFile: () => wasmPath });
    const db = new SQL.Database();
    db.run('CREATE TABLE workers (id TEXT, full_name TEXT);');
    db.run('INSERT INTO workers VALUES (?, ?);', ['w1', 'Fictício']);
    const result = db.exec('SELECT full_name FROM workers WHERE id = ?', ['w1']);
    expect(result[0].values[0][0]).toBe('Fictício');
    const exported = db.export();
    const reopened = new SQL.Database(exported);
    expect(reopened.exec('SELECT count(*) FROM workers')[0].values[0][0]).toBe(1);
    db.close(); reopened.close();
  });
});

describe('applyBootstrap (sync)', () => {
  it('carrega snapshot no SQLite local e actualiza cursor', () => {
    const store = fakeStore();
    const cursor = applyBootstrap(store, {
      cursor: 42, license_state: 'active', license_expires_at: null, server_time: '2026-12-27T00:00:00Z',
      snapshot: {
        departments: [{ id: 'd1', name: 'Ciências e Tecnologias', version: 1 }],
        workers: [{ id: 'w1', full_name: 'Fictício Um', version: 2 }],
      },
    });
    expect(cursor).toBe(42);
    expect(store.meta('cursor')).toBe('42');
    expect(store.read('departments')[0].name).toBe('Ciências e Tecnologias');
    expect(store.read('workers')[0].version).toBe(2);
  });
});
