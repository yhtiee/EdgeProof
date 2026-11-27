import { useState } from 'react'
import { Link } from 'react-router'
import { CalendarClock, Check, Clock, Minus, Undo2, Users } from 'lucide-react'
import { EmptyState, SelectField } from '../../components/ui'
import { usePairs, type PairRow } from './api'
import {
  LABEL_ORDER,
  LABEL_TEXT,
  MARKET_OPTIONS,
  filterPairs,
  formatEventTime,
  formatScore,
  formatSince,
  hasCurrencies,
  instrumentName,
  rowLabel,
  rowScore,
  sortByBias,
} from './format'
import { LabelChip, ScannerProblem, ScoreBar, Skeleton, TrustLine } from './parts'

/**
 * Markets tab (docs/scanner/watchlist.md §4). The watchlist comes first: up to six FX pairs or gold
 * with the strongest lean on currency strength, at most two per currency, each with how long the
 * bias has held, the daily trend, any big release for either currency in the next 48 hours and any
 * crowded positioning. Then every instrument, ranked. FX and gold rank on the new direction;
 * indices, stocks and coins keep their older final bias until their scoring moves over. Filters run
 * on the client: it's about 60 rows.
 */
const CURRENCIES = ['EUR', 'GBP', 'AUD', 'NZD', 'USD', 'CAD', 'CHF', 'JPY', 'XAU']

export default function PairsPage() {
  const pairs = usePairs()
  const [market, setMarket] = useState('')
  const [label, setLabel] = useState('')
  const [currency, setCurrency] = useState('')
  const [strong, setStrong] = useState(false)

  if (pairs.isError) return <ScannerProblem error={pairs.error} />
  const data = pairs.data
  const rows = data ? sortByBias(filterPairs(data.pairs, { market, label, currency: hasCurrencies(market) ? currency : '', strong })) : []

  return (
    <div>
      <p className="mb-6 max-w-[70ch] text-small text-muted">
        Pairs to watch, picked by currency strength: mostly where markets expect interest rates to go (2-year government bond yields), then
        inflation, jobs and growth. The scanner gives the direction; your chart gives the entry.
      </p>

      <section aria-labelledby="watch-title" className="mb-10">
        <h2 id="watch-title" className="mb-1 text-h3">
          To watch
        </h2>
        <p className="mb-4 max-w-[70ch] text-small text-muted">
          The strongest leans, at most two pairs per currency so one currency isn&apos;t the same trade several times. Tested on the last three years:
          right about 54% of the time after three days, a small edge rather than a signal.
        </p>
        {!data ? (
          <Skeleton rows={3} />
        ) : data.watchlist.length === 0 ? (
          <EmptyState message="No pair leans strongly enough today. Nothing is Bullish or Bearish on currency strength." />
        ) : (
          <ol className="grid gap-3 md:grid-cols-2">
            {data.watchlist.map((p) => (
              <WatchCard key={p.symbol} p={p} hours={data.event_hours} />
            ))}
          </ol>
        )}
      </section>

      <section aria-labelledby="all-title">
        <h2 id="all-title" className="mb-4 text-h3">
          All markets
        </h2>
        <div className="mb-6 flex flex-wrap items-end gap-3">
          <SelectField
            label="Market"
            value={market}
            onChange={(e) => setMarket(e.target.value)}
            options={[{ value: '', label: 'All markets' }, ...MARKET_OPTIONS]}
          />
          <SelectField
            label="Bias"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            options={[{ value: '', label: 'All labels' }, ...LABEL_ORDER.map((l) => ({ value: l, label: LABEL_TEXT[l] }))]}
          />
          {hasCurrencies(market) && (
            <SelectField
              label="Currency"
              value={currency}
              onChange={(e) => setCurrency(e.target.value)}
              options={[{ value: '', label: 'All' }, ...CURRENCIES.map((c) => ({ value: c, label: c === 'XAU' ? 'Gold' : c }))]}
            />
          )}
          <label className="flex min-h-11 cursor-pointer items-center gap-2 rounded-md border border-control px-3 text-small font-semibold has-[:checked]:border-text has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-focus">
            <input type="checkbox" checked={strong} onChange={(e) => setStrong(e.target.checked)} className="size-4 accent-[var(--text)]" />
            Strong only
          </label>
        </div>

        {!data ? (
          <Skeleton rows={8} />
        ) : rows.length === 0 ? (
          <EmptyState message="Nothing matches these filters today." />
        ) : (
          <>
            <div className="mb-2 hidden grid-cols-[2.5rem_9rem_1fr_4rem_8rem_8rem_5.5rem] gap-4 px-3 text-caption text-subtle md:grid" aria-hidden="true">
              <span title="Most bullish first, most bearish last">#</span>
              <span>Instrument</span>
              <span className="flex justify-between">
                <span>−10</span>
                <span>0</span>
                <span>+10</span>
              </span>
              <span className="text-right">Score</span>
              <span>Bias</span>
              <span title="The daily trend against the bias">Daily trend</span>
              <span>Since</span>
            </div>
            <ol className="grid gap-1">
              {rows.map((p, i) => (
                <PairItem key={p.symbol} p={p} position={i + 1} />
              ))}
            </ol>
          </>
        )}
      </section>
      <TrustLine meta={data} />
    </div>
  )
}

const TREND_SHORT = { 1: 'Agrees', 0: 'Unclear', [-1]: 'Against' } as const

function TrendIcon({ trend }: { trend: -1 | 0 | 1 }) {
  const Icon = trend === 1 ? Check : trend === 0 ? Minus : Undo2
  return <Icon className="size-4 shrink-0" strokeWidth={2} aria-hidden="true" />
}

function WatchCard({ p, hours }: { p: PairRow; hours: number }) {
  const label = rowLabel(p)
  const name = instrumentName(p.symbol, p.name)
  const since = formatSince(p.direction_since)
  const change = p.direction_change && p.direction_change.on === p.direction_since ? p.direction_change : null
  return (
    <li className="grid gap-3 rounded-md border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="font-mono text-small text-subtle" aria-label={`Watchlist position ${p.watch_rank}`}>
          {p.watch_rank}
        </span>
        <Link to={`/scanner/${p.symbol}`} className={`text-h3 hover:underline ${p.market === 'forex' ? 'font-mono' : ''}`}>
          {name}
        </Link>
        <LabelChip label={label} />
        <span className="ml-auto font-mono text-body font-medium">{formatScore(p.direction)}</span>
      </div>
      <ScoreBar score={p.direction} label={label} />
      <ul className="grid gap-2 text-small">
        {(since || change) && (
          <li className="text-muted">
            {since}
            {change && (
              <>
                {' · '}Turned {LABEL_TEXT[label]} from {LABEL_TEXT[change.from]}
                {change.text ? `: ${change.text}` : ''}
              </>
            )}
          </li>
        )}
        {p.trend !== null && p.trend !== undefined && (
          <li className={`flex items-start gap-2 ${p.trend === 1 ? 'text-text' : 'text-muted'}`}>
            <TrendIcon trend={p.trend} />
            <span>{p.trend_text}</span>
          </li>
        )}
        {p.events.length === 0 ? (
          <li className="flex items-start gap-2 text-subtle">
            <CalendarClock className="size-4 shrink-0" strokeWidth={2} aria-hidden="true" />
            <span>No high-impact releases for {p.market === 'metal' ? 'the dollar' : 'either currency'} in the next {hours} hours</span>
          </li>
        ) : (
          p.events.map((e) => (
            <li key={`${e.currency}-${e.title}-${e.at}`} className="flex items-start gap-2 text-warning">
              <CalendarClock className="size-4 shrink-0" strokeWidth={2} aria-hidden="true" />
              <span>
                <span className="font-semibold">
                  {e.currency} {e.title}
                </span>{' '}
                · {formatEventTime(e.at)}
                {e.forecast ? ` · forecast ${e.forecast}` : ''}
                <span className="block text-caption text-muted">Inside a {hours / 24}-day hold: price can jump on the release.</span>
              </span>
            </li>
          ))
        )}
        {p.crowded.map((c) => (
          <li key={c} className="flex items-start gap-2 text-muted">
            <Users className="size-4 shrink-0" strokeWidth={2} aria-hidden="true" />
            <span>{c}</span>
          </li>
        ))}
      </ul>
    </li>
  )
}

function PairItem({ p, position }: { p: PairRow; position: number }) {
  const stale = p.stale_factors.length
  const label = rowLabel(p)
  const score = rowScore(p)
  const older = !p.direction_label
  const since = formatSince(p.direction_since)?.replace('Since ', '')
  const trend = p.trend !== null && p.trend !== undefined ? p.trend : null
  return (
    <li>
      <Link
        to={`/scanner/${p.symbol}`}
        className="grid grid-cols-[2rem_1fr_auto] items-center gap-x-3 gap-y-2 rounded-md border border-border bg-surface px-3 py-3 hover:border-control md:grid-cols-[2.5rem_9rem_1fr_4rem_8rem_8rem_5.5rem] md:gap-4"
        aria-label={`${instrumentName(p.symbol, p.name)}: ${LABEL_TEXT[label]}, score ${formatScore(score)}${
          trend !== null ? `, daily trend ${TREND_SHORT[trend].toLowerCase()}` : ''
        }${p.watch_rank ? `, on the watchlist at ${p.watch_rank}` : ''}${older ? ', older model' : ''}`}
      >
        <span className="font-mono text-small text-subtle">{position}</span>
        <span className={`flex min-w-0 items-center gap-2 text-body font-semibold ${p.market === 'forex' ? 'font-mono' : ''}`}>
          <span className="truncate" title={p.proxy ? `Prices from ${p.proxy}, a fund that tracks this index` : undefined}>
            {instrumentName(p.symbol, p.name)}
          </span>
          {stale > 0 && (
            <span title={`${stale} factor${stale > 1 ? 's' : ''} stale`} className="text-warning">
              <Clock className="size-3.5" strokeWidth={2} aria-hidden="true" />
            </span>
          )}
        </span>
        <span className="justify-self-end md:hidden">
          <LabelChip label={label} />
        </span>
        <ScoreBar score={score} label={label} className="col-span-2 md:col-span-1" />
        <span className="text-right font-mono text-body font-medium">{formatScore(score)}</span>
        <span className="hidden md:block">
          <LabelChip label={label} />
        </span>
        <Extra trend={trend} since={since} older={older} className="hidden md:flex" />
        <span className="hidden font-mono text-caption text-muted md:block">{since ?? (older ? '' : '—')}</span>
        <Extra trend={trend} since={since} older={older} className="col-span-3 -mt-1 flex md:hidden" mobile />
      </Link>
    </li>
  )
}

function Extra({ trend, since, older, className, mobile = false }: { trend: -1 | 0 | 1 | null; since?: string; older: boolean; className: string; mobile?: boolean }) {
  if (older) {
    return (
      <span className={`${className} items-center text-caption text-subtle`} title="Indices, stocks and coins still use the older regime and momentum model">
        Older model
      </span>
    )
  }
  return (
    <span className={`${className} flex-wrap items-center gap-x-3 gap-y-1 text-caption text-muted`}>
      {trend !== null ? (
        <span className="inline-flex items-center gap-1">
          <TrendIcon trend={trend} />
          {TREND_SHORT[trend]}
        </span>
      ) : (
        <span className="text-subtle">—</span>
      )}
      {mobile && since && <span className="font-mono">Since {since}</span>}
    </span>
  )
}
