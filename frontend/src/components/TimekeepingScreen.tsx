import { useCallback, useEffect, useState } from 'react';
import { useApp } from '../context/AppContext';
import type { EntityRecord } from '../types';

export function TimekeepingScreen() {
  const { custom, list, online, can, setNotice } = useApp();
  const [tab, setTab] = useState<'schedules' | 'leave' | 'alerts'>('leave');
  const [workers, setWorkers] = useState<EntityRecord[]>([]);
  const [schedules, setSchedules] = useState<EntityRecord[]>([]);
  const [requests, setRequests] = useState<EntityRecord[]>([]);
  const [balances, setBalances] = useState<EntityRecord[]>([]);
  const [timeAlerts, setTimeAlerts] = useState<Record<string, unknown> | null>(null);
  const [sub, setSub] = useState<Record<string, string>>({});

  const nameOf = (id: unknown): string => String(workers.find((w) => w.id === id)?.full_name || String(id || '').slice(0, 8));

  const load = useCallback(async () => {
    if (!online) { setNotice({ kind: 'warn', text: 'Horários e férias requerem ligação ao servidor para decisões e cálculo de saldos.' }); return; }
    try {
      const [w, s, r, b, a] = await Promise.all([
        list('workers', true),
        custom<EntityRecord[]>('/api/schedules?include_history=true'),
        custom<EntityRecord[]>('/api/leave/requests'),
        custom<EntityRecord[]>('/api/leave/balances'),
        custom<Record<string, unknown>>('/api/alerts/timekeeping'),
      ]);
      setWorkers(w); setSchedules(s); setRequests(r); setBalances(b); setTimeAlerts(a);
    } catch (e) { setNotice({ kind: 'err', text: String(e) }); }
  }, [online, list, custom, setNotice]);

  useEffect(() => { void load(); }, [load]);

  async function submitSchedule(e: React.FormEvent) {
    e.preventDefault();
    try {
      await custom('/api/schedules', 'POST', sub);
      setSub({}); setNotice({ kind: 'ok', text: 'Horário registado; anterior preservado no histórico.' });
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  async function submitLeave(e: React.FormEvent) {
    e.preventDefault();
    try {
      await custom('/api/leave/requests', 'POST', { ...sub, reference_year: Number(sub.reference_year || new Date().getFullYear()) });
      setSub({}); setNotice({ kind: 'ok', text: 'Pedido criado; aguarda parecer do chefe imediato.' });
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  async function decide(id: string, step: string, decision: 'approve' | 'reject') {
    try {
      await custom(`/api/leave/requests/${id}/decision`, 'POST', { step, decision });
      setNotice({ kind: 'ok', text: `Decisão ${decision === 'approve' ? 'aprovada' : 'rejeitada'} e auditada.` });
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  const set = (k: string, v: string) => setSub((s) => ({ ...s, [k]: v }));

  return (
    <div className="panel">
      <h2>Horários, férias e ausências</h2>
      <p className="small muted">Cadeia de aprovação: Chefe imediato → RH → Direcção/Secretaria-Geral · Fuso Africa/Luanda · Auditoria em cada decisão</p>
      <div className="tabs">
        <button className={tab === 'leave' ? 'active' : ''} onClick={() => setTab('leave')}>Pedidos ({requests.length})</button>
        <button className={tab === 'schedules' ? 'active' : ''} onClick={() => setTab('schedules')}>Horários ({schedules.length})</button>
        <button className={tab === 'alerts' ? 'active' : ''} onClick={() => setTab('alerts')}>Saldos e alertas</button>
      </div>

      {tab === 'leave' && <>
        <div className="table-wrap"><table>
          <thead><tr><th>Trabalhador</th><th>Tipo</th><th>Início</th><th>Fim</th><th>Dias</th><th>Estado</th><th>Decisão</th></tr></thead>
          <tbody>{requests.length === 0 && <tr><td colSpan={7} className="muted">Sem pedidos</td></tr>}
            {requests.map((r) => {
              const step = r.status === 'pending_chief' ? 'chief' : r.status === 'pending_rh' ? 'rh' : r.status === 'pending_direction' ? 'direction' : null;
              return <tr key={r.id}>
                <td>{nameOf(r.worker_id)}</td><td>{String(r.kind)}</td>
                <td>{String(r.start_date)}</td><td>{String(r.end_date)}</td><td>{String(r.days_requested)}</td>
                <td>{String(r.status)}</td>
                <td>{step && can('leave', 'approve') && <>
                  <button className="link" onClick={() => void decide(r.id, step, 'approve')}>Aprovar ({step})</button>
                  <button className="link danger" onClick={() => void decide(r.id, step, 'reject')}>Rejeitar</button>
                </>}</td>
              </tr>;
            })}</tbody></table></div>
        {online && can('leave', 'create') && (
          <form className="inline-form" onSubmit={(e) => void submitLeave(e)}>
            <strong>Novo pedido:</strong>
            <select name="worker_id" required value={sub.worker_id || ''} onChange={(e) => set('worker_id', e.target.value)}>
              <option value="">Trabalhador…</option>
              {workers.map((w) => <option key={w.id} value={w.id}>{String(w.full_name)}</option>)}
            </select>
            <select name="kind" value={sub.kind || 'vacation'} onChange={(e) => set('kind', e.target.value)}>
              <option value="vacation">Férias</option><option value="license">Licença</option><option value="absence">Ausência</option>
            </select>
            <input name="reference_year" type="number" defaultValue={new Date().getFullYear()} />
            <input name="start_date" type="date" required onChange={(e) => set('start_date', e.target.value)} />
            <input name="end_date" type="date" required onChange={(e) => set('end_date', e.target.value)} />
            <input name="contact_during_leave" placeholder="Contacto durante férias" onChange={(e) => set('contact_during_leave', e.target.value)} />
            <input name="reason" placeholder="Motivo" onChange={(e) => set('reason', e.target.value)} />
            <button className="btn primary">Submeter</button>
          </form>
        )}
      </>}

      {tab === 'schedules' && <>
        <div className="table-wrap"><table>
          <thead><tr><th>Trabalhador</th><th>Dia</th><th>Entrada</th><th>Saída</th><th>Intervalo</th><th>Vigência</th><th>Activo</th><th>Motivo</th></tr></thead>
          <tbody>{schedules.map((s) => <tr key={s.id}>
            <td>{nameOf(s.worker_id)}</td><td>{String(s.weekday)}</td><td>{String(s.start_time)}</td><td>{String(s.end_time)}</td>
            <td>{String(s.break_minutes)} min</td><td>{String(s.effective_from)} → {String(s.effective_to || '—')}</td>
            <td>{s.is_active ? 'Sim' : 'Histórico'}</td><td>{String(s.change_reason || '—')}</td>
          </tr>)}</tbody></table></div>
        {online && can('schedules', 'create') && (
          <form className="inline-form" onSubmit={(e) => void submitSchedule(e)}>
            <strong>Novo horário:</strong>
            <select name="worker_id" required value={sub.worker_id || ''} onChange={(e) => set('worker_id', e.target.value)}>
              <option value="">Trabalhador…</option>
              {workers.map((w) => <option key={w.id} value={w.id}>{String(w.full_name)}</option>)}
            </select>
            <input name="weekday" placeholder="segunda" required onChange={(e) => set('weekday', e.target.value)} />
            <input name="start_time" placeholder="08:00" required onChange={(e) => set('start_time', e.target.value)} />
            <input name="end_time" placeholder="16:00" required onChange={(e) => set('end_time', e.target.value)} />
            <input name="effective_from" type="date" required onChange={(e) => set('effective_from', e.target.value)} />
            <input name="change_reason" placeholder="Motivo da alteração" onChange={(e) => set('change_reason', e.target.value)} />
            <button className="btn primary">Registar</button>
          </form>
        )}
      </>}

      {tab === 'alerts' && <>
        <h3>Saldos de férias (calculados)</h3>
        <div className="table-wrap"><table><thead><tr><th>Trabalhador</th><th>Ano</th><th>Direito</th><th>Transitados</th><th>Usados</th><th>Disponíveis</th></tr></thead>
          <tbody>{balances.map((b) => <tr key={b.id}>
            <td>{nameOf(b.worker_id)}</td><td>{String(b.reference_year)}</td><td>{String(b.entitled_days)}</td>
            <td>{String(b.carried_over_days)}</td><td>{String(b.used_days)}</td><td>{String(b.remaining_days)}</td>
          </tr>)}</tbody></table></div>
        {timeAlerts && <div className="grid2" style={{ marginTop: 12 }}>
          <section className="card"><h3>Aprovações pendentes</h3>
            <p>{(timeAlerts.pending_approvals as unknown[])?.length || 0} pedido(s)</p></section>
          <section className="card"><h3>Férias próximas (30 dias)</h3>
            <p>{(timeAlerts.upcoming_leave as unknown[])?.length || 0} pedido(s) aprovado(s)</p></section>
        </div>}
      </>}
    </div>
  );
}
