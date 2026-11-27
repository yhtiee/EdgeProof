import { NavLink, Outlet } from 'react-router'
import { PageHeader } from '../../components/layout/PageHeader'

/**
 * Fundamental Bias Scanner home (docs/scanner/fundamental-bias-scanner.md §5, docs/scanner/watchlist.md).
 * Open to every signed-in learner, no gate. Three tabs: Markets (the watchlist, then every pair, index,
 * stock and coin, ranked), the currency strength board behind it, and the evidence for how well it has held up.
 */
const TABS = [
  { to: '/scanner', label: 'Markets', end: true },
  { to: '/scanner/currencies', label: 'Currencies' },
  { to: '/scanner/evidence', label: 'Evidence' },
]

export default function ScannerLayout() {
  return (
    <div>
      <PageHeader
        title="Scanner"                                                            
        description="Which way the fundamentals lean for 28 major pairs and gold, led by where markets expect interest rates to go, then inflation, jobs and growth. Plus the top 10 stock indices, stocks and coins. A starting point for your own analysis, not a trade signal."
      />
      <nav aria-label="Scanner" className="-mt-4 mb-6 flex gap-1 overflow-x-auto border-b border-border">
        {TABS.map((t) => (
          <NavLink
            key={t.to}
            to={t.to}
            end={t.end}
            className={({ isActive }) =>
              `-mb-px inline-flex min-h-11 shrink-0 items-center border-b-2 px-3 text-small font-semibold ${
                isActive ? 'border-text text-text' : 'border-transparent text-muted hover:text-text'
              }`
            }
          >
            {t.label}
          </NavLink>
        ))}
      </nav>
      <Outlet />
    </div>
  )
}
