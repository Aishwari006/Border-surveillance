import { Circle } from 'lucide-react';
import { classNames, titleCase } from '../lib/api';

export function StatusPill({ value }: { value?: string | null }) {
  const key = (value || 'unknown').toLowerCase();
  const allowed = ['completed', 'online', 'resolved', 'low'];
  const warn = ['queued', 'pending', 'acknowledged', 'investigating', 'medium', 'busy', 'running'];
  const bad = ['failed', 'offline', 'critical', 'high', 'dismissed'];
  const tone = allowed.includes(key) ? 'good' : warn.includes(key) ? 'warn' : bad.includes(key) ? 'bad' : 'neutral';
  return <span className={classNames('status-pill', `status-${tone}`)}><Circle size={7} fill="currentColor" />{titleCase(key)}</span>;
}
