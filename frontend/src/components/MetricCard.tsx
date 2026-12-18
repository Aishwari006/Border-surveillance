import type { LucideIcon } from 'lucide-react';
import { ArrowUpRight } from 'lucide-react';

export function MetricCard({ label, value, hint, icon: Icon, tone = 'cyan' }: {
  label: string; value: string | number; hint: string; icon: LucideIcon; tone?: string;
}) {
  return <article className={`metric-card tone-${tone}`}>
    <div className="metric-top"><span>{label}</span><span className="metric-icon"><Icon size={18} /></span></div>
    <div className="metric-value">{value.toLocaleString?.() ?? value}</div>
    <div className="metric-hint"><span>{hint}</span><ArrowUpRight size={14} /></div>
  </article>;
}
