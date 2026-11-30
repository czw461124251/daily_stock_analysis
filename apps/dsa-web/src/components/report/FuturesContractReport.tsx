import { Bar, ComposedChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { BarShapeProps, TooltipContentProps } from 'recharts';
import type { FuturesAnalysisBar, FuturesContractAnalysis, ReportLanguage, ReportMeta } from '../../types/analysis';
import { Card } from '../common';
import { DashboardPanelHeader } from '../dashboard';

const copy = {
  zh: {
    title: '国内期货合约分析', quote: '报价快照', history: '合约日 K 线', technical: '技术指标',
    noReport: '这条报告没有保存合约行情。', noQuote: '暂未取得该合约的报价。', noHistory: '暂未取得该合约的完整日线。',
    last: '价格', change: '较昨结算', settlement: '结算价', volume: '成交量（手）', interest: '持仓量（手）', interestChange: '持仓增减（手）',
    source: '来源', tradeDate: '交易日', quoteTime: '报价时间', basis: '价格口径', closeBasis: '收盘价', snapshotBasis: '行情快照', postCloseBasis: '盘后快照',
    bars: '根日线', latestBar: '末根日线', range: '区间高低', sessions: '个交易日', details: '日线明细',
    date: '日期', open: '开盘', high: '最高', low: '最低', close: '收盘', limitations: '数据说明',
  },
  en: {
    title: 'China Futures Contract Analysis', quote: 'Quote snapshot', history: 'Daily candlesticks', technical: 'Technical indicators',
    noReport: 'This report has no saved contract data.', noQuote: 'No quote was available for this contract.', noHistory: 'No completed daily bars were available for this contract.',
    last: 'Price', change: 'Vs previous settlement', settlement: 'Settlement', volume: 'Volume (contracts)', interest: 'Open interest', interestChange: 'OI change',
    source: 'Source', tradeDate: 'Trading date', quoteTime: 'Quote time', basis: 'Price basis', closeBasis: 'Closing price', snapshotBasis: 'Quote snapshot', postCloseBasis: 'Post-close snapshot',
    bars: 'daily bars', latestBar: 'Latest bar', range: 'Observed range', sessions: 'sessions', details: 'Daily-bar details',
    date: 'Date', open: 'Open', high: 'High', low: 'Low', close: 'Close', limitations: 'Data notes',
  },
  ko: {
    title: '중국 선물 계약 분석', quote: '시세 스냅샷', history: '계약 일봉', technical: '기술 지표',
    noReport: '이 보고서에 저장된 계약 데이터가 없습니다.', noQuote: '이 계약의 시세를 확인하지 못했습니다.', noHistory: '이 계약의 확정 일봉을 확인하지 못했습니다.',
    last: '가격', change: '전일 결제 대비', settlement: '결제 가격', volume: '거래량(계약)', interest: '미결제약정', interestChange: '미결제약정 증감',
    source: '출처', tradeDate: '거래일', quoteTime: '시세 시간', basis: '가격 기준', closeBasis: '종가', snapshotBasis: '시세 스냅샷', postCloseBasis: '장 마감 후 스냅샷',
    bars: '일봉', latestBar: '최신 일봉', range: '관측 범위', sessions: '거래일', details: '일봉 상세',
    date: '날짜', open: '시가', high: '고가', low: '저가', close: '종가', limitations: '데이터 참고사항',
  },
};

const numeric = new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 });
const formatNumber = (value?: number | null): string => value != null && Number.isFinite(value) ? numeric.format(value) : '—';

const formatPercent = (value?: number | null): string => (
  value != null && Number.isFinite(value) ? `${value > 0 ? '+' : ''}${value.toFixed(2)}%` : '—'
);

type CandleDatum = FuturesAnalysisBar & { wick: [number, number] };

const Candle = ({ x, y, width, height, payload }: BarShapeProps) => {
  const bar = payload as CandleDatum;
  if (!bar || x == null || y == null || width == null || height == null) return null;
  const span = bar.high - bar.low;
  const top = span ? y + (bar.high - Math.max(bar.open, bar.close)) / span * height : y;
  const bottom = span ? y + (bar.high - Math.min(bar.open, bar.close)) / span * height : y;
  const color = bar.close >= bar.open ? 'var(--home-price-up)' : 'var(--home-price-down)';
  const center = x + width / 2;
  return (
    <g>
      <line x1={center} x2={center} y1={y} y2={y + height} stroke={color} />
      <rect x={x} y={top} width={width} height={Math.max(1, bottom - top)} fill={color} />
    </g>
  );
};

function BarTooltip({ active, payload, text }: Pick<TooltipContentProps<number, string>, 'active' | 'payload'> & { text: (typeof copy)[ReportLanguage] }) {
  const bar = payload?.[0]?.payload as CandleDatum | undefined;
  if (!active || !bar) return null;
  const values = [
    [text.open, bar.open], [text.high, bar.high], [text.low, bar.low], [text.close, bar.close],
    [text.settlement, bar.settlement], [text.volume, bar.volume], [text.interest, bar.openInterest],
  ] as const;
  return (
    <div className="rounded-lg border border-subtle bg-elevated px-3 py-2 text-xs shadow-lg">
      <p className="mb-1 font-mono text-foreground">{bar.date}</p>
      <dl className="grid grid-cols-[auto_auto] gap-x-3 gap-y-1 text-secondary-text">
        {values.map(([label, value]) => (
          <div key={label} className="contents">
            <dt>{label}</dt><dd className="text-right font-mono text-foreground">{formatNumber(value)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function Metrics({ values }: { values: Array<readonly [string, string]> }) {
  return (
    <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      {values.map(([label, value]) => (
        <div key={label} className="min-w-0 break-words rounded-lg border border-subtle px-3 py-2">
          <dt className="text-xs text-muted-text">{label}</dt>
          <dd className="mt-1 font-mono text-base tabular-nums text-foreground">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function FuturesContractReport({ meta, analysis, language }: {
  meta: ReportMeta;
  analysis?: FuturesContractAnalysis;
  language: ReportLanguage;
}) {
  const text = copy[language];
  const rows = analysis?.history?.rows ?? [];
  const chartRows: CandleDatum[] = rows.map((row) => ({ ...row, wick: [row.low, row.high] }));
  const quote = analysis?.quote;
  const technical = analysis?.technical;
  const lastBarDate = technical?.latestBarDate || rows.at(-1)?.date;
  const displayName = analysis?.name || meta.stockName || meta.stockCode;
  const priceBasis = quote?.priceBasis === 'close' ? text.closeBasis
    : quote?.priceBasis === 'post_close_snapshot' ? text.postCloseBasis : text.snapshotBasis;

  return (
    <div className="space-y-4">
      <Card variant="gradient" padding="md" className="home-report-hero text-left">
        <p className="text-xs font-semibold text-secondary-text">{text.title}</p>
        <h2 className="mt-1 text-2xl font-bold text-foreground">{displayName}</h2>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-text">
          <span className="home-accent-chip px-2 py-0.5 font-mono">{meta.stockCode}</span>
          {analysis?.exchange ? <span>{analysis.exchange}</span> : null}
        </div>
      </Card>
      {analysis ? (
        <>
          <Card variant="bordered" padding="md" className="home-panel-card text-left">
            <DashboardPanelHeader title={text.quote} className="mb-3" />
            {quote ? (
              <>
                <Metrics values={[
                  [text.last, formatNumber(quote.price)], [text.change, formatPercent(quote.changePct)],
                  [text.settlement, formatNumber(quote.settlement)], [text.volume, formatNumber(quote.volume)],
                  [text.interest, formatNumber(quote.openInterest)], [text.interestChange, formatNumber(quote.openInterestChange)],
                ]} />
                <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-text">
                  <span>{text.basis} {priceBasis}</span>
                  <span>{text.tradeDate} {quote.tradingDate || '—'}</span>
                  <span>{text.quoteTime} {quote.quoteTime || '—'}</span>
                  <span>{text.source} {quote.source || '—'}</span>
                </p>
              </>
            ) : <p className="text-sm text-secondary-text">{text.noQuote}</p>}
          </Card>
          <Card variant="bordered" padding="md" className="home-panel-card text-left">
            <DashboardPanelHeader title={text.history} className="mb-3" />
            {rows.length > 0 ? (
              <>
                <p className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-text">
                  <span>{rows.length} {text.bars}</span>
                  <span>{text.latestBar} {lastBarDate}</span>
                  <span>{text.source} {analysis.history?.source || '—'}</span>
                </p>
                <div className="h-[19rem] w-full" role="img" aria-label={text.history}>
                  <ResponsiveContainer width="100%" height="100%">
                    <ComposedChart data={chartRows} margin={{ top: 10, right: 18, bottom: 5, left: 0 }}>
                      <XAxis dataKey="date" tickFormatter={(value: string) => value.slice(5)} tick={{ fontSize: 10 }} minTickGap={16} />
                      <YAxis domain={['dataMin', 'dataMax']} tickFormatter={formatNumber} tick={{ fontSize: 10 }} width={58} />
                      <Tooltip content={({ active, payload }) => <BarTooltip active={active} payload={payload} text={text} />} />
                      <Bar dataKey="wick" shape={Candle} maxBarSize={12} isAnimationActive={false} />
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>
                <details className="mt-3 rounded-lg border border-subtle">
                  <summary className="cursor-pointer px-3 py-2 text-sm text-secondary-text">{text.details}</summary>
                  <div className="max-h-80 overflow-auto">
                    <table className="w-full text-left text-sm">
                      <caption className="sr-only">{text.details}</caption>
                      <thead className="sticky top-0 whitespace-nowrap bg-elevated text-xs text-muted-text">
                        <tr>
                          {[text.date, text.open, text.high, text.low, text.close, text.settlement, text.volume, text.interest].map((label) => (
                            <th key={label} scope="col" className="px-2 py-2">{label}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-subtle font-mono tabular-nums text-secondary-text">
                        {[...rows].reverse().map((bar) => (
                          <tr key={bar.date}>
                            <th scope="row" className="whitespace-nowrap px-2 py-2 font-medium text-foreground">{bar.date}</th>
                            {[bar.open, bar.high, bar.low, bar.close, bar.settlement, bar.volume, bar.openInterest].map((value, index) => (
                              <td key={index} className="whitespace-nowrap px-2 py-2">{formatNumber(value)}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </details>
              </>
            ) : <p className="text-sm text-secondary-text">{text.noHistory}</p>}
          </Card>
          {technical && rows.length > 0 ? (
            <Card variant="bordered" padding="md" className="home-panel-card text-left">
              <DashboardPanelHeader title={text.technical} className="mb-3" />
              <Metrics values={[
                ['MA5', formatNumber(technical.ma5)], ['MA10', formatNumber(technical.ma10)], ['MA20', formatNumber(technical.ma20)],
                [technical.rangeSessions ? `${text.range} · ${technical.rangeSessions} ${text.sessions}` : text.range,
                  technical.rangeLow != null && technical.rangeHigh != null
                    ? `${formatNumber(technical.rangeLow)} – ${formatNumber(technical.rangeHigh)}` : '—'],
              ]} />
            </Card>
          ) : null}
          {analysis.limitations?.length ? (
            <Card variant="bordered" padding="md" className="home-panel-card text-left">
              <DashboardPanelHeader title={text.limitations} className="mb-3" />
              <ul className="list-disc space-y-1 pl-5 text-sm text-secondary-text">
                {analysis.limitations.map((note) => <li key={note}>{note}</li>)}
              </ul>
            </Card>
          ) : null}
        </>
      ) : <p className="rounded-xl border border-subtle px-3 py-3 text-sm text-secondary-text">{text.noReport}</p>}
    </div>
  );
}
