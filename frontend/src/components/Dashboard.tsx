import { useEffect, useState } from 'react';
import { useApp } from '../context/AppContext';
import type { AlertsData, DashboardData } from '../types';
import type { PageId } from './Layout';

export function Dashboard({ setPage }: { setPage: (p: PageId) => void }) {
  const { custom, list, auth, pendingCount, lastSync, online, storeMode, setNotice, can } = useApp();
  const [dash, setDash] = useState<DashboardData | null>(null);
  const [alerts, setAlerts] = useState<AlertsData | null>(null);
  const [localCounts, setLocalCounts] = useState<{ workers: number; contracts: number; docs: number }>({ workers: 0, contracts: 0, docs: 0 });

  useEffect(() => {
    if (online) {
      void Promise.all([
        custom<DashboardData>('/api/dashboard'),
        custom<AlertsData>('/api/alerts'),
      ]).then(([d, a]) => { setDash(d); setAlerts(a); })
        .catch((e) => setNotice({ kind: 'err', text: `Painel: ${String(e)}` }));
    } else {
      void Promise.all([list('workers', true), list('contracts', true), list('worker_documents', true)])
        .then(([w, c, d]) => setLocalCounts({ workers: w.length, contracts: c.length, docs: d.length }));
    }
  }, [online, custom, list, setNotice]);

  const licenseDays = auth?.license.expires_at
    ? Math.ceil((new Date(auth.license.expires_at).getTime() - Date.now()) / 86400000) : null;

  return (
    <div className="dash">
      {!dash && (
        <div className="kpis">
          <div className="kpi"><span>Trabalhadores (cache local)</span><strong>{localCounts.workers}</strong></div>
          <div className="kpi"><span>Contratos (cache local)</span><strong>{localCounts.contracts}</strong></div>
          <div className="kpi"><span>Documentos (cache local)</span><strong>{localCounts.docs}</strong></div>
        </div>
      )}
      {dash && <>
        <div className="kpis">
          <div className="kpi"><span>Total de trabalhadores</span><strong>{dash.total_workers}</strong><small>consulta SQL</small></div>
          <div className="kpi"><span>Activos</span><strong>{dash.active_workers}</strong><small>{dash.suspended_workers} suspensos · {dash.ceased_workers} cessados</small></div>
          <div className="kpi"><span>Contratos activos</span><strong>{dash.active_contracts}</strong><small>{dash.expiring_contracts} a expirar · {dash.expired_contracts} expirados</small></div>
          <div className="kpi"><span>Documentos em falta</span><strong>{dash.missing_documents}</strong><small>{dash.expired_documents} expirados · {dash.expiring_documents} a expirar</small></div>
          <div className="kpi"><span>Aniversariantes hoje</span><strong>{dash.birthdays_today.length}</strong><small>{dash.birthdays_week.length} na semana (Africa/Luanda)</small></div>
          <div className="kpi"><span>Licença</span><strong>{auth?.license.state === 'active' ? `${licenseDays ?? '—'} d` : auth?.license.state}</strong><small>sem apagar dados</small></div>
        </div>
        <div className="grid2">
          <section className="card"><h3>Trabalhadores por departamento</h3>
            <table><thead><tr><th>Departamento</th><th>Total</th></tr></thead><tbody>
              {Object.entries(dash.by_department).map(([k, v]) => <tr key={k}><td>{k}</td><td>{v}</td></tr>)}
            </tbody></table></section>
          <section className="card"><h3>Trabalhadores por categoria</h3>
            <table><thead><tr><th>Categoria</th><th>Total</th></tr></thead><tbody>
              {Object.entries(dash.by_category).map(([k, v]) => <tr key={k}><td>{k}</td><td>{v}</td></tr>)}
            </tbody></table></section>
        </div>
        <div className="grid2">
          <section className="card"><h3>Aniversariantes do dia e da semana</h3>
            {dash.birthdays_week.length === 0 ? <p className="muted">Sem aniversariantes nos próximos 7 dias.</p> :
              <ul>{dash.birthdays_week.map((b) => <li key={b.id}>{b.full_name} — {'in_days' in b && b.in_days ? `em ${b.in_days} dia(s)` : 'hoje'}</li>)}</ul>}
            <p className="small muted">Apenas painel informativo; mensagens externas dependem de autorização e consentimento.</p></section>
          <section className="card"><h3>Alertas (janelas de {dash.warning_days} dias)</h3>
            {alerts && <>
              <ul>
                <li>Contratos a expirar: <b>{alerts.contracts_expiring.length}</b> · expirados: <b>{alerts.contracts_expired.length}</b></li>
                <li>Documentos a expirar: <b>{alerts.documents_expiring.length}</b> · expirados: <b>{alerts.documents_expired.length}</b></li>
                <li>Trabalhadores com documentos em falta: <b>{alerts.missing_documents.length}</b></li>
              </ul>
              {alerts.contracts_expiring.slice(0, 4).map((c) => <div key={String(c.id)} className="small muted">
                Contrato {String(c.contract_number || c.id).slice(0, 8)} — {String(c.worker_name)} (fim {String(c.end_date)})
              </div>)}
            </>}</section>
        </div>
      </>}
      <section className="card"><h3>Estado da demonstração</h3>
        <ul>
          <li>Ligação: <b>{online ? 'online' : 'offline'}</b> · SQLite local: <code>{storeMode}</code></li>
          <li>Alterações pendentes de sincronização: <b>{pendingCount}</b></li>
          <li>Última sincronização: <b>{lastSync ? `${new Date(lastSync.at).toLocaleString('pt-AO')} (${lastSync.pushed} enviadas / ${lastSync.pulled} recebidas)` : '—'}</b></li>
        </ul>
        <div className="row-actions">
          {can('workers', 'read') && <button className="btn primary" onClick={() => setPage('search')}>Pesquisar trabalhadores</button>}
          {can('workers', 'read') && <button className="btn" onClick={() => setPage('workers')}>Lista de trabalhadores</button>}
          {can('teaching_assignments', 'read') && <button className="btn" onClick={() => setPage('teaching_assignments')}>Docência transversal</button>}
          {auth?.user.is_superadmin && <button className="btn" onClick={() => setPage('permissions')}>Gerir Permissões</button>}
        </div>
      </section>
    </div>
  );
}
