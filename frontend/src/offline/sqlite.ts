/**
 * SQLite WASM (sql.js) persistido em OPFS, com fallback para IndexedDB.
 * Não usa localStorage para dados — apenas para tokens de sessão.
 */
import initSqlJs, { type Database } from 'sql.js';
import type { EntityName, EntityRecord, SyncEventLocal } from '../types';

const DB_FILE = 'isp_rh_offline.sqlite';
const IDB_NAME = 'isp_rh_offline_idb';
const IDB_STORE = 'blobs';

export type StorageMode = 'opfs-sqlite-wasm' | 'idb-sqlite-wasm';

export interface OfflineStore {
  mode: StorageMode;
  read(entity: EntityName): EntityRecord[];
  upsert(entity: EntityName, record: EntityRecord): void;
  softDelete(entity: EntityName, id: string, deletedAt?: string): void;
  enqueue(event: SyncEventLocal): void;
  outbox(): SyncEventLocal[];
  ack(eventId: string): void;
  meta(key: string): string | null;
  setMeta(key: string, value: string): void;
  clear(): Promise<void>;
}

const ENTITIES: EntityName[] = [
  'departments', 'sectors', 'categories', 'workers', 'contracts',
  'courses', 'curricular_units', 'teaching_assignments', 'worker_movements', 'worker_documents',
  'academic_qualifications', 'professional_trainings',
  'work_schedules', 'leave_balances', 'leave_requests', 'pedagogical_records',
];

async function readOpfs(): Promise<Uint8Array | null> {
  if (!navigator.storage?.getDirectory) return null;
  const root = await navigator.storage.getDirectory();
  const handle = await root.getFileHandle(DB_FILE, { create: true });
  const file = await handle.getFile();
  if (file.size === 0) return null;
  return new Uint8Array(await file.arrayBuffer());
}

async function writeOpfs(bytes: Uint8Array): Promise<void> {
  const root = await navigator.storage.getDirectory();
  const handle = await root.getFileHandle(DB_FILE, { create: true });
  const writable = await handle.createWritable();
  await writable.write(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer);
  await writable.close();
}

function openIdb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(IDB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(IDB_STORE)) db.createObjectStore(IDB_STORE);
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function readIdb(): Promise<Uint8Array | null> {
  const db = await openIdb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(IDB_STORE, 'readonly');
    const req = tx.objectStore(IDB_STORE).get(DB_FILE);
    req.onsuccess = () => resolve(req.result ? new Uint8Array(req.result as ArrayBuffer) : null);
    req.onerror = () => reject(req.error);
  });
}

async function writeIdb(bytes: Uint8Array): Promise<void> {
  const db = await openIdb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(IDB_STORE, 'readwrite');
    tx.objectStore(IDB_STORE).put(bytes, DB_FILE);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

export async function initOfflineDb(): Promise<OfflineStore> {
  const SQL = await initSqlJs({ locateFile: () => '/sql-wasm.wasm' });
  let bytes: Uint8Array | null = null;
  let mode: StorageMode = 'opfs-sqlite-wasm';
  try {
    bytes = await readOpfs();
  } catch {
    mode = 'idb-sqlite-wasm';
    bytes = await readIdb();
  }
  const db: Database = bytes ? new SQL.Database(bytes) : new SQL.Database();
  db.run('PRAGMA foreign_keys = OFF;');
  for (const entity of ENTITIES) {
    db.run(`CREATE TABLE IF NOT EXISTS "${entity}" (
      id TEXT PRIMARY KEY, version INTEGER, deleted_at TEXT, data TEXT NOT NULL
    );`);
  }
  db.run(`CREATE TABLE IF NOT EXISTS outbox (
    event_id TEXT PRIMARY KEY, entity TEXT, operation TEXT, entity_id TEXT,
    base_version INTEGER, payload TEXT, device_id TEXT, offline_at TEXT
  );`);
  db.run('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);');

  let chain: Promise<void> = Promise.resolve();
  const persist = (): Promise<void> => {
    const snapshot = db.export();
    chain = chain.then(async () => {
      if (mode === 'opfs-sqlite-wasm') {
        try { await writeOpfs(snapshot); } catch { mode = 'idb-sqlite-wasm'; await writeIdb(snapshot); }
      } else {
        await writeIdb(snapshot);
      }
    });
    return chain;
  };

  const read = (entity: EntityName): EntityRecord[] => {
    const stmt = db.prepare(`SELECT data FROM "${entity}" WHERE deleted_at IS NULL`);
    const rows: EntityRecord[] = [];
    try {
      while (stmt.step()) {
        const row = stmt.getAsObject() as { data: string };
        rows.push(JSON.parse(row.data) as EntityRecord);
      }
    } finally { stmt.free(); }
    return rows;
  };

  const upsert = (entity: EntityName, record: EntityRecord): void => {
    db.run(`INSERT INTO "${entity}" (id, version, deleted_at, data) VALUES (?, ?, NULL, ?)
      ON CONFLICT(id) DO UPDATE SET version=excluded.version, deleted_at=NULL, data=excluded.data`,
      [record.id, record.version ?? 1, JSON.stringify(record)]);
    void persist();
  };

  const softDelete = (entity: EntityName, id: string, deletedAt = new Date().toISOString()): void => {
    db.run(`UPDATE "${entity}" SET deleted_at = ? WHERE id = ?`, [deletedAt, id]);
    void persist();
  };

  const enqueue = (event: SyncEventLocal): void => {
    db.run(`INSERT OR REPLACE INTO outbox VALUES (?, ?, ?, ?, ?, ?, ?, ?)`, [
      event.event_id, event.entity, event.operation, event.entity_id,
      event.base_version, JSON.stringify(event.payload), event.device_id, event.offline_at,
    ]);
    void persist();
  };

  const outbox = (): SyncEventLocal[] => {
    const stmt = db.prepare('SELECT * FROM outbox ORDER BY rowid');
    const rows: SyncEventLocal[] = [];
    try {
      while (stmt.step()) {
        const r = stmt.getAsObject() as Record<string, unknown>;
        rows.push({
          event_id: String(r.event_id),
          entity: r.entity as EntityName,
          operation: r.operation as SyncEventLocal['operation'],
          entity_id: r.entity_id ? String(r.entity_id) : null,
          base_version: r.base_version == null ? null : Number(r.base_version),
          payload: JSON.parse(String(r.payload)) as Record<string, unknown>,
          device_id: String(r.device_id),
          offline_at: String(r.offline_at),
        });
      }
    } finally { stmt.free(); }
    return rows;
  };

  const ack = (eventId: string): void => {
    db.run('DELETE FROM outbox WHERE event_id = ?', [eventId]);
    void persist();
  };

  const meta = (key: string): string | null => {
    const stmt = db.prepare('SELECT value FROM meta WHERE key = ?');
    stmt.bind([key]);
    try { return stmt.step() ? String((stmt.getAsObject() as { value: string }).value) : null; }
    finally { stmt.free(); }
  };

  const setMeta = (key: string, value: string): void => {
    db.run('INSERT OR REPLACE INTO meta VALUES (?, ?)', [key, value]);
    void persist();
  };

  const clear = async (): Promise<void> => {
    for (const entity of ENTITIES) db.run(`DELETE FROM "${entity}"`);
    db.run('DELETE FROM outbox');
    db.run('DELETE FROM meta');
    await persist();
  };

  // Guardar imediatamente a estrutura criada
  await persist();
  return { get mode() { return mode; }, read, upsert, softDelete, enqueue, outbox, ack, meta, setMeta, clear };
}
