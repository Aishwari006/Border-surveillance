import { useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  Activity, AlertOctagon, BellRing, Camera, ChartNoAxesCombined, ChevronLeft,
  ChevronRight, Command, Database, FileClock, Gauge, Menu, RadioTower,
  Shield, UploadCloud, Video, Wifi, WifiOff, LogOut,
} from 'lucide-react';
import { api } from '../lib/api';
import { useAuth } from '../lib/auth';

const navigation = [
  { label: 'Command centre', to: '/', icon: Gauge },
  { label: 'Upload & process', to: '/upload', icon: UploadCloud },
  { label: 'Analysis runs', to: '/analyses', icon: Video },
  { label: 'Cameras & zones', to: '/cameras', icon: Camera },
  { label: 'Events', to: '/events', icon: Activity },
  { label: 'Alerts', to: '/alerts', icon: BellRing },
  { label: 'Analytics', to: '/analytics', icon: ChartNoAxesCombined },
];

export function Layout() {
  const [collapsed, setCollapsed] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [dbOnline, setDbOnline] = useState<boolean | null>(null);
  const { username, logout } = useAuth();
  const location = useLocation();

  useEffect(() => {
    let live = true;
    const check = async () => {
      try { await api('/health/db'); if (live) setDbOnline(true); }
      catch { if (live) setDbOnline(false); }
    };
    void check();
    const timer = window.setInterval(check, 15000);
    return () => { live = false; window.clearInterval(timer); };
  }, []);

  const title = navigation.find((item) => item.to === location.pathname)?.label
    || (location.pathname.startsWith('/analyses/') ? 'Analysis detail' : 'Border intelligence');

  return <div className={`app-shell ${collapsed ? 'sidebar-collapsed' : ''}`}>
    <aside className={`sidebar ${menuOpen ? 'mobile-open' : ''}`}>
      <div className="brand-row"><div className="brand-mark"><Shield size={22} /></div>{!collapsed && <div className="brand-copy"><strong>SENTINEL</strong><span>BORDER INTELLIGENCE</span></div>}<button className="icon-button sidebar-toggle" onClick={() => setCollapsed((v) => !v)} title="Collapse sidebar">{collapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}</button></div>
      <div className="sidebar-section-label">WORKSPACE</div>
      <nav className="side-nav">
        {navigation.map(({ label, to, icon: Icon }) => <NavLink key={to} to={to} end={to === '/'} onClick={() => setMenuOpen(false)} className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`} title={collapsed ? label : undefined}>
          <Icon size={18} /><span>{label}</span>{label === 'Alerts' && <i className="nav-live-dot" />}
        </NavLink>)}
      </nav>
      {!collapsed && <div className="sidebar-bottom">
        <div className="sidebar-callout"><div className="callout-icon"><RadioTower size={17} /></div><strong>Live intelligence</strong><p>Camera analytics and event monitoring are served from your database.</p></div>
        <div className="sidebar-meta"><span><Database size={13} /> PostgreSQL</span><span>API v1 · M10</span></div>
      </div>}
    </aside>

    <div className="main-column">
      <header className="topbar">
        <div className="topbar-left"><button className="icon-button mobile-menu" onClick={() => setMenuOpen((v) => !v)}><Menu size={19} /></button><div className="breadcrumbs"><span>Sentinel</span><span className="crumb-slash">/</span><strong>{title}</strong></div></div>
        <div className="topbar-right"><span className={`connection-indicator ${dbOnline ? 'online' : dbOnline === false ? 'offline' : ''}`}>{dbOnline ? <Wifi size={14} /> : <WifiOff size={14} />}{dbOnline === null ? 'Checking database' : dbOnline ? 'Database connected' : 'Database unavailable'}</span><span className="topbar-divider" /><div className="operator-avatar">{(username || "OP").slice(0, 2).toUpperCase()}</div><div className="operator-copy"><strong>{username || "Operator"}</strong><span>Authenticated session</span></div><button className="logout-button" onClick={() => void logout()} title="Sign out"><LogOut size={15} /><span>Sign out</span></button></div>
      </header>
      <main className="page-content"><Outlet /></main>
      <footer className="app-footer"><span><Command size={12} /> SENTINEL INTELLIGENCE PLATFORM</span><span>Connected to FastAPI · PostgreSQL is the source of truth</span></footer>
    </div>
  </div>;
}
