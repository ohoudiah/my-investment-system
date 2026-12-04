import json
import os
from datetime import datetime
import numpy as np
import pandas as pd
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Hybrid 70/30 Dashboard", layout="wide")

MOM_TICKERS = ["SPY", "EFA", "GLD", "TLT"]
QV_TICKERS = ["QUAL", "VLUE"]
BENCHMARK_TICKER = "SHY"
ALL_TICKERS = MOM_TICKERS + QV_TICKERS + [BENCHMARK_TICKER]
STATE_FILE = "portfolio_state.json"

DEFAULT_STATE = {
    "cash_usd": 0.0,
    "actual_shares": {t: 0.0 for t in ALL_TICKERS},
    "mom_scheme": "equal_4w",
    "rebalance_threshold_pct": 5.0,
}


def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            merged = {
                "cash_usd": float(data.get("cash_usd", 0.0)),
                "actual_shares": {
                    t: float(data.get("actual_shares", {}).get(t, 0.0))
                    for t in ALL_TICKERS
                },
                "mom_scheme": data.get("mom_scheme", "equal_4w"),
                "rebalance_threshold_pct": float(
                    data.get("rebalance_threshold_pct", 5.0)
                ),
            }
            return merged
        except Exception:
            pass
    return json.loads(json.dumps(DEFAULT_STATE))


def save_state(state: dict) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


@st.cache_data(ttl=900, show_spinner=False)
def fetch_daily_close(tickers: list[str], period: str = "2y") -> pd.DataFrame:
    raw = yf.download(
        tickers=tickers,
        period=period,
        interval="1d",
        auto_adjust=True,
        progress=False,
        threads=True,
    )
    if raw is None or raw.empty:
        return pd.DataFrame()

    if isinstance(raw.columns, pd.MultiIndex):
        if "Close" in raw.columns.get_level_values(0):
            close = raw["Close"].copy()
        else:
            close = raw.xs("Close", axis=1, level=-1).copy()
    else:
        close = raw.to_frame(name=tickers[0]) if isinstance(raw, pd.Series) else raw.copy()

    close.index = pd.to_datetime(close.index)
    if getattr(close.index, "tz", None) is not None:
        close.index = close.index.tz_localize(None)
    close = close.sort_index().ffill().dropna(how="all")
    return close


def compute_momentum_table(signal_df: pd.DataFrame, scheme: str) -> pd.DataFrame:
    rows = []
    if len(signal_df) < 252:
        return pd.DataFrame()

    last_idx = len(signal_df) - 1
    for t in MOM_TICKERS + [BENCHMARK_TICKER]:
        if t not in signal_df.columns:
            continue
        series = signal_df[t].dropna()
        if len(series) < 252:
            continue
        p_ref = float(series.iloc[-1])

        def pct_lookback(days: int) -> float:
            idx = max(0, len(series) - 1 - days)
            base = float(series.iloc[idx])
            return ((p_ref / base) - 1.0) * 100.0 if base != 0 else 0.0

        r_1m = pct_lookback(21)
        r_3m = pct_lookback(63)
        r_6m = pct_lookback(126)
        r_12m = pct_lookback(252)

        if scheme == "weighted_12_4_2_1":
            comp_mom = (12.0 * r_1m + 4.0 * r_3m + 2.0 * r_6m + 1.0 * r_12m) / 19.0
        else:
            comp_mom = (r_1m + r_3m + r_6m + r_12m) / 4.0

        rows.append(
            {
                "Ticker": t,
                "Signal_Price_$": round(p_ref, 2),
                "1M%": round(r_1m, 2),
                "3M%": round(r_3m, 2),
                "6M%": round(r_6m, 2),
                "12M%": round(r_12m, 2),
                "CompMom%": round(comp_mom, 2),
            }
        )

    df = pd.DataFrame(rows)
    if df.empty:
        return df

    shy_row = df[df["Ticker"] == BENCHMARK_TICKER]
    shy_mom = float(shy_row["CompMom%"].iloc[0]) if not shy_row.empty else 0.0

    def status_label(row) -> str:
        if row["Ticker"] == BENCHMARK_TICKER:
            return "BENCHMARK"
        return "PASS" if float(row["CompMom%"]) > shy_mom else "FAIL"

    df["vs_SHY"] = df.apply(status_label, axis=1)
    df = df.sort_values(by="CompMom%", ascending=False).reset_index(drop=True)
    return df


def main():
    st.title("Hybrid 70/30 Dashboard")

    state = load_state()

    with st.sidebar:
        st.header("إعدادات المحفظة والمنهجية")

        mom_label = st.selectbox(
            "معادلة حساب الزخم (Momentum Formula)",
            options=[
                "متوسط بسيط متساوٍ (1M, 3M, 6M, 12M)",
                "أوزان مائلة للمدى القصير (12×1M + 4×3M + 2×6M + 1×12M)",
            ],
            index=1 if state["mom_scheme"] == "weighted_12_4_2_1" else 0,
        )
        mom_scheme = (
            "weighted_12_4_2_1"
            if "12×1M" in mom_label
            else "equal_4w"
        )

        threshold_pct = st.number_input(
            "عتبة الانحراف للتعديل (% من المحفظة)",
            min_value=0.0,
            max_value=50.0,
            value=float(state["rebalance_threshold_pct"]),
            step=0.5,
            help="يتم إصدار أمر شراء/بيع فقط إذا تجاوز فرق القيمة هذه النسبة المئوية من إجمالي قيمة المحفظة.",
        )

        force_january_mode = st.checkbox(
            "محاكاة وضع يناير (إعادة موازنة كاملة 70/30)",
            value=False,
            help="بشكل تلقائي يتم تفعيل إعادة الموازنة الكاملة للـ 70/30 فقط في شهر يناير، وخارج يناير يتم التدوير داخل جيب الزخم فقط.",
        )

        st.divider()
        st.subheader("الكاش والأسهم الفعلية (Actual Shares)")
        cash_usd = st.number_input(
            "رصيد الكاش المتاح ($)",
            min_value=0.0,
            value=float(state["cash_usd"]),
            step=1.0,
            format="%.2f",
        )

        actual_shares = {}
        for t in ALL_TICKERS:
            actual_shares[t] = st.number_input(
                f"{t} (Actual_Sh)",
                min_value=0.0,
                value=float(state["actual_shares"].get(t, 0.0)),
                step=0.01,
                format="%.4f",
                key=f"sh_{t}",
            )

        if st.button("حفظ الحالة (الكاش والأسهم)", type="primary"):
            new_state = {
                "cash_usd": float(cash_usd),
                "actual_shares": {k: float(v) for k, v in actual_shares.items()},
                "mom_scheme": mom_scheme,
                "rebalance_threshold_pct": float(threshold_pct),
            }
            save_state(new_state)
            st.success("تم حفظ الكاش والأسهم الفعلية في ملف portfolio_state.json.")

    close_df = fetch_daily_close(ALL_TICKERS, period="2y")
    if close_df.empty:
        st.error("تعذر جلب بيانات الأسعار حالياً من yfinance. حاول تحديث الصفحة أو طابق الأسعار مع الوسيط.")
        return

    # 2. قاعدة آخر شهر مكتمل للإشارة + السعر الحالي للتنفيذ
    today_ts = pd.Timestamp.today()
    month_start = today_ts.to_period("M").start_time
    signal_df = close_df[close_df.index < month_start].copy()
    if signal_df.empty:
        st.warning("لا توجد بيانات شهر سابق مكتمل كافية لحساب إشارة آخر شهر.")
        return

    signal_as_of = signal_df.index[-1]
    exec_as_of = close_df.index[-1]
    current_prices = close_df.iloc[-1].ffill()

    # 4. حساب إجمالي المحفظة من الأسهم الفعلية × السعر الحالي + الكاش
    holdings_value = {}
    for t in ALL_TICKERS:
        px = float(current_prices.get(t, np.nan))
        sh = float(actual_shares.get(t, 0.0))
        holdings_value[t] = (sh * px) if np.isfinite(px) else 0.0

    total_portfolio_usd = float(sum(holdings_value.values()) + float(cash_usd))
    is_january = (today_ts.month == 1) or force_january_mode

    # حساب جدول الزخم بناءً على إغلاق آخر شهر مكتمل فقط
    mom_df = compute_momentum_table(signal_df, mom_scheme)
    if mom_df.empty:
        st.warning("البيانات التاريخية غير كافية لحساب نافذة 12 شهراً.")
        return

    passing_mom = mom_df[
        (mom_df["Ticker"] != BENCHMARK_TICKER) & (mom_df["vs_SHY"] == "PASS")
    ]["Ticker"].tolist()
    top_two_mom = passing_mom[:2]

    # 3. منطق 70/30: في يناير موازنة كاملة؛ خارج يناير تدوير داخل جيب الزخم فقط
    current_mom_bucket_usd = sum(holdings_value.get(t, 0.0) for t in MOM_TICKERS)
    current_qv_bucket_usd = sum(holdings_value.get(t, 0.0) for t in QV_TICKERS)

    target_dollars = {t: 0.0 for t in ALL_TICKERS}

    if is_january:
        mom_pool_target = 0.70 * total_portfolio_usd
        for t in QV_TICKERS:
            target_dollars[t] = 0.15 * total_portfolio_usd
        if top_two_mom:
            per_mom = mom_pool_target / len(top_two_mom)
            for t in top_two_mom:
                target_dollars[t] = per_mom
    else:
        # خارج يناير: لا نعدل أوزان QUAL وVLUE بناءً على الإجمالي؛ نبقي جيب الزخم على قيمته الفعلية الحالية
        for t in QV_TICKERS:
            target_dollars[t] = holdings_value.get(t, 0.0)
        if top_two_mom and current_mom_bucket_usd > 0:
            per_mom = current_mom_bucket_usd / len(top_two_mom)
            for t in top_two_mom:
                target_dollars[t] = per_mom

    # بناء جدول الأوامر للصفوف التي لها وزن مستهدف أو رصيد فعلي أو فرق يتجاوز العتبة
    threshold_usd = (float(threshold_pct) / 100.0) * total_portfolio_usd
    order_rows = []

    for t in ALL_TICKERS:
        px = float(current_prices.get(t, np.nan))
        if not np.isfinite(px) or px <= 0:
            continue
        act_sh = float(actual_shares.get(t, 0.0))
        cur_val = act_sh * px
        tgt_val = float(target_dollars.get(t, 0.0))
        diff_val = tgt_val - cur_val
        sugg_sh = tgt_val / px
        diff_sh = sugg_sh - act_sh

        has_position_or_target = (act_sh > 0) or (tgt_val > 0)
        if not has_position_or_target:
            continue

        if abs(diff_val) <= threshold_usd and not (act_sh > 0 and tgt_val == 0):
            action = "HOLD"
            display_diff_sh = 0.0
        elif diff_sh > 0:
            action = f"BUY +{diff_sh:.2f}"
            display_diff_sh = diff_sh
        elif diff_sh < 0:
            action = f"SELL {diff_sh:.2f}"
            display_diff_sh = diff_sh
        else:
            action = "HOLD"
            display_diff_sh = 0.0

        bucket_label = (
            "Momentum (70%)" if t in MOM_TICKERS else (
                "Value/Quality (30%)" if t in QV_TICKERS else "Benchmark"
            )
        )
        weight_pct = (
            (tgt_val / total_portfolio_usd * 100.0) if total_portfolio_usd > 0 else 0.0
        )

        order_rows.append(
            {
                "Ticker": t,
                "Bucket": bucket_label,
                "Weight%": round(weight_pct, 1),
                "Target_$": round(tgt_val, 2),
                "Current_Val_$": round(cur_val, 2),
                "Exec_Price_$": round(px, 2),
                "Suggested_Sh": round(sugg_sh, 4),
                "Actual_Sh": round(act_sh, 4),
                "Diff_Sh": round(display_diff_sh, 4),
                "Action": action,
            }
        )

    orders_df = pd.DataFrame(order_rows)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("إجمالي المحفظة ($)", f"{total_portfolio_usd:,.2f}")
    c2.metric("الكاش المتاح ($)", f"{float(cash_usd):,.2f}")
    c3.metric("تاريخ إشارة آخر شهر مكتمل", signal_as_of.strftime("%Y-%m-%d"))
    c4.metric(
        "وضع الموازنة الحالي",
        "يناير (موازنة كاملة 70/30)" if is_january else "خارج يناير (تدوير الزخم فقط)",
    )
    st.caption(
        f"تاريخ أحدث سعر للتنفيذ في البيانات: {exec_as_of.strftime('%Y-%m-%d %H:%M')} | "
        f"قيمة جيب الزخم الحالية: {current_mom_bucket_usd:,.2f}$ | "
        f"قيمة الجودة والقيمة الحالية: {current_qv_bucket_usd:,.2f}$ | "
        f"عتبة التعديل: {threshold_pct:.1f}% (~{threshold_usd:,.2f}$)"
    )

    st.subheader("أوامر التنفيذ (حسب السعر الحالي وقاعدة الشهر)")
    if orders_df.empty:
        st.info("أدخل رصيد الكاش أو الأسهم الفعلية من القائمة الجانبية لعرض الأوامر المستهدفة.")
    else:
        st.dataframe(orders_df, use_container_width=True, hide_index=True)

    with st.expander("عرض تفاصيل ترتيب الزخم (Momentum Ranking — بناءً على إغلاق آخر شهر مكتمل)", expanded=True):
        st.dataframe(mom_df, use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
