import { LoaderCircle } from 'lucide-react';
export function Loading({ label = 'Loading live database data…' }: { label?: string }) {
  return <div className="loading-state"><LoaderCircle className="spin" size={20} /><span>{label}</span></div>;
}
