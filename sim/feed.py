"""
automation/sim/feed.py — 報價來源（M1 Day 3）

QuoteFeed：
- 主源：yfinance（台股代號加 `.TW`，ETF 同上；~15 分鐘延遲）
- 5 秒快取，避免短時間重複拉
- 拉失敗時 fallback 到上一筆已知價（last known price）
- 真網路連線實測：2330.TW、0050.TW 能用 分鐘線取得價格與時間

設計原則：
- 純讀取，不對外狀態（除快取）
- 失敗安靜：log warning 但不 raise，回傳能給的就給
- 可被 mock：subclass override _fetch() 或直接傳 fake QuoteFeed
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
import math
import logging
import time

from sim.calendar import should_run_now
from typing import Optional

logger = logging.getLogger(__name__)


class QuoteFeed:
    """yfinance 報價快取與 fallback 包裝。"""

    def __init__(self, cache_ttl_sec: float = 5.0):
        self._bar_times: dict[str, datetime] = {}
        self.cache_ttl = float(cache_ttl_sec)
        # symbol -> (price, fetched_ts)
        self._cache: dict[str, tuple[float, float]] = {}
        # symbol -> last known price（即使快取過期、拉失敗，仍可用）
        self._last_known: dict[str, float] = {}

    # ─────────────────────────────────────────────────────
    # 公開介面
    # ─────────────────────────────────────────────────────

    def get_quotes(self, symbols: list[str]) -> dict[str, float]:
        """
        拉一批 symbols 的最新報價。
        - 快取內（< cache_ttl）直接回快取
        - 過期 → 重拉，成功就更新快取與 last_known
        - 拉失敗 → fallback 到 last_known（若有）
        - 從沒成功過的 symbol → 不放進回傳 dict（呼叫端要處理 missing key）
        """
        return self._quotes(symbols, allow_fallback=True)

    def matching_quotes(self, symbols: list[str]) -> dict[str, float]:
        prices = self._quotes(symbols, allow_fallback=False)
        now = datetime.now(ZoneInfo("Asia/Taipei"))
        market_open = should_run_now(now)
        for sym in list(prices):
            bar = self._bar_times.get(sym)
            if bar and (not market_open or bar.date() != now.date() or not 0 <= (now - bar).total_seconds() <= 20 * 60):
                del prices[sym]
        return prices

    def market_time(self, symbol: str) -> str:
        bar = self._bar_times.get(symbol)
        return bar.strftime("%m/%d %H:%M") if bar else "未知"

    def fetched_at(self, symbol: str) -> str:
        cached = self._cache.get(symbol)
        if not cached:
            return "未知"
        return datetime.fromtimestamp(cached[1], ZoneInfo("Asia/Taipei")).strftime("%m/%d %H:%M:%S")

    def _quotes(self, symbols: list[str], *, allow_fallback: bool) -> dict[str, float]:
        result: dict[str, float] = {}
        now = time.time()
        to_fetch: list[str] = []

        for sym in symbols:
            cached = self._cache.get(sym)
            if cached and (now - cached[1]) < self.cache_ttl:
                result[sym] = cached[0]
            else:
                to_fetch.append(sym)

        if to_fetch:
            fresh = self._fetch(to_fetch)
            for sym in to_fetch:
                if fresh.get(sym) is not None and math.isfinite(fresh[sym]) and fresh[sym] > 0:
                    price = float(fresh[sym])
                    result[sym] = price
                    self._cache[sym] = (price, now)
                    self._last_known[sym] = price
                elif allow_fallback and sym in self._last_known:
                    # 拉失敗但有歷史 → fallback
                    fallback_price = self._last_known[sym]
                    result[sym] = fallback_price
                    logger.warning(
                        "QuoteFeed: %s 拉取失敗，fallback 到 last_known=%s",
                        sym, fallback_price,
                    )
                # 否則：第一次拉就失敗，這個 sym 不在 result 中

        return result

    def last_known(self, symbol: str) -> Optional[float]:
        """查 symbol 的最後成功報價（debug / report 用）"""
        return self._last_known.get(symbol)

    # ─────────────────────────────────────────────────────
    # 實際拉取（可被 subclass / 測試 override）
    # ─────────────────────────────────────────────────────

    def _fetch(self, symbols: list[str]) -> dict[str, Optional[float]]:
        """
        實際呼叫 yfinance 拉報價。
        回傳 dict[symbol, price or None]，失敗的 sym 為 None。
        """
        try:
            import yfinance as yf
        except ImportError:
            logger.error("QuoteFeed: yfinance 未安裝，請 pip install yfinance")
            return {sym: None for sym in symbols}

        result: dict[str, Optional[float]] = {}
        for sym in symbols:
            try:
                ticker = yf.Ticker(sym)
                bars = ticker.history(period="5d", interval="1m", auto_adjust=False)
                prices = bars.loc[bars["Volume"] > 0, "Close"].dropna()
                if prices.empty:
                    continue
                timestamp = prices.index[-1].to_pydatetime()
                if timestamp.tzinfo is None:
                    continue
                result[sym] = float(prices.iloc[-1])
                self._bar_times[sym] = timestamp.astimezone(ZoneInfo("Asia/Taipei"))
            except Exception as exc:
                logger.warning("QuoteFeed: yfinance fetch %s 失敗: %s", sym, exc)
                result[sym] = None
        return result


def matching_quotes(feed, symbols):
    """Legacy replay feeds supply their own prices and have no fallback cache."""
    return getattr(feed, "matching_quotes", feed.get_quotes)(symbols)
