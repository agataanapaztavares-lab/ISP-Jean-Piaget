import { useCallback, useEffect, useMemo, useState } from 'react';
import { useApp } from '../context/AppContext';
import { displayValue, ENTITY_CONFIGS, type FieldDef } from '../fields';
import type { EntityName, EntityRecord } from '../types';

export function EntityScreen({ entity, onOpenWorker }: { entity: EntityName; onOpenWorker?: (id: string) => void }) {
  const { list, save, remove, custom, online, can, setNotice } = useApp();
  const cfg = ENTITY_CONFIGS[entity];
  const [rows, setRows] = useState<EntityRecord[]>([]);
  const [lookups, setLookups] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState<EntityRecord | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [showForm, setShowForm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState('');
  const [transferId, setTransferId] = useState<string | null>(null);
  const [transferDept, setTransferDept] = useState('');

  const refEntities = useMemo(
    () => Array.from(new Set(cfg.fields.filter((f) => f.ref).map((f) => f.ref as EntityName))),
    [cfg],
  );

  const load = useCallback(async () => {
    try {
      const data = await list(entity, entity === 'departments' || entity === 'sectors' || entity === 'categories' || entity === 'courses' || entity === 'curricular_units');
      setRows(data);
      const map: Record<string, string> = {};
      for (const ref of refEntities) {
        const opts = await list(ref, true);
        for (const o of opts) map[`${ref}:${o.id}`] = String(o.name || o.full_name || o.code || o.id);
      }
      setLookups(map);
    } catch (err) {
      setNotice({ kind: 'err', text: `Falha ao carregar ${cfg.label}: ${String(err)}` });
    }
  }, [list, entity, refEntities, cfg.label, setNotice]);

  useEffect(() => { void load(); }, [load]);

  function openForm(row?: EntityRecord) {
    setEditing(row || null);
    const initial: Record<string, string> = {};
    for (const f of cfg.fields) {
      const v = row ? row[f.key] : f.defaultValue;
      initial[f.key] = v === null || v === undefined ? '' : String(v);
    }
    setForm(initial);
    setShowForm(true);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const payload: Record<string, unknown> = {};
      for (const f of cfg.fields) {
        const raw = form[f.key];
        if (raw === '' || raw === undefined) {
          if (f.required) throw new Error(`Campo obrigatório: ${f.label}`);
          if (f.type === 'select' && f.key === 'is_active') payload[f.key] = true;
          continue;
        }
        if (f.type === 'number') payload[f.key] = Number(raw);
        else if (f.type === 'select' && (raw === 'true' || raw === 'false')) payload[f.key] = raw === 'true';
        else payload[f.key] = raw;
      }
      await save(entity, payload, editing?.id, editing?.version);
      setShowForm(false);
      setNotice({ kind: 'ok', text: editing ? 'Registo actualizado.' : 'Registo criado.' });
      await load();
    } catch (err) {
      setNotice({ kind: 'err', text: err instanceof Error ? err.message : String(err) });
    } finally { setBusy(false); }
  }

  async function del(row: EntityRecord) {
    if (!confirm('Eliminar logicamente este registo? O histórico será preservado.')) return;
    try {
      await remove(entity, row.id, row.version);
      setNotice({ kind: 'ok', text: 'Registo eliminado logicamente.' });
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  async function doTransfer() {
    if (!transferId || !transferDept) return;
    try {
      await custom(`/api/workers/${transferId}/department?to_department_id=${encodeURIComponent(transferDept)}&reason=transferência`, 'PATCH');
      setNotice({ kind: 'ok', text: 'Transferência registada; vínculo laboral preservado.' });
      setTransferId(null); setTransferDept('');
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  async function uploadDoc(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    try {
      await custom('/api/documents/upload', 'POST', fd);
      setNotice({ kind: 'ok', text: 'Anexo gravado com SHA-256 e controlo de permissões.' });
      (e.target as HTMLFormElement).reset();
      await load();
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  const visible = rows.filter((r) => !search || Object.values(r).some((v) => String(v ?? '').toLowerCase().includes(search.toLowerCase())));

  return (
    <div className="panel">
      <div className="toolbar">
        <div>
          <h2>{cfg.label}</h2>
          <p className="small muted">{rows.length} registo(s) · {online ? 'dados do servidor + cache SQLite' : 'dados locais SQLite (offline)'}</p>
        </div>
        <div className="toolbar-actions">
          <input className="search" placeholder="Pesquisar…" value={search} onChange={(e) => setSearch(e.target.value)} />
          {can(cfg.module, 'create') && <button className="btn primary" onClick={() => openForm()}>Novo registo</button>}
        </div>
      </div>

      {entity === 'worker_documents' && online && can('documents', 'create') && (
        <form className="inline-form" onSubmit={(e) => void uploadDoc(e)}>
          <strong>Anexar ficheiro privado (SHA-256):</strong>
          <select name="worker_id" required>
            <option value="">Trabalhador…</option>
            {Object.entries(lookups).filter(([k]) => k.startsWith('workers:')).map(([k, v]) =>
              <option key={k} value={k.slice('workers:'.length)}>{v}</option>)}
          </select>
          <input name="doc_type" placeholder="Tipo de documento" required />
          <input name="document_number" placeholder="Número" />
          <input name="expiry_date" type="date" />
          <input name="file" type="file" required accept=".pdf,.png,.jpg,.jpeg,.webp,.txt,.doc,.docx" />
          <button className="btn">Carregar</button>
        </form>
      )}

      <div className="table-wrap">
        <table>
          <thead><tr>
            {cfg.columns.map((c) => <th key={c}>{c === 'is_active' ? 'Activo' : (c.replace(/_id$/, ''))}</th>)}
            <th>Acções</th>
          </tr></thead>
          <tbody>
            {visible.length === 0 && <tr><td colSpan={cfg.columns.length + 1} className="muted">Sem registos</td></tr>}
            {visible.map((r) => (
              <tr key={r.id}>
                {cfg.columns.map((c) => {
                  const f = cfg.fields.find((x) => x.key === c);
                  return <td key={c}>{displayValue(r[c], f || { key: c, label: c, type: 'text' }, lookups)}
                    {f?.sensitive && r._sensitive_masked && <span title="Campo protegido"> 🔒</span>}
                  </td>;
                })}
                <td className="actions">
                  {entity === 'workers' && onOpenWorker && <button className="link" onClick={() => onOpenWorker(String(r.id))}>Ficha</button>}
                  {can(cfg.module, 'update') && <button className="link" onClick={() => openForm(r)}>Editar</button>}
                  {entity === 'workers' && online && can('workers', 'update') && r.employment_status !== 'ceased' && (
                    <button className="link" onClick={() => { setTransferId(String(r.id)); setTransferDept(''); }}>Transferir</button>
                  )}
                  {can(cfg.module, 'delete') && <button className="link danger" onClick={() => void del(r)}>Eliminar</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {transferId && (
        <div className="inline-form">
          <strong>Transferência (sem cessar vínculo):</strong>
          <select value={transferDept} onChange={(e) => setTransferDept(e.target.value)}>
            <option value="">Novo departamento…</option>
            {Object.entries(lookups).filter(([k]) => k.startsWith('departments:')).map(([k, v]) =>
              <option key={k} value={k.slice('departments:'.length)}>{v}</option>)}
          </select>
          <button className="btn primary" onClick={() => void doTransfer()}>Confirmar</button>
          <button className="btn" onClick={() => setTransferId(null)}>Cancelar</button>
        </div>
      )}

      {showForm && (
        <div className="modal-backdrop" onClick={() => setShowForm(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>{editing ? 'Editar' : 'Novo'} — {cfg.label}</h3>
            <form className="form-grid" onSubmit={(e) => void submit(e)}>
              {cfg.fields.map((f: FieldDef) => (
                <label key={f.key} className={f.sensitive ? 'sensitive' : ''}>
                  {f.label} {f.sensitive ? '🔒' : ''}{f.required ? ' *' : ''}
                  {f.type === 'ref' ? (
                    <select value={form[f.key] || ''} required={f.required} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}>
                      <option value="">— seleccionar —</option>
                      {Object.entries(lookups).filter(([k]) => k.startsWith(`${f.ref}:`)).map(([k, v]) =>
                        <option key={k} value={k.slice((f.ref as string).length + 1)}>{v}</option>)}
                    </select>
                  ) : f.type === 'select' ? (
                    <select value={form[f.key] || ''} required={f.required} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}>
                      <option value="">—</option>
                      {f.options?.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </select>
                  ) : f.type === 'textarea' ? (
                    <textarea value={form[f.key] || ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                  ) : (
                    <input type={f.type === 'date' ? 'date' : f.type === 'number' ? 'number' : 'text'}
                      value={form[f.key] || ''} required={f.required}
                      onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                  )}
                </label>
              ))}
              <div className="modal-actions">
                <button className="btn" type="button" onClick={() => setShowForm(false)}>Cancelar</button>
                <button className="btn primary" disabled={busy}>{busy ? 'A gravar…' : 'Guardar'}</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
