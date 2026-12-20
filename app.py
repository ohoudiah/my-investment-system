import streamlit as st
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar
from pandas.tseries.offsets import CustomBusinessDay

# ---------------------------------------------------------------------------
# قائمة الصفحات بأسماء عربية، مقسومة قسمين
# ---------------------------------------------------------------------------
P_MONTHLY = st.Page("pages/monthly.py", title="النظام الشهري", icon="📊", default=True)
P_SIGNAL = st.Page("pages/signal_mean_reversion.py", title="إشارة المضاربة اليومية", icon="🎯")
P_BT_MONTHLY = st.Page("pages/backtest_70_30.py", title="اختبار النظام الشهري", icon="🧪")
P_BT_MR = st.Page("pages/backtest_mean_reversion.py", title="اختبار المضاربة", icon="⚡")

pg = st.navigation(
    {
        "للتنفيذ": [P_MONTHLY, P_SIGNAL],
        "للاختبار والتجربة": [P_BT_MONTHLY, P_BT_MR],
    }
)

# ---------------------------------------------------------------------------
# موعد التنفيذ الشهري الجاي: أول يوم تداول في الشهر (بتوقيت نيويورك)
# ---------------------------------------------------------------------------
TRADING_DAY = CustomBusinessDay(calendar=USFederalHolidayCalendar())
ny_today = pd.Timestamp.now(tz="America/New_York").tz_localize(None).normalize()


def first_trading_day(month_start):
    d = month_start
    if not TRADING_DAY.is_on_offset(d):
        d = d + TRADING_DAY
    return d


this_first = first_trading_day(ny_today.replace(day=1))
if ny_today == this_first:
    monthly_when = "<strong>اليوم موعد التنفيذ الشهري</strong> — نفّذي بعد افتتاح السوق."
elif ny_today < this_first:
    monthly_when = f"الموعد الجاي: <strong>{this_first:%Y-%m-%d}</strong>"
else:
    nxt = first_trading_day((ny_today + pd.offsets.MonthBegin(1)).normalize())
    jan = " (موعد إعادة الموازنة السنوية)" if nxt.month == 1 else ""
    monthly_when = f"الموعد الجاي: <strong>{nxt:%Y-%m-%d}</strong>{jan}"

OPEN_TXT = "افتتاح السوق الأمريكي 5:30 العصر بتوقيت الرياض (4:30 من مارس لين نوفمبر)"

BRIEFS = {
    P_MONTHLY.title: (
        "لوحة النظام الشهري لفلوسك الأساسية: الصناديق السبعة، وجنب كل صندوق كم سهم تشترين أو تبيعين.",
        f"مرة وحدة في الشهر، أول يوم تداول بعد نهاية الشهر، بعد {OPEN_TXT}. {monthly_when}",
    ),
    P_SIGNAL.title: (
        "إشارة المضاربة لمبلغ المضاربة الصغير: تفحص SPY وGLD وQUAL وVLUE وتقول لك اشتري، بيعي، أو لا شيء.",
        f"كل يوم تداول (الاثنين للجمعة)، قبل {OPEN_TXT}.",
    ),
    P_BT_MONTHLY.title: (
        "اختبار تاريخي للنظام الشهري من 2005: العائد، والانهيارات، والأداء في الأزمات. ما يطلع منها أوامر شراء أو بيع.",
        "مرة للفهم، أو إذا فكرتي تغيّرين شي في النظام الشهري.",
    ),
    P_BT_MR.title: (
        "تختبرين فيها أي صندوق على استراتيجية المضاربة قبل ما تضيفينه للقائمة. ما يطلع منها أوامر شراء أو بيع.",
        "لما تبين تجربين صندوق جديد.",
    ),
}

# ---------------------------------------------------------------------------
# إصلاحات الجوال: اتجاه RTL للمحتوى فقط (مو لهيكل الصفحة)، عشان القائمة الجانبية
# ما تنكسر على الشاشات الصغيرة، وتصغير العناوين على الجوال
# ---------------------------------------------------------------------------
st.markdown(
    """
    <style>
    .stApp { direction: ltr !important; }
    [data-testid="stMain"], [data-testid="stSidebarContent"] { direction: rtl; text-align: right; }
    .vega-embed { direction: ltr; }
    @media (max-width: 640px) {
        h1 { font-size: 1.6rem !important; line-height: 1.4 !important; }
        h2, h3 { font-size: 1.2rem !important; }
        [data-testid="stMainBlockContainer"], .block-container {
            padding-left: 0.8rem !important; padding-right: 0.8rem !important; padding-top: 3rem !important;
        }
        [data-testid="stMetricValue"] { font-size: 1.4rem !important; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

what, when = BRIEFS.get(pg.title, ("", ""))
if what:
    st.markdown(
        f"""
        <div style="direction: rtl; text-align: right; background: #f0f7ff; border-right: 4px solid #2b6cb0;
                    border-radius: 8px; padding: 10px 14px; margin-bottom: 6px; color: #1a202c;
                    line-height: 1.8; font-size: 0.95rem;">
            <strong>وش هي:</strong> {what}<br>
            <strong>متى تفتحينها:</strong> {when}
        </div>
        """,
        unsafe_allow_html=True,
    )

pg.run()
