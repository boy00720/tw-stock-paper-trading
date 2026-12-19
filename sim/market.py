"""台股現股委託價位與交割日期。"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from sim.calendar import is_trading_day


def quoted_price(price, product, *, up):
    value = Decimal(str(price))
    if product == "stock":
        bands = [(10, ".01"), (50, ".05"), (100, ".1"), (500, ".5"), (1000, "1")]
        step = next((tick for cap, tick in bands if value < cap), "5")
    elif product == "etf":
        step = ".01" if value < 50 else ".05"
    else:
        return price
    tick = Decimal(step)
    rounding = ROUND_CEILING if up else ROUND_FLOOR
    return float((value / tick).to_integral_value(rounding=rounding) * tick)


def settlement_day(trade_day):
    day = trade_day
    for _ in range(2):
        day += timedelta(days=1)
        while not is_trading_day(day):
            day += timedelta(days=1)
    return day

def unsettled_cash(fills, today):
    """按交割日彙總尚未交割的淨收付，包含舊版成交紀錄。"""
    pending = {}
    due_dates = {}
    for fill in fills:
        timestamp = fill.get("filled_at") or fill.get("time")
        if not timestamp:
            continue
        trade_time = datetime.fromisoformat(timestamp)
        if trade_time.tzinfo:
            trade_time = trade_time.astimezone(ZoneInfo("Asia/Taipei"))
        day = trade_time.date()
        if day not in due_dates:
            due_dates[day] = settlement_day(day)
        due = due_dates[day]
        if due <= today:
            continue
        gross = float(fill["price"]) * int(fill["qty"])
        amount = gross if fill["side"] == "SELL" else -gross
        net = amount - float(fill.get("fee") or 0) - float(fill.get("tax") or 0)
        pending[due] = pending.get(due, 0) + net
    return pending
