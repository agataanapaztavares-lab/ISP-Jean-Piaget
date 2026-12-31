import { useCallback, useEffect, useState } from 'react';
import { useApp } from '../context/AppContext';

interface UserRow { id: string; username: string; full_name: string; email: string; is_active: boolean; is_superadmin: boolean; department_id: string | null; }
interface PermRow { id: string; user_id: string; module: string; action: string; scope: string; scope_key: string; }
interface LicenseRow { id: string; kind: string; status: string; starts_at: string; expires_at: string; }

export function UsersScreen() {
  const { custom, setNotice } = useApp();
  const [users, setUsers] = useState<UserRow[]>([]);
  const [form, setForm] = useState({ username: '', full_name: '', email: '', password: '' });
  const load = useCallback(async () => setUsers(await custom<UserRow[]>('/api/users')), [custom]);
  useEffect(() => { void load(); }, [load]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    try {
      await custom('/api/users', 'POST', form);
      setForm({ username: '', full_name: '', email: '', password: '' });
      setNotice({ kind: 'ok', text: 'Utilizador criado. Atribua permissões individuais no ecrã de Permissões.' });
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  async function toggle(u: UserRow) {
    try {
      await custom(`/api/users/${u.id}`, 'PATCH', { is_active: !u.is_active });
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  return (
    <div className="panel">
      <h2>Utilizadores</h2>
      <p className="small muted">Apenas o Administrador Principal pode criar, activar, bloquear e atribuir permissões.</p>
      <div className="table-wrap">
        <table><thead><tr><th>Utilizador</th><th>Nome</th><th>E-mail</th><th>Perfil</th><th>Estado</th><th>Acção</th></tr></thead>
          <tbody>{users.map((u) => <tr key={u.id}>
            <td>{u.username}</td><td>{u.full_name}</td><td>{u.email}</td>
            <td>{u.is_superadmin ? 'Administrador Principal' : 'Utilizador comum'}</td>
            <td>{u.is_active ? 'Activo' : 'Bloqueado'}</td>
            <td>{!u.is_superadmin && <button className="link" onClick={() => void toggle(u)}>{u.is_active ? 'Bloquear' : 'Desbloquear'}</button>}</td>
          </tr>)}</tbody></table>
      </div>
      <form className="inline-form" onSubmit={(e) => void create(e)}>
        <strong>Novo utilizador:</strong>
        <input placeholder="Utilizador" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required />
        <input placeholder="Nome completo" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} required />
        <input placeholder="E-mail" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
        <input placeholder="Palavra-passe (mín. 10)" type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required minLength={10} />
        <button className="btn primary">Criar</button>
      </form>
    </div>
  );
}

interface DeptRow { id: string; code: string; name: string; is_active: boolean; }

export function PermissionsScreen() {
  const { custom, setNotice, refreshMe } = useApp();
  const [users, setUsers] = useState<UserRow[]>([]);
  const [perms, setPerms] = useState<PermRow[]>([]);
  const [departments, setDepartments] = useState<DeptRow[]>([]);
  const [catalog, setCatalog] = useState<{ modules: string[]; actions: string[]; scopes: string[] }>({ modules: [], actions: [], scopes: [] });
  const [form, setForm] = useState({ user_id: '', module: 'workers', action: 'read', scope: 'department' });
  const [deptIds, setDeptIds] = useState<string[]>([]);
  const [allDepts, setAllDepts] = useState(false);

  const load = useCallback(async () => {
    const [u, p, c, d] = await Promise.all([
      custom<UserRow[]>('/api/users'), custom<PermRow[]>('/api/permissions'),
      custom<{ modules: string[]; actions: string[]; scopes: string[] }>('/api/permissions/catalog'),
      custom<DeptRow[]>('/api/departments?include_inactive=true'),
    ]);
    setUsers(u.filter((x) => !x.is_superadmin)); setPerms(p); setCatalog(c); setDepartments(d);
  }, [custom]);
  useEffect(() => { void load(); }, [load]);

  const deptLabel = (id: string) => {
    const d = departments.find((x) => x.id === id);
    return d ? `${d.code} — ${d.name}` : id.slice(0, 8);
  };
  const effectiveKey = form.scope === 'global' || form.scope === 'self' || allDepts
    ? '*'
    : deptIds.join(',');
  const canGrant = Boolean(form.user_id && form.module && form.action && effectiveKey);

  function changeScope(scope: string) {
    setForm({ ...form, scope });
    if (scope !== 'department') { setDeptIds([]); setAllDepts(false); }
  }

  function toggleDept(id: string) {
    setAllDepts(false);
    setDeptIds((current) => current.includes(id) ? current.filter((x) => x !== id) : [...current, id]);
  }

  async function grant(e: React.FormEvent) {
    e.preventDefault();
    if (!canGrant) return;
    try {
      await custom('/api/permissions', 'POST', { ...form, scope_key: effectiveKey });
      setNotice({ kind: 'ok', text: 'Permissão atribuída e auditada.' });
      await load();
      await refreshMe();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  async function revoke(p: PermRow) {
    try {
      await custom('/api/permissions', 'DELETE', { user_id: p.user_id, module: p.module, action: p.action, scope_key: p.scope_key });
      await load();
      await refreshMe();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  function scopeLabel(p: PermRow) {
    if (p.scope === 'global') return 'Global — todos os departamentos';
    if (p.scope === 'self') return 'Próprio departamento';
    if (p.scope_key === '*') return 'Departamental — todos os departamentos (*)';
    return `Departamental — ${p.scope_key.split(',').map((id) => deptLabel(id.trim())).join('; ')}`;
  }

  return (
    <div className="panel">
      <h2>Permissões individuais</h2>
      <p className="small muted">
        <b>Global</b>: todos os departamentos. <b>Departamento específico</b>: apenas os departamentos marcados
        (utilizadores sem departamento só acedem se forem marcados departamentos concretos).
        <b> Próprio departamento</b>: apenas o departamento associado ao utilizador. O backend valida sempre.
      </p>
      <form className="form-stack" onSubmit={(e) => void grant(e)}>
        <div className="inline-form">
          <select value={form.user_id} required onChange={(e) => setForm({ ...form, user_id: e.target.value })}>
            <option value="">Utilizador…</option>
            {users.map((u) => {
              const dep = u.department_id ? deptLabel(u.department_id) : 'sem departamento';
              return <option key={u.id} value={u.id}>{u.username} ({u.full_name}) · {dep}</option>;
            })}
          </select>
          <select value={form.module} onChange={(e) => setForm({ ...form, module: e.target.value })}>
            {catalog.modules.map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
          <select value={form.action} onChange={(e) => setForm({ ...form, action: e.target.value })}>
            {catalog.actions.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
          <select value={form.scope} onChange={(e) => changeScope(e.target.value)} aria-label="Âmbito da permissão">
            <option value="department">Departamento específico</option>
            <option value="global">Global — todos os departamentos</option>
            <option value="self">Próprio departamento</option>
          </select>
        </div>
        {form.scope === 'global' && (
          <div className="warn small"><b>Acesso global:</b> este utilizador verá dados de <b>todos os departamentos</b>.</div>
        )}
        {form.scope === 'self' && (
          <div className="small muted">Acesso limitado ao departamento associado ao utilizador; se não tiver departamento, não terá acesso departamental.</div>
        )}
        {form.scope === 'department' && (
          <div className="card">
            <label className="small">
              <input type="checkbox" checked={allDepts} onChange={(e) => { setAllDepts(e.target.checked); if (e.target.checked) setDeptIds([]); }} />
              {' '}<b>Todos os departamentos (scope_key=*)</b> — acesso departamental total
            </label>
            <div className="small muted" style={{ margin: '6px 0' }}>Ou seleccione um ou mais departamentos específicos:</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
              {departments.map((d) => (
                <label key={d.id} className="small" style={{ opacity: allDepts ? 0.55 : 1 }}>
                  <input type="checkbox" checked={deptIds.includes(d.id)} disabled={allDepts} onChange={() => toggleDept(d.id)} />
                  {' '}{d.code} — {d.name}{!d.is_active ? ' (inactivo)' : ''}
                </label>
              ))}
              {departments.length === 0 && <span className="small muted">Sem departamentos disponíveis.</span>}
            </div>
            {!allDepts && deptIds.length === 0 && <div className="small muted" style={{ marginTop: 6 }}>Seleccione pelo menos um departamento para atribuir.</div>}
          </div>
        )}
        <div><button className="btn primary" disabled={!canGrant}>Atribuir</button></div>
      </form>
      <div className="table-wrap">
        <table><thead><tr><th>Utilizador</th><th>Módulo</th><th>Operação</th><th>Âmbito</th><th>Chave</th><th></th></tr></thead>
          <tbody>{perms.length === 0 && <tr><td colSpan={6} className="muted">Sem permissões individuais atribuídas.</td></tr>}
            {perms.map((p) => <tr key={p.id}>
              <td>{users.find((u) => u.id === p.user_id)?.username || p.user_id.slice(0, 8)}</td>
              <td>{p.module}</td><td>{p.action}</td><td>{scopeLabel(p)}</td><td>{p.scope_key}</td>
              <td><button className="link danger" onClick={() => void revoke(p)}>Revogar</button></td>
            </tr>)}</tbody></table>
      </div>
    </div>
  );
}

export function LicensesScreen() {
  const { custom, setNotice, refreshMe } = useApp();
  const [rows, setRows] = useState<LicenseRow[]>([]);
  const [kind, setKind] = useState('demo_7d');
  const [days, setDays] = useState('');
  const load = useCallback(async () => setRows(await custom<LicenseRow[]>('/api/licenses')), [custom]);
  useEffect(() => { void load(); }, [load]);

  async function issue(e: React.FormEvent) {
    e.preventDefault();
    try {
      await custom('/api/licenses', 'POST', { kind, duration_days: days ? Number(days) : null });
      setNotice({ kind: 'ok', text: 'Nova licença emitida; histórico preservado e nenhum dado apagado.' });
      await load(); await refreshMe();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  return (
    <div className="panel">
      <h2>Licenciamento</h2>
      <p className="small muted">Modalidades: 7, 15, 30, 90, 180, 365 dias ou personalizada. A expiração bloqueia funções protegidas sem apagar dados.</p>
      <form className="inline-form" onSubmit={(e) => void issue(e)}>
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="demo_7d">Demonstração 7 dias</option><option value="days_15">15 dias</option>
          <option value="days_30">30 dias</option><option value="quarterly_90">Trimestral 90</option>
          <option value="semestral_180">Semestral 180</option><option value="annual_365">Anual 365</option>
          <option value="custom">Personalizada</option>
        </select>
        {kind === 'custom' && <input type="number" min={1} max={3650} placeholder="Dias" value={days} onChange={(e) => setDays(e.target.value)} required />}
        <button className="btn primary">Emitir licença</button>
      </form>
      <div className="table-wrap">
        <table><thead><tr><th>Tipo</th><th>Estado</th><th>Início</th><th>Expiração</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.id}><td>{r.kind}</td><td>{r.status}</td>
            <td>{new Date(r.starts_at).toLocaleString('pt-AO')}</td><td>{new Date(r.expires_at).toLocaleString('pt-AO')}</td></tr>)}</tbody></table>
      </div>
    </div>
  );
}

export function AuditScreen() {
  const { custom, setNotice } = useApp();
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [chain, setChain] = useState<{ valid: boolean; events: number; error: string | null } | null>(null);
  const load = useCallback(async () => setRows(await custom<Record<string, unknown>[]>('/api/audit?limit=150')), [custom]);
  useEffect(() => { void load(); }, [load]);

  async function verify() {
    try {
      const r = await custom<{ valid: boolean; events: number; error: string | null }>('/api/audit/verify');
      setChain(r);
      setNotice({ kind: r.valid ? 'ok' : 'err', text: r.valid ? `Cadeia de auditoria válida (${r.events} eventos).` : String(r.error) });
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  return (
    <div className="panel">
      <div className="toolbar">
        <div><h2>Auditoria</h2><p className="small muted">Registo imutável com encadeamento SHA-256; sem edição ou eliminação via API.</p></div>
        <button className="btn primary" onClick={() => void verify()}>Verificar integridade</button>
      </div>
      {chain && <div className={`banner ${chain.valid ? 'ok' : 'err'}`}>Cadeia: {chain.valid ? 'válida' : 'QUEBRADA'} · {chain.events} eventos</div>}
      <div className="table-wrap">
        <table><thead><tr><th>Seq</th><th>Data/hora</th><th>Actor</th><th>Acção</th><th>Módulo</th><th>Resultado</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={String(r.id)}>
            <td>{String(r.seq)}</td><td>{new Date(String(r.created_at)).toLocaleString('pt-AO')}</td>
            <td>{String(r.actor_username)}</td><td>{String(r.action)}</td><td>{String(r.module)}</td>
            <td>{String(r.result) === 'denied' ? 'NEGADO' : String(r.result)}</td>
          </tr>)}</tbody></table>
      </div>
    </div>
  );
}
