import { apiFetch } from '../api';
import type { EntityName, EntityRecord, SyncConflict, SyncResult } from '../types';
import type { OfflineStore } from './sqlite';

export interface SyncSummary {
  pushed: number;
  pulled: number;
  conflicts: SyncConflict[];
  denied: string[];
  cursor: number;
  mode: string;
  at: string;
}

interface BootstrapPayload {
  cursor: number;
  license_state: string;
  license_expires_at: string | null;
  server_time: string;
  snapshot: Partial<Record<EntityName, EntityRecord[]>>;
}

interface PullPayload {
  cursor: number;
  has_more: boolean;
  changes: Array<{
    entity: EntityName;
    operation: 'create' | 'update' | 'delete';
    entity_id: string;
    version: number;
    payload: EntityRecord;
  }>;
}

function deviceId(store: OfflineStore): string {
  let id = store.meta('device_id');
  if (!id) {
    id = `web-${crypto.randomUUID()}`;
    store.setMeta('device_id', id);
  }
  return id;
}

export function applyBootstrap(store: OfflineStore, data: BootstrapPayload): number {
  for (const [entity, rows] of Object.entries(data.snapshot) as [EntityName, EntityRecord[] | undefined][]) {
    if (!rows) continue;
    for (const row of rows) store.upsert(entity, row);
  }
  store.setMeta('cursor', String(data.cursor));
  store.setMeta('license_state', data.license_state);
  return data.cursor;
}

export async function syncNow(store: OfflineStore): Promise<SyncSummary> {
  const dev = deviceId(store);
  const outbox = store.outbox();
  const conflicts: SyncConflict[] = [];
  const denied: string[] = [];
  let pushed = 0;

  if (outbox.length > 0) {
    const response = await apiFetch<{ results: SyncResult[] }>('/api/sync/push', {
      method: 'POST',
      body: JSON.stringify({ events: outbox, device_id: dev }),
    });
    for (const result of response.results) {
      const local = outbox.find((e) => e.event_id === result.event_id);
      if (result.status === 'applied' || result.status === 'duplicate') {
        store.ack(result.event_id);
        pushed++;
        if (local && result.entity && result.entity_id && result.version) {
          store.upsert(local.entity, {
            ...local.payload,
            id: result.entity_id,
            version: result.version,
          } as EntityRecord);
          // O cursor de pull só avança com o pull: avançar aqui saltaria eventos de outros clientes.
        }
      } else if (result.status === 'conflict' && local && result.server_payload) {
        conflicts.push({
          event_id: result.event_id,
          entity: result.entity || local.entity,
          entity_id: result.entity_id || local.entity_id || '',
          local_payload: local.payload,
          server_payload: result.server_payload,
        });
      } else if (result.status === 'denied') {
        store.ack(result.event_id);
        denied.push(`${result.event_id}: ${result.detail || 'negado'}`);
      }
    }
  }

  let cursor = Number(store.meta('cursor') || '0');
  if (cursor === 0 && outbox.length === 0) {
    const boot = await apiFetch<BootstrapPayload>('/api/sync/bootstrap');
    cursor = applyBootstrap(store, boot);
    return {
      pushed: 0, pulled: Object.values(boot.snapshot).reduce((n, r) => n + r.length, 0),
      conflicts: [], denied: [], cursor, mode: store.mode, at: new Date().toISOString(),
    };
  }

  let pulled = 0;
  for (let iteration = 0; iteration < 20; iteration++) {
    const page = await apiFetch<PullPayload>(`/api/sync/pull?since=${cursor}&limit=200`);
    for (const change of page.changes) {
      if (change.operation === 'delete') {
        store.softDelete(change.entity, change.entity_id);
      } else {
        store.upsert(change.entity, { ...change.payload, id: change.entity_id, version: change.version });
      }
      pulled++;
    }
    cursor = page.cursor;
    store.setMeta('cursor', String(cursor));
    if (!page.has_more) break;
  }

  return { pushed, pulled, conflicts, denied, cursor, mode: store.mode, at: new Date().toISOString() };
}
