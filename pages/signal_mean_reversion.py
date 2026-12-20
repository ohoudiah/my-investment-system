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
    [data-testid="stMetricValue"] { direction: ltr; text-align: right; }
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
st.caption("استراتيجية الارتداد القصير على قائمة مختبرة. الإشارة تُحسب على آخر إغلاق مكتمل.")

# القائمة: الرموز اللي نجحت في الاختبار التاريخي (معامل ربح فوق 1.3 وإيجابية بعد 2010)
WATCHLIST = ["SPY", "GLD", "QUAL", "VLUE"]
# القواعد ثابتة عن قصد: نفس القيم المنشورة اللي اختبرناها
RSI_ENTRY = 10
TREND_LEN = 200
EXIT_LEN = 5
TZ_NY = "America/New_York"
TZ_RUH = "Asia/Riyadh"


def show_df(data):
    try:
        st.dataframe(data, width="stretch", hide_index=True)
    except Exception:
        st.dataframe(data, use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# حالة الصفقة (تنحفظ في رابط الصفحة)
# ---------------------------------------------------------------------------
qp = st.query_params
in_trade = st.toggle("أنا داخل صفقة الحين", value=qp.get("in", "0") == "1")
held_t, entry_px, entry_date, entry_sh = None, None, None, None
if in_trade:
    q_t = qp.get("t", WATCHLIST[0])
    held_t = st.selectbox(
        "الصندوق اللي اشتريتيه", WATCHLIST, index=WATCHLIST.index(q_t) if q_t in WATCHLIST else 0
    )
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

new_qp = {"in": "1" if in_trade else "0"}
if in_trade:
    new_qp.update({"t": held_t, "px": f"{entry_px:.2f}", "d": str(entry_date), "sh": f"{entry_sh:.4f}"})
if dict(qp) != new_qp:
    st.query_params.clear()
    st.query_params.update(new_qp)
st.caption("حالتك تنحفظ في رابط الصفحة. احفظي الرابط في المفضلة بعد ما تدخلين صفقة.")

# ---------------------------------------------------------------------------
# البيانات
# ---------------------------------------------------------------------------
@st.cache_data(ttl=900)
def fetch(tickers):
    raw = yf.download(
        list(tickers), period="2y", interval="1d", group_by="ticker",
        auto_adjust=True, progress=False, threads=True,
    )
    out = {}
    for t in tickers:
        try:
            df = raw[t][["Open", "Close"]].dropna().copy()
        except Exception:
            continue
        if df.index.tz is not None:
            df.index = df.index.tz_localize(None)
        out[t] = df
    return out


try:
    data = fetch(tuple(WATCHLIST))
except Exception as e:
    st.error(f"تعذّر سحب البيانات من Yahoo Finance: {e}")
    st.stop()

missing = [t for t in WATCHLIST if t not in data or len(data[t]) < TREND_LEN + 10]
if missing:
    st.warning("ما قدرت أجيب بيانات كافية لـ: " + "، ".join(missing))
tickers = [t for t in WATCHLIST if t not in missing]
if not tickers:
    st.stop()


def rsi(close, n=2):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


# استبعاد شمعة اليوم إذا السوق لسا مفتوح (الإشارة على الإغلاق المكتمل فقط)
ny_now = pd.Timestamp.now(tz=TZ_NY)
market_closed_today = ny_now.hour > 16 or (ny_now.hour == 16 and ny_now.minute >= 15)
dropped_live = False
ind = {}
for t in tickers:
    df = data[t].copy()
    if df.index[-1].date() == ny_now.date() and not market_closed_today:
        df = df.iloc[:-1]
        dropped_live = True
    df["RSI2"] = rsi(df["Close"])
    df["SMA200"] = df["Close"].rolling(TREND_LEN).mean()
    df["SMA5"] = df["Close"].rolling(EXIT_LEN).mean()
    ind[t] = df
if dropped_live:
    st.info("السوق الأمريكي مفتوح الحين. الإشارة محسوبة على إغلاق أمس، وسعر اليوم ما دخل في الحساب.")

sig_date = max(ind[t].index[-1] for t in tickers)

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
# فحص القائمة
# ---------------------------------------------------------------------------
rows = []
for t in tickers:
    last = ind[t].iloc[-1]
    c, r2, s200, s5 = float(last["Close"]), float(last["RSI2"]), float(last["SMA200"]), float(last["SMA5"])
    up = c > s200
    buy = up and r2 < RSI_ENTRY
    if buy:
        status = "🟢 إشارة شراء"
    elif not up:
        status = "⚪ تحت متوسط 200"
    else:
        status = "⚪ RSI مرتفع"
    rows.append(
        {"الرمز": t, "الإغلاق": c, "RSI(2)": r2, "مقابل متوسط 200 %": (c / s200 - 1) * 100,
         "متوسط 5": s5, "الحالة": status, "_buy": buy}
    )
scan = pd.DataFrame(rows)
buys = scan[scan["_buy"]].sort_values("RSI(2)")

st.subheader(f"الإشارة على إغلاق {sig_date:%Y-%m-%d}")

if not in_trade:
    if not buys.empty:
        pick = buys.iloc[0]["الرمز"]
        others = list(buys["الرمز"].iloc[1:])
        extra = f" فيه إشارات ثانية ({'، '.join(others)})، بس القاعدة صفقة وحدة: اخترنا الأكثر نزولاً." if others else ""
        st.markdown(
            f'<div class="sig sig-buy">🟢 اشتري {pick} مع الافتتاح'
            f"<small>التنفيذ: {exec_txt}.{extra} بعد التنفيذ فعّلي «أنا داخل صفقة» واكتبي السعر.</small></div>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            '<div class="sig sig-hold">⚪ لا شيء، انتظري'
            "<small>ولا صندوق في القائمة عليه إشارة شراء اليوم.</small></div>",
            unsafe_allow_html=True,
        )
else:
    if held_t not in ind:
        st.error(f"ما فيه بيانات لـ {held_t} اليوم.")
    else:
        hl = ind[held_t].iloc[-1]
        c, s5 = float(hl["Close"]), float(hl["SMA5"])
        if c > s5:
            st.markdown(
                f'<div class="sig sig-sell">🔴 بيعي {held_t} مع الافتتاح'
                f"<small>الإغلاق ({c:.2f}) فوق متوسط 5 أيام ({s5:.2f}). التنفيذ: {exec_txt}.</small></div>",
                unsafe_allow_html=True,
            )
        else:
            exit_level = float(ind[held_t]["Close"].iloc[-4:].mean())
            st.markdown(
                f'<div class="sig sig-hold">⚪ اثبتي على {held_t}، لا تبيعين'
                f"<small>الإغلاق ({c:.2f}) لسا تحت متوسط 5 أيام ({s5:.2f}). "
                f"إشارة البيع تطلع إذا أغلق اليوم الجاي فوق {exit_level:.2f} تقريباً.</small></div>",
                unsafe_allow_html=True,
            )
        if entry_px and entry_px > 0:
            pnl_pct = (c / entry_px - 1) * 100
            held_days = int(np.busday_count(pd.Timestamp(entry_date).date(),
                                             (pd.Timestamp(ind[held_t].index[-1]) + pd.Timedelta(days=1)).date()))
            m1, m2, m3 = st.columns(3)
            m1.metric("الربح/الخسارة على الإغلاق", f"{pnl_pct:+.2f}%")
            m2.metric("بالدولار", f"{(c - entry_px) * (entry_sh or 0):+,.2f}$")
            m3.metric("أيام التداول في الصفقة", held_days)
            if held_days >= 10:
                st.warning("الصفقة طولت أكثر من المعتاد (المتوسط 3–4 أيام). القواعد ما فيها حد زمني، بس انتبهي.")
        else:
            st.caption("اكتبي سعر الشراء فوق عشان يطلع لك الربح أو الخسارة.")
        if not buys.empty:
            st.caption("فيه إشارات شراء على: " + "، ".join(buys["الرمز"]) + " — تجاهليها لين تطلعين من صفقتك الحالية.")

st.markdown("**حالة القائمة**")
show_df(
    scan.drop(columns=["_buy"]).style.format(
        {"الإغلاق": "{:.2f}", "RSI(2)": "{:.1f}", "مقابل متوسط 200 %": "{:+.1f}", "متوسط 5": "{:.2f}"}
    )
)
st.caption(f"الشراء يحتاج: الإغلاق فوق متوسط 200 (رقم موجب) و RSI(2) أقل من {RSI_ENTRY}.")

# ---------------------------------------------------------------------------
# سجل الصفقات حسب القواعد على القائمة كاملة (آخر سنة، صفقة وحدة في نفس الوقت)
# ---------------------------------------------------------------------------
st.subheader("سجل الصفقات حسب القواعد (آخر سنة)")

all_dates = sorted(set().union(*[set(ind[t].index) for t in tickers]))
all_dates = [d for d in all_dates if d >= all_dates[-1] - pd.Timedelta(days=365)]
trades, pos_t, e_px, e_dt = [], None, 0.0, None
pend_in, pend_out = None, False
for d in all_dates:
    # تنفيذ الأوامر المعلقة على الافتتاح
    if pend_out and pos_t and d in ind[pos_t].index:
        px = float(data[pos_t].loc[d, "Open"])
        trades.append({"الرمز": pos_t, "دخول": e_dt, "خروج": d, "العائد %": (px / e_px - 1) * 100})
        pos_t, pend_out = None, False
    if pend_in and pos_t is None and d in ind[pend_in].index:
        pos_t, e_px, e_dt = pend_in, float(data[pend_in].loc[d, "Open"]), d
        pend_in = None
    # تقييم الإشارات على الإغلاق
    if pos_t:
        if d in ind[pos_t].index:
            row = ind[pos_t].loc[d]
            if row["Close"] > row["SMA5"]:
                pend_out = True
    else:
        cands = []
        for t in tickers:
            if d in ind[t].index:
                row = ind[t].loc[d]
                if row["Close"] > row["SMA200"] and row["RSI2"] < RSI_ENTRY:
                    cands.append((row["RSI2"], t))
        pend_in = min(cands)[1] if cands else None

if trades:
    tr = pd.DataFrame(trades)
    wins = (tr["العائد %"] > 0).mean() * 100
    total = (np.prod(1 + tr["العائد %"] / 100) - 1) * 100
    st.caption(f"{len(tr)} صفقة مكتملة · نسبة الربح {wins:.0f}% · العائد المركب {total:+.2f}% (بدون تكاليف)")
    show = tr.tail(15).iloc[::-1].copy()
    show["دخول"] = show["دخول"].dt.strftime("%Y-%m-%d")
    show["خروج"] = show["خروج"].dt.strftime("%Y-%m-%d")
    show_df(show.style.format({"العائد %": "{:+.2f}"}))
else:
    st.caption("ما فيه صفقات مكتملة في آخر سنة.")
if pos_t:
    st.caption(f"حسب القواعد، فيه صفقة مفتوحة على {pos_t} من {e_dt:%Y-%m-%d} بسعر {e_px:.2f}.")

# ---------------------------------------------------------------------------
# رسم صندوق واحد
# ---------------------------------------------------------------------------
chart_t = st.selectbox("رسم آخر 6 أشهر لـ", tickers, index=tickers.index(held_t) if held_t in tickers else 0)
view = ind[chart_t].iloc[-130:]
plot = pd.DataFrame(
    {"Date": view.index, "السعر": view["Close"].values, "متوسط 200": view["SMA200"].values}
).melt("Date", var_name="Series", value_name="Y")
chart = alt.Chart(plot).mark_line(strokeWidth=2).encode(
    x=alt.X("Date:T", title=None, axis=alt.Axis(grid=False)),
    y=alt.Y("Y:Q", title="$", scale=alt.Scale(zero=False), axis=alt.Axis(gridOpacity=0.3)),
    color=alt.Color(
        "Series:N",
        scale=alt.Scale(domain=["السعر", "متوسط 200"], range=["#257de0", "#9c9c9c"]),
        legend=alt.Legend(orient="top", title=None),
    ),
    tooltip=[alt.Tooltip("Date:T", title="التاريخ"), alt.Tooltip("Series:N", title=""), alt.Tooltip("Y:Q", format=".2f")],
)
if trades:
    mk = pd.DataFrame(
        [{"Date": r["دخول"], "Type": "شراء"} for r in trades if r["الرمز"] == chart_t]
        + [{"Date": r["خروج"], "Type": "بيع"} for r in trades if r["الرمز"] == chart_t]
    )
    if not mk.empty:
        mk = mk[mk["Date"] >= view.index[0]]
        mk["Y"] = [float(data[chart_t].loc[d, "Open"]) for d in mk["Date"]]
        if not mk.empty:
            pts = alt.Chart(mk).mark_point(size=90, filled=True).encode(
                x="Date:T", y="Y:Q",
                shape=alt.Shape("Type:N", scale=alt.Scale(domain=["شراء", "بيع"], range=["triangle-up", "triangle-down"]),
                                legend=alt.Legend(orient="top", title=None)),
                color=alt.value("#2d3748"),
                tooltip=[alt.Tooltip("Date:T", title="التاريخ"), alt.Tooltip("Type:N", title=""), alt.Tooltip("Y:Q", format=".2f")],
            )
            chart = chart + pts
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
    2. إذا فيه أكثر من إشارة بنفس اليوم: خذي صاحب أقل RSI (الأكثر نزولاً).<br>
    3. بيع: الإغلاق فوق متوسط {EXIT_LEN} أيام ← بيعي مع افتتاح اليوم التالي.<br>
    4. صفقة وحدة بس في نفس الوقت، وبمبلغ المضاربة فقط، منفصل عن النظام الشهري.<br>
    5. لا تعدّلين القواعد عشان صفقة وحدة، ولا تشترين زيادة إذا نزل السعر بعد الدخول.
    </div>
    <div class="rule-card">
    <strong>تنبيه:</strong> الإجازات الأمريكية ما تنحسب في موعد التنفيذ، فإذا كان اليوم التالي إجازة نفذي في أول يوم تداول بعده.
    والأسعار من Yahoo Finance، فطابقيها مع عوائد قبل التنفيذ. QUAL و VLUE تاريخها من 2014 بس، فاختبارها أقصر.
    </div>
    """,
    unsafe_allow_html=True,
)
