import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np

st.set_page_config(page_title="Hybrid 70/30 Dashboard", page_icon="📊", layout="centered")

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

# ---------------------------------------------------------------------------
# الثوابت
# ---------------------------------------------------------------------------
RISKY = ["SPY", "EFA", "GLD", "TLT"]
SAFE = "SHY"
QV = ["QUAL", "VLUE"]
MOM_TICKERS = RISKY + [SAFE]
ALL_TICKERS = MOM_TICKERS + QV

MOM_SHARE = 0.70   # حصة جيب الزخم
QV_EACH = 0.15     # حصة كل صندوق في جيب الجودة والقيمة
LOOKBACKS = {"1M": 21, "3M": 63, "6M": 126, "12M": 252}


def show_df(data):
    """عرض الجدول بعرض كامل، متوافق مع إصدارات Streamlit القديمة والجديدة."""
    try:
        st.dataframe(data, width="stretch", hide_index=True)
    except Exception:
        st.dataframe(data, use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# 1. سحب البيانات (مع ffill ومعالجة آمنة للأعمدة)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=3600)
def fetch_data(tickers):
    raw = yf.download(
        list(tickers),
        period="3y",
        interval="1d",
        group_by="ticker",
        auto_adjust=True,
        progress=False,
        threads=True,
    )
    close_dict = {}
    for t in tickers:
        if isinstance(raw.columns, pd.MultiIndex):
            if t in raw.columns.get_level_values(0):
                s = raw[t]["Close"].copy()
            elif "Close" in raw.columns.get_level_values(0) and t in raw["Close"].columns:
                s = raw["Close"][t].copy()
            else:
                continue
        else:
            s = raw["Close"].copy()

        if getattr(s.index, "tz", None) is not None:
            s.index = s.index.tz_localize(None)
        close_dict[t] = s

    return pd.DataFrame(close_dict).sort_index().ffill().dropna()


try:
    close_df = fetch_data(tuple(ALL_TICKERS))
except Exception as e:
    st.error(f"تعذّر سحب البيانات من Yahoo Finance: {e}")
    st.stop()

if close_df.empty or len(close_df.columns) < len(ALL_TICKERS):
    st.error("البيانات فارغة أو ناقصة لأحد الصناديق. جرّبي لاحقاً.")
    st.stop()

# ---------------------------------------------------------------------------
# 2. تاريخ الإشارة = آخر إغلاق لشهر مكتمل (بتوقيت نيويورك)
# ---------------------------------------------------------------------------
ny_now = pd.Timestamp.now(tz="America/New_York").tz_localize(None)
month_start = ny_now.to_period("M").start_time
signal_df = close_df[close_df.index < month_start]

if len(signal_df) <= max(LOOKBACKS.values()):
    st.error("لا توجد بيانات تاريخية كافية لحساب الزخم.")
    st.stop()

signal_date = signal_df.index[-1]
p_signal = signal_df.iloc[-1]

price_date = close_df.index[-1]
p_now = close_df.iloc[-1]

expected_month = (month_start - pd.Timedelta(days=1)).to_period("M")
if signal_date.to_period("M") != expected_month:
    st.warning(
        f"آخر بيانات متاحة قبل بداية الشهر هي {signal_date:%Y-%m-%d}، "
        f"وليست من شهر {expected_month}. البيانات قد تكون ناقصة، لا تنفّذي قبل التأكد."
    )

# ---------------------------------------------------------------------------
# 3. الإعدادات
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("⚙️ الإعدادات")
    method = st.radio(
        "طريقة حساب الزخم",
        ["متوسط بسيط (الأصلي)", "متوسط موزون (13612W)"],
        index=1,
        help=(
            "المتوسط البسيط: عائد 12 شهر يسيطر لأن رقمه أكبر.\n\n"
            "الموزون (13612W): (12×شهر + 4×3 أشهر + 2×6 أشهر + 1×سنة) ÷ 19، "
            "يعطي الفترات الأقرب وزناً أكبر ويكون أسرع في الاستجابة وقت الأزمات."
        ),
    )
    fractional = st.checkbox("الوسيط يدعم الأسهم الكسرية", value=True)
    threshold_pct = st.number_input(
        "تجاهل الفروقات الأقل من (% من المحفظة)",
        min_value=0.0,
        max_value=50.0,
        value=5.0,
        step=0.5,
        format="%.1f",
    )
    commission = st.number_input(
        "عمولة الأمر الواحد عند الوسيط ($)",
        min_value=0.0,
        value=0.0,
        step=0.5,
        format="%.2f",
    )

weighted = "13612W" in method

# ---------------------------------------------------------------------------
# 4. حساب الزخم على تاريخ الإشارة
# ---------------------------------------------------------------------------
scores = {}
mom_rows = []
for t in MOM_TICKERS:
    s = signal_df[t]
    r = {k: float(s.iloc[-1] / s.iloc[-1 - lb] - 1.0) for k, lb in LOOKBACKS.items()}
    if weighted:
        score = (12 * r["1M"] + 4 * r["3M"] + 2 * r["6M"] + 1 * r["12M"]) / 19.0
    else:
        score = float(np.mean(list(r.values())))
    scores[t] = score
    mom_rows.append(
        {
            "Ticker": t,
            "Signal_Price$": float(p_signal[t]),
            "1M%": r["1M"] * 100,
            "3M%": r["3M"] * 100,
            "6M%": r["6M"] * 100,
            "12M%": r["12M"] * 100,
            "Score%": score * 100,
        }
    )

shy_score = scores[SAFE]
top2 = sorted(RISKY, key=lambda t: scores[t], reverse=True)[:2]

mom_weights = {t: 0.0 for t in MOM_TICKERS}
for t in top2:
    if scores[t] > shy_score:
        mom_weights[t] += 0.5
    else:
        mom_weights[SAFE] += 0.5

mom_df = pd.DataFrame(mom_rows)
mom_df["vs_SHY"] = mom_df.apply(
    lambda r: "BENCHMARK" if r["Ticker"] == SAFE else ("PASS" if r["Score%"] / 100 > shy_score else "FAIL"),
    axis=1,
)
mom_df["Weight_in_Mom%"] = mom_df["Ticker"].map(lambda t: mom_weights[t] * 100)
mom_df = mom_df.sort_values("Score%", ascending=False).reset_index(drop=True)

st.success(f"تاريخ الإشارة (آخر إغلاق لشهر مكتمل): {signal_date:%Y-%m-%d}")
st.caption(
    f"أسعار التنفيذ من: {price_date:%Y-%m-%d}. أثناء ساعات السوق الأمريكي "
    "قد يكون هذا سعراً لحظياً وليس إغلاقاً، فطابقيه مع سعر الوسيط قبل التنفيذ."
)

# ---------------------------------------------------------------------------
# 5. المحفظة الحالية (مع حفظ وتحميل)
# ---------------------------------------------------------------------------
st.subheader("1. محفظتك الحالية")

for t in ALL_TICKERS:
    st.session_state.setdefault(f"sh_{t}", 0.0)
st.session_state.setdefault("cash", 266.67)

uploaded = st.file_uploader("تحميل ملف محفظة محفوظ سابقاً (CSV)", type="csv")
if uploaded is not None:
    file_id = getattr(uploaded, "file_id", None) or f"{uploaded.name}-{uploaded.size}"
    if st.session_state.get("loaded_file_id") != file_id:
        try:
            saved = pd.read_csv(uploaded)
            saved_map = dict(zip(saved["Item"].astype(str), saved["Value"].astype(float)))
            for t in ALL_TICKERS:
                if t in saved_map:
                    st.session_state[f"sh_{t}"] = float(saved_map[t])
            if "CASH" in saved_map:
                st.session_state["cash"] = float(saved_map["CASH"])
            st.session_state["loaded_file_id"] = file_id
            st.success("تم تحميل المحفظة.")
        except Exception:
            st.error("صيغة الملف غير صحيحة. استخدمي ملفاً محفوظاً من هذه اللوحة.")

st.caption(
    "اكتبي المبلغ اللي تبين تستثمرينه في خانة الكاش، وجنب كل صندوق يطلع لك كم سهم تشترين أو تبيعين. "
    "بعد ما تنفذين: اكتبي عدد الأسهم اللي صارت عندك، وغيّري الكاش للمبلغ المتبقي فقط (أو صفر)، "
    "عشان المبلغ ما ينحسب مرتين."
)

cash = st.number_input(
    "المبلغ اللي تبين تستثمرينه / الكاش المتاح ($)",
    min_value=0.0,
    step=10.0,
    format="%.2f",
    key="cash",
)

shares = {}
def make_row():
    """صف من عمودين: خانة الإدخال على اليمين والمقترح جنبها."""
    try:
        return st.columns([3, 2], vertical_alignment="bottom")
    except TypeError:  # إصدارات Streamlit القديمة
        return st.columns([3, 2])


suggest_slots = {}
for t in ALL_TICKERS:
    c_in, c_sug = make_row()
    with c_in:
        shares[t] = float(
            st.number_input(
                f"أسهم {t} اللي عندك الآن",
                min_value=0.0,
                step=0.01,
                format="%.4f",
                key=f"sh_{t}",
            )
        )
    suggest_slots[t] = c_sug.empty()

save_df = pd.DataFrame(
    {"Item": ALL_TICKERS + ["CASH"], "Value": [shares[t] for t in ALL_TICKERS] + [cash]}
)
st.download_button(
    "💾 حفظ المحفظة كملف CSV",
    save_df.to_csv(index=False).encode("utf-8"),
    file_name=f"portfolio_{ny_now:%Y-%m-%d}.csv",
    mime="text/csv",
)

value = {t: shares[t] * float(p_now[t]) for t in ALL_TICKERS}
holdings_value = sum(value.values())
total = holdings_value + cash

if total <= 0:
    st.info("أدخلي الكاش أو عدد الأسهم اللي تملكينها عشان تطلع أوامر التنفيذ.")
    st.stop()

mom_value = sum(value[t] for t in MOM_TICKERS)
qv_value = sum(value[t] for t in QV)

c1, c2, c3 = st.columns(3)
c1.metric("قيمة المحفظة + الكاش", f"${total:,.2f}")
c2.metric("جيب الزخم الآن", f"{mom_value / total * 100:.1f}%")
c3.metric("جيب الجودة والقيمة الآن", f"{qv_value / total * 100:.1f}%")

# ---------------------------------------------------------------------------
# 6. وضع التنفيذ: موازنة كاملة (يناير أو بداية جديدة) أو تدوير شهري
# ---------------------------------------------------------------------------
auto_full = (ny_now.month == 1) or (holdings_value == 0)
full_rebalance = st.checkbox(
    "إعادة موازنة كاملة 70/30",
    value=auto_full,
    help="تتفعّل تلقائياً في يناير أو إذا ما عندك أسهم (بداية جديدة). في باقي الأشهر يُدوَّر جيب الزخم فقط.",
)

if full_rebalance:
    st.info("وضع الموازنة الكاملة: يرجّع الجيبين إلى 70% و30% من إجمالي المحفظة.")
    mom_budget = MOM_SHARE * total
    target_usd = {t: QV_EACH * total for t in QV}
else:
    st.info(
        "وضع الشهر العادي: يُدوَّر جيب الزخم داخل قيمته الحالية فقط، وجيب الجودة والقيمة ما يُباع منه شي. "
        "الكاش الجديد يتوزع 70% للزخم و15% لكل من QUAL وVLUE."
    )
    mom_budget = mom_value + MOM_SHARE * cash
    target_usd = {t: value[t] + QV_EACH * cash for t in QV}

for t in MOM_TICKERS:
    target_usd[t] = mom_budget * mom_weights[t]

# ---------------------------------------------------------------------------
# 7. أوامر التنفيذ
# ---------------------------------------------------------------------------
min_trade_usd = threshold_pct / 100.0 * total
exec_rows = []
for t in ALL_TICKERS:
    held = shares[t]
    tgt = target_usd[t]
    if tgt <= 0 and held <= 0:
        continue

    price = float(p_now[t])
    tgt_sh = tgt / price
    if not fractional:
        tgt_sh = float(np.floor(tgt_sh))
    diff_sh = tgt_sh - held
    diff_usd = diff_sh * price

    if tgt_sh <= 0 and held > 0:
        action = f"SELL ALL {held:.4f}"   # خروج كامل من أصل لم يعد مختاراً، مهما كان صغيراً
    elif abs(diff_usd) < min_trade_usd or abs(diff_sh) < 1e-9:
        action = "HOLD"
        diff_sh, diff_usd = 0.0, 0.0
    elif diff_sh > 0:
        action = f"BUY +{diff_sh:.4f}"
    else:
        action = f"SELL {diff_sh:.4f}"

    exec_rows.append(
        {
            "Ticker": t,
            "Bucket": "Quality/Value (30%)" if t in QV else "Momentum (70%)",
            "Target_$": tgt,
            "Price_$": price,
            "Target_Sh": tgt_sh,
            "Actual_Sh": held,
            "Diff_Sh": diff_sh,
            "Trade_$": diff_usd,
            "Action": action,
        }
    )

exec_df = pd.DataFrame(exec_rows)

# تعبئة المقترح جنب كل خانة إدخال
row_by_ticker = {r["Ticker"]: r for r in exec_rows}
for t in ALL_TICKERS:
    r = row_by_ticker.get(t)
    if r is None:
        suggest_slots[t].caption("المقترح: 0 — غير مختار هذا الشهر")
        continue
    act = r["Action"]
    if act.startswith("BUY"):
        line = f"🟢 اشتري {r['Diff_Sh']:.4f} سهم (≈ ${r['Trade_$']:,.2f})"
    elif act.startswith("SELL"):
        line = f"🔴 بيعي {abs(r['Diff_Sh']):.4f} سهم (≈ ${abs(r['Trade_$']):,.2f})"
    else:
        line = "⚪ لا شيء (HOLD)"
    suggest_slots[t].markdown(f"المقترح: **{r['Target_Sh']:.4f}** سهم  \n{line}")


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


st.subheader("2. أوامر التنفيذ")
st.caption(f"الفروقات الأقل من ${min_trade_usd:,.2f} تُتجاهل (HOLD). نفّذي أوامر البيع أولاً ثم الشراء.")

styled_exec = exec_df.style.map(style_action, subset=["Action"]).format(
    {
        "Target_$": "{:.2f}",
        "Price_$": "{:.2f}",
        "Target_Sh": "{:.4f}",
        "Actual_Sh": "{:.4f}",
        "Diff_Sh": "{:+.4f}",
        "Trade_$": "{:+.2f}",
    }
)
show_df(styled_exec)

# ملخص الكاش والعمولات
n_trades = int((exec_df["Action"] != "HOLD").sum())
cash_after = cash - float(exec_df["Trade_$"].sum())
fees = n_trades * commission

m1, m2, m3 = st.columns(3)
m1.metric("عدد الأوامر", n_trades)
m2.metric("الكاش المتبقي (تقريبي)", f"${cash_after:,.2f}")
m3.metric("العمولات المتوقعة", f"${fees:,.2f}", f"{fees / total * 100:.2f}% من المحفظة", delta_color="off")

if cash_after < -0.01:
    st.warning(
        "أوامر الشراء تحتاج كاش أكثر من المتاح (بسبب أوامر بيع صغيرة تم تجاهلها). "
        "قلّلي كمية آخر أمر شراء بقيمة العجز."
    )
if commission > 0 and fees / total > 0.01:
    st.warning("العمولات هذا الشهر تتجاوز 1% من المحفظة، وهذا يأكل جزءاً كبيراً من ميزة الزخم.")
if not fractional and (exec_df["Target_Sh"] == 0).any() and (exec_df["Target_$"] > 0).any():
    st.warning("بعض الأهداف أقل من سعر سهم واحد، فصارت 0 سهم. رأس المال لا يكفي لتطبيق النظام بأسهم كاملة.")

with st.expander("تفاصيل ترتيب الزخم (على تاريخ الإشارة)"):
    st.caption("الطريقة: " + method)
    styled_mom = mom_df.style.map(style_status, subset=["vs_SHY"]).format(
        {
            "Signal_Price$": "{:.2f}",
            "1M%": "{:.2f}",
            "3M%": "{:.2f}",
            "6M%": "{:.2f}",
            "12M%": "{:.2f}",
            "Score%": "{:.2f}",
            "Weight_in_Mom%": "{:.0f}",
        }
    )
    show_df(styled_mom)

# ---------------------------------------------------------------------------
# 8. دليل الجيوب وقواعد المراجعة
# ---------------------------------------------------------------------------
st.divider()
st.subheader("📌 دليل الجيوب وقواعد المراجعة")

st.markdown(
    """
    <div class="guide-card">
        <strong>جيب الزخم (70% — SPY / EFA / GLD / TLT مقابل SHY):</strong><br>
        الإشارة تُحسب دائماً على <strong>إغلاق آخر يوم تداول من الشهر المنتهي</strong>، مهما كان يوم فتح اللوحة.
        نفّذي في أول يوم تداول من الشهر الجديد. أفضل أصلين يأخذ كل واحد نصف الجيب، وأي أصل زخمه أقل من SHY يُستبدل بـ SHY.
    </div>
    <div class="guide-card guide-card-qv">
        <strong>جيب الجودة والقيمة (30% — QUAL وVLUE):</strong><br>
        لا يُباع منه شي خلال السنة، ويُضاف له فقط 30% من أي كاش جديد.
        إعادة موازنة الجيبين إلى 70% و30% تتم <strong>مرة واحدة في يناير</strong> (الوضع يتفعّل تلقائياً).
    </div>
    <div class="guide-card guide-card-rule">
        <strong>قاعدة الانضباط:</strong><br>
        تجاهلي أخبار وضجيج وسط الشهر؛ اللوحة تعرض نفس الإشارة طوال الشهر، ولا تتغير إلا بإغلاق الشهر التالي.
        احفظي ملف المحفظة بعد كل تنفيذ عشان ما تعيدين الإدخال.
    </div>
    """,
    unsafe_allow_html=True,
)
