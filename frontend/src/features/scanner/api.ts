import { useQuery } from '@tanstack/react-query'
import { api } from '../../lib/api/client'

/** Fundamental Bias Scanner API (docs/scanner/fundamental-bias-scanner.md). Read-only, no gate. */

export type Label = 'very_bullish' | 'bullish' | 'neutral' | 'bearish' | 'very_bearish' | 'insufficient'
export type CurrencyFactor = 'cot' | 'rates' | 'inflation' | 'growth' | 'labour' | 'business'
export type PairFactor = 'trend' | 'retail'
export type Factor = CurrencyFactor | PairFactor

export const CURRENCY_FACTORS: CurrencyFactor[] = ['cot', 'rates', 'inflation', 'growth', 'labour', 'business']
export const PAIR_FACTORS: PairFactor[] = ['trend', 'retail']

export type RunMeta = {
  as_of: string
  updated_at: string | null
  is_weekly_snapshot: boolean
  /** "EUR:inflation" or "EURUSD:trend" for every factor past its refresh window. */
  stale: string[]
  disclaimer: string
}

export type Agreement = { agree: number; of: number }

/** forex and metal rows are pairs with a base and quote; index, stock and crypto rows read a home economy instead. */
export type Market = 'forex' | 'metal' | 'index' | 'stock' | 'crypto'

/** Who a row is: FX pairs and gold have currencies; indices, stocks and coins have a home economy (and indices an ETF that tracks them). */
export type Identity = {
  symbol: string
  name: string
  market: Market
  base: string | null
  quote: string | null
  home: string | null
  /** The ETF whose prices stand in for an index ("SPY"), or "". */
  proxy: string
}

// --- The watchlist (docs/scanner/watchlist.md §4) ----------------------------------------------

/** The currency strength factors (strength.py): rate expectations weigh most; risk mood is shown, not counted. */
export type StrengthFactor = 'rates' | 'inflation' | 'labour' | 'growth' | 'surprises' | 'risk'
export const STRENGTH_FACTORS: StrengthFactor[] = ['rates', 'inflation', 'labour', 'growth', 'surprises', 'risk']
export type StrengthText = Record<StrengthFactor, { name: string; weight: number; about: string }>

/** A high-impact release for either currency within the next 48 hours. */
export type EventAhead = { currency: string; title: string; at: string; forecast: string; previous: string }
export type DirectionChange = { from: Label; on: string; text: string | null }

/** The watchlist reading of an FX pair or gold; all null for indices, stocks and coins (still on the older model). */
export type WatchFields = {
  direction: number | null
  direction_label: Label | null
  direction_label_text?: string
  direction_since?: string | null
  direction_change?: DirectionChange | null
  watch_rank?: number | null
  /** The daily trend relative to the bias: 1 agrees, 0 unclear, −1 price against it. Null without a lean. */
  trend?: -1 | 0 | 1 | null
  trend_text?: string | null
}

export type PairRow = Identity & WatchFields & {
  /** COT warnings for either currency: positioning at a 52-week extreme. */
  crowded: string[]
  events: EventAhead[]
  score: number | null
  label: Label
  label_text: string
  rank: number | null
  change_wow: number | null
  agreement: Agreement | null
  stale_factors: string[]
  /** Final bias: the regime `score` blended with momentum (docs/scanner/scoreboard.md). */
  final_score: number | null
  final_label: Label
  final_rank: number | null
  momentum: number | null
  mixed: boolean
  board_score: number | null
}

export type FactorValue = {
  score: number | null
  raw: number | null
  stale: boolean
  detail: Record<string, unknown> & { as_of?: string; period?: string; freq?: string; age_days?: number; reason?: string }
  source: string
}

export type CurrencyBlock = {
  code: string
  name: string
  central_bank: string
  score: number | null
  label: Label
  label_text: string
  factors_used: number
  factors: Partial<Record<CurrencyFactor, FactorValue>>
  /** Currency strength (strength.py): what the Markets tab and the watchlist rank by. Null on runs from before it. */
  strength: number | null
  strength_label: Label | null
  strength_factors: Partial<Record<StrengthFactor, number | null>> | null
  strength_parts: Partial<Record<StrengthFactor, number>> | null
  rate_inputs: RateInputs | null
  risk_state: -1 | 0 | 1 | null
}

/** The 2-year yield behind rate expectations: its level, its gap to the average, and its 4- and 8-week moves against the average. */
export type RateInputs = {
  score: number
  level: number
  gap: number
  changes: Record<string, number>
  rel_changes: Record<string, number>
  as_of: string
  proxy: boolean
}

export type FactorText = Record<Factor, { name: string; about: string; lesson: string }>

type DetailCommon = RunMeta & Identity & {
  score: number | null
  label: Label
  label_text: string
  rank: number | null
  rank_of: number
  change_wow: number | null
  agreement: Agreement | null
  contributions: Partial<Record<Factor | 'economy', number | null>>
  factor_text: FactorText
  summary: string
}

/** An FX pair or gold: the watchlist reading first, then both currencies' factors side by side. */
export type PairDetail = DetailCommon & WatchFields & {
  market: 'forex' | 'metal'
  base: CurrencyBlock
  quote: CurrencyBlock
  strength_text: StrengthText
  /** Each strength factor's effect on the pair's direction. */
  strength_effects: Partial<Record<StrengthFactor, number>>
  direction_summary: string | null
  pair_factors: Partial<Record<PairFactor, FactorValue>>
}

/** A home-economy factor with the score it gives a stock market (inflation and rates count the other way round). */
export type EquityFactorValue = FactorValue & { equity_score: number | null }

/** An index, stock or coin: its home economy read the stock-market way, then its own positioning, trend and crowd. */
export type InstrumentDetail = DetailCommon & {
  market: 'index' | 'stock' | 'crypto'
  home: string
  economy: number | null
  economy_name: string
  home_block: Omit<CurrencyBlock, 'factors'> & { factors: Partial<Record<CurrencyFactor, EquityFactorValue>> }
  has_cot: boolean
  pair_factors: Partial<Record<PairFactor | 'cot', FactorValue>>
}

export type ScorecardDetail = PairDetail | InstrumentDetail

export const isInstrument = (d: { market: Market }): d is InstrumentDetail => d.market === 'index' || d.market === 'stock' || d.market === 'crypto'

/** The economy factors an index, stock or coin reads, and which way each counts for a stock market. */
export const EQUITY_SIGN: Record<Exclude<CurrencyFactor, 'cot'>, 1 | -1> = { rates: -1, inflation: -1, growth: 1, labour: 1, business: 1 }

export type HistoryPoint = { as_of: string; score: number | null; label: Label; close: number | null; replay: boolean }

export type EvidenceRow = { n: number; hit_rate: number | null; avg_return_pct: number | null }
/** One strategy at one horizon in the backtest (docs/scanner/watchlist.md §6). */
export type BacktestCell = { signals: number; days: number; hit_rate: number | null; avg_move: number | null; ci95: [number, number] | null; independent_days: number }
export type BacktestPeriod = {
  from: string
  to: string
  days: number
  results: Record<string, Record<string, BacktestCell>>
  /** The current model's 3-day hit rate for the signals each currency was part of. */
  by_currency: Record<string, { signals: number; hit_rate: number }>
}
export type Backtest = {
  run_on: string | null
  horizons: number[]
  move_unit: string
  strategies: Record<string, string>
  periods: { tune?: BacktestPeriod; held_out?: BacktestPeriod }
}

export type Evidence = {
  /** The backtest on the trader's horizon, or null before the first saved run. */
  backtest: Backtest | null
  snapshots: number
  first: string | null
  last: string | null
  disclaimer: string
  horizons: Record<
    '1' | '4' | '12',
    Record<Exclude<Label, 'insufficient'>, EvidenceRow> & {
      strong_vs_neutral: { strong_hit_rate: number | null; strong_n: number; neutral_hit_rate: number | null; passes: boolean }
    }
  >
}

export type ScannerStatus = {
  last_run_at: string | null
  as_of: string | null
  stale: string[]
  insufficient: string[]
  sources: { name: string; ok: boolean; last_success_at: string | null; last_error: string }[]
}

// Scores change once a day at most, so a long stale time keeps tab switches instant.
const STALE = 5 * 60_000

export const usePairs = () =>
  useQuery({
    queryKey: ['scanner', 'pairs'],
    queryFn: () =>
      api<RunMeta & { pairs: PairRow[]; watchlist: PairRow[]; event_hours: number; markets?: Record<Market, string> }>('/scanner/pairs'),
    staleTime: STALE,
    retry: false,
  })

export const useCurrencies = () =>
  useQuery({
    queryKey: ['scanner', 'currencies'],
    queryFn: () => api<RunMeta & { currencies: CurrencyBlock[]; factor_text: FactorText; strength_text?: StrengthText }>('/scanner/currencies'),
    staleTime: STALE,
    retry: false,
  })

export const usePair = (symbol: string) =>
  useQuery({ queryKey: ['scanner', 'pair', symbol], queryFn: () => api<ScorecardDetail>(`/scanner/pairs/${symbol}`), staleTime: STALE, retry: false })

export const useHistory = (symbol: string, weeks: string) =>
  useQuery({
    queryKey: ['scanner', 'history', symbol, weeks],
    queryFn: () => api<{ symbol: string; points: HistoryPoint[] }>(`/scanner/pairs/${symbol}/history?weeks=${weeks}`),
    staleTime: STALE,
  })

export const useEvidence = () =>
  useQuery({ queryKey: ['scanner', 'evidence'], queryFn: () => api<Evidence>('/scanner/evidence'), staleTime: STALE })

export const useStatus = () =>
  useQuery({ queryKey: ['scanner', 'status'], queryFn: () => api<ScannerStatus>('/scanner/status'), staleTime: STALE })

// --- Evidence and "Explain it simply" ---------------------------------------------------------

export type Print = {
  period: string
  freq: string
  value: number
  released: string
  estimated_release: boolean
  change?: number | null
  current_as_of?: string
  long?: number | null
  short?: number | null
  sample?: number | null
}

export type Publication = { title: string; url: string; published_at: string; summary: string; source: string; topics: string[] }

export type CalendarItem = {
  currency: string
  title: string
  at: string
  impact: 'High' | 'Medium'
  forecast: string
  previous: string
  factor: string
  upcoming: boolean
}

export type EvidenceSide = {
  code: string
  current: { score: number | null; raw: number | null; stale: boolean; detail: FactorValue['detail'] } | null
  observations: Print[]
  data_source: string
  official: { label: string; url: string } | null
  news: Publication[]
}

export type FactorEvidence = {
  subject: string
  factor: Factor
  name: string
  about: string
  sides: EvidenceSide[]
  calendar?: CalendarItem[]
  calendar_link?: { label: string; url: string }
  /** Set for an index, stock or coin's economy factor: −1 when it counts the other way round for a stock market. */
  equity_sign?: 1 | -1
  disclaimer: string
}

export const useFactorEvidence = (subject: string, factor: Factor, enabled: boolean) =>
  useQuery({
    queryKey: ['scanner', 'factor', subject, factor],
    queryFn: () => api<FactorEvidence>(`/scanner/factor/${subject}/${factor}`),
    staleTime: STALE,
    enabled,
  })

export const useCalendar = (subject: string) =>
  useQuery({
    queryKey: ['scanner', 'calendar', subject],
    queryFn: () => api<{ events: CalendarItem[]; link: { label: string; url: string } }>(`/scanner/calendar/${subject}`),
    staleTime: STALE,
  })

export type ExplainStatus = { available: boolean; reason: { code: string; message: string } | null; remaining: number; limit: number }

export const useExplainStatus = () =>
  useQuery({ queryKey: ['scanner', 'explain-status'], queryFn: () => api<ExplainStatus>('/scanner/explain/status'), staleTime: 30_000 })
