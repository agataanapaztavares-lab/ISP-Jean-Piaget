import { useCallback, useEffect, useState } from 'react';
import { useApp } from '../context/AppContext';

interface SessionRow { id: string; device_id: string; created_at: string; expires_at: string; revoked_at: string | null; }

export function SecurityScreen() {
  const { custom, auth, online, setNotice, refreshMe } = useApp();
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [setup, setSetup] = useState<{ secret: string; provisioning_uri: string } | null>(null);

  const load = useCallback(async () => {
    if (!online) return;
    try { setSessions(await custom<SessionRow[]>('/api/auth/sessions')); } catch { /* ignorar */ }
  }, [online, custom]);

  useEffect(() => { void load(); }, [load]);
  const enabled = Boolean((auth?.user as unknown as { mfa_enabled?: boolean })?.mfa_enabled);

  async function mfaSetup(e: React.FormEvent) {
    e.preventDefault();
    try {
      setSetup(await custom('/api/auth/mfa/setup', 'POST', { password }));
      setPassword('');
      setNotice({ kind: 'ok', text: 'Segredo TOTP gerado. Registe-o na aplicação autenticadora e confirme com o código.' });
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  async function mfaEnable(e: React.FormEvent) {
    e.preventDefault();
    try {
      await custom('/api/auth/mfa/enable', 'POST', { code });
      setCode(''); setSetup(null); await refreshMe();
      setNotice({ kind: 'ok', text: 'MFA activado; o próximo início de sessão exigirá código TOTP.' });
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  async function mfaDisable(e: React.FormEvent) {
    e.preventDefault();
    try {
      await custom('/api/auth/mfa/disable', 'POST', { password, code });
      setPassword(''); setCode(''); await refreshMe();
      setNotice({ kind: 'ok', text: 'MFA desactivado e auditado.' });
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  async function revoke(id: string) {
    try {
      await custom(`/api/auth/sessions/${id}`, 'DELETE');
      await load();
      setNotice({ kind: 'ok', text: 'Sessão revogada e auditada.' });
    } catch (err) { setNotice({ kind: 'err', text: String(err) }); }
  }

  return (
    <div className="panel">
      <h2>Segurança da conta — MFA e sessões</h2>
      <div className="grid2">
        <section className="card">
          <h3>Autenticação em dois factores (TOTP)</h3>
          <p>Estado: <b>{enabled ? 'ACTIVADO' : 'DESACTIVADO'}</b></p>
          {!enabled ? (
            <>
              <form className="form-stack" onSubmit={(e) => void mfaSetup(e)}>
                <label>Confirmar palavra-passe<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
                <button className="btn primary">Configurar MFA</button>
              </form>
              {setup && <form className="form-stack" style={{ marginTop: 12 }} onSubmit={(e) => void mfaEnable(e)}>
                <div className="warn"><b>Segredo TOTP:</b> <code>{setup.secret}</code><br />
                  <span className="small">URI: {setup.provisioning_uri}</span></div>
                <label>Código de 6 dígitos<input value={code} onChange={(e) => setCode(e.target.value)} required minLength={6} maxLength={8} /></label>
                <button className="btn primary">Activar MFA</button>
              </form>}
            </>
          ) : (
            <form className="form-stack" onSubmit={(e) => void mfaDisable(e)}>
              <label>Palavra-passe<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
              <label>Código MFA<input value={code} onChange={(e) => setCode(e.target.value)} required minLength={6} maxLength={8} /></label>
              <button className="btn danger">Desactivar MFA</button>
            </form>
          )}
        </section>
        <section className="card">
          <h3>Sessões e dispositivos</h3>
          <table><thead><tr><th>Dispositivo</th><th>Criada</th><th>Estado</th><th></th></tr></thead>
            <tbody>{sessions.map((s) => <tr key={s.id}>
              <td>{s.device_id}</td><td>{new Date(s.created_at).toLocaleString('pt-AO')}</td>
              <td>{s.revoked_at ? 'Revogada' : 'Activa'}</td>
              <td>{!s.revoked_at && <button className="link danger" onClick={() => void revoke(s.id)}>Revogar</button>}</td>
            </tr>)}</tbody></table>
        </section>
      </div>
    </div>
  );
}
