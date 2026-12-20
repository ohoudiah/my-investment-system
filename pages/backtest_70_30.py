import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import altair as alt

st.set_page_config(page_title="Backtest Hybrid 70/30", page_icon="🧪", layout="wide")

st.markdown(
    """
    <style>
    .stApp { direction: rtl; text-align: right; }
    .vega-embed { direction: ltr; }
    .note-card {
        background-color: #f8f9fa;
        border-right: 4px solid #b7791f;
        border-radius: 8px;
        padding: 12px 16px;
        margin-bottom: 10px;
        color: #1a202c;
        line-height: 1.7;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("🧪 الاختبار التاريخي لنظام Hybrid 70/30")
st.caption("نفس قواعد لوحة الإشارة الشهرية، مطبّقة على التاريخ يوماً بيوم.")

# ---------------------------------------------------------------------------
# الثوابت
# ---------------------------------------------------------------------------
RISKY = ["SPY", "EFA", "GLD", "TLT"]
SAFE = "SHY"
QV = ["QUAL", "VLUE"]
MOM_TICKERS = RISKY + [SAFE]
ALL_TICKERS = MOM_TICKERS + QV
PROXIES = {"QUAL": "SPY", "VLUE": "IVE"}  # بدائل قبل إطلاق الصندوقين في 2013
MOM_SHARE, QV_EACH = 0.70, 0.15
LOOKBACKS = {"1M": 21, "3M": 63, "6M": 126, "12M": 252}

S_STRAT = "النظام (Hybrid 70/30)"
S_SPY = "SPY شراء واحتفاظ"
S_STATIC = "خليط ثابت بدون زخم"
SERIES = [S_STRAT, S_SPY, S_STATIC]
COLORS = alt.Scale(domain=SERIES, range=["#257de0", "#f47230", "#00b894"])


def show_df(data):
    try:
        st.dataframe(data, width="stretch", hide_index=True)
    except Exception:
        st.dataframe(data, use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# البيانات
# ---------------------------------------------------------------------------
@st.cache_data(ttl=6 * 3600)
def fetch_all(tickers):
    raw = yf.download(
        list(tickers),
        period="max",
        interval="1d",
        group_by="ticker",
        auto_adjust=True,
        progress=False,
        threads=True,
    )
    out = {}
    for t in tickers:
        s = raw[t]["Close"].dropna().copy()
        if s.index.tz is not None:
            s.index = s.index.tz_localize(None)
        out[t] = s
    return pd.DataFrame(out).sort_index()


def splice(real, proxy):
    """قبل تاريخ إطلاق الصندوق الحقيقي نستخدم عوائد البديل، وبعده عوائد الصندوق نفسه."""
    first = real.first_valid_index()
    r = proxy.pct_change()
    r_real = real.pct_change()
    r.loc[r.index > first] = r_real.loc[r.index > first]
    r = r.loc[proxy.first_valid_index():]
    return (1 + r.fillna(0)).cumprod() * 100


# ---------------------------------------------------------------------------
# الإعدادات
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("⚙️ إعدادات الاختبار")
    method = st.radio("طريقة حساب الزخم", ["متوسط بسيط (الأصلي)", "متوسط سنوي موزون (13612W)"])
    use_proxies = st.checkbox(
        "استخدام بدائل قبل 2013 (يغطي 2008)",
        value=True,
        help="QUAL وVLUE بدأت في 2013. قبلها نستخدم SPY بدل QUAL وIVE (S&P 500 Value) بدل VLUE.",
    )
    start_year = st.number_input("سنة البداية", min_value=2000, max_value=2026, value=2000, step=1)
    initial = st.number_input("رأس المال الأولي ($)", min_value=10.0, value=266.67, step=10.0, format="%.2f")
    deposit = st.number_input("إيداع شهري ($)", min_value=0.0, value=0.0, step=10.0, format="%.2f")
    threshold_pct = st.number_input("تجاهل الفروقات الأقل من (% من المحفظة)", 0.0, 50.0, 5.0, 0.5, format="%.1f")
    cost_pct = st.number_input(
        "تكلفة التداول (% من قيمة الصفقة)",
        0.0, 5.0, 0.10, 0.05, format="%.2f",
        help="فرق سعر العرض والطلب + أي عمولة نسبية.",
    )
    fixed_fee = st.number_input("عمولة ثابتة لكل أمر ($)", 0.0, 50.0, 0.0, 0.5, format="%.2f")
    run = st.button("▶️ شغّلي الاختبار", type="primary")

weighted = method.startswith("متوسط سنوي")

if not run and "bt_ran" not in st.session_state:
    st.info("اضبطي الإعدادات من الشريط الجانبي واضغطي «شغّلي الاختبار».")
    st.stop()
st.session_state["bt_ran"] = True

try:
    raw = fetch_all(tuple(ALL_TICKERS + ["IVE"]))
except Exception as e:
    st.error(f"تعذّر سحب البيانات من Yahoo Finance: {e}")
    st.stop()

prices = raw[ALL_TICKERS].copy()
if use_proxies:
    for t, p in PROXIES.items():
        prices[t] = splice(raw[t], raw[p])
prices = prices.dropna().sort_index()

if len(prices) < 300:
    st.error("البيانات غير كافية.")
    st.stop()


# ---------------------------------------------------------------------------
# محرك المحاكاة
# ---------------------------------------------------------------------------
def momentum_weights(p, k):
    """أوزان جيب الزخم على إغلاق اليوم k (نفس منطق اللوحة)."""
    scores = {}
    for j, t in enumerate(MOM_TICKERS):
        col = p[:, j]
        r = {name: col[k] / col[k - lb] - 1.0 for name, lb in LOOKBACKS.items()}
        if weighted:
            scores[t] = (12 * r["1M"] + 4 * r["3M"] + 2 * r["6M"] + r["12M"]) / 4.0
        else:
            scores[t] = float(np.mean(list(r.values())))
    w = {t: 0.0 for t in MOM_TICKERS}
    for t in sorted(RISKY, key=lambda x: scores[x], reverse=True)[:2]:
        if scores[t] > scores[SAFE]:
            w[t] += 0.5
        else:
            w[SAFE] += 0.5
    return w


def simulate(prices, kind):
    """kind = 'strategy' أو 'static'. يرجّع NAV يومي ومعلومات الصفقات."""
    p = prices[ALL_TICKERS].values
    dates = prices.index
    month = dates.to_period("M")
    is_month_end = np.append(month[:-1] != month[1:], False)  # الشهر الأخير غير مكتمل

    start_ts = pd.Timestamp(int(start_year), 1, 1)
    max_lb = max(LOOKBACKS.values())
    exec_days = [
        k + 1 for k in range(max_lb, len(dates) - 1)
        if is_month_end[k] and dates[k + 1] >= start_ts
    ]
    if not exec_days:
        return None

    idx = {t: j for j, t in enumerate(ALL_TICKERS)}
    sh = np.zeros(len(ALL_TICKERS))
    cash = float(initial)
    units = None
    first_k = exec_days[0]
    exec_set = set(exec_days)

    nav, values, contributed = [], [], []
    total_in = float(initial)
    n_orders, total_costs = 0, 0.0
    history = []

    for k in range(first_k, len(dates)):
        px = p[k]
        if k in exec_set:
            if k != first_k and deposit > 0:
                pre_value = float(sh @ px) + cash
                units += deposit / (pre_value / units)
                cash += deposit
                total_in += deposit

            value = sh * px
            hold_val = float(value.sum())
            total = hold_val + cash
            full = (dates[k].month == 1) or hold_val == 0

            if kind == "strategy":
                w = momentum_weights(p, k - 1)
                mom_val = sum(value[idx[t]] for t in MOM_TICKERS)
                mom_budget = MOM_SHARE * total if full else mom_val + MOM_SHARE * cash
                tgt = {t: mom_budget * w[t] for t in MOM_TICKERS}
                for t in QV:
                    tgt[t] = QV_EACH * total if full else value[idx[t]] + QV_EACH * cash
                history.append(
                    {"Date": dates[k], **{t: w[t] * MOM_SHARE * 100 for t in MOM_TICKERS}}
                )
            else:
                static_w = {t: MOM_SHARE / len(RISKY) for t in RISKY}
                static_w.update({SAFE: 0.0, "QUAL": QV_EACH, "VLUE": QV_EACH})
                tgt = {
                    t: static_w[t] * total if full else value[idx[t]] + static_w[t] * cash
                    for t in ALL_TICKERS
                }

            min_trade = threshold_pct / 100.0 * total
            orders = {}
            for t in ALL_TICKERS:
                j = idx[t]
                diff = tgt[t] - value[j]
                if tgt[t] <= 0 and sh[j] > 0:
                    orders[t] = -value[j]
                elif abs(diff) >= min_trade and abs(diff) > 1e-9:
                    orders[t] = diff

            # البيع أولاً
            for t, amt in orders.items():
                if amt < 0:
                    j = idx[t]
                    fee = -amt * cost_pct / 100 + fixed_fee
                    sh[j] += amt / px[j]
                    sh[j] = max(sh[j], 0.0)
                    cash += -amt - fee
                    total_costs += fee
                    n_orders += 1
            # ثم الشراء (مع تصغير الكميات إذا الكاش ما يكفي)
            buys = {t: a for t, a in orders.items() if a > 0}
            if buys:
                need = sum(buys.values()) * (1 + cost_pct / 100) + fixed_fee * len(buys)
                scale = min(1.0, max(cash, 0.0) / need) if need > 0 else 0.0
                for t, amt in buys.items():
                    j = idx[t]
                    amt *= scale
                    if amt <= 0:
                        continue
                    fee = amt * cost_pct / 100 + fixed_fee
                    sh[j] += amt / px[j]
                    cash -= amt + fee
                    total_costs += fee
                    n_orders += 1

            if units is None:
                units = (float(sh @ px) + cash) / 100.0

        v = float(sh @ px) + cash
        values.append(v)
        nav.append(v / units)
        contributed.append(total_in)

    out = pd.DataFrame(
        {"NAV": nav, "Value": values, "Contributed": contributed}, index=dates[first_k:]
    )
    return {
        "df": out,
        "orders": n_orders,
        "costs": total_costs,
        "history": pd.DataFrame(history),
    }


with st.spinner("جاري تشغيل المحاكاة..."):
    strat = simulate(prices, "strategy")
    static = simulate(prices, "static")

if strat is None:
    st.error("سنة البداية بعد آخر بيانات متاحة.")
    st.stop()

nav = pd.DataFrame(
    {
        S_STRAT: strat["df"]["NAV"],
        S_STATIC: static["df"]["NAV"],
    }
)
spy = prices["SPY"].loc[nav.index]
nav[S_SPY] = spy / spy.iloc[0] * 100
nav = nav[SERIES]
shy_ret = prices[SAFE].loc[nav.index].pct_change().fillna(0)


# ---------------------------------------------------------------------------
# المقاييس
# ---------------------------------------------------------------------------
def metrics(s):
    r = s.pct_change().fillna(0)
    years = (s.index[-1] - s.index[0]).days / 365.25
    cagr = (s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1
    vol = r.std() * np.sqrt(252)
    ex = r - shy_ret
    sharpe = ex.mean() / ex.std() * np.sqrt(252) if ex.std() > 0 else np.nan
    dd = s / s.cummax() - 1
    yearly = s.resample("YE").last().pct_change()
    yearly.iloc[0] = s.resample("YE").last().iloc[0] / s.iloc[0] - 1
    return {
        "العائد السنوي المركب %": cagr * 100,
        "التذبذب السنوي %": vol * 100,
        "شارب (مقابل SHY)": sharpe,
        "أقصى انهيار %": dd.min() * 100,
        "أسوأ سنة %": yearly.min() * 100,
        "أفضل سنة %": yearly.max() * 100,
    }


start_d, end_d = nav.index[0], nav.index[-1]
st.success(
    f"فترة الاختبار: {start_d:%Y-%m-%d} إلى {end_d:%Y-%m-%d} "
    f"({(end_d - start_d).days / 365.25:.1f} سنة)"
)

st.subheader("1. الملخص")
summary = pd.DataFrame({name: metrics(nav[name]) for name in SERIES}).T
summary.insert(0, "Series", summary.index)
show_df(
    summary.style.format(
        {c: "{:.2f}" for c in summary.columns if c != "Series"}
    )
)

sdf = strat["df"]
yrs = (end_d - start_d).days / 365.25
c1, c2, c3, c4 = st.columns(4)
c1.metric("القيمة النهائية للنظام", f"${sdf['Value'].iloc[-1]:,.2f}")
c2.metric("إجمالي المودَع", f"${sdf['Contributed'].iloc[-1]:,.2f}")
c3.metric("متوسط الأوامر في السنة", f"{strat['orders'] / yrs:.1f}")
c4.metric("إجمالي التكاليف", f"${strat['costs']:,.2f}")

# ---------------------------------------------------------------------------
# الرسوم
# ---------------------------------------------------------------------------
def line_chart(wide, y_title, log=False, fmt=".1f"):
    weekly = wide.resample("W-FRI").last().dropna()
    long = weekly.reset_index(names="Date").melt("Date", var_name="Series", value_name="Y")
    nearest = alt.selection_point(nearest=True, on="mouseover", fields=["Date"], empty=False)
    if log:
        y_scale = alt.Scale(type="log", nice=False, domain=[float(long["Y"].min()) * 0.95, float(long["Y"].max()) * 1.05])
    else:
        y_scale = alt.Scale(zero=False)
    base = alt.Chart(long).encode(
        x=alt.X("Date:T", title=None, axis=alt.Axis(grid=False)),
        color=alt.Color("Series:N", scale=COLORS, legend=alt.Legend(orient="top", title=None)),
    )
    lines = base.mark_line(strokeWidth=2).encode(
        y=alt.Y("Y:Q", title=y_title, scale=y_scale, axis=alt.Axis(gridOpacity=0.3))
    )
    points = lines.mark_point(size=64, filled=True).encode(
        opacity=alt.condition(nearest, alt.value(1), alt.value(0))
    )
    rule = (
        alt.Chart(long)
        .transform_pivot("Series", value="Y", groupby=["Date"])
        .mark_rule(color="#9c9c9c")
        .encode(
            x="Date:T",
            opacity=alt.condition(nearest, alt.value(0.6), alt.value(0)),
            tooltip=[alt.Tooltip("Date:T", title="التاريخ")]
            + [alt.Tooltip(f"{s}:Q", format=fmt) for s in SERIES],
        )
        .add_params(nearest)
    )
    chart = (lines + points + rule).properties(height=380)
    try:
        st.altair_chart(chart, width="stretch")
    except Exception:
        st.altair_chart(chart, use_container_width=True)


st.subheader("2. نمو 100 دولار (مقياس لوغاريتمي)")
st.caption("الأداء محسوب كوحدات صندوق، فالإيداعات الشهرية ما تضخّم المنحنى.")
line_chart(nav, "قيمة 100$", log=True)

st.subheader("3. الانهيارات (% تحت أعلى قمة سابقة)")
line_chart((nav / nav.cummax() - 1) * 100, "%")

# ---------------------------------------------------------------------------
# السنوات وفترات الضغط
# ---------------------------------------------------------------------------
st.subheader("4. العائد لكل سنة %")
ye = nav.resample("YE").last()
yearly = ye.pct_change()
yearly.iloc[0] = ye.iloc[0] / nav.iloc[0] - 1
yearly = (yearly * 100).round(2)
yearly.index = yearly.index.year
yearly = yearly.reset_index(names="Year")
yearly["Year"] = yearly["Year"].astype(str)
if start_d.month > 1:
    yearly.loc[yearly.index[0], "Year"] += " (جزئية)"
if end_d.month < 12:
    yearly.loc[yearly.index[-1], "Year"] += " (حتى الآن)"


def color_ret(v):
    if isinstance(v, (int, float)) and not pd.isna(v):
        return "color: #155724;" if v >= 0 else "color: #721c24;"
    return ""


show_df(yearly.style.map(color_ret, subset=SERIES).format({s: "{:+.2f}" for s in SERIES}))

st.subheader("5. فترات الضغط")
stress = [
    ("الأزمة المالية 2008", "2007-10-09", "2009-03-09"),
    ("انهيار كورونا 2020", "2020-02-19", "2020-03-23"),
    ("سنة 2022 (أسهم وسندات معاً)", "2021-12-31", "2022-12-30"),
]
rows = []
for name, a, b in stress:
    a, b = pd.Timestamp(a), pd.Timestamp(b)
    if a < nav.index[0] or b > nav.index[-1]:
        continue
    seg = nav.loc[a:b]
    rows.append({"الفترة": name, **{s: (seg[s].iloc[-1] / seg[s].iloc[0] - 1) * 100 for s in SERIES}})
if rows:
    show_df(pd.DataFrame(rows).style.map(color_ret, subset=SERIES).format({s: "{:+.2f}" for s in SERIES}))
else:
    st.caption("فترة الاختبار لا تغطي فترات الضغط المحددة.")

# ---------------------------------------------------------------------------
# سجل الإشارات
# ---------------------------------------------------------------------------
hist = strat["history"]
if not hist.empty:
    st.subheader("6. سجل توزيع جيب الزخم")
    in_shy = (hist[SAFE] >= MOM_SHARE * 100 - 1e-6).mean() * 100
    st.caption(f"نسبة الأشهر اللي كان فيها جيب الزخم كله في SHY: {in_shy:.1f}%")
    with st.expander("آخر 24 شهر"):
        last = hist.tail(24).copy()
        last["Date"] = last["Date"].dt.strftime("%Y-%m-%d")
        show_df(last.style.format({t: "{:.1f}" for t in MOM_TICKERS}))

# ---------------------------------------------------------------------------
# تنبيهات منهجية
# ---------------------------------------------------------------------------
st.divider()
st.subheader("⚠️ قبل ما تثقين بالأرقام")
st.markdown(
    f"""
    <div class="note-card">
    <strong>التنفيذ:</strong> الإشارة على إغلاق آخر يوم في الشهر، والتنفيذ على إغلاق أول يوم تداول بعده.
    التكاليف المحسوبة: {cost_pct:.2f}% من كل صفقة + {fixed_fee:.2f}$ لكل أمر. ما فيه ضرائب على التوزيعات.
    </div>
    <div class="note-card">
    <strong>البدائل:</strong> {"قبل 2013 استخدمنا SPY بدل QUAL و IVE بدل VLUE، فالنتائج قبلها تقريبية." if use_proxies else "بدون بدائل، الاختبار يبدأ بعد إطلاق QUAL و VLUE (2013)، فما يغطي 2008."}
    </div>
    <div class="note-card">
    <strong>الإفراط في المواءمة:</strong> لو جربتي إعدادات كثيرة واخترتي الأفضل، النتيجة بتكون مفصّلة على الماضي.
    الأداء التاريخي لا يضمن المستقبل، والسؤال الأهم: هل تقدرين تتحملين أسوأ انهيار في الجدول بدون ما توقفين النظام؟
    </div>
    """,
    unsafe_allow_html=True,
)
