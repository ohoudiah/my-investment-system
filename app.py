import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np

st.set_page_config(page_title="Hybrid 70/30 Dashboard", page_icon="📊", layout="centered")

st.title("📊 لوحة الإشارة الشهرية")
st.caption("نظام Hybrid_70Mom_30QV (70% زخم شهري + 30% جودة وقيمة سنوي)")

# --- 1. مدخلات المستخدم ---
total_capital = st.number_input(
    "إجمالي رأس المال بالدولار ($)",
    min_value=100.0,
    value=10000.0,
    step=100.0
)

with st.expander("الأسهم التي تملكينها حالياً (اختياري — اتركيها 0 لو بتبدئين من الصفر)"):
    cols = st.columns(2)
    tickers_all = ["SPY", "EFA", "GLD", "TLT", "SHY", "QUAL", "VLUE"]
    current_shares = {}
    for i, t in enumerate(tickers_all):
        with cols[i % 2]:
            current_shares[t] = st.number_input(f"أسهم {t}", min_value=0.0, value=0.0, step=0.1, format="%.2f")

# --- 2. سحب البيانات وحساب المعادلة ---
@st.cache_data(ttl=3600)
def fetch_data():
    risky = ["SPY", "EFA", "GLD", "TLT"]
    safe = "SHY"
    qv_bucket = ["QUAL", "VLUE"]
    all_tickers = risky + [safe] + qv_bucket

    raw = yf.download(
        all_tickers, period="2y", interval="1d",
        group_by="ticker", auto_adjust=True, progress=False, threads=True
    )
    close_dict = {}
    for t in all_tickers:
        s = raw[t]["Close"].dropna().copy()
        if s.index.tz is not None:
            s.index = s.index.tz_localize(None)
        close_dict[t] = s

    return pd.DataFrame(close_dict).dropna().sort_index()

if st.button("🔄 تحديث الإشارة وحساب الأوامر", type="primary", use_container_width=True):
    with st.spinner("جاري سحب أحدث أسعار السوق..."):
        close_df = fetch_data()

    risky = ["SPY", "EFA", "GLD", "TLT"]
    safe = "SHY"
    qv_bucket = ["QUAL", "VLUE"]
    all_tickers = risky + [safe] + qv_bucket

    as_of_date = close_df.index[-1]
    p_now = close_df.iloc[-1]

    lbs = {"1M%": 21, "3M%": 63, "6M%": 126, "12M%": 252}
    mom_rows = []
    comp_scores = {}

    for t in risky + [safe]:
        rets = {label: (p_now[t] / close_df[t].iloc[-1 - lb]) - 1.0 for label, lb in lbs.items()}
        comp = np.mean(list(rets.values()))
        comp_scores[t] = comp
        mom_rows.append({
            "Ticker": t,
            "Price$": round(p_now[t], 2),
            "1M%": round(rets["1M%"] * 100, 2),
            "3M%": round(rets["3M%"] * 100, 2),
            "6M%": round(rets["6M%"] * 100, 2),
            "12M%": round(rets["12M%"] * 100, 2),
            "CompMom%": round(comp * 100, 2),
        })

    shy_score = comp_scores[safe]
    mom_df = pd.DataFrame(mom_rows)
    mom_df["vs_SHY"] = mom_df.apply(
        lambda r: "BENCHMARK" if r["Ticker"] == safe else ("PASS" if r["CompMom%"] / 100.0 > shy_score else "FAIL"),
        axis=1
    )
    mom_df = mom_df.sort_values(by="CompMom%", ascending=False).reset_index(drop=True)

    # بناء التوزيع النهائي (70/30)
    risky_sorted = sorted(risky, key=lambda t: comp_scores[t], reverse=True)
    top2 = risky_sorted[:2]

    target_weights = {t: 0.0 for t in all_tickers}
    for s in top2:
        if comp_scores[s] > shy_score:
            target_weights[s] += 0.35
        else:
            target_weights[safe] += 0.35

    target_weights["QUAL"] = 0.15
    target_weights["VLUE"] = 0.15

    exec_rows = []
    for t in all_tickers:
        w = target_weights[t]
        curr_sh = current_shares.get(t, 0.0)
        if w == 0 and curr_sh == 0:
            continue
        bucket = "Value/Quality (30%)" if t in qv_bucket else "Momentum (70%)"
        target_usd = total_capital * w
        target_sh = target_usd / p_now[t]
        diff_sh = target_sh - curr_sh

        if abs(diff_sh * p_now[t]) < 25.0:
            action = "HOLD"
        elif diff_sh > 0:
            action = f"BUY +{diff_sh:.2f}"
        else:
            action = f"SELL {diff_sh:.2f}"

        exec_rows.append({
            "Ticker": t,
            "Bucket": bucket,
            "Weight%": round(w * 100, 1),
            "Target_$": round(target_usd, 2),
            "Price_$": round(p_now[t], 2),
            "Action": action
        })

    st.success(f"تم التحديث — آخر إغلاق متاح: {as_of_date.strftime('%Y-%m-%d')}")

    st.subheader("1. أوامر التنفيذ المطلوبة")
    st.dataframe(pd.DataFrame(exec_rows), use_container_width=True, hide_index=True)

    with st.expander("عرض تفاصيل ترتيب الزخم (Momentum Ranking)"):
        st.dataframe(mom_df, use_container_width=True, hide_index=True)

    st.info(
        "**قواعد التشغيل:**\n"
        "• جيب الزخم (70%): يُعدّل فقط في آخر يوم تداول من كل شهر.\n"
        "• جيب الجودة والقيمة (30% - QUAL/VLUE): يُترك طوال السنة ويُعاد توازنه مرة واحدة في يناير."
    )
