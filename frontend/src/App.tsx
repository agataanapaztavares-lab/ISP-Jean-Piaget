import { useState } from 'react';
import { useApp } from './context/AppContext';
import type { EntityName } from './types';
import { LoginScreen } from './components/LoginScreen';
import { Layout, type PageId } from './components/Layout';
import { Dashboard } from './components/Dashboard';
import { EntityScreen } from './components/EntityScreen';
import { PersonnelSearch } from './components/PersonnelSearch';
import { WorkerDetail } from './components/WorkerDetail';
import { AuditScreen, LicensesScreen, PermissionsScreen, UsersScreen } from './components/AdminScreens';
import { SyncScreen } from './components/SyncScreen';
import { TimekeepingScreen } from './components/TimekeepingScreen';
import { ReportsScreen } from './components/ReportsScreen';
import { SecurityScreen } from './components/SecurityScreen';

export default function App() {
  const { auth, ready } = useApp();
  const [page, setPage] = useState<PageId>('dashboard');
  const [workerId, setWorkerId] = useState<string | null>(null);

  if (!ready) return <div className="loading">A inicializar SQLite local…</div>;
  if (!auth) return <LoginScreen />;

  const openWorker = (id: string) => { setWorkerId(id); setPage('worker-detail'); };

  let content: React.ReactNode;
  switch (page) {
    case 'dashboard': content = <Dashboard setPage={setPage} />; break;
    case 'search': content = <PersonnelSearch onOpen={openWorker} />; break;
    case 'worker-detail': content = workerId
      ? <WorkerDetail workerId={workerId} onBack={() => setPage('search')} />
      : <PersonnelSearch onOpen={openWorker} />; break;
    case 'users': content = <UsersScreen />; break;
    case 'permissions': content = <PermissionsScreen />; break;
    case 'licenses': content = <LicensesScreen />; break;
    case 'audit': content = <AuditScreen />; break;
    case 'sync': content = <SyncScreen />; break;
    case 'timekeeping': content = <TimekeepingScreen />; break;
    case 'reports': content = <ReportsScreen />; break;
    case 'security': content = <SecurityScreen />; break;
    default: content = <EntityScreen entity={page as EntityName} onOpenWorker={openWorker} />;
  }

  return <Layout page={page} setPage={setPage}>{content}</Layout>;
}
