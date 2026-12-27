import { useState } from 'react';
import { useApp } from '../context/AppContext';

export function LoginScreen() {
  const { login, verifyMfa, bootstrap, notice } = useApp();
  const [mode, setMode] = useState<'login' | 'bootstrap' | 'mfa'>('login');
  const [mfaTicket, setMfaTicket] = useState('');
  const [mfaCode, setMfaCode] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError('');
    try {
      if (mode === 'mfa') {
        await verifyMfa(mfaTicket, mfaCode, 'web');
      } else if (mode === 'login') {
        const res = await login(username, password);
        if (res && 'mfa_required' in res && res.mfa_required) {
          setMfaTicket(res.mfa_ticket || '');
          setMode('mfa');
        }
      } else {
        await bootstrap({ bootstrap_token: token, username, full_name: fullName, email, password });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally { setBusy(false); }
  }

  return (
    <div className="login-wrap">
      <div className="login-card">
        <div className="brand">
          <div className="brand-mark">ISP</div>
          <div>
            <h1>ISP Jean Piaget de Benguela</h1>
            <p>Plataforma Institucional de Gestão de Recursos Humanos</p>
          </div>
        </div>
        <div className="tabs">
          <button type="button" className={mode === 'login' ? 'active' : ''} onClick={() => setMode('login')}>Iniciar sessão</button>
          <button type="button" className={mode === 'bootstrap' ? 'active' : ''} onClick={() => setMode('bootstrap')}>Primeiro acesso</button>
        </div>
        <form onSubmit={submit} className="form-stack">
          {mode === 'mfa' && (
            <>
              <p className="small muted">Autenticação em dois factores activa. Introduza o código de 6 dígitos da aplicação autenticadora.</p>
              <label>Código MFA
                <input value={mfaCode} onChange={(e) => setMfaCode(e.target.value)} required minLength={6} maxLength={8} inputMode="numeric" />
              </label>
            </>
          )}
          {mode === 'bootstrap' && (
            <>
              <label>Token de primeiro acesso
                <input value={token} onChange={(e) => setToken(e.target.value)} required placeholder="Consultar backend/data/.bootstrap_token" />
              </label>
              <label>Nome completo
                <input value={fullName} onChange={(e) => setFullName(e.target.value)} required />
              </label>
              <label>E-mail institucional
                <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
              </label>
            </>
          )}
          {mode !== 'mfa' && <>
            <label>Utilizador
              <input value={username} onChange={(e) => setUsername(e.target.value)} required autoComplete="username" />
            </label>
            <label>Palavra-passe
              <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={mode === 'bootstrap' ? 10 : 6} autoComplete="current-password" />
            </label>
          </>}
          {error && <div className="alert err">{error}</div>}
          {notice?.kind === 'err' && <div className="alert err">{notice.text}</div>}
          <button className="btn primary" disabled={busy}>{busy ? 'A processar…' :
            mode === 'mfa' ? 'Verificar código' : mode === 'login' ? 'Entrar' : 'Criar Administrador Principal'}</button>
        </form>
        <p className="small muted">
          Demonstração funcional com dados fictícios · Fuso horário Africa/Luanda ·
          Primeiro acesso via token gerado no servidor (sem palavras-passe no código).
        </p>
      </div>
    </div>
  );
}
