import { useCallback, useEffect, useMemo, useState } from 'react';
import { useApp } from '../context/AppContext';
import { ENTITY_CONFIGS, displayValue, type FieldDef } from '../fields';
import type { AlertsData, EntityRecord, IndividualReport, PersonnelMeta } from '../types';

type Tab = 'dados' | 'contratos' | 'documentos' | 'formacao' | 'movimentos' | 'relatorio';

const DEFAULT_META: PersonnelMeta = {
  document_types: ['BI', 'Fotografia', 'Certificado académico', 'Certificado profissional', 'Contrato', 'Declaração', 'Currículo', 'Outro'],
  required_document_types: ['BI', 'Fotografia', 'Contrato'],
  movement_types: ['admissão', 'transferência de departamento', 'mudança de categoria', 'alteração de função',
    'alteração contratual', 'promoção', 'suspensão', 'cessação de funções', 'reintegração'],
  contract_modalities: ['full_time', 'part_time', 'service_provision'],
  employment_statuses: ['active', 'suspended', 'ceased'],
  marital_statuses: ['solteiro', 'casado', 'divorciado', 'viúvo', 'união de facto', 'outro'],
  warning_days: 30, timezone: 'Africa/Luanda',
  permissions: { sensitive: false, bank_read: false, bank_update: false, salary_read: false, export: false, report: false },
};

export function WorkerDetail({ workerId, onBack }: { workerId: string; onBack: () => void }) {
  const { custom, list, save, download, online, can, setNotice } = useApp();
  const [tab, setTab] = useState<Tab>('dados');
  const [worker, setWorker] = useState<EntityRecord | null>(null);
  const [meta, setMeta] = useState<PersonnelMeta>(DEFAULT_META);
  const [lookups, setLookups] = useState<Record<string, string>>({});
  const [contratos, setContratos] = useState<EntityRecord[]>([]);
  const [docs, setDocs] = useState<EntityRecord[]>([]);
  const [quals, setQuals] = useState<EntityRecord[]>([]);
  const [trainings, setTrainings] = useState<EntityRecord[]>([]);
  const [movements, setMovements] = useState<EntityRecord[]>([]);
  const [report, setReport] = useState<IndividualReport | null>(null);
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<Record<string, string>>({});
  const [subForm, setSubForm] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  const loadLookups = useCallback(async () => {
    const map: Record<string, string> = {};
    for (const [key, labelKey] of [['departments', 'name'], ['sectors', 'name'], ['categories', 'name'],
      ['courses', 'name'], ['curricular_units', 'name']] as const) {
      const rows = await list(key, true).catch(() => []);
      for (const r of rows) map[`${key}:${r.id}`] = String(r[labelKey] || r.code || r.id);
    }
    setLookups(map);
  }, [list]);

  const load = useCallback(async () => {
    try {
      const [w, m] = await Promise.all([
        online ? custom<EntityRecord>(`/api/workers/${workerId}`) : list('workers', true).then((r) => r.find((x) => x.id === workerId)),
        online ? custom<PersonnelMeta>('/api/meta/personnel').catch(() => DEFAULT_META) : Promise.resolve(DEFAULT_META),
      ]);
      if (!w) { setNotice({ kind: 'err', text: 'Trabalhador não encontrado ou sem permissão.' }); return; }
      setWorker(w); setMeta(m);
      await loadLookups();
      const [cs, ds, qs, ts, ms, alerts] = await Promise.all([
        list('contracts', true), list('worker_documents', true),
        list('academic_qualifications', true), list('professional_trainings', true),
        list('worker_movements', true),
        online ? custom<AlertsData>('/api/alerts').catch(() => null) : Promise.resolve(null),
      ]);
      void alerts;
      setContratos(cs.filter((r) => r.worker_id === workerId));
      setDocs(ds.filter((r) => r.worker_id === workerId));
      setQuals(qs.filter((r) => r.worker_id === workerId));
      setTrainings(ts.filter((r) => r.worker_id === workerId));
      setMovements(ms.filter((r) => r.worker_id === workerId).sort((a, b) => String(a.movement_date).localeCompare(String(b.movement_date))));
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }, [workerId, online, custom, list, loadLookups, setNotice]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (tab === 'relatorio' && online && can('reports', 'read')) {
      custom<IndividualReport>(`/api/workers/${workerId}/report`)
        .then(setReport)
        .catch((e) => setNotice({ kind: 'err', text: `Relatório: ${String(e)}` }));
    }
  }, [tab, workerId, online, custom, can, setNotice]);

  const workerFields = ENTITY_CONFIGS.workers.fields;

  function openEdit() {
    const init: Record<string, string> = {};
    for (const f of workerFields) init[f.key] = worker?.[f.key] == null ? '' : String(worker[f.key]);
    setForm(init); setEditing(true);
  }

  function visibleFields(fields: FieldDef[]): FieldDef[] {
    return fields.filter((f) => {
      if (f.bank && !meta.permissions.bank_update) return false;
      if (f.sensitive && !meta.permissions.sensitive) return false;
      return true;
    });
  }

  async function submitWorker(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const payload: Record<string, unknown> = {};
      for (const f of visibleFields(workerFields)) {
        const v = form[f.key];
        if (v === '' || v === undefined) continue;
        payload[f.key] = f.type === 'date' ? v : v;
      }
      await save('workers', payload, workerId, worker?.version);
      setEditing(false);
      setNotice({ kind: 'ok', text: 'Trabalhador actualizado; movimentos automáticos e auditoria registados quando aplicável.' });
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
    finally { setBusy(false); }
  }

  async function uploadPhoto(file: File) {
    const fd = new FormData(); fd.append('file', file);
    try {
      await custom(`/api/workers/${workerId}/photo`, 'POST', fd);
      setNotice({ kind: 'ok', text: 'Fotografia gravada com SHA-256.' });
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  async function submitSub(kind: 'contracts' | 'movements' | 'academic_qualifications' | 'professional_trainings' | 'documents', e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const payload: Record<string, unknown> = { ...subForm, worker_id: workerId };
      for (const k of Object.keys(payload)) if (payload[k] === '') delete payload[k];
      if (kind === 'documents') {
        const fd = new FormData();
        for (const [k, v] of Object.entries(payload)) fd.append(k, String(v));
        const fileInput = (e.currentTarget as HTMLFormElement).querySelector<HTMLInputElement>('input[name="file"]');
        if (fileInput?.files?.[0]) fd.append('file', fileInput.files[0]);
        await custom('/api/documents/upload', 'POST', fd);
      } else if (kind === 'movements') {
        await custom(`/api/workers/${workerId}/movements`, 'POST', payload);
      } else {
        await save(kind, payload);
      }
      setSubForm({});
      setNotice({ kind: 'ok', text: 'Registo criado.' });
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
    finally { setBusy(false); }
  }

  const groups = useMemo(() => Array.from(new Set(workerFields.map((f) => f.group || 'Outros'))), []);
  if (!worker) return <div className="panel"><p>A carregar ficha…</p></div>;

  return (
    <div className="panel">
      <div className="toolbar">
        <div>
          <button className="link" onClick={onBack}>← Voltar</button>
          <h2>{String(worker.full_name)} <span className="small muted">({String(worker.employee_no)})</span></h2>
          <p className="small muted">{displayValue(worker.department_id, { key: 'department_id', label: '', type: 'ref', ref: 'departments' }, lookups)} · Situação: {String(worker.employment_status)}</p>
        </div>
        <div className="toolbar-actions">
          {can('workers', 'update') && !editing && <button className="btn primary" onClick={openEdit}>Editar trabalhador</button>}
          {can('workers', 'deactivate') && worker.employment_status !== 'ceased' && online && (
            <button className="btn danger" onClick={async () => {
              if (!confirm('Registar cessação de funções? O histórico será preservado.')) return;
              try { await custom(`/api/workers/${workerId}/deactivate`, 'POST', {}); await load(); }
              catch (e) { setNotice({ kind: 'err', text: String(e) }); }
            }}>Desactivar</button>
          )}
        </div>
      </div>

      <div className="tabs">
        {([['dados', 'Dados do trabalhador'], ['contratos', `Contratos (${contratos.length})`], ['documentos', `Documentos (${docs.length})`],
          ['formacao', `Formação (${quals.length + trainings.length})`], ['movimentos', `Movimentos (${movements.length})`],
          ['relatorio', 'Relatório individual']] as [Tab, string][]).map(([id, label]) => (
          <button key={id} className={tab === id ? 'active' : ''} onClick={() => setTab(id)}>{label}</button>
        ))}
      </div>

      {tab === 'dados' && (editing ? (
        <form className="form-stack" onSubmit={(e) => void submitWorker(e)}>
          {groups.map((g) => {
            const fs = visibleFields(workerFields.filter((f) => (f.group || 'Outros') === g));
            if (fs.length === 0) return null;
            return <fieldset key={g}><legend>{g}</legend><div className="form-grid">
              {fs.map((f) => <label key={f.key} className={f.bank ? 'sensitive' : ''}>
                {f.label} {f.bank ? '🏦' : f.sensitive ? '🔒' : ''}
                {f.type === 'ref' ? (
                  <select value={form[f.key] || ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}>
                    <option value="">—</option>
                    {Object.entries(lookups).filter(([k]) => k.startsWith(`${f.ref}:`)).map(([k, v]) =>
                      <option key={k} value={k.slice((f.ref as string).length + 1)}>{v}</option>)}
                  </select>
                ) : f.type === 'select' ? (
                  <select value={form[f.key] || ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}>
                    <option value="">—</option>
                    {f.options?.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </select>
                ) : f.type === 'textarea' ? (
                  <textarea value={form[f.key] || ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                ) : (
                  <input type={f.type === 'date' ? 'date' : f.type === 'number' ? 'number' : 'text'}
                    value={form[f.key] || ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                )}
              </label>)}
            </div></fieldset>;
          })}
          <div className="row-actions">
            <button className="btn primary" disabled={busy}>Guardar alterações</button>
            <button className="btn" type="button" onClick={() => setEditing(false)}>Cancelar</button>
          </div>
        </form>
      ) : (
        <>
          {groups.map((g) => {
            const fs = workerFields.filter((f) => (f.group || 'Outros') === g);
            return <fieldset key={g}><legend>{g}</legend>
              <div className="form-grid">{fs.map((f) => {
                const masked = worker[f.key] == null && (f.sensitive || f.bank);
                const val = displayValue(worker[f.key], f, lookups);
                return <div key={f.key} className="kv"><small>{f.label} {f.bank ? '🏦' : f.sensitive ? '🔒' : ''}</small>
                  <strong>{masked ? 'Restrito / não preenchido' : val}</strong></div>;
              })}</div>
            </fieldset>;
          })}
          {online && can('documents', 'create') && (
            <div className="inline-form">
              <strong>Fotografia do trabalhador:</strong>
              <input type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => {
                const f = e.target.files?.[0]; if (f) void uploadPhoto(f);
              }} />
            </div>
          )}
        </>
      ))}

      {tab === 'contratos' && <>
        <div className="table-wrap"><table>
          <thead><tr><th>N.º</th><th>Modalidade</th><th>Início</th><th>Fim</th><th>Função</th><th>Carga h</th><th>Remuneração</th><th>Estado</th></tr></thead>
          <tbody>{contratos.length === 0 && <tr><td colSpan={8} className="muted">Sem contratos</td></tr>}
            {contratos.map((c) => <tr key={c.id}>
              <td>{String(c.contract_number || c.id.slice(0, 8))}</td>
              <td>{displayValue(c.modality, ENTITY_CONFIGS.contracts.fields.find((f) => f.key === 'modality')!, lookups)}</td>
              <td>{String(c.start_date || '—')}</td><td>{String(c.end_date || '—')}</td>
              <td>{String(c.contracted_function || '—')}</td><td>{String(c.workload_hours ?? '—')}</td>
              <td>{c.remuneration == null ? '🔒 restrito' : String(c.remuneration)}</td>
              <td>{String(c.status)}</td>
            </tr>)}</tbody></table></div>
        {online && can('contracts', 'create') && (
          <form className="inline-form" onSubmit={(e) => void submitSub('contracts', e)}>
            <strong>Novo contrato:</strong>
            <select name="modality" required>
              <option value="full_time">Efectivo tempo integral</option>
              <option value="part_time">Efectivo tempo parcial</option>
              <option value="service_provision">Prestação de serviços</option>
            </select>
            <select name="term"><option value="indeterminate">Indeterminado</option><option value="determined">Determinado</option></select>
            <input name="contract_number" placeholder="Número do contrato" />
            <input name="start_date" type="date" required />
            <input name="end_date" type="date" />
            <input name="contracted_function" placeholder="Função contratada" />
            <input name="workload_hours" type="number" min={0} max={200} placeholder="Carga horária" />
            <input name="work_schedule" placeholder="Horário" />
            {meta.permissions.salary_read && <input name="remuneration" type="number" min={0} step="0.01" placeholder="Remuneração" />}
            <button className="btn primary">Adicionar contrato</button>
          </form>
        )}
      </>}

      {tab === 'documentos' && <>
        <p className="small muted">Tipos obrigatórios: {meta.required_document_types.join(', ')} · Armazenamento privado com SHA-256.</p>
        <div className="table-wrap"><table>
          <thead><tr><th>Tipo</th><th>Número</th><th>Emissão</th><th>Validade</th><th>Estado</th><th>Acções</th></tr></thead>
          <tbody>{docs.length === 0 && <tr><td colSpan={6} className="muted">Sem documentos carregados</td></tr>}
            {docs.map((d) => <tr key={d.id}>
              <td>{String(d.doc_type)}</td><td>{String(d.document_number || '—')}</td>
              <td>{String(d.issue_date || '—')}</td><td>{String(d.expiry_date || '—')}</td>
              <td>{String(d.calculated_status || d.doc_status || 'válido')}</td>
              <td>{Boolean(d.asset_id) && online && <button className="link" onClick={() => void download(`/api/documents/${String(d.asset_id)}`, `${String(d.doc_type)}.bin`).catch((e) => setNotice({ kind: 'err', text: String(e) }))}>Descarregar</button>}</td>
            </tr>)}</tbody></table></div>
        {online && can('documents', 'create') && (
          <form className="inline-form" onSubmit={(e) => void submitSub('documents', e)}>
            <strong>Carregar documento:</strong>
            <select name="doc_type" required>{meta.document_types.map((t) => <option key={t} value={t}>{t}</option>)}</select>
            <input name="document_number" placeholder="Número / referência" />
            <input name="issue_date" type="date" />
            <input name="expiry_date" type="date" />
            <input name="file" type="file" required accept=".pdf,.png,.jpg,.jpeg,.webp,.txt,.doc,.docx" />
            <button className="btn primary">Carregar</button>
          </form>
        )}
      </>}

      {tab === 'formacao' && <>
        <h3>Formação académica</h3>
        <div className="table-wrap"><table><thead><tr><th>Grau</th><th>Instituição</th><th>Curso</th><th>Conclusão</th></tr></thead>
          <tbody>{quals.map((q) => <tr key={q.id}><td>{String(q.degree)}</td><td>{String(q.institution || '—')}</td>
            <td>{String(q.course || '—')}</td><td>{String(q.end_date || '—')}</td></tr>)}</tbody></table></div>
        {online && <form className="inline-form" onSubmit={(e) => void submitSub('academic_qualifications', e)}>
          <input name="degree" placeholder="Grau / habilitação" required />
          <input name="institution" placeholder="Instituição" />
          <input name="course" placeholder="Curso / área" />
          <input name="end_date" type="date" />
          <button className="btn primary">Adicionar</button>
        </form>}
        <h3>Formação profissional</h3>
        <div className="table-wrap"><table><thead><tr><th>Nome</th><th>Instituição</th><th>Área</th><th>Horas</th><th>Conclusão</th></tr></thead>
          <tbody>{trainings.map((t) => <tr key={t.id}><td>{String(t.name)}</td><td>{String(t.institution || '—')}</td>
            <td>{String(t.area || '—')}</td><td>{String(t.duration_hours ?? '—')}</td><td>{String(t.completion_date || '—')}</td></tr>)}</tbody></table></div>
        {online && <form className="inline-form" onSubmit={(e) => void submitSub('professional_trainings', e)}>
          <input name="name" placeholder="Formação" required />
          <input name="institution" placeholder="Instituição formadora" />
          <input name="area" placeholder="Área" />
          <input name="duration_hours" type="number" placeholder="Horas" />
          <input name="completion_date" type="date" />
          <button className="btn primary">Adicionar</button>
        </form>}
      </>}

      {tab === 'movimentos' && <>
        <div className="table-wrap"><table><thead><tr><th>Data</th><th>Tipo</th><th>Situação anterior</th><th>Nova situação</th><th>Motivo</th></tr></thead>
          <tbody>{movements.map((m) => <tr key={m.id}><td>{String(m.movement_date)}</td><td>{String(m.movement_type)}</td>
            <td>{String(m.from_situation || '—')}</td><td>{String(m.to_situation || '—')}</td><td>{String(m.reason || '—')}</td></tr>)}</tbody></table></div>
        {online && can('worker_movements', 'create') && (
          <form className="inline-form" onSubmit={(e) => void submitSub('movements', e)}>
            <strong>Novo movimento:</strong>
            <input name="movement_date" type="date" required />
            <select name="movement_type">{meta.movement_types.map((t) => <option key={t} value={t}>{t}</option>)}</select>
            <input name="reason" placeholder="Motivo" required />
            <button className="btn primary">Registar movimento</button>
          </form>
        )}
      </>}

      {tab === 'relatorio' && <>
        {!online || !can('reports', 'read') ? <p className="warn">Relatório indisponível offline ou sem permissão <code>reports:read</code>.</p> : !report ? (
          <p>A carregar relatório…</p>
        ) : (
          <>
            <div className="row-actions">
              {can('reports', 'generate') && <button className="btn primary" onClick={() =>
                void download(`/api/workers/${workerId}/report.pdf`, `relatorio-${worker.employee_no}.pdf`)
                  .catch((e) => setNotice({ kind: 'err', text: String(e) }))}>Gerar PDF</button>}
              <span className="small muted">Gerado em {new Date(report.generated_at).toLocaleString('pt-AO')} · {report.timezone}</span>
            </div>
            <div className="grid2">
              <section className="card"><h3>Identificação e contactos</h3>
                <pre>{JSON.stringify({ identification: report.identification, contacts: report.contacts }, null, 2)}</pre></section>
              <section className="card"><h3>Situação profissional e bancária</h3>
                <pre>{JSON.stringify({ professional: report.professional, bank: report.bank.included ? report.bank : 'omitido (sem permissão)' }, null, 2)}</pre></section>
              <section className="card"><h3>Contratos e movimentos</h3>
                <pre>{JSON.stringify({ contracts: report.contracts, movements: report.movements }, null, 2)}</pre></section>
              <section className="card"><h3>Documentos e formação</h3>
                <pre>{JSON.stringify({ documents_missing: report.documents.missing, documents_expired: report.documents.expired,
                  academic: report.academic_qualifications, professional_trainings: report.professional_trainings,
                  teaching: report.teaching_assignments }, null, 2)}</pre></section>
            </div>
            <div className="grid2" style={{ marginTop: 12 }}>
              <section className="card"><h3>Horários, férias e ausências (dados reais)</h3>
                <pre>{JSON.stringify(report.schedules_and_leave, null, 2)}</pre></section>
              <section className="card"><h3>Agregação e reconhecimento</h3>
                <pre>{JSON.stringify(report.pedagogical || 'Sem registo', null, 2)}</pre></section>
            </div>
            <div className="warn"><b>Nota:</b> {report.external_delivery.note}</div>
          </>
        )}
      </>}
    </div>
  );
}
