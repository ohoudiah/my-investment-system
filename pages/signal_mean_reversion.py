import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import altair as alt

st.set_page_config(page_title="إشارة المضاربة اليومية", page_icon="🎯", layout="centered")

st.markdown(
    """
    <style>
    .stApp { direction: rtl; text-align: right; }
    .vega-embed { direction: ltr; }
    .sig {
        border-radius: 12px;
        padding: 18px 20px;
        margin: 8px 0 16px 0;
        font-size: 1.25rem;
        font-weight: 700;
        line-height: 1.8;
    }
    .sig small { font-size: 0.95rem; font-weight: 400; display: block; }
    .sig-buy  { background: #d4edda; color: #155724; border-right: 6px solid #28a745; }
    .sig-sell { background: #f8d7da; color: #721c24; border-right: 6px solid #dc3545; }
    .sig-hold { background: #e2e8f0; color: #2d3748; border-right: 6px solid #718096; }
    .rule-card {
        background-color: #f8f9fa;
        border-right: 4px solid #2b6cb0;
        border-radius: 8px;
        padding: 12px 16px;
        margin-bottom: 10px;
        color: #1a202c;
        line-height: 1.8;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("🎯 إشارة المضاربة اليومية")
st.caption("استراتيجية الارتداد القصير بنفس قواعد الاختبار التاريخي. الإشارة تُحسب على آخر إغلاق مكتمل.")

# القواعد ثابتة عن قصد: نفس القيم المنشورة اللي اختبرناها
RSI_ENTRY = 10
TREND_LEN = 200
EXIT_LEN = 5
TZ_NY = "America/New_York"
TZ_RUH = "Asia/Riyadh"

# ---------------------------------------------------------------------------
# حالة الصفقة (تنحفظ في رابط الصفحة)
# ---------------------------------------------------------------------------
qp = st.query_params
ticker = st.selectbox(
    "الرمز",
    ["SPY", "QQQ", "IWM", "DIA"],
    index=["SPY", "QQQ", "IWM", "DIA"].index(qp.get("t", "SPY")) if qp.get("t", "SPY") in ["SPY", "QQQ", "IWM", "DIA"] else 0,
    help="ابدئي بـ SPY: كان الأفضل في الاختبار وفرق سعره أصغر.",
)

in_trade = st.toggle("أنا داخل صفقة الحين", value=qp.get("in", "0") == "1")
entry_px, entry_date, entry_sh = None, None, None
if in_trade:
    c1, c2 = st.columns(2)
    with c1:
        entry_px = st.number_input(
            "سعر الشراء ($)", min_value=0.0, value=float(qp.get("px", 0) or 0), step=0.01, format="%.2f"
        )
    with c2:
        try:
            default_date = pd.Timestamp(qp.get("d")).date() if qp.get("d") else pd.Timestamp.now(tz=TZ_RUH).date()
        except Exception:
            default_date = pd.Timestamp.now(tz=TZ_RUH).date()
        entry_date = st.date_input("تاريخ الشراء", value=default_date)
    entry_sh = st.number_input(
        "عدد الأسهم", min_value=0.0, value=float(qp.get("sh", 0) or 0), step=0.0001, format="%.4f"
    )

# حفظ الحالة في الرابط عشان ما تعيدين الإدخال
new_qp = {"t": ticker, "in": "1" if in_trade else "0"}
if in_trade:
    new_qp.update({"px": f"{entry_px:.2f}", "d": str(entry_date), "sh": f"{entry_sh:.4f}"})
if dict(qp) != new_qp:
    st.query_params.clear()
    st.query_params.update(new_qp)
st.caption("حالتك تنحفظ في رابط الصفحة. احفظي الرابط في المفضلة بعد ما تدخلين صفقة.")

# ---------------------------------------------------------------------------
# البيانات
# ---------------------------------------------------------------------------
@st.cache_data(ttl=900)
def fetch(t):
    df = yf.download(t, period="2y", interval="1d", auto_adjust=True, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df[["Open", "Close"]].dropna().copy()
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    return df


try:
    raw = fetch(ticker)
except Exception as e:
    st.error(f"تعذّر سحب البيانات من Yahoo Finance: {e}")
    st.stop()

if len(raw) < TREND_LEN + 10:
    st.error("البيانات غير كافية.")
    st.stop()

# استبعاد شمعة اليوم إذا السوق لسا مفتوح (الإشارة على الإغلاق المكتمل فقط)
ny_now = pd.Timestamp.now(tz=TZ_NY)
df = raw.copy()
last_day = df.index[-1].date()
market_closed_today = ny_now.hour > 16 or (ny_now.hour == 16 and ny_now.minute >= 15)
if last_day == ny_now.date() and not market_closed_today:
    df = df.iloc[:-1]
    st.info("السوق الأمريكي مفتوح الحين. الإشارة محسوبة على إغلاق أمس، وسعر اليوم ما دخل في الحساب.")


def rsi(close, n=2):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


df["RSI2"] = rsi(df["Close"])
df["SMA200"] = df["Close"].rolling(TREND_LEN).mean()
df["SMA5"] = df["Close"].rolling(EXIT_LEN).mean()

last = df.iloc[-1]
sig_date = df.index[-1]
close = float(last["Close"])
r2 = float(last["RSI2"])
sma200 = float(last["SMA200"])
sma5 = float(last["SMA5"])
uptrend = close > sma200

# موعد التنفيذ: افتتاح يوم التداول التالي (9:30 نيويورك) بتوقيت الرياض
next_day = (pd.Timestamp(sig_date) + pd.offsets.BDay(1)).normalize()
open_ny = pd.Timestamp(next_day.date()).tz_localize(TZ_NY) + pd.Timedelta(hours=9, minutes=30)
open_ruh = open_ny.tz_convert(TZ_RUH)
exec_txt = f"{open_ruh:%A %d-%m-%Y} الساعة {open_ruh:%I:%M %p} بتوقيت الرياض"
exec_txt = (
    exec_txt.replace("Monday", "الاثنين").replace("Tuesday", "الثلاثاء").replace("Wednesday", "الأربعاء")
    .replace("Thursday", "الخميس").replace("Friday", "الجمعة").replace("AM", "ص").replace("PM", "م")
)

# ---------------------------------------------------------------------------
# الإشارة
# ---------------------------------------------------------------------------
st.subheader(f"إشارة {ticker} على إغلاق {sig_date:%Y-%m-%d}")

if not in_trade:
    if uptrend and r2 < RSI_ENTRY:
        st.markdown(
            f'<div class="sig sig-buy">🟢 اشتري {ticker} مع الافتتاح'
            f"<small>التنفيذ: {exec_txt}. اكتبي سعر الشراء الفعلي فوق بعد التنفيذ.</small></div>",
            unsafe_allow_html=True,
        )
    else:
        why = []
        if not uptrend:
            why.append(f"السعر ({close:.2f}) تحت متوسط 200 يوم ({sma200:.2f})، يعني الاتجاه العام مو صاعد")
        if r2 >= RSI_ENTRY:
            why.append(f"RSI(2) = {r2:.1f}، والشراء يحتاج أقل من {RSI_ENTRY}")
        st.markdown(
            '<div class="sig sig-hold">⚪ لا شيء، انتظري'
            f"<small>{' · '.join(why)}</small></div>",
            unsafe_allow_html=True,
        )
else:
    if close > sma5:
        st.markdown(
            f'<div class="sig sig-sell">🔴 بيعي {ticker} مع الافتتاح'
            f"<small>الإغلاق ({close:.2f}) فوق متوسط 5 أيام ({sma5:.2f}). التنفيذ: {exec_txt}.</small></div>",
            unsafe_allow_html=True,
        )
    else:
        exit_level = float(df["Close"].iloc[-4:].mean())
        st.markdown(
            '<div class="sig sig-hold">⚪ اثبتي، لا تبيعين'
            f"<small>الإغلاق ({close:.2f}) لسا تحت متوسط 5 أيام ({sma5:.2f}). "
            f"إشارة البيع تطلع إذا أغلق اليوم الجاي فوق {exit_level:.2f} تقريباً.</small></div>",
            unsafe_allow_html=True,
        )

    if entry_px and entry_px > 0:
        pnl_pct = (close / entry_px - 1) * 100
        held = int(np.busday_count(pd.Timestamp(entry_date).date(), (pd.Timestamp(sig_date) + pd.Timedelta(days=1)).date()))
        m1, m2, m3 = st.columns(3)
        m1.metric("الربح/الخسارة على الإغلاق", f"{pnl_pct:+.2f}%")
        m2.metric("بالدولار", f"${(close - entry_px) * (entry_sh or 0):+,.2f}")
        m3.metric("أيام التداول في الصفقة", held)
        if held >= 10:
            st.warning("الصفقة طولت أكثر من المعتاد (المتوسط 3–4 أيام). القواعد ما فيها حد زمني، بس انتبهي.")
    else:
        st.caption("اكتبي سعر الشراء فوق عشان يطلع لك الربح أو الخسارة.")

c1, c2, c3 = st.columns(3)
c1.metric("RSI(2)", f"{r2:.1f}", help=f"الشراء يحتاج أقل من {RSI_ENTRY}")
c2.metric("الإغلاق مقابل متوسط 200", f"{(close / sma200 - 1) * 100:+.1f}%", help="لازم يكون موجب للشراء")
c3.metric("متوسط 5 أيام", f"{sma5:.2f}", help="البيع لما يغلق السعر فوقه")

# ---------------------------------------------------------------------------
# سجل الإشارات (نفس القواعد على آخر سنة)
# ---------------------------------------------------------------------------
st.subheader("سجل الصفقات حسب القواعد (آخر سنة)")

o = raw.loc[df.index, "Open"].values
cl = df["Close"].values
rr = df["RSI2"].values
s200 = df["SMA200"].values
s5 = df["SMA5"].values
dates = df.index
start = max(TREND_LEN, len(df) - 260)

trades, pos, pend_in, pend_out, e_px, e_dt = [], False, False, False, 0.0, None
buy_marks, sell_marks = [], []
for i in range(start, len(df)):
    if pend_out and pos:
        trades.append({"دخول": e_dt, "خروج": dates[i], "العائد %": (o[i] / e_px - 1) * 100})
        sell_marks.append((dates[i], o[i]))
        pos, pend_out = False, False
    if pend_in and not pos:
        pos, pend_in, e_px, e_dt = True, False, o[i], dates[i]
        buy_marks.append((dates[i], o[i]))
    if pos:
        if cl[i] > s5[i]:
            pend_out = True
    elif cl[i] > s200[i] and rr[i] < RSI_ENTRY:
        pend_in = True

if trades:
    tr = pd.DataFrame(trades)
    wins = (tr["العائد %"] > 0).mean() * 100
    total = (np.prod(1 + tr["العائد %"] / 100) - 1) * 100
    st.caption(f"{len(tr)} صفقة مكتملة · نسبة الربح {wins:.0f}% · العائد المركب {total:+.2f}% (بدون تكاليف)")
    show = tr.tail(12).iloc[::-1].copy()
    show["دخول"] = show["دخول"].dt.strftime("%Y-%m-%d")
    show["خروج"] = show["خروج"].dt.strftime("%Y-%m-%d")
    try:
        st.dataframe(show.style.format({"العائد %": "{:+.2f}"}), width="stretch", hide_index=True)
    except Exception:
        st.dataframe(show.style.format({"العائد %": "{:+.2f}"}), use_container_width=True, hide_index=True)
else:
    st.caption("ما فيه صفقات مكتملة في آخر سنة.")
if pos:
    st.caption(f"حسب القواعد، فيه صفقة مفتوحة من {e_dt:%Y-%m-%d} بسعر {e_px:.2f}.")

# رسم آخر 6 أشهر
view = df.iloc[-130:]
plot = pd.DataFrame(
    {"Date": view.index, "السعر": view["Close"].values, "متوسط 200": view["SMA200"].values}
).melt("Date", var_name="Series", value_name="Y")
marks = pd.DataFrame(
    [{"Date": d, "Y": p, "Type": "شراء"} for d, p in buy_marks]
    + [{"Date": d, "Y": p, "Type": "بيع"} for d, p in sell_marks]
)
base = alt.Chart(plot).mark_line(strokeWidth=2).encode(
    x=alt.X("Date:T", title=None, axis=alt.Axis(grid=False)),
    y=alt.Y("Y:Q", title="$", scale=alt.Scale(zero=False), axis=alt.Axis(gridOpacity=0.3)),
    color=alt.Color(
        "Series:N",
        scale=alt.Scale(domain=["السعر", "متوسط 200"], range=["#257de0", "#9c9c9c"]),
        legend=alt.Legend(orient="top", title=None),
    ),
    tooltip=[alt.Tooltip("Date:T", title="التاريخ"), alt.Tooltip("Series:N", title=""), alt.Tooltip("Y:Q", format=".2f")],
)
chart = base
if not marks.empty:
    marks = marks[marks["Date"] >= view.index[0]]
    if not marks.empty:
        pts = alt.Chart(marks).mark_point(size=90, filled=True).encode(
            x="Date:T",
            y="Y:Q",
            shape=alt.Shape("Type:N", scale=alt.Scale(domain=["شراء", "بيع"], range=["triangle-up", "triangle-down"]), legend=alt.Legend(orient="top", title=None)),
            color=alt.value("#2d3748"),
            tooltip=[alt.Tooltip("Date:T", title="التاريخ"), alt.Tooltip("Type:N", title=""), alt.Tooltip("Y:Q", format=".2f")],
        )
        chart = base + pts
try:
    st.altair_chart(chart.properties(height=320), width="stretch")
except Exception:
    st.altair_chart(chart.properties(height=320), use_container_width=True)

# ---------------------------------------------------------------------------
# القواعد
# ---------------------------------------------------------------------------
st.divider()
st.markdown(
    f"""
    <div class="rule-card">
    <strong>القواعد (ثابتة، نفس الاختبار التاريخي):</strong><br>
    1. شراء: الإغلاق فوق متوسط {TREND_LEN} يوم <strong>و</strong> RSI(2) أقل من {RSI_ENTRY} ← اشتري مع افتتاح اليوم التالي.<br>
    2. بيع: الإغلاق فوق متوسط {EXIT_LEN} أيام ← بيعي مع افتتاح اليوم التالي.<br>
    3. صفقة وحدة بس في نفس الوقت، وبمبلغ المضاربة فقط.<br>
    4. لا تعدّلين القواعد عشان صفقة وحدة، ولا تشترين زيادة إذا نزل السعر بعد الدخول.
    </div>
    <div class="rule-card">
    <strong>تنبيه:</strong> الإجازات الأمريكية ما تنحسب في موعد التنفيذ، فإذا كان اليوم التالي إجازة نفذي في أول يوم تداول بعده.
    والأسعار من Yahoo Finance، فطابقيها مع عوائد قبل التنفيذ.
    </div>
    """,
    unsafe_allow_html=True,
)
