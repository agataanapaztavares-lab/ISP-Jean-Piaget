import { useState } from 'react';
import { useApp } from '../context/AppContext';

export function ReportsScreen() {
  const { download, online, can, setNotice } = useApp();
  const [departmentId, setDepartmentId] = useState('');
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);

  async function get(format: string) {
    setBusy(true);
    try {
      const p = new URLSearchParams({ format });
      if (departmentId) p.set('department_id', departmentId);
      if (status) p.set('employment_status', status);
      await download(`/api/reports/aggregate?${p.toString()}`, `relatorio-agregado.${format}`);
      setNotice({ kind: 'ok', text: `Relatório ${format.toUpperCase()} gerado com as permissões do utilizador e registado na auditoria.` });
    } catch (e) { setNotice({ kind: 'err', text: String(e) }); }
    finally { setBusy(false); }
  }

  return (
    <div className="panel">
      <h2>Relatórios agregados</h2>
      <p className="small muted">Respeitam permissões de departamento, campos sensíveis e dados bancários; cada exportação gera evento de auditoria.</p>
      {!online || !can('reports', 'read') ? (
        <div className="warn">Disponível online com permissão <code>reports:read</code>.</div>
      ) : (
        <div className="inline-form">
          <strong>Filtros:</strong>
          <input placeholder="ID do departamento (opcional)" value={departmentId} onChange={(e) => setDepartmentId(e.target.value)} />
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Todas as situações</option>
            <option value="active">Activo</option><option value="suspended">Suspenso</option><option value="ceased">Cessado</option>
          </select>
          {(['json', 'csv', 'xlsx', 'pdf'] as const).map((f) => (
            <button key={f} className="btn primary" disabled={busy} onClick={() => void get(f)}>{f.toUpperCase()}</button>
          ))}
        </div>
      )}
    </div>
  );
}
