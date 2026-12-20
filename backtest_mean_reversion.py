import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import altair as alt

st.set_page_config(page_title="Backtest - Short-term Mean Reversion", page_icon="⚡", layout="wide")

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

st.title("⚡ اختبار المضاربة: الارتداد القصير")
st.caption("شراء صندوق مؤشر بعد نزول حاد قصير داخل اتجاه صاعد، والبيع أول ما يرتد. الاحتفاظ عادة أيام.")

S_STRAT = "الاستراتيجية"
S_BH = "شراء واحتفاظ"
COLORS = alt.Scale(domain=[S_STRAT, S_BH], range=["#257de0", "#f47230"])


def show_df(data):
    try:
        st.dataframe(data, width="stretch", hide_index=True)
    except Exception:
        st.dataframe(data, use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# الإعدادات
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("⚙️ الإعدادات")
    tickers_txt = st.text_input(
        "الرموز (افصلي بفاصلة)",
        value="SPY, QQQ, IWM, DIA",
        help="تأكدي إن الرموز موجودة في عوائد. الاستراتيجية مصممة لصناديق المؤشرات، مو للأسهم الفردية.",
    )
    st.subheader("القواعد")
    rsi_entry = st.number_input("ادخلي إذا RSI(2) أقل من", 1.0, 50.0, 10.0, 1.0, format="%.0f")
    trend_len = st.number_input("فلتر الاتجاه: السعر فوق متوسط (يوم)", 0, 400, 200, 10,
                                help="0 = بدون فلتر اتجاه.")
    exit_len = st.number_input("اخرجي إذا الإغلاق فوق متوسط (يوم)", 2, 50, 5, 1)
    max_days = st.number_input("أقصى مدة احتفاظ (يوم تداول، 0 = بدون)", 0, 60, 0, 1)
    stop_pct = st.number_input("وقف خسارة على الإغلاق (%، 0 = بدون)", 0.0, 50.0, 0.0, 1.0, format="%.1f")
    st.subheader("التنفيذ والتكاليف")
    exec_mode = st.radio(
        "متى تنفذين؟",
        ["افتتاح اليوم التالي (واقعي)", "نفس الإغلاق (متفائل)"],
        help="الإشارة تطلع بعد الإغلاق، يعني الساعة 12 بالليل بتوقيت الرياض، فالواقعي إنك تنفذين مع افتتاح اليوم اللي بعده.",
    )
    cost_pct = st.number_input(
        "تكلفة كل عملية بيع أو شراء (%)", 0.0, 2.0, 0.05, 0.01, format="%.2f",
        help="فرق سعر العرض والطلب + أي انزلاق. عوائد بدون عمولة، لكن الفرق موجود.",
    )
    start_year = st.number_input("سنة البداية", 1993, 2026, 1993, 1)
    run = st.button("▶️ شغّلي الاختبار", type="primary")

if not run and "mr_ran" not in st.session_state:
    st.markdown(
        f"""
        <div class="rule-card">
        <strong>القواعد الافتراضية (المنشورة، بدون تعديل):</strong><br>
        1. الإغلاق فوق متوسط {trend_len} يوم (الاتجاه العام صاعد).<br>
        2. RSI(2) أقل من {rsi_entry:.0f} (نزول حاد خلال يومين أو ثلاثة) ← شراء.<br>
        3. الإغلاق فوق متوسط {exit_len} أيام ← بيع.
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.info("اضبطي الإعدادات من الشريط الجانبي واضغطي «شغّلي الاختبار».")
    st.stop()
st.session_state["mr_ran"] = True

tickers = [t.strip().upper() for t in tickers_txt.split(",") if t.strip()]
if not tickers:
    st.error("اكتبي رمز واحد على الأقل.")
    st.stop()


# ---------------------------------------------------------------------------
# البيانات
# ---------------------------------------------------------------------------
@st.cache_data(ttl=6 * 3600)
def fetch_ohlc(tickers):
    raw = yf.download(
        list(tickers), period="max", interval="1d", group_by="ticker",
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
        if len(df) > 300:
            out[t] = df
    return out


def rsi(close, n=2):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


# ---------------------------------------------------------------------------
# المحاكاة
# ---------------------------------------------------------------------------
next_open = exec_mode.startswith("افتتاح")
c = cost_pct / 100.0


def simulate(df):
    o = df["Open"].values
    cl = df["Close"].values
    r = rsi(df["Close"]).values
    sma_exit = df["Close"].rolling(int(exit_len)).mean().values
    if trend_len > 0:
        sma_trend = df["Close"].rolling(int(trend_len)).mean().values
    else:
        sma_trend = np.full(len(df), -np.inf)
    dates = df.index

    first = max(int(trend_len), int(exit_len), 5)
    start_i = max(first, int(np.searchsorted(dates, pd.Timestamp(int(start_year), 1, 1))))
    if start_i >= len(df) - 2:
        return None

    cash, shares = 100.0, 0.0
    in_pos, pend_in, pend_out = False, False, False
    entry_px, entry_date, held = 0.0, None, 0
    eq, trades, in_mkt = [], [], 0

    for i in range(start_i, len(df)):
        # تنفيذ الأوامر المعلقة على افتتاح اليوم
        if next_open:
            if pend_out and in_pos:
                px = o[i] * (1 - c)
                cash = shares * px
                trades.append((entry_date, dates[i], entry_px, px, held))
                shares, in_pos, pend_out = 0.0, False, False
            if pend_in and not in_pos:
                px = o[i] * (1 + c)
                shares, cash = cash / px, 0.0
                in_pos, pend_in = True, False
                entry_px, entry_date, held = px, dates[i], 0

        # تقييم الإشارات على الإغلاق
        if in_pos:
            held += 1
            exit_sig = cl[i] > sma_exit[i]
            if max_days > 0 and held >= max_days:
                exit_sig = True
            if stop_pct > 0 and cl[i] <= entry_px * (1 - stop_pct / 100):
                exit_sig = True
            if exit_sig:
                if next_open:
                    pend_out = True
                else:
                    px = cl[i] * (1 - c)
                    cash = shares * px
                    trades.append((entry_date, dates[i], entry_px, px, held))
                    shares, in_pos = 0.0, False
        else:
            entry_sig = (cl[i] > sma_trend[i]) and (r[i] < rsi_entry)
            if entry_sig:
                if next_open:
                    pend_in = True
                else:
                    px = cl[i] * (1 + c)
                    shares, cash = cash / px, 0.0
                    in_pos = True
                    entry_px, entry_date, held = px, dates[i], 0

        if in_pos:
            in_mkt += 1
        eq.append(cash + shares * cl[i])

    equity = pd.Series(eq, index=dates[start_i:])
    bh = df["Close"].iloc[start_i:] / df["Close"].iloc[start_i] * 100
    tr = pd.DataFrame(trades, columns=["Entry", "Exit", "EntryPx", "ExitPx", "Days"])
    if not tr.empty:
        tr["Return%"] = (tr["ExitPx"] / tr["EntryPx"] - 1) * 100
    return {"equity": equity, "bh": bh, "trades": tr, "in_mkt": in_mkt / len(equity)}


def perf(s):
    years = (s.index[-1] - s.index[0]).days / 365.25
    cagr = (s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1 if years > 0 else np.nan
    dd = (s / s.cummax() - 1).min()
    return cagr * 100, dd * 100


try:
    data = fetch_ohlc(tuple(tickers))
except Exception as e:
    st.error(f"تعذّر سحب البيانات من Yahoo Finance: {e}")
    st.stop()

missing = [t for t in tickers if t not in data]
if missing:
    st.warning("ما لقيت بيانات كافية لـ: " + "، ".join(missing))
if not data:
    st.stop()

results = {}
with st.spinner("جاري تشغيل المحاكاة..."):
    for t, df in data.items():
        res = simulate(df)
        if res is not None:
            results[t] = res

if not results:
    st.error("سنة البداية بعد آخر بيانات متاحة.")
    st.stop()

# ---------------------------------------------------------------------------
# 1. المقارنة بين الرموز
# ---------------------------------------------------------------------------
st.subheader("1. الملخص لكل رمز")
st.caption("لو الاستراتيجية فيها ميزة حقيقية، المفروض تشتغل على أكثر من رمز، مو على واحد بس.")

rows = []
for t, res in results.items():
    tr = res["trades"]
    eq, bh = res["equity"], res["bh"]
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    s_cagr, s_dd = perf(eq)
    b_cagr, b_dd = perf(bh)
    if tr.empty:
        win = avg_w = avg_l = pf = avg_days = np.nan
    else:
        wins, losses = tr[tr["Return%"] > 0], tr[tr["Return%"] <= 0]
        win = len(wins) / len(tr) * 100
        avg_w = wins["Return%"].mean() if len(wins) else 0.0
        avg_l = losses["Return%"].mean() if len(losses) else 0.0
        gross_l = -losses["Return%"].sum()
        pf = wins["Return%"].sum() / gross_l if gross_l > 0 else np.nan
        avg_days = tr["Days"].mean()
    rows.append(
        {
            "الرمز": t,
            "من": f"{eq.index[0]:%Y}",
            "عدد الصفقات": len(tr),
            "صفقات/سنة": len(tr) / years if years > 0 else np.nan,
            "متوسط الأيام": avg_days,
            "نسبة الربح %": win,
            "متوسط الربح %": avg_w,
            "متوسط الخسارة %": avg_l,
            "معامل الربح": pf,
            "الوقت في السوق %": res["in_mkt"] * 100,
            "العائد السنوي %": s_cagr,
            "أقصى انهيار %": s_dd,
            "شراء واحتفاظ: العائد السنوي %": b_cagr,
            "شراء واحتفاظ: أقصى انهيار %": b_dd,
        }
    )
summary = pd.DataFrame(rows)
num_cols = [c_ for c_ in summary.columns if c_ not in ("الرمز", "من", "عدد الصفقات")]
show_df(summary.style.format({c_: "{:.2f}" for c_ in num_cols}))

st.caption(
    "معامل الربح = مجموع الأرباح ÷ مجموع الخسائر. أقل من 1 يعني الاستراتيجية خسرانة، "
    "وفوق 1.5 يعتبر جيد لهالنوع."
)

# ---------------------------------------------------------------------------
# 2. التفاصيل لرمز واحد
# ---------------------------------------------------------------------------
st.subheader("2. التفاصيل")
pick = st.selectbox("اختاري الرمز", list(results.keys()))
res = results[pick]


def line_chart(wide, y_title, log=False, fmt=".1f"):
    weekly = wide.resample("W-FRI").last().dropna()
    long = weekly.reset_index(names="Date").melt("Date", var_name="Series", value_name="Y")
    nearest = alt.selection_point(nearest=True, on="mouseover", fields=["Date"], empty=False)
    if log:
        y_scale = alt.Scale(type="log", nice=False,
                            domain=[float(long["Y"].min()) * 0.95, float(long["Y"].max()) * 1.05])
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
            + [alt.Tooltip(f"{s}:Q", format=fmt) for s in [S_STRAT, S_BH]],
        )
        .add_params(nearest)
    )
    chart = (lines + points + rule).properties(height=360)
    try:
        st.altair_chart(chart, width="stretch")
    except Exception:
        st.altair_chart(chart, use_container_width=True)


wide = pd.DataFrame({S_STRAT: res["equity"], S_BH: res["bh"]})
st.markdown("**نمو 100 دولار (مقياس لوغاريتمي)**")
line_chart(wide, "قيمة 100$", log=True)
st.markdown("**الانهيارات (% تحت أعلى قمة سابقة)**")
line_chart((wide / wide.cummax() - 1) * 100, "%")

# هل الميزة ضعفت مع الوقت؟
st.subheader("3. هل الميزة ضعفت مع الوقت؟")
tr = res["trades"]
if not tr.empty:
    tr = tr.copy()
    tr["Period"] = pd.cut(
        tr["Entry"].dt.year,
        bins=[0, 1999, 2009, 2019, 3000],
        labels=["قبل 2000", "2000–2009", "2010–2019", "2020 وبعد"],
    )
    per = (
        tr.groupby("Period", observed=True)
        .agg(
            صفقات=("Return%", "size"),
            نسبة_الربح=("Return%", lambda x: (x > 0).mean() * 100),
            متوسط_الصفقة=("Return%", "mean"),
            مجموع_مركب=("Return%", lambda x: (np.prod(1 + x / 100) - 1) * 100),
        )
        .reset_index()
        .rename(
            columns={
                "Period": "الفترة",
                "نسبة_الربح": "نسبة الربح %",
                "متوسط_الصفقة": "متوسط الصفقة %",
                "مجموع_مركب": "العائد المركب للفترة %",
            }
        )
    )
    show_df(per.style.format({"نسبة الربح %": "{:.1f}", "متوسط الصفقة %": "{:+.2f}", "العائد المركب للفترة %": "{:+.1f}"}))

    worst = tr.nsmallest(5, "Return%")[["Entry", "Exit", "Days", "Return%"]].copy()
    st.markdown("**أسوأ 5 صفقات**")
    worst["Entry"] = worst["Entry"].dt.strftime("%Y-%m-%d")
    worst["Exit"] = worst["Exit"].dt.strftime("%Y-%m-%d")
    show_df(worst.style.format({"Return%": "{:+.2f}"}))

    with st.expander("آخر 30 صفقة"):
        last = tr.tail(30)[["Entry", "Exit", "Days", "EntryPx", "ExitPx", "Return%"]].copy()
        last["Entry"] = last["Entry"].dt.strftime("%Y-%m-%d")
        last["Exit"] = last["Exit"].dt.strftime("%Y-%m-%d")
        show_df(last.style.format({"EntryPx": "{:.2f}", "ExitPx": "{:.2f}", "Return%": "{:+.2f}"}))
else:
    st.caption("ما فيه صفقات بهالإعدادات.")

# ---------------------------------------------------------------------------
# تنبيهات
# ---------------------------------------------------------------------------
st.divider()
st.subheader("⚠️ قبل ما تثقين بالأرقام")
st.markdown(
    f"""
    <div class="note-card">
    <strong>الإفراط في المواءمة:</strong> القيم الافتراضية (RSI أقل من 10، متوسط 200، خروج فوق متوسط 5) منشورة من قبل،
    ومو مختارة على بياناتك. لو غيرتيها لين تطلع أحلى نتيجة، الرقم بيكون مفصّل على الماضي وما يعني شي للمستقبل.
    </div>
    <div class="note-card">
    <strong>وقف الخسارة:</strong> يتحسب على سعر الإغلاق، مو خلال اليوم. والاستراتيجية بطبيعتها تشتري وقت النزول،
    فوقف الخسارة القريب غالباً يطلعك قبل الارتداد. جربي الحالتين وشوفي الفرق في أسوأ الصفقات.
    </div>
    <div class="note-card">
    <strong>التكاليف:</strong> {cost_pct:.2f}% على كل عملية شراء وبيع. ما فيه ضرائب على التوزيعات.
    التنفيذ: {"افتتاح اليوم التالي" if next_open else "نفس الإغلاق، وهذا متفائل لأنك ما تعرفين الإغلاق إلا بعده"}.
    </div>
    """,
    unsafe_allow_html=True,
)
