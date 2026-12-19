import { FormEvent, useState } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { LockKeyhole, ShieldCheck } from 'lucide-react';
import { useAuth } from '../lib/auth';
import { ApiError } from '../lib/api';

export function LoginPage() {
  const { authenticated, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const destination = (location.state as { from?: { pathname?: string } } | null)?.from?.pathname || '/';
  if (authenticated) return <Navigate to={destination} replace />;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    setSubmitting(true);
    try {
      await login(username.trim(), password);
      navigate(destination, { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to sign in. Check your connection and try again.');
    } finally { setSubmitting(false); }
  }

  return <main className="login-screen">
    <section className="login-panel">
      <div className="login-brand"><div className="login-brand-mark"><ShieldCheck size={25} /></div><div><strong>SENTINEL</strong><span>BORDER INTELLIGENCE</span></div></div>
      <div className="login-heading">
        <span className="login-eyebrow">RESTRICTED OPERATOR ACCESS</span>
        <h1>Welcome back</h1>
        <p>Sign in with your authorized operator credentials to access the surveillance platform.</p>
      </div>
      <form className="login-form" onSubmit={handleSubmit}>
        <label htmlFor="operator-username">Username</label>
        <input id="operator-username" name="username" type="text" autoComplete="username" value={username}
          onChange={(event) => setUsername(event.target.value)} placeholder="Enter your username" required autoFocus />
        <label htmlFor="operator-password">Password</label>
        <input id="operator-password" name="password" type="password" autoComplete="current-password" value={password}
          onChange={(event) => setPassword(event.target.value)} placeholder="Enter your password" required />
        {error && <div className="login-error" role="alert">{error}</div>}
        <button type="submit" disabled={submitting || !username.trim() || !password}>
          <LockKeyhole size={16} />{submitting ? 'Authenticating…' : 'Sign in securely'}
        </button>
      </form>
      <div className="login-security-note"><LockKeyhole size={13} /><span>Authorized operators only · Secure session</span></div>
    </section>
    <div className="login-footer">SENTINEL INTELLIGENCE PLATFORM <span>•</span> PRIVATE ACCESS</div>
  </main>;
}
