import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../lib/auth';

export function ProtectedRoute() {
  const { authenticated, checking } = useAuth();
  const location = useLocation();
  if (checking) return <div className="auth-loading"><div className="auth-spinner" /><span>Verifying secure session…</span></div>;
  if (!authenticated) return <Navigate to="/login" replace state={{ from: location }} />;
  return <Outlet />;
}
