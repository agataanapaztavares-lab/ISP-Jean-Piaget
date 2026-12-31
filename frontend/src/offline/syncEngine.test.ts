import { beforeEach, describe, expect, it, vi } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import initSqlJs from 'sql.js';
import { applyBootstrap, syncNow } from './syncEngine';
import { apiFetch } from '../api';
import type { OfflineStore } from './sqlite';
import type { EntityRecord, SyncEventLocal } from '../types';

vi.mock('../api', () => ({ apiFetch: vi.fn() }));
const mockApiFetch = vi.mocked(apiFetch);

beforeEach(() => { mockApiFetch.mockReset(); });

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

  it('não avança o cursor de pull com o cursor_seq do push', async () => {
    const store = fakeStore();
    const outbox: SyncEventLocal[] = [{
      event_id: 'evt-local-1', entity: 'workers', operation: 'update', entity_id: 'w1',
      base_version: 1, payload: { full_name: 'Local' }, device_id: 'dev', offline_at: '2026-12-31T10:00:00Z',
    }];
    const acked: string[] = [];
    store.outbox = () => outbox;
    store.ack = (id) => { acked.push(id); };
    store.metaMap.set('cursor', '10');
    mockApiFetch
      .mockResolvedValueOnce({ results: [{ event_id: 'evt-local-1', status: 'applied', entity: 'workers', entity_id: 'w1', version: 2, cursor_seq: 99 }] })
      .mockResolvedValueOnce({ cursor: 12, has_more: false, changes: [] });

    const summary = await syncNow(store);
    expect(mockApiFetch).toHaveBeenNthCalledWith(2, '/api/sync/pull?since=10&limit=200');
    expect(store.meta('cursor')).toBe('12');
    expect(summary.cursor).toBe(12);
    expect(acked).toEqual(['evt-local-1']);
  });
});
