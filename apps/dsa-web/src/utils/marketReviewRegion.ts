import type { MarketReviewRegion } from '../types/analysis';

export type { MarketReviewRegion };

export const MARKET_REVIEW_REGION_ORDER: readonly MarketReviewRegion[] = ['cn', 'hk', 'us', 'jp', 'kr', 'tw', 'au', 'cn_futures'];

export function serializeMarketReviewRegions(regions: readonly MarketReviewRegion[]): string {
  const ordered = MARKET_REVIEW_REGION_ORDER.filter((region) => regions.includes(region));
  return ordered.join(',');
}

export function parseMarketReviewRegions(value: string | undefined): MarketReviewRegion[] {
  const codes = value?.split(',').map((code) => code.trim().toLowerCase()) ?? [];
  return MARKET_REVIEW_REGION_ORDER.filter((region) => codes.includes(region));
}
