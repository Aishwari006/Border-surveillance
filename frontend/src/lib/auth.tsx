import { createContext, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { api } from './api';

type AuthContextValue = {
  authenticated: boolean;
  checking: boolean;
  username: string | null;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
};
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [authenticated, setAuthenticated] = useState(false);
  const [checking, setChecking] = useState(true);
  const [username, setUsername] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const onUnauthorized = () => {
      if (active) { setAuthenticated(false); setUsername(null); }
    };
    window.addEventListener('auth:unauthorized', onUnauthorized);
    api<{ authenticated: boolean; username: string }>('/auth/me')
      .then((result) => {
        if (active) { setAuthenticated(true); setUsername(result.username); }
      })
      .catch(() => {
        if (active) { setAuthenticated(false); setUsername(null); }
      })
      .finally(() => { if (active) setChecking(false); });
    return () => {
      active = false;
      window.removeEventListener('auth:unauthorized', onUnauthorized);
    };
  }, []);

  const value = useMemo<AuthContextValue>(() => ({
    authenticated, checking, username,
    async login(user, password) {
      const result = await api<{ authenticated: boolean; username: string }>('/auth/login', {
        method: 'POST', body: JSON.stringify({ username: user, password }),
      });
      setAuthenticated(true);
      setUsername(result.username);
    },
    async logout() {
      try { await api('/auth/logout', { method: 'POST' }); }
      finally { setAuthenticated(false); setUsername(null); }
    },
  }), [authenticated, checking, username]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider.');
  return context;
}
