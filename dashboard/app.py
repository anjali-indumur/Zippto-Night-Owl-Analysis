import streamlit as st
import pandas as pd
import plotly.express as px
from pathlib import Path

st.set_page_config(page_title="Zippto Night Owl Analysis",layout="wide")
ROOT=Path(__file__).resolve().parents[1]
df=pd.read_csv(ROOT/"outputs"/"delivered_orders_since_launch_clean.csv",parse_dates=["created_at_ist"])
st.title("Zippto Night Owl | CFO Decision Dashboard")
st.caption("Delivered, non-test orders since 28 Sep 2026. Night = 00:00–03:59 IST.")
cities=st.sidebar.multiselect("City",sorted(df.city.unique()),default=sorted(df.city.unique()))
period=st.sidebar.selectbox("Period",["All","Night","Day"])
d=df[df.city.isin(cities)].copy()
if period!="All": d=d[d.is_night.eq(period=="Night")]
if d.empty: st.warning("No orders match the selected filters."); st.stop()
c1,c2,c3,c4=st.columns(4)
c1.metric("Delivered orders",f"{len(d):,}")
c2.metric("GMV",f"INR{d.gmv.sum():,.0f}")
c3.metric("AOV",f"INR{d.gmv.mean():,.2f}")
c4.metric("Contribution / order",f"INR{d.contribution.mean():,.2f}")
left,right=st.columns(2)
with left: st.plotly_chart(px.histogram(d,x="hour_ist",color="is_night",nbins=24,title="Orders by hour (IST)"),use_container_width=True)
with right:
 g=d.groupby("city",as_index=False).agg(orders=("order_id","size"),contribution=("contribution","sum")); g["contribution_per_order"]=g.contribution/g.orders
 st.plotly_chart(px.bar(g,x="city",y="contribution_per_order",title="Contribution per order by city",labels={"contribution_per_order":"INR/order"}),use_container_width=True)
left,right=st.columns(2)
with left:
 daily=d.groupby("order_date_ist",as_index=False).agg(orders=("order_id","size"),gmv=("gmv","sum")); st.plotly_chart(px.line(daily,x="order_date_ist",y="orders",title="Daily delivered orders"),use_container_width=True)
with right:
 st.plotly_chart(px.box(d,x="is_night",y="gmv",title="Order value: night vs day"),use_container_width=True)
repeat=d[d.is_night].groupby("customer_id").size(); repeat_rate=(repeat.ge(2).mean()*100) if len(repeat) else 0
st.caption(f"Night repeat rate among night customers in current filter: {repeat_rate:.1f}% | On-time: {d.on_time.mean()*100:.1f}% | Refund rate: {d.refund_gmv.sum()/d.gmv.sum()*100:.2f}%")
st.dataframe(d.head(500),use_container_width=True)
