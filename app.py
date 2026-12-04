import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np

st.set_page_config(page_title="Hybrid 70/30 Dashboard", page_icon="📊", layout="centered")

# ضبط اتجاه الواجهة والعربية بشكل أنظف
st.markdown(
    """
    <style>
    .stApp {
        direction: rtl;
        text-align: right;
    }
    .guide-card {
        background-color: #f8f9fa;
        border-right: 4px solid #2b6cb0;
        border-radius: 8px;
        padding: 14px 16px;
        margin-bottom: 12px;
        color: #1a202c;
        line-height: 1.7;
    }
    .guide-card-qv {
        border-right-color: #2f855a;
    }
    .guide-card-rule {
        border-right-color: #b7791f;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("📊 لوحة الإشارة الشهرية")
st.caption("نظام Hybrid_70Mom_30QV (70% زخم شهري + 30% جودة وقيمة سنوي)")

# --- 1. مدخلات المستخدم ---
total_capital = st.number_input(
    "إجمالي رأس المال بالدولار ($)",
    min_value=100.0,
    value=266.67,
    step=10.0,
    format="%.2f",
)

with st.expander("الأسهم التي تملكينها حالياً (اختياري — اتركيها 0 لو بتبدئين من الصفر)"):
    cols = st.columns(2)
    tickers_all = ["SPY", "EFA", "GLD", "TLT", "SHY", "QUAL", "VLUE"]
    current_shares = {}
    for i, t in enumerate(tickers_all):
        with cols[i % 2]:
            current_shares[t] = st.number_input(
                f"أسهم {t}", min_value=0.0, value=0.0, step=0.1, format="%.2f"
            )

# --- 2. سحب البيانات وحساب المعادلة ---
@st.cache_data(ttl=3600)
def fetch_data():
    risky = ["SPY", "EFA", "GLD", "TLT"]
    safe = "SHY"
    qv_bucket = ["QUAL", "VLUE"]
    all_tickers = risky + [safe] + qv_bucket

    raw = yf.download(
        all_tickers,
        period="2y",
        interval="1d",
        group_by="ticker",
        auto_adjust=True,
        progress=False,
        threads=True,
    )
    close_dict = {}
    for t in all_tickers:
        s = raw[t]["Close"].dropna().copy()
        if s.index.tz is not None:
            s.index = s.index.tz_localize(None)
        close_dict[t] = s

    return pd.DataFrame(close_dict).dropna().sort_index()

def style_action(val):
    s = str(val)
    if s.startswith("BUY"):
        return "background-color: #d4edda; color: #155724; font-weight: bold;"
    if s.startswith("SELL"):
        return "background-color: #f8d7da; color: #721c24; font-weight: bold;"
    return "background-color: #e2e8f0; color: #2d3748; font-weight: bold;"

def style_status(val):
    if val == "PASS":
        return "background-color: #d4edda; color: #155724; font-weight: bold;"
    if val == "FAIL":
        return "background-color: #f8d7da; color: #721c24; font-weight: bold;"
    if val == "BENCHMARK":
        return "background-color: #ebf8ff; color: #2b6cb0; font-weight: bold;"
    return ""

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
        mom_rows.append(
            {
                "Ticker": t,
                "Price$": round(p_now[t], 2),
                "1M%": round(rets["1M%"] * 100, 2),
                "3M%": round(rets["3M%"] * 100, 2),
                "6M%": round(rets["6M%"] * 100, 2),
                "12M%": round(rets["12M%"] * 100, 2),
                "CompMom%": round(comp * 100, 2),
            }
        )

    shy_score = comp_scores[safe]
    mom_df = pd.DataFrame(mom_rows)
    mom_df["vs_SHY"] = mom_df.apply(
        lambda r: "BENCHMARK"
        if r["Ticker"] == safe
        else ("PASS" if r["CompMom%"] / 100.0 > shy_score else "FAIL"),
        axis=1,
    )
    mom_df = mom_df.sort_values(by="CompMom%", ascending=False).reset_index(drop=True)

    # بناء التوزيع النهائي (70% زخم شهري + 30% جودة وقيمة سنوي)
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

        exec_rows.append(
            {
                "Ticker": t,
                "Bucket": bucket,
                "Weight%": round(w * 100, 1),
                "Target_$": round(target_usd, 2),
                "Price_$": round(p_now[t], 2),
                "Action": action,
            }
        )

    st.success(f"تم التحديث — آخر إغلاق متاح: {as_of_date.strftime('%Y-%m-%d')}")

    st.subheader("1. أوامر التنفيذ المطلوبة")
    exec_df = pd.DataFrame(exec_rows)
    styled_exec = exec_df.style.map(style_action, subset=["Action"]).format(
        {"Weight%": "{:.1f}", "Target_$": "{:.2f}", "Price_$": "{:.2f}"}
    )
    st.dataframe(styled_exec, use_container_width=True, hide_index=True)

    with st.expander("عرض تفاصيل ترتيب الزخم (Momentum Ranking)"):
        styled_mom = mom_df.style.map(style_status, subset=["vs_SHY"]).format(
            {
                "Price$": "{:.2f}",
                "1M%": "{:.2f}",
                "3M%": "{:.2f}",
                "6M%": "{:.2f}",
                "12M%": "{:.2f}",
                "CompMom%": "{:.2f}",
            }
        )
        st.dataframe(styled_mom, use_container_width=True, hide_index=True)

# --- 3. تعريف الجيوب وقواعد المراجعة ---
st.divider()
st.subheader("📌 دليل الجيوب وقواعد المراجعة")

st.markdown(
    """
    <div class="guide-card">
        <strong>جيب الزخم (70% — SPY / EFA / GLD / TLT مقابل SHY):</strong><br>
        يُراجع ويُنفّذ فقط في <strong>آخر يوم تداول من كل شهر</strong> عشان نلتقط إغلاق الشهر الكامل بدون مطاردة تذبذبات وسط الشهر.
    </div>
    <div class="guide-card guide-card-qv">
        <strong>جيب الجودة والقيمة (30% — QUAL وVLUE):</strong><br>
        تشتريه وتتركينه <strong>طوال السنة</strong>، وتعيدين موازنة النسب بين الجيبين (لإرجاعها إلى 70% و30%) <strong>مرة واحدة في السنة في شهر يناير</strong>.
    </div>
    <div class="guide-card guide-card-rule">
        <strong>قاعدة الانضباط:</strong><br>
        تجاهلي أخبار وضجيج وسط الشهر؛ القرار الرسمي يُؤخذ وفق الجدول والمواعيد المحددة فقط.
    </div>
    """,
    unsafe_allow_html=True,
)
