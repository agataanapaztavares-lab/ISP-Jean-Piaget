import { useCallback, useEffect, useState } from 'react';
import { useApp } from '../context/AppContext';
import type { EntityRecord, PersonnelMeta } from '../types';

interface SearchResponse { items: EntityRecord[]; total: number; page: number; page_size: number; pages: number; }

export function PersonnelSearch({ onOpen }: { onOpen: (id: string) => void }) {
  const { custom, list, download, online, can, setNotice } = useApp();
  const [q, setQ] = useState('');
  const [employeeNo, setEmployeeNo] = useState('');
  const [idNumber, setIdNumber] = useState('');
  const [departmentId, setDepartmentId] = useState('');
  const [categoryId, setCategoryId] = useState('');
  const [status, setStatus] = useState('');
  const [modality, setModality] = useState('');
  const [sortBy, setSortBy] = useState('full_name');
  const [sortDir, setSortDir] = useState('asc');
  const [page, setPage] = useState(1);
  const [data, setData] = useState<SearchResponse>({ items: [], total: 0, page: 1, page_size: 20, pages: 0 });
  const [deps, setDeps] = useState<EntityRecord[]>([]);
  const [cats, setCats] = useState<EntityRecord[]>([]);
  const [meta, setMeta] = useState<PersonnelMeta | null>(null);

  useEffect(() => {
    void list('departments', true).then(setDeps);
    void list('categories', true).then(setCats);
    if (online) void custom<PersonnelMeta>('/api/meta/personnel').then(setMeta).catch(() => undefined);
  }, [list, online, custom]);

  const search = useCallback(async () => {
    if (!online) {
      const all = await list('workers', true);
      const filtered = all.filter((w) =>
        (!q || JSON.stringify(w).toLowerCase().includes(q.toLowerCase())) &&
        (!employeeNo || String(w.employee_no).includes(employeeNo)) &&
        (!departmentId || w.department_id === departmentId) &&
        (!categoryId || w.category_id === categoryId) &&
        (!status || w.employment_status === status));
      setData({ items: filtered, total: filtered.length, page: 1, page_size: filtered.length, pages: 1 });
      return;
    }
    const params = new URLSearchParams();
    if (q) params.set('q', q);
    if (employeeNo) params.set('employee_no', employeeNo);
    if (idNumber) params.set('id_number', idNumber);
    if (departmentId) params.set('department_id', departmentId);
    if (categoryId) params.set('category_id', categoryId);
    if (status) params.set('employment_status', status);
    if (modality) params.set('modality', modality);
    params.set('sort_by', sortBy); params.set('sort_dir', sortDir);
    params.set('page', String(page)); params.set('page_size', '20');
    try {
      setData(await custom<SearchResponse>(`/api/workers/search?${params.toString()}`));
    } catch (e) { setNotice({ kind: 'err', text: String(e) }); }
  }, [online, list, q, employeeNo, idNumber, departmentId, categoryId, status, modality, sortBy, sortDir, page, custom, setNotice]);

  useEffect(() => { void search(); }, [search]);

  return (
    <div className="panel">
      <div className="toolbar">
        <div><h2>Pesquisa e filtros de trabalhadores</h2>
          <p className="small muted">{data.total} resultado(s) · filtros combinados, ordenação e paginação · validados no backend</p></div>
        {online && can('workers', 'export') && <button className="btn primary" onClick={() =>
          void download('/api/workers/export?format=csv', 'trabalhadores.csv').catch((e) => setNotice({ kind: 'err', text: String(e) }))}>Exportar CSV</button>}
      </div>
      <div className="filters">
        <input placeholder="Pesquisa por nome / n.º interno" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        <input placeholder="Número interno" value={employeeNo} onChange={(e) => { setEmployeeNo(e.target.value); setPage(1); }} />
        {meta?.permissions.sensitive && <input placeholder="Pesquisa por BI" value={idNumber} onChange={(e) => { setIdNumber(e.target.value); setPage(1); }} />}
        <select value={departmentId} onChange={(e) => { setDepartmentId(e.target.value); setPage(1); }}>
          <option value="">Todos departamentos</option>
          {deps.map((d) => <option key={d.id} value={d.id}>{String(d.name)}</option>)}
        </select>
        <select value={categoryId} onChange={(e) => { setCategoryId(e.target.value); setPage(1); }}>
          <option value="">Todas categorias</option>
          {cats.map((c) => <option key={c.id} value={c.id}>{String(c.name)}</option>)}
        </select>
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="">Todas situações</option>
          <option value="active">Activo</option><option value="suspended">Suspenso</option><option value="ceased">Cessado</option>
        </select>
        <select value={modality} onChange={(e) => { setModality(e.target.value); setPage(1); }}>
          <option value="">Todas modalidades</option>
          <option value="full_time">Efectivo integral</option>
          <option value="part_time">Efectivo parcial</option>
          <option value="service_provision">Prestação de serviços</option>
        </select>
        <select value={sortBy} onChange={(e) => setSortBy(e.target.value)}>
          <option value="full_name">Ordenar: Nome</option>
          <option value="employee_no">Número interno</option>
          <option value="admission_date">Admissão</option>
          <option value="employment_status">Situação</option>
        </select>
        <select value={sortDir} onChange={(e) => setSortDir(e.target.value)}>
          <option value="asc">Ascendente</option><option value="desc">Descendente</option>
        </select>
      </div>
      <div className="table-wrap"><table>
        <thead><tr><th>N.º interno</th><th>Nome</th><th>Sexo</th><th>Departamento</th><th>Categoria</th><th>Função</th><th>Situação</th><th></th></tr></thead>
        <tbody>{data.items.length === 0 && <tr><td colSpan={8} className="muted">Sem resultados</td></tr>}
          {data.items.map((w) => <tr key={w.id}>
            <td>{String(w.employee_no)}</td><td>{String(w.full_name)}</td><td>{String(w.sex)}</td>
            <td>{String(deps.find((d) => d.id === w.department_id)?.name || String(w.department_id).slice(0, 8))}</td>
            <td>{String(cats.find((c) => c.id === w.category_id)?.name || '—')}</td>
            <td>{String(w.job_function || '—')}</td><td>{String(w.employment_status)}</td>
            <td><button className="link" onClick={() => onOpen(w.id)}>Abrir ficha</button></td>
          </tr>)}</tbody></table></div>
      {data.pages > 1 && <div className="row-actions">
        <button className="btn" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Anterior</button>
        <span>Página {data.page} de {data.pages}</span>
        <button className="btn" disabled={page >= data.pages} onClick={() => setPage((p) => p + 1)}>Seguinte</button>
      </div>}
    </div>
  );
}
