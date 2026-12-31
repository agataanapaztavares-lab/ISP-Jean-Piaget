import { useState, type ReactNode } from 'react';
import { useApp } from '../context/AppContext';

export type PageId =
  | 'dashboard' | 'search' | 'worker-detail' | 'departments' | 'sectors' | 'categories' | 'workers' | 'contracts'
  | 'courses' | 'curricular_units' | 'teaching_assignments' | 'worker_movements'
  | 'worker_documents' | 'users' | 'permissions' | 'licenses' | 'audit' | 'sync'
  | 'timekeeping' | 'reports' | 'security';

interface NavItem { id: PageId; label: string; module: string; group: string; }

export const NAV: NavItem[] = [
  { id: 'dashboard', label: 'Painel', module: 'workers', group: 'Geral' },
  { id: 'search', label: 'Pesquisa e filtros', module: 'workers', group: 'Pessoal' },
  { id: 'workers', label: 'Trabalhadores', module: 'workers', group: 'Pessoal' },
  { id: 'contracts', label: 'Contratos', module: 'contracts', group: 'Pessoal' },
  { id: 'worker_documents', label: 'Documentos', module: 'worker_documents', group: 'Pessoal' },
  { id: 'worker_movements', label: 'Movimentos', module: 'worker_movements', group: 'Pessoal' },
  { id: 'timekeeping', label: 'Horários e férias', module: 'leave', group: 'Pessoal' },
  { id: 'reports', label: 'Relatórios agregados', module: 'reports', group: 'Geral' },
  { id: 'departments', label: 'Departamentos', module: 'departments', group: 'Estrutura' },
  { id: 'sectors', label: 'Sectores', module: 'sectors', group: 'Estrutura' },
  { id: 'categories', label: 'Categorias', module: 'categories', group: 'Estrutura' },
  { id: 'courses', label: 'Cursos', module: 'courses', group: 'Docência' },
  { id: 'curricular_units', label: 'Unidades curriculares', module: 'curricular_units', group: 'Docência' },
  { id: 'teaching_assignments', label: 'Atribuições lectivas', module: 'teaching_assignments', group: 'Docência' },
  { id: 'users', label: 'Utilizadores', module: 'users', group: 'Administração' },
  { id: 'permissions', label: 'Permissões', module: 'permissions', group: 'Administração' },
  { id: 'licenses', label: 'Licenças', module: 'licenses', group: 'Administração' },
  { id: 'audit', label: 'Auditoria', module: 'audit', group: 'Administração' },
  { id: 'security', label: 'Segurança (MFA / Sessões)', module: 'users', group: 'Administração' },
  { id: 'sync', label: 'Sincronização / Offline', module: 'sync', group: 'Geral' },
];

export function Layout({ page, setPage, children }: { page: PageId; setPage: (p: PageId) => void; children: ReactNode }) {
  const {
    auth, online, storeMode, pendingCount, lastSync, conflicts, notice, setNotice,
    sync, logout, can, refreshMe, permissionsLoading, permissionsError,
  } = useApp();
  const [busy, setBusy] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  if (!auth) return null;

  const items = NAV.filter((n) => n.id === 'dashboard' || can(n.module, 'read'));
  const groups = Array.from(new Set(items.map((i) => i.group)));

  async function doSync() {
    setBusy(true);
    const res = await sync();
    setBusy(false);
    if (res) setNotice({ kind: 'ok', text: `Sincronização concluída: ${res.pushed} enviadas, ${res.pulled} recebidas (${res.mode}).` });
  }

  return (
    <div className="app-shell">
      <aside className={`sidebar ${menuOpen ? 'open' : ''}`}>
        <div className="side-brand">
          <div className="brand-mark small">ISP</div>
          <div><strong>ISP RH</strong><small>Jean Piaget de Benguela</small></div>
        </div>
        {groups.map((g) => (
          <div key={g} className="nav-group">
            <h4>{g}</h4>
            {items.filter((i) => i.group === g).map((i) => (
              <button key={i.id} className={`nav-item ${page === i.id ? 'active' : ''}`}
                onClick={() => { setPage(i.id); setMenuOpen(false); }}>{i.label}</button>
            ))}
          </div>
        ))}
        <div className="side-foot">
          <button className="nav-item danger" onClick={() => void logout()}>Terminar sessão</button>
        </div>
      </aside>
      <div className="main-col">
        <header className="topbar">
          <button className="menu-btn" onClick={() => setMenuOpen((v) => !v)}>☰</button>
          <div className="top-title">{NAV.find((n) => n.id === page)?.label || 'Painel'}</div>
          <div className="top-actions">
            <span className={`pill ${online ? 'ok' : 'off'}`}>{online ? '● Online' : '● Offline'}</span>
            {pendingCount > 0 && <span className="pill warn">{pendingCount} pendente(s)</span>}
            {can('sync', 'read') && <button className="btn light" onClick={() => void doSync()} disabled={busy || !online}>{busy ? 'A sincronizar…' : 'Sincronizar agora'}</button>}
            <button className="btn danger" onClick={() => void logout()}>Terminar sessão</button>
            <span className="user-chip">{auth.user.full_name} {auth.user.is_superadmin ? '· Admin Principal' : ''}</span>
          </div>
        </header>
        {auth.license.state !== 'active' && !auth.user.is_superadmin && (
          <div className="banner err">Licença {auth.license.state}. Funcionalidades protegidas bloqueadas; os dados permanecem intactos. Contacte o Administrador Principal.</div>
        )}
        {permissionsError && (
          <div className="banner err">
            Não foi possível actualizar as permissões: {permissionsError}.
            {' '}<button className="link" onClick={() => void refreshMe().catch(() => undefined)} disabled={permissionsLoading}>
              {permissionsLoading ? 'A tentar…' : 'Recarregar permissões'}
            </button>
          </div>
        )}
        {notice && (
          <div className={`banner ${notice.kind}`}>
            {notice.text} <button className="link" onClick={() => setNotice(null)}>fechar</button>
          </div>
        )}
        {conflicts.length > 0 && (
          <div className="banner warn">Existem {conflicts.length} conflito(s) de sincronização pendentes. <button className="link" onClick={() => setPage('sync')}>Resolver</button></div>
        )}
        <main className="content">{children}</main>
        <footer className="foot">
          SQLite local: <code>{storeMode}</code> · Última sincronização: {lastSync ? new Date(lastSync.at).toLocaleString('pt-AO') : '—'} · Africa/Luanda
        </footer>
      </div>
    </div>
  );
}
