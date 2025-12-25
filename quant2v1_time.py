import streamlit as st
import pandas as pd
import akshare as ak
from pytdx.hq import TdxHq_API
import datetime
import time
import plotly.express as px

class ProConfig:
    MV_MIN, MV_MAX = 50 * 1e8, 500 * 1e8
    EST_VOL_RATIO = 1.3        

class DeepAnalysisEngine:
    def __init__(self):
        self.api = TdxHq_API()

    def connect(self):
        hosts = [('119.147.212.210', 7709), ('124.71.187.122', 7709),('119.147.212.210', 7709), # 深圳
        ('121.14.110.210', 7709),  # 广东
    		('115.238.90.165', 7709),  # 浙江
    		('180.153.18.170', 7709),  # 上海
    		('218.75.126.9', 7709)     # 湖南
    		]
        for h, p in hosts:
            try:
                if self.api.connect(h, p, time_out=2): return True
            except: continue
        return False

    def calculate_rsi(self, prices, period=14):
        delta = prices.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        rs = gain / (loss + 1e-9)
        return 100 - (100 / (1 + rs))

    def get_trading_minutes(self, target_time):
        if target_time <= datetime.time(9, 30): return 1
        if target_time >= datetime.time(15, 0): return 240
        if target_time <= datetime.time(11, 30):
            delta = datetime.datetime.combine(datetime.date.today(), target_time) - \
                    datetime.datetime.combine(datetime.date.today(), datetime.time(9, 30))
            return max(1, delta.seconds // 60)
        return 120 + ((datetime.datetime.combine(datetime.date.today(), target_time) - \
                datetime.datetime.combine(datetime.date.today(), datetime.time(13, 0))).seconds // 60)

    def get_market_data(self, market, code, target_date_obj, target_time_obj):
        k_bars = self.api.get_security_bars(9, market, code, 0, 100)
        k_df = self.api.to_df(k_bars)
        if k_df is None or len(k_df) < 30: return None
        
        k_df['datetime'] = pd.to_datetime(k_df['datetime']).dt.date
        try:
            target_idx = k_df[k_df['datetime'] <= target_date_obj].index[-1]
            days_back = (len(k_df) - 1) - target_idx
        except: return None

        sub_k = k_df.iloc[:target_idx+1]
        last_close = sub_k['close'].iloc[-2]
        ma20 = sub_k['close'].rolling(20).mean().iloc[-1]
        is_daily_up = sub_k['close'].iloc[-1] > ma20
        box_h = sub_k['high'].iloc[-16:-1].max()
        is_breakout = sub_k['close'].iloc[-1] > box_h
        rsi_val = self.calculate_rsi(sub_k['close']).iloc[-1]
        last_shadow = (sub_k.iloc[-2]['high'] - max(sub_k.iloc[-2]['open'], sub_k.iloc[-2]['close'])) / last_close

        start_pos = days_back * 240
        bars = self.api.get_security_bars(8, market, code, start_pos, 240)
        df = self.api.to_df(bars)
        if df is None or df.empty: return None
        df['datetime'] = pd.to_datetime(df['datetime'])
        df = df[df['datetime'].dt.date == sub_k['datetime'].iloc[-1]].copy()
        df = df[df['datetime'].dt.time <= target_time_obj].copy()
        if len(df) < 2: return None 

        price_at_time = df['close'].iloc[-1]
        inc_at_time = round((price_at_time - last_close) / last_close * 100, 2)
        passed_mins = self.get_trading_minutes(target_time_obj)
        est_daily_vol = (df['vol'].sum() / passed_mins) * 240 

        segment = len(df) // 3
        is_low_rising = False
        if segment >= 1:
            l1, l2, l3 = df['low'].iloc[:segment].min(), df['low'].iloc[segment:segment*2].min(), df['low'].iloc[segment*2:].min()
            is_low_rising = l3 >= l2 >= l1

        macd_hist = ((df['close'].ewm(span=12).mean() - df['close'].ewm(span=26).mean()) - \
                     (df['close'].ewm(span=12).mean() - df['close'].ewm(span=26).mean()).ewm(span=9).mean()) * 2
        
        return {
            "inc": inc_at_time, "price": price_at_time, "est_vol": est_daily_vol,
            "avg_vol_20": sub_k['vol'].iloc[:-1].mean(), "low_rising": is_low_rising,
            "macd_strong": macd_hist.tail(10).max() > abs(macd_hist.tail(10).min()),
            "last_macd": macd_hist.iloc[-1], "prev_macd": macd_hist.iloc[-2],
            "vwap": (df['close'] * df['vol']).cumsum() / df['vol'].cumsum(),
            "is_daily_up": is_daily_up, "is_breakout": is_breakout,
            "is_rsi_safe": rsi_val < 75, "is_shadow_safe": last_shadow < 0.035
        }

def calculate_v21_score(data):
    score, tags = 1, ["活跃属性"]
    if data['est_vol'] >= data['avg_vol_20'] * ProConfig.EST_VOL_RATIO: score += 1; tags.append("倍量")
    if data['low_rising']: score += 1; tags.append("支撑抬升")
    if data['price'] >= data['vwap'].iloc[-1]: score += 1; tags.append("均线上方")
    if data['macd_strong']: score += 1; tags.append("多头强")
    if data['last_macd'] > data['prev_macd']: score += 1; tags.append("动能增")
    if data['is_daily_up']: score += 1; tags.append("日线多头")
    if data['is_breakout']: score += 1; tags.append("平台突破")
    if data['is_rsi_safe'] and data['is_shadow_safe']: score += 1; tags.append("基因安全")
    return score, tags

def main():
    # --- 新增密码验证 ---
    if "password_correct" not in st.session_state:
        st.session_state["password_correct"] = False
    
    if not st.session_state["password_correct"]:
        pwd = st.text_input("请输入访问暗号", type="password")
        if pwd == "wangjia":  # 这里设置你的密码
            st.session_state["password_correct"] = True
            st.rerun()
        else:
            if pwd: st.error("暗号错误")
            st.stop()
    st.set_page_config(page_title="沪深主板量化终端 v21", layout="wide")
    if 'scan_df' not in st.session_state: st.session_state.scan_df = None
    if 'search_result' not in st.session_state: st.session_state.search_result = None

    with st.sidebar:
        st.header("⚙️ 模式选择")
        mode = st.radio("时间节点", ["实盘实时", "历史回溯复盘"])
        if mode == "历史回溯复盘":
            target_date = st.date_input("选择日期", datetime.date.today() - datetime.timedelta(days=1))
            target_time = st.time_input("选择时间", datetime.time(10, 30))
        else:
            target_date = datetime.date.today()
            now = datetime.datetime.now().time()
            target_time = now if datetime.time(9,30) < now < datetime.time(15,0) else datetime.time(15,0)
        
        st.divider()
        search_code = st.text_input("🔍 个股快速诊断", "").strip()
        search_btn = st.button("立即诊断", use_container_width=True)
        run_btn = st.button("🚀 执行全量池扫描", use_container_width=True)

    st.title("🏹 沪深主板量化系统 (v21 历史版)")

    if search_btn and search_code:
        engine = DeepAnalysisEngine()
        if engine.connect():
            res_data = engine.get_market_data(1 if search_code.startswith('6') else 0, search_code, target_date, target_time)
            if res_data:
                s, t = calculate_v21_score(res_data)
                st.session_state.search_result = {"code": search_code, "data": res_data, "score": s, "tags": t}
            engine.api.close()

    if run_btn:
        engine = DeepAnalysisEngine()
        if engine.connect():
            spot_df = ak.stock_zh_a_spot_em()
            pool = spot_df[(spot_df['代码'].str.startswith(('60', '00'))) & (spot_df['流通市值'].between(ProConfig.MV_MIN, ProConfig.MV_MAX))].copy()
            results = []
            check_pool = pool.sort_values('成交额', ascending=False).head(80)
            prog = st.progress(0)
            for i, (idx, row) in enumerate(check_pool.iterrows()):
                prog.progress((i+1)/len(check_pool))
                data = engine.get_market_data(1 if row['代码'].startswith('6') else 0, row['代码'], target_date, target_time)
                if data and 0.0 <= data['inc'] <= 6:
                    s, t = calculate_v21_score(data)
                    results.append({"代码": row['代码'], "名称": row['名称'], "总星级": s, "当时涨幅%": data['inc'], "标签": " | ".join(t)})
            st.session_state.scan_df = pd.DataFrame(results)
            engine.api.close()

    if st.session_state.search_result:
        sr = st.session_state.search_result
        st.markdown(f"### 📊 穿透诊断：{sr['code']}")
        cols = st.columns(4); cols[0].metric("评分", f"{sr['score']}⭐"); cols[1].metric("当时涨幅", f"{sr['data']['inc']}%")
        st.info(f"**标签：** {' | '.join(sr['tags'])}")

    if st.session_state.scan_df is not None:
        df = st.session_state.scan_df.sort_values(['总星级', '当时涨幅%'], ascending=[False, False])
        col_l, col_r = st.columns([1, 2])
        with col_l: st.plotly_chart(px.pie(df, names='总星级', title="星级分布", hole=0.4), use_container_width=True)
        with col_r: st.plotly_chart(px.bar(df.head(10), x='名称', y='当时涨幅%', color='总星级'), use_container_width=True)
        st.dataframe(df, use_container_width=True)
				# --- 新增：评测脚本快捷复制 ---
        st.divider()
        st.subheader("📋 评测脚本代码块 (前10个股)")
        top_10 = df.head(10)['代码'].tolist()
        # 直接写死版本名
        test_code = f'"quant2v1_V2.1": {top_10},'
        st.code(test_code, language='python')

if __name__ == "__main__":
    main()
