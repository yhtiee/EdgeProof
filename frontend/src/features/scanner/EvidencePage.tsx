import { useState } from 'react'
import { CircleCheck, CircleAlert } from 'lucide-react'
import { Banner, Segmented } from '../../components/ui'
import { useEvidence, useStatus, type Backtest, type BacktestPeriod, type Evidence } from './api'
import { LABEL_ORDER, formatDate } from './format'
import { LabelChip, ScannerProblem, Skeleton, TrustLine } from './parts'

/**
 * Evidence (spec "Validating the scoring", docs/scanner/watchlist.md §6): first the backtest on
 * a swing trader's horizon (did the direction point the right way 1, 2, 3 and 5 trading days
 * later, against the older model and the trend alone), then the older model's weekly record over
 * 1, 4 and 12 weeks. Shown as it is, good or bad: it's how a learner checks a tool instead of
 * trusting it.
 */
type Horizon = '1' | '4' | '12'
const pct = (x: number | null, digits = 0) => (x === null ? '—' : `${(x * 100).toFixed(digits)}%`)
const signedPct = (x: number | null) => (x === null ? '—' : `${x > 0 ? '+' : x < 0 ? '−' : ''}${Math.abs(x).toFixed(2)}%`)

const SOURCE_NAME: Record<string, string> = {
  cftc: 'CFTC (positioning)',
  bis: 'BIS (policy rates)',
  oecd: 'OECD (macro data)',
  eurostat: 'Eurostat (euro area)',
  fred: 'FRED (euro area prices)',
  snb: 'Swiss National Bank (Swiss prices)',
  dbnomics: 'DBnomics (Japan prices)',
  fred_us: 'FRED (US 2-year yield, VIX, S&P 500)',
  ecb: 'ECB (euro area 2-year yield)',
  boe: 'Bank of England (UK 2-year yield)',
  mof: 'Japan Ministry of Finance (2-year yield)',
  rba: 'Reserve Bank of Australia (2-year yield)',
  boc: 'Bank of Canada (2-year yield)',
  snb_bonds: 'Swiss National Bank (2-year yield, monthly)',
  releases: 'Official release figures',
  twelvedata: 'Twelve Data (prices)',
  myfxbook: 'Myfxbook (retail sentiment)',
  news: 'Central bank publications',
  calendar: 'Forex Factory (release calendar)',
}

export default function EvidencePage() {
  const ev = useEvidence()
  const [h, setH] = useState<Horizon>('4')
  if (ev.isError) return <ScannerProblem error={ev.error} />
  return (
    <div className="grid gap-10">
      {!ev.data ? (
        <Skeleton rows={5} />
      ) : (
        <>
          {ev.data.backtest && <HorizonReport bt={ev.data.backtest} />}
          <Report ev={ev.data} h={h} setH={setH} />
        </>
      )}
      <Sources />
      <TrustLine meta={ev.data ? { as_of: ev.data.last ?? '', updated_at: null, disclaimer: ev.data.disclaimer } : undefined} />
    </div>
  )
}

function Report({ ev, h, setH }: { ev: Evidence; h: Horizon; setH: (h: Horizon) => void }) {
  const table = ev.horizons[h]
  const sv = table.strong_vs_neutral
  return (
    <section className="grid gap-6" aria-labelledby="ev-title">
      <div>
        <h2 id="ev-title" className="text-h3">
          The older model, week by week
        </h2>
        <p className="mt-2 max-w-[70ch] text-small text-muted">
          The regime score the Markets tab showed before 27 Nov 2026, which indices, stocks and coins still use, run on every Saturday from{' '}
          {formatDate(ev.first)} to {formatDate(ev.last)} ({ev.snapshots} weekly snapshots). For each label we checked whether the pair then moved
          the way the score leaned.
        </p>
      </div>

      <div className="max-w-sm">
        <Segmented<Horizon>
          label="Looking ahead"
          value={h}
          onChange={setH}
          options={[
            { value: '1', label: '1 week' },
            { value: '4', label: '4 weeks' },
            { value: '12', label: '12 weeks' },
          ]}
        />
      </div>

      {sv.strong_hit_rate !== null && (
        <Banner kind={sv.passes ? 'info' : 'warning'} title={sv.passes ? 'Strong labels beat neutral ones' : 'Strong labels did not beat neutral ones'}>
          Over {h} week{h === '1' ? '' : 's'}, Very Bullish and Very Bearish pairs moved the labelled way {pct(sv.strong_hit_rate)} of the time (
          {sv.strong_n} cases), against {pct(sv.neutral_hit_rate)} for Neutral pairs. Around 50% is a coin flip: fundamentals work slowly and
          unevenly, which is why this is a starting point for analysis, not a signal.
        </Banner>
      )}

      <div className="overflow-x-auto">
        <table className="w-full min-w-[30rem] border-collapse text-left text-small">
          <thead>
            <tr className="border-b border-border text-caption text-subtle">
              <th scope="col" className="py-2 pr-4 font-normal">
                Label
              </th>
              <th scope="col" className="py-2 pr-4 text-right font-normal">
                Cases
              </th>
              <th scope="col" className="py-2 pr-4 text-right font-normal">
                Moved the labelled way
              </th>
              <th scope="col" className="py-2 text-right font-normal">
                Average move that way
              </th>
            </tr>
          </thead>
          <tbody>
            {LABEL_ORDER.map((l) => {
              const r = table[l]
              return (
                <tr key={l} className="border-b border-border">
                  <th scope="row" className="py-3 pr-4 font-normal">
                    <LabelChip label={l} />
                  </th>
                  <td className="py-3 pr-4 text-right font-mono">{r.n.toLocaleString('en-GB')}</td>
                  <td className="py-3 pr-4 text-right font-mono">{pct(r.hit_rate, 1)}</td>
                  <td className={`py-3 text-right font-mono ${r.avg_return_pct === null ? '' : r.avg_return_pct > 0 ? 'text-gain' : 'text-loss'}`}>
                    {signedPct(r.avg_return_pct)}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      <div className="max-w-[70ch] text-small text-muted">
        <h3 className="mb-2 text-body font-semibold text-text">Read this with care</h3>
        <ul className="grid list-disc gap-1 pl-5">
          <li>Past weeks are a replay: today&apos;s rules applied to the data that was out at the time, by estimated release dates.</li>
          <li>Economic figures are today&apos;s revised values, not the first releases, so the past looks a little cleaner than it was.</li>
          <li>Retail sentiment has no free history, so replayed weeks score without it.</li>
          <li>The 28 pairs share 8 currencies, and most indices, stocks and coins share the US economy, so the cases overlap and are not independent. Small counts swing a lot.</li>
          <li>Neutral pairs still lean slightly one way; &quot;labelled way&quot; means the direction of the score.</li>
        </ul>
      </div>
    </section>
  )
}

const fmtPct = (x: number | null | undefined) => (x === null || x === undefined ? '—' : `${(x * 100).toFixed(1)}%`)

/** The backtest on the trader's horizon: the current model against the older one and the trend alone. */
function HorizonReport({ bt }: { bt: Backtest }) {
  const held = bt.periods.held_out
  const best = held?.results.direction?.['3']
  return (
    <section className="grid gap-6" aria-labelledby="bt-title">
      <div>
        <h2 id="bt-title" className="text-h3">
          Tested on a swing trader&apos;s horizon
        </h2>
        <p className="mt-2 max-w-[70ch] text-small text-muted">
          Every trading day since Aug 2023, scored the way the scanner would have scored it with the data out at the time. For each signal we
          checked whether the pair closed the signalled way 1, 2, 3 and 5 trading days later. The 4h entries themselves can&apos;t be replayed;
          this checks the direction. FX pairs and gold. Run on {formatDate(bt.run_on)}.
        </p>
      </div>
      {best?.hit_rate !== null && best?.hit_rate !== undefined && (
        <Banner kind="info" title={`The current model was right ${fmtPct(best.hit_rate)} of the time after 3 days`}>
          On data it wasn&apos;t tuned on (from {formatDate(held?.from)}), across {best.signals.toLocaleString('en-GB')} signals. 50% is a coin flip.
          {best.ci95 && ` Allowing for how much the pairs move together, the true figure is likely between ${fmtPct(best.ci95[0])} and ${fmtPct(best.ci95[1])}.`}{' '}
          A small edge, not a signal: your chart still decides the entry.
        </Banner>
      )}
      {held && <PeriodTable bt={bt} p={held} title="Not used for tuning" />}
      {bt.periods.tune && <PeriodTable bt={bt} p={bt.periods.tune} title="Used to set the weights" />}
      {held && Object.keys(held.by_currency).length > 0 && (
        <p className="max-w-[70ch] text-caption text-subtle">
          Current model after 3 days, by currency (signals it was part of):{' '}
          {Object.entries(held.by_currency)
            .map(([c, v]) => `${c === 'XAU' ? 'Gold' : c} ${fmtPct(v.hit_rate)}`)
            .join(', ')}
          .
        </p>
      )}
      <div className="max-w-[70ch] text-small text-muted">
        <h3 className="mb-2 text-body font-semibold text-text">Read this with care</h3>
        <ul className="grid list-disc gap-1 pl-5">
          <li>A signal is a Bullish or Bearish reading (±2 or more), entered at that day&apos;s close.</li>
          <li>Following the daily trend alone lost slightly over this period: prices tended to pull back after trending days. That&apos;s why the trend is shown on the watchlist but doesn&apos;t filter it.</li>
          <li>Recent data surprises only exist from Oct 2026, so the test barely includes them.</li>
          <li>Economic figures are today&apos;s revised values, so the past looks a little cleaner than it was.</li>
        </ul>
      </div>
    </section>
  )
}

function PeriodTable({ bt, p, title }: { bt: Backtest; p: BacktestPeriod; title: string }) {
  return (
    <div className="grid gap-2">
      <h3 className="text-small font-semibold">
        {title}: {formatDate(p.from)} to {formatDate(p.to)}
      </h3>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[34rem] border-collapse text-left text-small">
          <thead>
            <tr className="border-b border-border text-caption text-subtle">
              <th scope="col" className="py-2 pr-4 font-normal">
                Right after
              </th>
              {bt.horizons.map((h) => (
                <th key={h} scope="col" className="py-2 pr-4 text-right font-normal">
                  {h} day{h === 1 ? '' : 's'}
                </th>
              ))}
              <th scope="col" className="py-2 text-right font-normal">
                Signals
              </th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(bt.strategies).map(([key, label]) => {
              const r = p.results[key]
              if (!r) return null
              const current = key === 'direction' || key === 'new_watchlist_open'
              return (
                <tr key={key} className="border-b border-border">
                  <th scope="row" className={`py-3 pr-4 ${current ? 'font-semibold' : 'font-normal text-muted'}`}>
                    {label}
                  </th>
                  {bt.horizons.map((h) => {
                    const v = r[String(h)]?.hit_rate
                    return (
                      <td key={h} className={`py-3 pr-4 text-right font-mono ${v === null || v === undefined ? '' : v > 0.5 ? 'text-gain' : 'text-loss'}`}>
                        {fmtPct(v)}
                      </td>
                    )
                  })}
                  <td className="py-3 text-right font-mono text-muted">{(r['3']?.signals ?? 0).toLocaleString('en-GB')}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function Sources() {
  const s = useStatus()
  if (!s.data) return null
  return (
    <section aria-labelledby="src-title">
      <h2 id="src-title" className="text-h3">
        Data sources
      </h2>
      <p className="mt-2 max-w-[70ch] text-small text-muted">
        Every score comes from public data. A source that misses its update is flagged here, and the factors it feeds are marked stale and left out
        of scores.
      </p>
      <ul className="mt-4 grid gap-2 md:grid-cols-2">
        {s.data.sources.map((src) => (
          <li key={src.name} className="flex items-start gap-3 rounded-md border border-border bg-surface px-3 py-3">
            {src.ok ? (
              <CircleCheck className="mt-0.5 size-4 shrink-0 text-gain" strokeWidth={2} aria-hidden="true" />
            ) : (
              <CircleAlert className="mt-0.5 size-4 shrink-0 text-warning" strokeWidth={2} aria-hidden="true" />
            )}
            <div className="min-w-0">
              <p className="text-small font-semibold">
                {SOURCE_NAME[src.name] ?? src.name}
                <span className="sr-only">{src.ok ? ': up to date' : ': overdue'}</span>
              </p>
              <p className="text-caption text-subtle [overflow-wrap:anywhere]">
                {src.last_success_at ? `Last fetched ${formatDate(src.last_success_at)}` : 'Not fetched yet'}
                {!src.ok && src.last_error && ` · ${src.last_error.slice(0, 90)}`}
              </p>
            </div>
          </li>
        ))}
      </ul>
      {s.data.stale.length > 0 && (
        <p className="mt-3 text-caption text-subtle">
          Stale this week: {s.data.stale.map((x) => x.replace(':', ' ')).join(', ')}.
        </p>
      )}
    </section>
  )
}
