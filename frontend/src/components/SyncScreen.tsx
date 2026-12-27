import { useState } from 'react';
import { useApp } from '../context/AppContext';

export function SyncScreen() {
  const { online, storeMode, pendingCount, lastSync, conflicts, sync, setNotice, auth } = useApp();
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    const r = await sync();
    setBusy(false);
    if (r) setNotice({ kind: 'ok', text: `Push: ${r.pushed} · Pull: ${r.pulled} · Cursor: ${r.cursor}` });
  }

  return (
    <div className="panel">
      <h2>Sincronização e trabalho offline</h2>
      <div className="grid2">
        <section className="card">
          <h3>Estado do dispositivo</h3>
          <ul>
            <li>Ligação: <b>{online ? 'Online' : 'Offline'}</b></li>
            <li>Motor local: <code>{storeMode}</code> (SQLite WASM + OPFS, fallback IndexedDB)</li>
            <li>Alterações na fila de envio (outbox): <b>{pendingCount}</b></li>
            <li>Última sincronização: <b>{lastSync ? new Date(lastSync.at).toLocaleString('pt-AO') : 'A aguardar'}</b></li>
            <li>Cursor incremental: <b>{lastSync?.cursor ?? '—'}</b></li>
            <li>Licença: <b>{auth?.license.state}</b></li>
          </ul>
          <button className="btn primary" onClick={() => void run()} disabled={busy || !online}>
            {busy ? 'A sincronizar…' : 'Sincronizar agora'}
          </button>
        </section>
        <section className="card">
          <h3>Regras aplicadas</h3>
          <ul>
            <li>Servidor é a autoridade para permissões, licenças, auditoria e aprovações.</li>
            <li>Identificação de eventos por <code>event_id</code> (idempotência).</li>
            <li>Conflitos de versão optimistas devolvem <code>conflict</code> com o valor do servidor.</li>
            <li>Eliminações usam <i>tombstones</i> e não apagam histórico.</li>
            <li>Dados sensíveis são filtrados no servidor antes de sair e antes de gravar.</li>
            <li>Api e documentos não são cacheados pelo Service Worker.</li>
          </ul>
        </section>
      </div>
      <section className="card">
        <h3>Conflitos pendentes ({conflicts.length})</h3>
        {conflicts.length === 0 ? <p className="muted">Sem conflitos.</p> : (
          <table><thead><tr><th>Entidade</th><th>Registo</th><th>Valor local</th><th>Valor do servidor</th></tr></thead>
            <tbody>{conflicts.map((c) => <tr key={c.event_id}>
              <td>{c.entity}</td><td>{c.entity_id.slice(0, 8)}</td>
              <td><pre>{JSON.stringify(c.local_payload)}</pre></td>
              <td><pre>{JSON.stringify(c.server_payload)}</pre></td>
            </tr>)}</tbody></table>
        )}
      </section>
    </div>
  );
}
