# streamlit_app.py
import json
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt
import streamlit as st
import hashlib

st.set_page_config(page_title="Speaking Analytics", layout="wide")
st.title("📊 English Speaking — Analytics Dashboard")

path = Path("results/attempts.jsonl")
if not path.exists():
    st.warning("No results yet. Run the bot and complete some tasks.")
    st.stop()

rows = []
with path.open(encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if not line: continue
        try:
            rows.append(json.loads(line))
        except Exception:
            pass

df = pd.DataFrame(rows)
if df.empty:
    st.warning("Log is empty.")
    st.stop()

# anonymize user_id
def anon(uid):
    return hashlib.sha1(str(uid).encode()).hexdigest()[:8]
df["user"] = df["user_id"].apply(anon)

# basic filters
col1, col2, col3 = st.columns(3)
with col1:
    mode = st.selectbox("Mode", options=["all","exam","practice"], index=0)
with col2:
    exam_filter = st.selectbox("Exam (heuristic)", options=["all","det","toefl"], index=0)
with col3:
    user_filter = st.selectbox("User", options=["all"] + sorted(df["user"].unique().tolist()))

f = df.copy()
if mode != "all":
    f = f[f["mode"] == mode]
if exam_filter != "all":
    if exam_filter == "det":
        f = f[f["extra"].apply(lambda x: isinstance(x, dict) and "det_est" in x if pd.notnull(x) else False)]
    else:
        f = f[f["extra"].apply(lambda x: isinstance(x, dict) and "toefl_est" in x if pd.notnull(x) else False)]
if user_filter != "all":
    f = f[f["user"] == user_filter]

st.subheader("Overview")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Attempts", len(f))
c2.metric("Avg WPM", f["wpm"].mean().round(1) if "wpm" in f else None)
c3.metric("Avg Clarity", f["clarity"].mean().round(2) if "clarity" in f else None)

def _avg_score(frame):
    det = frame["extra"].dropna().apply(lambda x: x.get("det_est") if isinstance(x, dict) else None).dropna()
    toefl = frame["extra"].dropna().apply(lambda x: x.get("toefl_est") if isinstance(x, dict) else None).dropna()
    return det.mean() if not det.empty else (toefl.mean() if not toefl.empty else None)

avg_score = _avg_score(f)
c4.metric("Avg Score", round(avg_score,1) if avg_score is not None else "—")

st.subheader("Trends")
time_idx = pd.to_datetime(f["ts"])
f_plot = f.copy()
f_plot["ts_dt"] = pd.to_datetime(f_plot["ts"])

colA, colB = st.columns(2)
with colA:
    st.write("WPM over time")
    fig, ax = plt.subplots()
    ax.plot(f_plot["ts_dt"], f_plot["wpm"], marker="o")
    ax.set_xlabel("time"); ax.set_ylabel("wpm")
    st.pyplot(fig)

with colB:
    st.write("Clarity over time")
    fig2, ax2 = plt.subplots()
    ax2.plot(f_plot["ts_dt"], f_plot["clarity"], marker="o")
    ax2.set_xlabel("time"); ax2.set_ylabel("clarity (0..1)")
    st.pyplot(fig2)

st.subheader("Distributions")
colC, colD = st.columns(2)
with colC:
    st.write("WPM distribution")
    fig3, ax3 = plt.subplots()
    ax3.hist(f["wpm"], bins=20)
    st.pyplot(fig3)
with colD:
    st.write("Fillers per attempt")
    fig4, ax4 = plt.subplots()
    ax4.hist(f["fillers"], bins=15)
    st.pyplot(fig4)

st.subheader("Leaderboard (avg score)")
# avg score per user
def user_avg_score(frame):
    def get_score(row):
        ex = row.get("extra")
        if isinstance(ex, dict) and "det_est" in ex:
            return ex["det_est"]
        if isinstance(ex, dict) and "toefl_est" in ex:
            return ex["toefl_est"]
        return None
    g = frame.groupby("user").apply(lambda g: pd.Series({
        "attempts": len(g),
        "avg_score": pd.Series([get_score(r) for r in g.to_dict("records")]).dropna().mean()
    })).reset_index()
    g = g.dropna(subset=["avg_score"]).sort_values("avg_score", ascending=False)
    return g

lb = user_avg_score(f)
st.dataframe(lb)
