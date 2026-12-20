"""
تنبيهات يومية تُرسل للجوال عن طريق ntfy.
يشتغل تلقائياً من GitHub Actions كل يوم (الثلاثاء للسبت) الساعة 7 الصبح بتوقيت الرياض،
بعد إغلاق السوق الأمريكي، ويرسل إشعار فقط إذا فيه شي يستاهل:
  1. اليوم (أو يوم التداول الجاي) موعد التنفيذ الشهري، مع ملخص الإشارة الشهرية.
  2. إشارة شراء أو بيع في المضاربة (SPY / GLD / QUAL / VLUE).
"""

import json
import os
import sys
import time
import urllib.request

import numpy as np
import pandas as pd
import yfinance as yf
from pandas.tseries.holiday import USFederalHolidayCalendar
from pandas.tseries.offsets import CustomBusinessDay

APP_URL = "https://shares-system.streamlit.app"
TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
SEND_TEST = os.environ.get("SEND_TEST", "").strip().lower() == "true"

# النظام الشهري
RISKY = ["SPY", "EFA", "GLD", "TLT"]
SAFE = "SHY"
QV = ["QUAL", "VLUE"]
MOM_TICKERS = RISKY + [SAFE]
LOOKBACKS = {"1M": 21, "3M": 63, "6M": 126, "12M": 252}

# المضاربة
WATCHLIST = ["SPY", "GLD", "QUAL", "VLUE"]
RSI_ENTRY, TREND_LEN, EXIT_LEN = 10, 200, 5

TRADING_DAY = CustomBusinessDay(calendar=USFederalHolidayCalendar())
DAYS_AR = {0: "الاثنين", 1: "الثلاثاء", 2: "الأربعاء", 3: "الخميس", 4: "الجمعة", 5: "السبت", 6: "الأحد"}


def send(title, message, tags, click=APP_URL, priority=4):
    if not TOPIC:
        print("NTFY_TOPIC غير موجود، ما أقدر أرسل. الرسالة كانت:\n", title, "\n", message)
        return
    body = json.dumps(
        {"topic": TOPIC, "title": title, "message": message, "tags": tags, "click": click, "priority": priority}
    ).encode("utf-8")
    req = urllib.request.Request("https://ntfy.sh/", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        print("ntfy:", r.status)


def download(tickers, period):
    last_err = None
    for attempt in range(3):
        try:
            raw = yf.download(
                list(tickers), period=period, interval="1d", group_by="ticker",
                auto_adjust=True, progress=False, threads=True,
            )
            out = {}
            for t in tickers:
                df = raw[t][["Open", "Close"]].dropna().copy()
                if df.index.tz is not None:
                    df.index = df.index.tz_localize(None)
                out[t] = df
            return out
        except Exception as e:  # Yahoo أحياناً يرفض مؤقتاً
            last_err = e
            time.sleep(20)
    raise RuntimeError(f"تعذّر سحب البيانات: {last_err}")


def rsi(close, n=2):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


def first_trading_day(month_start):
    d = month_start
    if not TRADING_DAY.is_on_offset(d):
        d = d + TRADING_DAY
    return d


def monthly_summary(data, session):
    """ملخص الإشارة الشهرية على إغلاق آخر شهر مكتمل قبل جلسة التنفيذ."""
    close = pd.DataFrame({t: data[t]["Close"] for t in MOM_TICKERS}).dropna()
    month_start = session.to_period("M").start_time
    sig = close[close.index < month_start]
    scores = {}
    for t in MOM_TICKERS:
        s = sig[t]
        r = {k: s.iloc[-1] / s.iloc[-1 - lb] - 1 for k, lb in LOOKBACKS.items()}
        scores[t] = (12 * r["1M"] + 4 * r["3M"] + 2 * r["6M"] + r["12M"]) / 19
    top2 = sorted(RISKY, key=lambda t: scores[t], reverse=True)[:2]
    picks = [t if scores[t] > scores[SAFE] else SAFE for t in top2]
    if picks[0] == picks[1]:
        mom_txt = f"جيب الزخم كله (70%) في {picks[0]}"
    else:
        mom_txt = f"جيب الزخم: {picks[0]} 35% و {picks[1]} 35%"
    return f"{mom_txt}، و QUAL و VLUE 15% لكل واحد. (إشارة إغلاق {sig.index[-1]:%Y-%m-%d})"


def mean_reversion_state(data):
    """نفس منطق صفحة الإشارة: صفقة وحدة في نفس الوقت، والأولوية لأقل RSI."""
    ind = {}
    for t in WATCHLIST:
        df = data[t].copy()
        df["RSI2"] = rsi(df["Close"])
        df["SMA200"] = df["Close"].rolling(TREND_LEN).mean()
        df["SMA5"] = df["Close"].rolling(EXIT_LEN).mean()
        ind[t] = df
    dates = sorted(set().union(*[set(ind[t].index) for t in WATCHLIST]))
    dates = [d for d in dates if d >= dates[-1] - pd.Timedelta(days=365)]
    pos_t, e_px, pend_in, pend_out = None, 0.0, None, False
    for d in dates:
        if pend_out and pos_t and d in ind[pos_t].index:
            pos_t, pend_out = None, False
        if pend_in and pos_t is None and d in ind[pend_in].index:
            pos_t, e_px, pend_in = pend_in, float(ind[pend_in].loc[d, "Open"]), None
        if pos_t:
            if d in ind[pos_t].index:
                row = ind[pos_t].loc[d]
                pend_out = bool(row["Close"] > row["SMA5"])
        else:
            cands = []
            for t in WATCHLIST:
                if d in ind[t].index:
                    row = ind[t].loc[d]
                    if row["Close"] > row["SMA200"] and row["RSI2"] < RSI_ENTRY:
                        cands.append((float(row["RSI2"]), t))
            pend_in = min(cands)[1] if cands else None
    return ind, pos_t, e_px, pend_in, pend_out


def main():
    if SEND_TEST:
        send("✅ تجربة التنبيهات", "التنبيهات شغّالة. بيوصلك إشعار بس لما يكون فيه إشارة أو موعد تنفيذ.", ["white_check_mark"])

    override = os.environ.get("ALERTS_TODAY")  # للتجربة فقط
    utc_today = pd.Timestamp(override) if override else pd.Timestamp.now(tz="UTC").tz_localize(None).normalize()
    expected_last = utc_today - pd.Timedelta(days=1)  # جلسة أمس بتوقيت نيويورك

    tickers = sorted(set(MOM_TICKERS + QV + WATCHLIST))
    data = download(tickers, "2y")
    last_bar = max(df.index[-1] for df in data.values()).normalize()
    if last_bar != expected_last:
        print(f"ما فيه جلسة جديدة (آخر إغلاق {last_bar:%Y-%m-%d})، غالباً إجازة. ما أرسلت شي.")
        return

    session = (last_bar + TRADING_DAY).normalize()  # جلسة التنفيذ الجاية
    day_txt = f"{DAYS_AR[session.dayofweek]} {session:%d-%m}"
    open_txt = "5:30 العصر" if session.month in (1, 2, 11, 12) else "4:30 العصر تقريباً"

    # 1) الموعد الشهري
    if session == first_trading_day(session.replace(day=1)):
        extra = " — وإعادة الموازنة السنوية 70/30" if session.month == 1 else ""
        send(
            f"📊 موعد التنفيذ الشهري: {day_txt}",
            f"افتحي «النظام الشهري» بعد افتتاح السوق ({open_txt} بتوقيت الرياض){extra}.\n{monthly_summary(data, session)}",
            ["bar_chart"],
            click=APP_URL,
            priority=5,
        )

    # 2) المضاربة
    ind, pos_t, e_px, pend_in, pend_out = mean_reversion_state(data)
    sig_url = f"{APP_URL}/signal_mean_reversion"
    if pos_t and pend_out:
        c = float(ind[pos_t]["Close"].iloc[-1])
        send(
            f"🔴 بيعي {pos_t} مع افتتاح {day_txt}",
            f"إغلاق {pos_t} ({c:.2f}) فوق متوسط 5 أيام. الربح التقريبي حسب القواعد: {(c / e_px - 1) * 100:+.2f}%.\n"
            "إذا ما كنتِ داخل صفقة على هالصندوق، تجاهلي التنبيه.",
            ["red_circle"],
            click=sig_url,
            priority=5,
        )
    elif pos_t is None and pend_in:
        r2 = float(ind[pend_in]["RSI2"].iloc[-1])
        send(
            f"🟢 اشتري {pend_in} مع افتتاح {day_txt}",
            f"RSI(2) = {r2:.1f} والاتجاه العام صاعد. نفّذي بعد الافتتاح ({open_txt} بتوقيت الرياض) "
            "وسجلي الصفقة في صفحة الإشارة.",
            ["green_circle"],
            click=sig_url,
            priority=5,
        )
    else:
        state = f"صفقة مفتوحة على {pos_t}، اثبتي" if pos_t else "لا شيء"
        print(f"المضاربة: {state}. ما أرسلت شي.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        send("⚠️ مشكلة في التنبيهات", f"السكربت ما اشتغل اليوم: {e}. افتحي صفحة الإشارة يدوياً.", ["warning"])
        sys.exit(1)
