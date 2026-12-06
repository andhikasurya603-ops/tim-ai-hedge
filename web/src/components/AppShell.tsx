import { useEffect, useRef, useState, type ReactNode } from "react";
import { HAS_SUPABASE_CONFIG, signInWithEmail, signOut } from "../api";
import { fmtDateTime, fmtIdr } from "../format";
import type { DashboardPayload, TabId } from "../types";

interface Props {
  activeTab: TabId;
  onTabChange: (tab: TabId) => void;
  data: DashboardPayload | null;
  loading: boolean;
  onRefresh: () => void;
  isLiveAuth: boolean;
  children: ReactNode;
}

const NAV_ITEMS: { id: TabId; label: string; icon: JSX.Element }[] = [
  {
    id: "radar",
    label: "Radar & Pagi",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <circle cx="12" cy="12" r="9" />
        <path d="M12 12l5-5" />
        <circle cx="12" cy="12" r="2" />
      </svg>
    ),
  },
  {
    id: "screener",
    label: "Screener & Chart",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="M3 3v18h18" />
        <path d="M7 15l4-4 3 3 5-6" />
      </svg>
    ),
  },
  {
    id: "portofolio",
    label: "Portofolio & Pantau",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <rect x="3" y="6" width="18" height="14" rx="2" />
        <path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
      </svg>
    ),
  },
  {
    id: "intel",
    label: "Intel & Riwayat Cek",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="M4 5h16M4 12h16M4 19h10" />
      </svg>
    ),
  },
  {
    id: "rapor",
    label: "Rapor & Audit",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="M12 20V10M18 20V4M6 20v-4" />
      </svg>
    ),
  },
];

export function AppShell({ activeTab, onTabChange, data, loading, onRefresh, isLiveAuth, children }: Props) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [loginOpen, setLoginOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loginErr, setLoginErr] = useState<string | null>(null);
  const [loginBusy, setLoginBusy] = useState(false);
  const triggerBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (loginOpen) setLoginOpen(false);
        if (mobileOpen) {
          setMobileOpen(false);
          triggerBtnRef.current?.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [loginOpen, mobileOpen]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setLoginBusy(true);
    setLoginErr(null);
    const res = await signInWithEmail(email, password);
    setLoginBusy(false);
    if (res.error) {
      setLoginErr(res.error);
      return;
    }
    setLoginOpen(false);
    onRefresh();
  }

  const macro = data?.settings.macro_view;
  const hb = data?.settings.system_health?.last_heartbeat ?? data?.settings.monitor_heartbeat;
  const monitorOk = data?.settings.system_health?.monitor_ok ??
    (hb ? Date.now() - new Date(hb).getTime() < 20 * 60_000 : false);

  return (
    <div className={`app-layout${collapsed ? " sidebar-collapsed" : ""}`}>
      {mobileOpen && (
        <div
          className="modal-backdrop"
          style={{ backgroundColor: "rgba(5, 8, 14, 0.55)" }}
          onClick={() => setMobileOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside className={`sidebar${mobileOpen ? " mobile-open" : ""}`} aria-label="Navigasi utama">
        <div className="brand-row">
          <div className="brand-mark">
            <div className="brand-icon" aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                <path d="M4 16l5-6 4 4 7-8" />
                <path d="M16 6h4v4" />
              </svg>
            </div>
            <div className="brand-text">
              <div className="brand-name">Tim AI Hedge</div>
              <div className="brand-sub">Pendamping Trading</div>
            </div>
          </div>

          <button
            type="button"
            className="btn icon-btn"
            aria-label={collapsed ? "Lebarkan menu samping" : "Ciutkan menu samping"}
            aria-expanded={!collapsed}
            onClick={() => (mobileOpen ? setMobileOpen(false) : setCollapsed((v) => !v))}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              {mobileOpen ? <path d="M18 6L6 18M6 6l12 12" /> : <path d="M15 18l-6-6 6-6" />}
            </svg>
          </button>
        </div>

        <nav className="nav-list">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="nav-btn"
              aria-current={activeTab === item.id ? "page" : undefined}
              onClick={() => {
                onTabChange(item.id);
                setMobileOpen(false);
              }}
              title={item.label}
            >
              {item.icon}
              <span className="nav-label">{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="card" style={{ padding: 12 }}>
          <div className="sidebar-footer-text">
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 4 }}>Sinkronisasi Telegram</div>
            <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
              Semua aksi /beli, /jual, /sl, /batal, dan /pantau tersinkron satu database.
            </div>
          </div>
        </div>
      </aside>

      <div className="main-col">
        <header className="topbar">
          <div className="topbar-left">
            <button
              ref={triggerBtnRef}
              type="button"
              className="btn icon-btn mobile-only"
              aria-label="Buka menu navigasi"
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen(true)}
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <path d="M3 6h18M3 12h18M3 18h18" />
              </svg>
            </button>

            <span className={`badge ${data?.mode === "live" ? "badge-up" : "badge-warn"}`}>
              {data?.mode === "live" ? "Terhubung Live (Supabase)" : "Mode Pratinjau (Data Contoh)"}
            </span>

            {macro?.stance && <span className="badge badge-accent">Makro: {macro.stance}</span>}
            <span className={`badge ${monitorOk ? "badge-up" : "badge-down"}`}>
              Monitor: {monitorOk ? "Aktif" : "Cek"}
            </span>
          </div>

          <div className="topbar-right">
            {data && (
              <span className="mono" style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                USD/IDR {fmtIdr(data.usd_idr).replace("Rp", "")} | Pembaruan {fmtDateTime(data.generated_at)}
              </span>
            )}
            <button type="button" className="btn" onClick={onRefresh} disabled={loading}>
              {loading ? "Memuat..." : "Muat Ulang"}
            </button>
            {isLiveAuth ? (
              <button type="button" className="btn" onClick={() => void signOut().then(onRefresh)}>
                Keluar
              </button>
            ) : (
              <button type="button" className="btn btn-primary" onClick={() => setLoginOpen(true)}>
                Masuk Live
              </button>
            )}
          </div>
        </header>

        <main className="content-wrap">{children}</main>
      </div>

      {loginOpen && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="login-modal-title">
          <form className="modal-card" onSubmit={handleLogin}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h2 id="login-modal-title" style={{ margin: 0, fontSize: 16 }}>Masuk ke Database Live</h2>
              <button type="button" className="btn icon-btn" aria-label="Tutup dialog" onClick={() => setLoginOpen(false)}>
                X
              </button>
            </div>
            {!HAS_SUPABASE_CONFIG ? (
              <div className="notice-banner" style={{ borderColor: "var(--warn)" }}>
                <div style={{ fontSize: 13 }}>
                  Variabel <code>VITE_SUPABASE_URL</code> dan <code>VITE_SUPABASE_ANON_KEY</code> belum diisi di <code>web/.env.local</code>. Saat ini berjalan pada Mode Pratinjau.
                </div>
              </div>
            ) : (
              <>
                <div className="field">
                  <label htmlFor="auth-email">Email Akun Pemilik</label>
                  <input
                    id="auth-email"
                    className="input"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="pemilik@email.com"
                  />
                </div>
                <div className="field">
                  <label htmlFor="auth-pass">Kata Sandi Supabase Auth</label>
                  <input
                    id="auth-pass"
                    className="input"
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </div>
                {loginErr && (
                  <div className="badge badge-down" style={{ borderRadius: 6, padding: 8, whiteSpace: "normal" }}>
                    {loginErr}
                  </div>
                )}
                <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                  <button type="button" className="btn" onClick={() => setLoginOpen(false)}>Batal</button>
                  <button type="submit" className="btn btn-primary" disabled={loginBusy}>
                    {loginBusy ? "Memverifikasi..." : "Masuk"}
                  </button>
                </div>
              </>
            )}
          </form>
        </div>
      )}
    </div>
  );
}
