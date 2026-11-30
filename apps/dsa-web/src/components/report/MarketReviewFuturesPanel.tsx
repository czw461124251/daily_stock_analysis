import { useState } from 'react';
import type { MarketReviewFutures, MarketReviewFuturesGroup, ReportLanguage } from '../../types/analysis';
import { cn } from '../../utils/cn';
import { Input, Select } from '../common';

const copy = {
  zh: {
    title: '国内期货行情', date: '交易日', source: '数据源', partial: '部分行情可用', unavailable: '暂无可用期货行情',
    categories: '期货类别', exchanges: '交易所', products: '品种', contracts: '合约',
    entries: '条记录', search: '搜索代码或名称', allCategories: '全部类别', allExchanges: '全部交易所',
    empty: '没有符合条件的行情', product: '品种代码', contract: '合约代码', name: '名称', main: '主力', price: '最新价', change: '涨跌幅',
    volume: '成交量', interest: '持仓量', interestChange: '持仓增减',
    up: '上涨', down: '下跌', flat: '平盘', missing: '缺涨跌幅', average: '平均涨跌幅',
    coverage: '当日有涨跌幅的品种', missingExchanges: '缺失交易所', missingProducts: '缺失品种',
    groupDate: '统计交易日', quoteTime: '行情时间',
  },
  en: {
    title: 'China Futures Quotes', date: 'Trading date', source: 'Source', partial: 'Partial quote coverage', unavailable: 'Futures quotes are unavailable',
    categories: 'Category', exchanges: 'Exchange', products: 'Products', contracts: 'Contracts',
    entries: 'results', search: 'Search code or name', allCategories: 'All categories', allExchanges: 'All exchanges',
    empty: 'No quotes match these filters', product: 'Product code', contract: 'Contract code', name: 'Name', main: 'Main', price: 'Last price', change: 'Change',
    volume: 'Volume', interest: 'Open interest', interestChange: 'OI change',
    up: 'Up', down: 'Down', flat: 'Flat', missing: 'Missing change', average: 'Average change',
    coverage: 'Same-day products with change data', missingExchanges: 'Missing exchanges', missingProducts: 'Missing products',
    groupDate: 'Review trading date', quoteTime: 'Quote time',
  },
  ko: {
    title: '중국 선물 시세', date: '거래일', source: '데이터 출처', partial: '일부 시세만 확인됨', unavailable: '확인 가능한 선물 시세가 없습니다',
    categories: '분류', exchanges: '거래소', products: '품목', contracts: '계약',
    entries: '건', search: '코드 또는 이름 검색', allCategories: '모든 분류', allExchanges: '모든 거래소',
    empty: '조건에 맞는 시세가 없습니다', product: '품목 코드', contract: '계약 코드', name: '이름', main: '주력', price: '현재가', change: '등락률',
    volume: '거래량', interest: '미결제약정', interestChange: '미결제약정 증감',
    up: '상승', down: '하락', flat: '보합', missing: '등락률 없음', average: '평균 등락률',
    coverage: '당일 등락률이 있는 품목', missingExchanges: '누락된 거래소', missingProducts: '누락된 품목',
    groupDate: '집계 거래일', quoteTime: '시세 시간',
  },
};

const cell = 'px-2.5 py-2';
const numericCell = `${cell} whitespace-nowrap text-right font-mono tabular-nums`;

const signClass = (value?: number | null) => value ? (value > 0 ? 'text-success' : 'text-danger') : undefined;

const percentage = (value?: number | null) => (
  value != null && Number.isFinite(value) ? `${value > 0 ? '+' : ''}${value.toFixed(2)}%` : '—'
);

const FuturesGroupTable = ({
  label, groups, text, exchangeSources,
}: {
  label: string;
  groups: MarketReviewFuturesGroup[];
  text: (typeof copy)[ReportLanguage];
  exchangeSources?: MarketReviewFutures['exchangeSources'];
}) => (
  <div className="overflow-x-auto rounded-lg border border-subtle">
    <table className="w-full text-left text-sm">
      <caption className="sr-only">{label}</caption>
      <thead className="whitespace-nowrap bg-surface/60 text-xs text-muted-text">
        <tr>
          {[label, text.products, text.contracts, text.up, text.down, text.flat, text.missing, text.average].map((heading, index) => (
            <th key={heading} scope="col" className={cn(cell, index > 0 && 'text-right')}>{heading}</th>
          ))}
          {exchangeSources ? <th scope="col" className={cell}>{text.source}</th> : null}
        </tr>
      </thead>
      <tbody className="divide-y divide-subtle text-secondary-text">
        {groups.map((group) => (
          <tr key={group.key}>
            <th scope="row" className={cn(cell, 'whitespace-nowrap font-medium text-foreground')}>{group.label}</th>
            <td className={numericCell}>{group.productCount}</td>
            <td className={numericCell}>{group.contractCount ?? '—'}</td>
            <td className={numericCell}>{group.upCount}</td>
            <td className={numericCell}>{group.downCount}</td>
            <td className={numericCell}>{group.flatCount}</td>
            <td className={numericCell}>{group.missingCount}</td>
            <td className={cn(numericCell, signClass(group.averageChangePct))}>{percentage(group.averageChangePct)}</td>
            {exchangeSources ? (
              <td className={cn(cell, 'whitespace-nowrap')}>{(exchangeSources[group.key] ?? exchangeSources[group.key.toLowerCase()])?.source || '—'}</td>
            ) : null}
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

export const MarketReviewFuturesPanel = ({
  futures, language,
}: {
  futures: MarketReviewFutures;
  language: ReportLanguage;
}) => {
  const text = copy[language];
  const [list, setList] = useState<'products' | 'contracts'>('products');
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [exchange, setExchange] = useState('');
  const { products = [], contracts = [], categories = [], exchanges = [], coverage } = futures;
  const availableList = products.length > 0 && list === 'products' ? 'products' : 'contracts';
  const query = search.trim().toLowerCase();
  const filteredRows = (availableList === 'products' ? products : contracts).filter((row) => (
    (!category || row.category === category)
    && (!exchange || row.exchange === exchange)
    && (!query || [row.code, row.name, row.product].some((value) => value?.toLowerCase().includes(query)))
  ));
  const formatter = new Intl.NumberFormat({ zh: 'zh-CN', en: 'en-US', ko: 'ko-KR' }[language], { maximumFractionDigits: 6 });
  const number = (value?: number | null) => value != null && Number.isFinite(value) ? formatter.format(value) : '—';
  const categoryLabels = new Map(categories.map(({ key, label }) => [key, label]));

  return (
    <section className="space-y-3" aria-label={text.title}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-text">
        <h4 className="text-sm font-semibold text-foreground">{text.title}</h4>
        {futures.tradingDate ? <span>{text.groupDate} {futures.tradingDate}</span> : null}
        {futures.source ? <span>{text.source} {futures.source}</span> : null}
        {coverage?.comparableProductCount != null && coverage.productCount != null ? (
          <span>{text.coverage} {coverage.comparableProductCount} / {coverage.productCount}</span>
        ) : null}
      </div>
      {futures.status !== 'available' ? (
        <div className="space-y-1 rounded-lg border border-warning/25 bg-warning/5 px-3 py-2 text-sm text-secondary-text">
          <p className="font-medium text-warning">{futures.status === 'partial' ? text.partial : text.unavailable}</p>
          {coverage?.missingExchanges?.length ? <p>{text.missingExchanges} {coverage.missingExchanges.join(' / ')}</p> : null}
          {coverage?.missingProducts?.length ? <p>{text.missingProducts} {coverage.missingProducts.join(' / ')}</p> : null}
        </div>
      ) : null}
      {categories.length > 0 ? <FuturesGroupTable label={text.categories} groups={categories} text={text} /> : null}
      {exchanges.length > 0 ? (
        <FuturesGroupTable label={text.exchanges} groups={exchanges} text={text} exchangeSources={futures.exchangeSources} />
      ) : null}

      {products.length > 0 || contracts.length > 0 ? (
        <div className="space-y-3 rounded-lg border border-subtle p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-2">
              {(['products', 'contracts'] as const).map((item) => {
                const count = item === 'products' ? products.length : contracts.length;
                return count > 0 ? (
                  <button
                    key={item}
                    type="button"
                    aria-pressed={availableList === item}
                    onClick={() => setList(item)}
                    className={cn('home-surface-button rounded-lg px-3 py-2 text-sm', availableList === item && 'bg-primary/15 text-primary')}
                  >
                    {text[item]} <span className="ml-1 font-mono text-xs">{count}</span>
                  </button>
                ) : null;
              })}
            </div>
            <p aria-live="polite" className="text-xs text-muted-text">{filteredRows.length} {text.entries}</p>
          </div>
          <div className="grid gap-2 sm:grid-cols-3">
            <Input label={text.search} type="search" value={search} onChange={(event) => setSearch(event.target.value)} />
            <Select
              label={text.categories}
              value={category}
              onChange={setCategory}
              options={[{ value: '', label: text.allCategories }, ...categories.map((group) => ({ value: group.key, label: group.label }))]}
            />
            <Select
              label={text.exchanges}
              value={exchange}
              onChange={setExchange}
              options={[{ value: '', label: text.allExchanges }, ...exchanges.map((group) => ({ value: group.key, label: group.label }))]}
            />
          </div>
          {filteredRows.length > 0 ? (
            <div className="max-h-[34rem] overflow-auto rounded-lg border border-subtle" tabIndex={0} role="region" aria-label={text[availableList]}>
              <table className="w-full text-left text-sm">
                <thead className="sticky top-0 whitespace-nowrap bg-elevated text-xs text-muted-text">
                  <tr>
                    {[text.product, text.contract, text.name, text.categories, text.exchanges].map((heading) => <th key={heading} scope="col" className={cell}>{heading}</th>)}
                    {[text.price, text.change, text.volume, text.interest, text.interestChange].map((heading) => <th key={heading} scope="col" className={cn(cell, 'text-right')}>{heading}</th>)}
                    {[text.date, text.quoteTime, text.source].map((heading) => <th key={heading} scope="col" className={cell}>{heading}</th>)}
                  </tr>
                </thead>
                <tbody className="divide-y divide-subtle text-secondary-text">
                  {filteredRows.map((row) => (
                    <tr key={`${row.exchange}-${row.code}`}>
                      <td className={cn(cell, 'whitespace-nowrap font-mono')}>{row.product || '—'}</td>
                      <th scope="row" className={cn(cell, 'whitespace-nowrap font-mono font-medium text-foreground')}>{row.code}</th>
                      <td className={cn(cell, 'whitespace-nowrap')}>
                        {row.name || '—'}
                        {availableList === 'contracts' && row.isMain ? (
                          <span className="ml-1.5 rounded bg-primary/10 px-1.5 py-0.5 text-xs text-primary">{text.main}</span>
                        ) : null}
                      </td>
                      <td className={cn(cell, 'whitespace-nowrap')}>{categoryLabels.get(row.category) || '—'}</td>
                      <td className={cn(cell, 'whitespace-nowrap')}>{row.exchange || '—'}</td>
                      <td className={numericCell}>{number(row.price)}</td>
                      <td className={cn(numericCell, signClass(row.changePct))}>{percentage(row.changePct)}</td>
                      <td className={numericCell}>{number(row.volume)}</td>
                      <td className={numericCell}>{number(row.openInterest)}</td>
                      <td className={cn(numericCell, signClass(row.openInterestChange))}>{number(row.openInterestChange)}</td>
                      <td className={cn(cell, 'whitespace-nowrap')}>{row.tradingDate || '—'}</td>
                      <td className={cn(cell, 'whitespace-nowrap')}>{row.quoteTime || '—'}</td>
                      <td className={cn(cell, 'whitespace-nowrap')}>{row.source || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="rounded-lg border border-subtle px-3 py-4 text-center text-sm text-muted-text">{text.empty}</p>
          )}
        </div>
      ) : null}
    </section>
  );
};
