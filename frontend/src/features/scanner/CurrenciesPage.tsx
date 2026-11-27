import { ChevronDown } from 'lucide-react'
import { CURRENCY_FACTORS, STRENGTH_FACTORS, useCurrencies, type CurrencyBlock, type FactorText, type Label, type StrengthText } from './api'
import { ExplainPanel } from './Explain'
import { FactorName, FactorReading, FactorScoreTag } from './factor'
import { formatDate, formatScore } from './format'
import { LabelChip, ScannerProblem, ScoreBar, Skeleton, TrustLine } from './parts'

/**
 * Currency strength board (docs/scanner/watchlist.md §3–4): the eight currencies, strongest first,
 * on the same scores the Markets tab and the watchlist rank by, so the two tabs can't disagree.
 * Each opens to its strength factors (rate expectations first), then the published data behind them.
 * A pair leans towards the stronger of its two currencies.
 */
export default function CurrenciesPage() {
  const q = useCurrencies()
  if (q.isError) return <ScannerProblem error={q.error} />
  const data = q.data
  return (
    <div>
      <p className="mb-6 max-w-[70ch] text-small text-muted">
        Each currency scores from −10 to +10 on currency strength. Rate expectations count most: where markets think the central bank is heading,
        read from 2-year government bond yields. A pair leans towards the stronger of its two currencies, and the bigger the gap, the stronger the
        lean.
      </p>
      {!data ? (
        <Skeleton rows={8} />
      ) : (
        <ul className="grid gap-2">
          {data.currencies.map((c) => (
            <CurrencyRow key={c.code} c={c} text={data.factor_text} strengthText={data.strength_text} />
          ))}
        </ul>
      )}
      <TrustLine meta={data} />
    </div>
  )
}

const signed = (v: number, digits = 2) => `${v > 0 ? '+' : ''}${v.toFixed(digits)}`.replace('-', '−')

function RateLine({ c }: { c: CurrencyBlock }) {
  const r = c.rate_inputs
  if (!r) return <p className="text-caption text-subtle">No fresh 2-year yield, so no rate reading and no strength score.</p>
  const moves = (['28', '56'] as const)
    .filter((d) => r.rel_changes[d] !== undefined)
    .map((d) => `${d === '28' ? '4' : '8'} weeks ${signed(r.rel_changes[d])}`)
    .join(', ')
  return (
    <p className="text-caption text-muted">
      {r.proxy ? '3-month interbank rate (no free 2-year yield)' : '2-year yield'} {r.level.toFixed(2)}% on {formatDate(r.as_of)},{' '}
      {signed(r.gap)} points against the average{moves ? `; moved ${moves} points against the others` : ''}.
    </p>
  )
}

function CurrencyRow({ c, text, strengthText }: { c: CurrencyBlock; text: FactorText; strengthText?: StrengthText }) {
  const stale = CURRENCY_FACTORS.filter((f) => c.factors[f]?.stale).length
  const hasStrength = c.strength_label !== null && c.strength_label !== undefined
  const score = hasStrength ? c.strength : c.score
  const label: Label = hasStrength ? (c.strength_label as Label) : c.label
  return (
    <li>
      <details className="group rounded-md border border-border bg-surface open:border-control">
        <summary className="grid cursor-pointer list-none grid-cols-[3.5rem_1fr_auto] items-center gap-x-3 gap-y-2 px-3 py-3 md:grid-cols-[3.5rem_12rem_1fr_4rem_8rem_1.5rem] md:gap-4 [&::-webkit-details-marker]:hidden">
          <span className="font-mono text-body font-semibold">{c.code}</span>
          <span className="min-w-0 truncate text-small text-muted">
            {c.name}
            <span className="hidden text-subtle lg:inline"> · {c.central_bank}</span>
          </span>
          <span className="justify-self-end md:hidden">
            <LabelChip label={label} />
          </span>
          <ScoreBar score={score} label={label} className="col-span-2 md:col-span-1" />
          <span className="text-right font-mono text-body font-medium">{formatScore(score)}</span>
          <span className="hidden md:block">
            <LabelChip label={label} />
          </span>
          <ChevronDown className="hidden size-5 text-muted transition-transform group-open:rotate-180 md:block" strokeWidth={1.75} aria-hidden="true" />
        </summary>
        <div className="grid gap-5 border-t border-border px-3 pb-4 pt-3">
          <ExplainPanel subject={c.code} label={`Explain the ${c.name} simply`} />
          {hasStrength && strengthText && (
            <div className="grid gap-3">
              <h3 className="text-small font-semibold">Currency strength</h3>
              <RateLine c={c} />
              <ul className="grid gap-2 md:grid-cols-2">
                {STRENGTH_FACTORS.map((f) => {
                  const value = c.strength_factors?.[f]
                  const share = c.strength_parts?.[f]
                  const counted = strengthText[f].weight > 0
                  return (
                    <li key={f} className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 rounded-sm bg-bg p-3">
                      <span className="text-small font-semibold">
                        {strengthText[f].name}
                        <span className="font-normal text-subtle"> · {counted ? `${Math.round(strengthText[f].weight * 100)}%` : 'shown only'}</span>
                      </span>
                      <span className="font-mono text-small">{value === null || value === undefined ? '—' : signed(value, 1)}</span>
                      <span className="col-span-2 text-caption text-muted">
                        {strengthText[f].about}
                        {share !== undefined && counted ? ` Adds ${formatScore(share)} to the score.` : ''}
                        {value === null || value === undefined ? ' No reading today, so it is left out.' : ''}
                      </span>
                    </li>
                  )
                })}
              </ul>
            </div>
          )}
          <div className="grid gap-3">
            <h3 className="text-small font-semibold">The data behind it</h3>
            <p className="text-caption text-subtle">
              The published readings, each scored −2 to +2. Positioning (COT) is a warning on the watchlist, not part of the score.
              {stale ? ` ${stale} stale and left out.` : ''}
            </p>
            <ul className="grid gap-3 md:grid-cols-2">
              {CURRENCY_FACTORS.map((f) => (
                <li key={f} className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 rounded-sm bg-bg p-3">
                  <FactorName factor={f} text={text} subject={c.code} />
                  <FactorScoreTag value={c.factors[f]} />
                  <div className="col-span-2">
                    <FactorReading factor={f} value={c.factors[f]} />
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </details>
    </li>
  )
}
