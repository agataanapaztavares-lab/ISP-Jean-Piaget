import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError, api, apiFetch, loadTokens, saveTokens } from '../api';
import { initOfflineDb, type OfflineStore } from '../offline/sqlite';
import { syncNow, type SyncSummary } from '../offline/syncEngine';
import type { AuthState, EntityName, EntityRecord, SyncConflict, Tokens } from '../types';

interface AppContextValue {
  auth: AuthState | null;
  ready: boolean;
  online: boolean;
  storeMode: string;
  pendingCount: number;
  lastSync: SyncSummary | null;
  conflicts: SyncConflict[];
  notice: { kind: 'ok' | 'err' | 'warn'; text: string } | null;
  setNotice: (n: { kind: 'ok' | 'err' | 'warn'; text: string } | null) => void;
  login: (username: string, password: string) => Promise<{ mfa_required?: boolean; mfa_ticket?: string } | void>;
  verifyMfa: (mfa_ticket: string, code: string, device_id: string) => Promise<void>;
  bootstrap: (data: { bootstrap_token: string; username: string; full_name: string; email: string; password: string }) => Promise<void>;
  logout: () => Promise<void>;
  refreshMe: () => Promise<void>;
  permissionsLoading: boolean;
  permissionsError: string | null;
  sync: () => Promise<SyncSummary | null>;
  can: (module: string, action: string) => boolean;
  list: (entity: EntityName, includeInactive?: boolean) => Promise<EntityRecord[]>;
  save: (entity: EntityName, payload: Record<string, unknown>, id?: string, baseVersion?: number) => Promise<EntityRecord>;
  remove: (entity: EntityName, id: string, baseVersion?: number) => Promise<void>;
  custom: <T = unknown>(path: string, method?: string, body?: unknown) => Promise<T>;
  download: (path: string, filename: string) => Promise<void>;
}

const AppContext = createContext<AppContextValue | null>(null);

const API_PATH: Record<EntityName, string> = {
  departments: '/api/departments',
  sectors: '/api/sectors',
  categories: '/api/categories',
  workers: '/api/workers',
  contracts: '/api/contracts',
  courses: '/api/courses',
  curricular_units: '/api/curricular-units',
  teaching_assignments: '/api/teaching-assignments',
  worker_movements: '/api/movements',
  worker_documents: '/api/worker-documents',
  academic_qualifications: '/api/academic-qualifications',
  professional_trainings: '/api/professional-trainings',
  work_schedules: '/api/schedules',
  leave_balances: '/api/leave/balances',
  leave_requests: '/api/leave/requests',
  pedagogical_records: '/api/pedagogical-records',
};

function uuid(): string {
  return crypto.randomUUID();
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [auth, setAuth] = useState<AuthState | null>(null);
  const [online, setOnline] = useState(navigator.onLine);
  const [store, setStore] = useState<OfflineStore | null>(null);
  const [storeMode, setStoreMode] = useState('a iniciar');
  const [pendingCount, setPendingCount] = useState(0);
  const [lastSync, setLastSync] = useState<SyncSummary | null>(null);
  const [conflicts, setConflicts] = useState<SyncConflict[]>([]);
  const [notice, setNotice] = useState<AppContextValue['notice']>(null);
  const [permissionsLoading, setPermissionsLoading] = useState(false);
  const [permissionsError, setPermissionsError] = useState<string | null>(null);
  const refreshSeq = useRef(0);

  useEffect(() => {
    const up = () => setOnline(true);
    const down = () => setOnline(false);
    window.addEventListener('online', up);
    window.addEventListener('offline', down);
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js').catch(() => undefined);
    }
    initOfflineDb().then((s) => {
      setStore(s);
      setStoreMode(s.mode);
      setPendingCount(s.outbox().length);
      setReady(true);
    }).catch((err) => {
      setStoreMode(`erro: ${String(err)}`);
      setReady(true);
    });
    return () => { window.removeEventListener('online', up); window.removeEventListener('offline', down); };
  }, []);

  const refreshMe = useCallback(async () => {
    const seq = ++refreshSeq.current;
    if (!loadTokens()) {
      setAuth(null);
      setPermissionsLoading(false);
      setPermissionsError(null);
      return;
    }
    setPermissionsLoading(true);
    try {
      const me = await api.get<AuthState>('/api/auth/me');
      if (seq !== refreshSeq.current || !loadTokens()) return;
      setAuth(me);
      setPermissionsError(null);
    } catch (err) {
      if (seq !== refreshSeq.current) return;
      if (err instanceof ApiError && err.status === 401) {
        saveTokens(null);
        setAuth(null);
        setPermissionsError(null);
      } else {
        // Falha transitória/rede: não encerrar a sessão; manter estado e permitir repetir.
        setPermissionsError(err instanceof Error ? err.message : String(err));
      }
      throw err;
    } finally {
      if (seq === refreshSeq.current) setPermissionsLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!ready) return;
    if (loadTokens()) void refreshMe().catch(() => undefined);
  }, [ready, refreshMe]);

  // Revogações são aplicadas no backend de imediato; o frontend actualiza
  // periodicamente e ao recuperar foco/visibilidade para reflectir o estado real.
  useEffect(() => {
    if (!ready || !auth) return;
    const reload = () => {
      if (!navigator.onLine || !loadTokens()) return;
      void refreshMe().catch(() => undefined);
    };
    const onVisibility = () => { if (document.visibilityState === 'visible') reload(); };
    const onDenied = () => reload();
    const timer = window.setInterval(reload, 30000);
    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('focus', reload);
    window.addEventListener('isp-rh-permissions-refresh', onDenied);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisibility);
      window.removeEventListener('focus', reload);
      window.removeEventListener('isp-rh-permissions-refresh', onDenied);
    };
  }, [ready, auth?.user.id, refreshMe]);

  const applyTokens = useCallback(async (tokens: Tokens): Promise<boolean> => {
    saveTokens(tokens);
    refreshSeq.current += 1;
    setPermissionsError(null);
    setPermissionsLoading(true);
    setAuth({
      user: tokens.user, permissions: [], license: { state: 'active' },
      available_modules: [], available_actions: [], timezone: 'Africa/Luanda',
    });
    try {
      await refreshMe();
      return Boolean(loadTokens());
    } catch {
      // Sessão mantida, mas permissões ainda não carregadas; o banner permite repetir.
      return false;
    }
  }, [refreshMe]);

  const login = useCallback(async (username: string, password: string) => {
    const res = await api.post<Tokens | { mfa_required: boolean; mfa_ticket: string }>('/api/auth/login', {
      username, password, device_id: store?.meta('device_id') || 'web',
    });
    if ('mfa_required' in res && res.mfa_required) return { mfa_required: true, mfa_ticket: res.mfa_ticket };
    const tokens = res as Tokens;
    const loaded = await applyTokens(tokens);
    if (loaded) {
      setNotice({ kind: 'ok', text: `Sessão iniciada: ${tokens.user.full_name}` });
    } else {
      setNotice({ kind: 'warn', text: `Sessão iniciada, mas as permissões não foram carregadas: ${tokens.user.full_name}` });
    }
  }, [applyTokens, store]);

  const verifyMfa = useCallback(async (mfa_ticket: string, code: string, device_id: string) => {
    const tokens = await api.post<Tokens>('/api/auth/mfa/verify', { mfa_ticket, code, device_id });
    const loaded = await applyTokens(tokens);
    if (loaded) {
      setNotice({ kind: 'ok', text: `Sessão iniciada com MFA: ${tokens.user.full_name}` });
    } else {
      setNotice({ kind: 'warn', text: `Sessão iniciada com MFA, mas as permissões não foram carregadas: ${tokens.user.full_name}` });
    }
  }, [applyTokens]);

  const bootstrap = useCallback(async (data: Parameters<AppContextValue['bootstrap']>[0]) => {
    const tokens = await api.post<Tokens>('/api/auth/bootstrap', data);
    const loaded = await applyTokens(tokens);
    if (loaded) {
      setNotice({ kind: 'ok', text: 'Administrador Principal criado com licença de demonstração de 7 dias.' });
    } else {
      setNotice({ kind: 'warn', text: 'Administrador Principal criado, mas as permissões não foram carregadas.' });
    }
  }, [applyTokens]);

  const logout = useCallback(async () => {
    refreshSeq.current += 1;
    try {
      const tokens = loadTokens();
      // Envia o refresh token para que o servidor revogue a sessão mesmo
      // se o access token já tiver expirado.
      await api.post('/api/auth/logout', tokens?.refresh_token ? { refresh_token: tokens.refresh_token } : {});
    } catch { /* logout local mesmo offline */ }
    saveTokens(null);
    setAuth(null);
    setPermissionsLoading(false);
    setPermissionsError(null);
    setConflicts([]);
    if (store) await store.clear();
    setPendingCount(0);
    setNotice({ kind: 'ok', text: 'Sessão encerrada e dados locais removidos.' });
  }, [store]);

  const sync = useCallback(async (): Promise<SyncSummary | null> => {
    if (!store || !auth || !navigator.onLine) return null;
    try {
      const result = await syncNow(store);
      setLastSync(result);
      setConflicts(result.conflicts);
      setPendingCount(store.outbox().length);
      await refreshMe();
      return result;
    } catch (err) {
      setNotice({ kind: 'err', text: `Sincronização falhou: ${String(err)}` });
      return null;
    }
  }, [store, auth, refreshMe]);

  // Sincronização automática ao autenticar e ao recuperar ligação (apenas com permissão de sincronização)
  const canSync = Boolean(auth && (auth.user.is_superadmin || auth.permissions.some((p) => p.module === 'sync' && p.action === 'read')));
  useEffect(() => {
    if (ready && auth && online && store && canSync) void sync();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, auth?.user.id, canSync, online, store]);

  const can = useCallback((module: string, action: string): boolean => {
    if (!auth) return false;
    if (auth.user.is_superadmin) return true;
    return auth.permissions.some((p) => p.module === module && p.action === action);
  }, [auth]);

  const list = useCallback(async (entity: EntityName, includeInactive = false): Promise<EntityRecord[]> => {
    if (online && auth) {
      try {
        const suffix = includeInactive ? '?include_inactive=true' : '';
        const rows = await api.get<EntityRecord[]>(API_PATH[entity] + suffix);
        if (store) {
          for (const row of rows) store.upsert(entity, row);
        }
        return rows;
      } catch (err) {
        if (store) return store.read(entity);
        throw err;
      }
    }
    return store ? store.read(entity) : [];
  }, [online, auth, store]);

  const save = useCallback(async (
    entity: EntityName, payload: Record<string, unknown>, id?: string, baseVersion?: number,
  ): Promise<EntityRecord> => {
    const dev = store?.meta('device_id') || 'web';
    if (online && auth) {
      const result = id
        ? await api.patch<EntityRecord>(`${API_PATH[entity]}/${id}`, payload)
        : await api.post<EntityRecord>(API_PATH[entity], payload);
      if (store) store.upsert(entity, result);
      return result;
    }
    if (!store) throw new Error('Armazenamento offline indisponível');
    const recordId = id || uuid();
    const existing = store.read(entity).find((r) => r.id === recordId);
    const record = { ...(existing || {}), ...payload, id: recordId, version: (baseVersion ?? existing?.version ?? 0) + 1 } as EntityRecord;
    store.upsert(entity, record);
    store.enqueue({
      event_id: uuid(),
      entity,
      operation: id ? 'update' : 'create',
      entity_id: recordId,
      base_version: id ? (baseVersion ?? existing?.version ?? null) : null,
      payload: payload as Record<string, unknown>,
      device_id: dev,
      offline_at: new Date().toISOString(),
    });
    setPendingCount(store.outbox().length);
    return record;
  }, [online, auth, store]);

  const remove = useCallback(async (entity: EntityName, id: string, baseVersion?: number): Promise<void> => {
    const dev = store?.meta('device_id') || 'web';
    if (online && auth) {
      await api.delete(`${API_PATH[entity]}/${id}`);
      if (store) store.softDelete(entity, id);
      return;
    }
    if (!store) throw new Error('Armazenamento offline indisponível');
    store.softDelete(entity, id);
    store.enqueue({
      event_id: uuid(), entity, operation: 'delete', entity_id: id,
      base_version: baseVersion ?? null, payload: {}, device_id: dev, offline_at: new Date().toISOString(),
    });
    setPendingCount(store.outbox().length);
  }, [online, auth, store]);

  const custom = useCallback(async <T = unknown>(path: string, method = 'GET', body?: unknown): Promise<T> => {
    if (method === 'GET') return apiFetch<T>(path);
    return apiFetch<T>(path, { method, body: body instanceof FormData ? body : JSON.stringify(body ?? {}) });
  }, []);

  const download = useCallback(async (path: string, filename: string): Promise<void> => {
    const tokens = loadTokens();
    const headers = new Headers();
    if (tokens?.access_token) headers.set('Authorization', `Bearer ${tokens.access_token}`);
    const res = await fetch(path, { headers });
    if (!res.ok) throw new Error(`Transferência falhou (HTTP ${res.status})`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = filename;
    document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(url);
  }, []);

  return (
    <AppContext.Provider value={{
      auth, ready, online, storeMode, pendingCount, lastSync, conflicts, notice, setNotice,
      login, verifyMfa, bootstrap, logout, refreshMe, permissionsLoading, permissionsError,
      sync, can, list, save, remove, custom, download,
    }}>
      {children}
    </AppContext.Provider>
  );
}

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp fora do AppProvider');
  return ctx;
}
