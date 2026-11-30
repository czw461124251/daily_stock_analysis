import type { UiLanguage } from '../i18n/uiText';
import { resolveActiveUiLanguage } from './format';

interface ValidationResult {
  valid: boolean;
  message?: string;
  normalized: string;
}

const SUPPORTED_QUERY_CHARACTERS = /^[A-Z0-9.\u3400-\u9FFF\s]+$/;
const DATED_FUTURES_CODE = /^[A-Z]{1,4}\d{1,2}(?:0[1-9]|1[0-2])$/;
const FUTURES_VENUE_CODE = /^(?:SHFE|INE|DCE|CZCE|CZC|ZCE|CFFEX|GFEX)$/;

/** Accept the shape of a dated contract. The API verifies its product and venue. */
export function normalizeDatedFuturesCodeInput(value: string | null | undefined): string | null {
  const code = value?.trim().toUpperCase() ?? '';
  const [left, right, extra] = code.split(/[.:]/);
  if (right === undefined) return DATED_FUTURES_CODE.test(left) ? code : null;
  if (extra !== undefined) return null;
  return (FUTURES_VENUE_CODE.test(left) && DATED_FUTURES_CODE.test(right))
    || (FUTURES_VENUE_CODE.test(right) && DATED_FUTURES_CODE.test(left)) ? code : null;
}

const STOCK_CODE_PATTERNS = [
  /^\d{6}$/, // A-share 6-digit code
  /^(SH|SZ|BJ)\d{6}$/, // A-share code with exchange prefix (also covers index canonical sh000016 / sh000300)
  /^\d{6}\.(SH|SZ|SS|BJ)$/, // A-share code with exchange suffix
  /^\d{5}$/, // HK code without prefix
  /^HK\d{1,5}$/, // HK-prefixed code, for example HK00700
  /^\d{1,5}\.HK$/, // HK suffix format, for example 00700.HK
  /^\d{4,5}\.T$/, // Japan Yahoo suffix format, for example 7203.T
  /^\d{4,6}\.(TW|TWO)$/, // Taiwan Yahoo suffix format, for example 2330.TW or 6488.TWO
  /^\d{6}\.(KS|KQ)$/, // Korea Yahoo suffix format, for example 005930.KS or 247540.KQ
  /^[A-Z0-9]{1,6}\.AX$/, // Australia ASX suffix format, for example BHP.AX or A2M.AX
  /^[A-Z]{1,5}(?:\.(?:US|[A-Z]))?$/, // Common US ticker format
  /^[A-Z]{1,5}-[A-Z]{1,2}$/, // Yahoo class-share and preferred-share symbols
  /^CSI\d{6}$/, // Registered CSI index canonical (e.g. csi930955)
  /^\d{6}\.CSI$/, // Registered CSI index display form (e.g. 930955.CSI)
];

/**
 * Check whether the input looks like a stock code.
 */
export const looksLikeStockCode = (value: string): boolean => {
  const normalized = value.trim().toUpperCase();
  return STOCK_CODE_PATTERNS.some((regex) => regex.test(normalized));
};

/**
 * Validate common A-share, HK, US, JP, KR, TW, and AU stock code formats.
 */
export const validateStockCode = (value: string, language?: UiLanguage): ValidationResult => {
  const normalized = value.trim().toUpperCase();
  const isEnglish = resolveActiveUiLanguage(language) === 'en';

  if (!normalized) {
    return {
      valid: false,
      message: isEnglish ? 'Please enter a stock code' : '请输入股票代码',
      normalized,
    };
  }

  const valid = looksLikeStockCode(normalized);

  return {
    valid,
    message: valid ? undefined : (isEnglish ? 'Invalid stock code format' : '股票代码格式不正确'),
    normalized,
  };
};

/**
 * Reject obviously invalid free-text queries before they reach the backend.
 */
export const isObviouslyInvalidStockQuery = (value: string): boolean => {
  const normalized = value.trim().toUpperCase();

  if (!normalized || looksLikeStockCode(normalized)) {
    return false;
  }

  if (!SUPPORTED_QUERY_CHARACTERS.test(normalized)) {
    return true;
  }

  const hasLetters = /[A-Z]/.test(normalized);
  const hasDigits = /\d/.test(normalized);

  return hasLetters && hasDigits;
};
