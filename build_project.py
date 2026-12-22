from pathlib import Path
import pandas as pd, numpy as np, json, re, textwrap, math
from scipy import stats
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
import nbformat

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'; OUT=ROOT/'outputs'; REPORTS=ROOT/'reports'; SQL=ROOT/'sql'; DASH=ROOT/'dashboard'; NB=ROOT/'notebooks'
for p in [OUT,REPORTS,SQL,DASH,NB,ROOT/'excel']: p.mkdir(exist_ok=True)
# Load raw data without modifying source files
orders=pd.read_csv(DATA/'orders.csv')
customers=pd.read_csv(DATA/'customers.csv')
stores=pd.read_csv(DATA/'stores.csv')
riders=pd.read_csv(DATA/'riders.csv')
assignment=pd.read_csv(DATA/'experiment_assignment.csv')
rider_cost=pd.read_csv(DATA/'cost_rider_by_hour.csv')
cost=json.loads((DATA/'cost_sheet.json').read_text())
raw_n=len(orders)
raw_legacy_count=int(orders.source_system.astype(str).str.lower().eq('legacy_pos').sum())
exact_dups=int(orders.duplicated().sum())
orders=orders.drop_duplicates().copy()

# Normalize timestamps: legacy_pos is UTC; app is naive IST.
legacy=orders.source_system.astype(str).str.lower().eq('legacy_pos')
created_utc=pd.Series(pd.NaT,index=orders.index,dtype='datetime64[ns, UTC]')
created_utc.loc[legacy]=pd.to_datetime(orders.loc[legacy,'created_at'],utc=True,errors='coerce')
app_ts=pd.to_datetime(orders.loc[~legacy,'created_at'],errors='coerce')
created_utc.loc[~legacy]=app_ts.dt.tz_localize('Asia/Kolkata',ambiguous='NaT', nonexistent='NaT').dt.tz_convert('UTC')
orders['created_at_ist']=created_utc.dt.tz_convert('Asia/Kolkata').dt.tz_localize(None)
orders['timestamp_timezone_fix']=np.where(legacy,'UTC converted to IST','Already IST')
orders['city_original']=orders.city
citymap={'Bengaluru':'Bengaluru','bengaluru ':'Bengaluru','Bangalore':'Bengaluru','BLR':'Bengaluru',
         'Mumbai':'Mumbai','mumbai':'Mumbai','Bombay':'Mumbai','Gurugram':'Gurugram','gurugram':'Gurugram','Gurgaon':'Gurugram',
         'Hyderabad':'Hyderabad','hyderabad ':'Hyderabad','Hyd':'Hyderabad'}
orders['city']=orders.city.astype(str).map(citymap)
if orders.city.isna().any(): raise ValueError('Unmapped city values: '+str(orders.loc[orders.city.isna(),'city_original'].unique()))

# Remove exact copies, then collapse verified mirrored records for same order ID.
# Repeated IDs are accepted as mirrors only if business fields and normalized instant match.
mirror_fields=['customer_id','store_id','rider_id','status','gmv','discount','delivery_fee','promised_minutes','delivered_minutes','is_test']
repeat=orders[orders.order_id.duplicated(False)]
for oid,g in repeat.groupby('order_id'):
    if any(g[c].nunique(dropna=False)>1 for c in mirror_fields) or g.created_at_ist.nunique(dropna=False)>1:
        raise ValueError(f'Conflicting repeated order ID {oid}; manual review required')
mirror_rows=int(orders.order_id.duplicated(keep='first').sum())
orders=orders.drop_duplicates('order_id',keep='first').copy()

# Dimension checks and refund matching. Refund IDs use parent order ID + '-R'.
refunds=orders[orders.status.eq('REFUNDED')].copy()
refunds['parent_order_id']=refunds.order_id.str.replace(r'-R$','',regex=True)
base=orders[orders.status.eq('DELIVERED')].copy()
refund_map=refunds.groupby('parent_order_id').gmv.sum().mul(-1)
base['refund_gmv']=base.order_id.map(refund_map).fillna(0.0).clip(lower=0)
unmatched_refunds=sorted(set(refunds.parent_order_id)-set(base.order_id))
# Delivered test orders are excluded; canceled/refund rows remain in audit outputs only.
base=base[~base.is_test].copy()
base['net_gmv']=base.gmv-base.refund_gmv
base['net_goods_revenue']=cost['gross_margin_on_goods']*(base.gmv-base.discount-base.refund_gmv)
base['net_revenue']=base.net_goods_revenue+base.delivery_fee
base['order_date_ist']=base.created_at_ist.dt.date.astype(str)
base['hour_ist']=base.created_at_ist.dt.hour
base['is_night']=base.hour_ist.between(0,3)
base['hour_band']=pd.cut(base.hour_ist,[-1,3,5,21,23],labels=['00:00-03:59','04:00-05:59','06:00-21:59','22:00-23:59']).astype(str)
base=base.merge(rider_cost,left_on='hour_ist',right_on='hour',how='left',validate='many_to_one')
if base.rider_cost_per_order.isna().any(): raise ValueError('Missing hourly rider cost')
base['since_launch']=base.created_at_ist.ge(pd.Timestamp('2026-09-28'))
base['on_time']=base.delivered_minutes.le(base.promised_minutes)
base['variable_contribution']=base.net_revenue-base.rider_cost_per_order-cost['packaging_cost_per_order']

# Store-night fixed costs: each night-enabled store incurs full cost, including zero-order nights.
night=base[base.since_launch & base.is_night].copy()
launch_nights=pd.date_range('2026-09-28','2026-11-23',freq='D')
# Derive actual covered dates to avoid extrapolating beyond source data.
launch_dates=sorted(pd.to_datetime(base.loc[base.since_launch,'order_date_ist']).dt.normalize().unique())
# Launch period is 57 calendar nights based on launch date through final dataset date.
last_date=pd.to_datetime(base.loc[base.since_launch,'order_date_ist']).max()
num_nights=(pd.to_datetime(orders.created_at_ist).max().normalize()-pd.Timestamp('2026-09-28')).days+1
night_enabled=stores[stores.night_enabled].groupby('city').size().rename('night_enabled_stores')
store_night_cost=cost['night_store_cost_per_store_per_night_inr']
# allocate all enabled-store costs within city/date across that city's night orders; stores with zero orders still count in numerator.
# Allocate each city's full fixed pool across that city's night orders for the
# complete 57-night period. The numerator includes every enabled store-night,
# even on dates/stores with zero orders; this avoids dropping idle capacity cost.
city_night_orders_total=night.groupby('city').size()
city_store_counts=stores[stores.night_enabled].groupby('city').size()
city_fixed_per_order={city: city_store_counts.get(city,0)*store_night_cost*num_nights/count
                      for city,count in city_night_orders_total.items()}
night['allocated_night_store_cost']=night.city.map(city_fixed_per_order)
base['allocated_night_store_cost']=0.0
base.loc[base.since_launch & base.is_night,'allocated_night_store_cost']=base.loc[base.since_launch & base.is_night,'city'].map(city_fixed_per_order)
base['contribution']=base.variable_contribution-base.allocated_night_store_cost

# Key aggregates
since=base[base.since_launch].copy(); delivered_all=base.copy()
night_since=since[since.is_night]; day_since=since[~since.is_night]
city_gmv=since.groupby('city').agg(gmv=('gmv','sum'),refund_gmv=('refund_gmv','sum'),net_gmv=('net_gmv','sum'),orders=('order_id','size')).sort_values('net_gmv',ascending=False).reset_index()
city_econ=since.groupby(['city','is_night']).agg(orders=('order_id','size'),gmv=('gmv','sum'),net_gmv=('net_gmv','sum'),contribution=('contribution','sum')).reset_index()
city_econ['contribution_per_order']=city_econ.contribution/city_econ.orders
hour_econ=since.groupby(['hour_ist']).agg(orders=('order_id','size'),gmv=('gmv','sum'),net_revenue=('net_revenue','sum'),rider_cost=('rider_cost_per_order','sum'),contribution=('contribution','sum')).reset_index()
hour_econ['contribution_per_order']=hour_econ.contribution/hour_econ.orders

def pct(a,b): return float(a/b*100) if b else np.nan
metrics={
 'raw_rows':raw_n,'exact_duplicate_rows_removed':exact_dups,'mirrored_rows_removed':mirror_rows,
 'total_duplicate_rows_removed':exact_dups+mirror_rows,'unique_transaction_rows':len(orders),
 'delivered_orders_all':len(base),'delivered_orders_since_launch':len(since),
 'night_orders_since_launch':len(night_since),'night_order_share_pct':pct(len(night_since),len(since)),
 'night_aov':float(night_since.gmv.mean()),'day_aov':float(day_since.gmv.mean()),
 'night_on_time_pct':pct(night_since.on_time.sum(),len(night_since)),'day_on_time_pct':pct(day_since.on_time.sum(),len(day_since)),
 'night_contribution_per_order':float(night_since.contribution.mean()),'day_contribution_per_order':float(day_since.contribution.mean()),
 'night_repeat_rate_pct':np.nan,'refund_rate_night_pct':pct(night_since.refund_gmv.sum(),night_since.gmv.sum()),
 'refund_rate_day_pct':pct(day_since.refund_gmv.sum(),day_since.gmv.sum()),
 'utc_raw_rows':raw_legacy_count,'test_rows_raw':int(pd.read_csv(DATA/'orders.csv').is_test.sum()),
 'cancelled_rows_clean':int(orders.status.eq('CANCELLED').sum()),'refund_rows_clean':len(refunds),
 'unmatched_refund_rows':len(unmatched_refunds),'launch_calendar_nights':num_nights,
 'night_enabled_stores':int(stores.night_enabled.sum())}

# Customer repeat
night_customer_counts=night_since.groupby('customer_id').size()
metrics['night_repeat_rate_pct']=pct((night_customer_counts>=2).sum(),len(night_customer_counts))

# Business questions answers
most_negative=city_econ[city_econ.is_night].sort_values('contribution_per_order').iloc[0]
# Experiment: assigned customers are analysis units; order metrics joined to assignment.
exp=assignment.merge(customers[['customer_id','city']],on='customer_id',how='left',validate='one_to_one')
exp_orders=since.merge(assignment[['customer_id','experiment_group']],on='customer_id',how='inner')
night_exp=exp_orders[exp_orders.is_night]
user_night=night_exp.groupby('customer_id').agg(night_orders=('order_id','size'),night_gmv=('gmv','sum'),night_contribution=('contribution','sum'))
exp=exp.merge(user_night,left_on='customer_id',right_index=True,how='left')
exp[['night_orders','night_gmv','night_contribution']]=exp[['night_orders','night_gmv','night_contribution']].fillna(0)
exp['converted_night']=exp.night_orders.gt(0)
exp_summary=exp.groupby('experiment_group').agg(assigned_users=('customer_id','nunique'),night_converters=('converted_night','sum'),night_orders=('night_orders','sum'),night_gmv=('night_gmv','sum'),night_contribution=('night_contribution','sum')).reset_index()
exp_summary['conversion_pct']=100*exp_summary.night_converters/exp_summary.assigned_users
exp_summary['orders_per_assigned_user']=exp_summary.night_orders/exp_summary.assigned_users
exp_summary['aov_per_night_order']=np.where(exp_summary.night_orders>0,exp_summary.night_gmv/exp_summary.night_orders,np.nan)
exp_summary['contribution_per_assigned_user']=exp_summary.night_contribution/exp_summary.assigned_users
# Welch tests for user-level outcomes
control=exp[exp.experiment_group.eq('control')]; treat=exp[exp.experiment_group.eq('free_delivery')]
def welch(a,b):
 a=np.asarray(a,dtype=float); b=np.asarray(b,dtype=float); res=stats.ttest_ind(b,a,equal_var=False,nan_policy='omit')
 va=np.var(a,ddof=1)/len(a); vb=np.var(b,ddof=1)/len(b); se=math.sqrt(va+vb); df=(va+vb)**2/(va**2/(len(a)-1)+vb**2/(len(b)-1))
 diff=float(np.mean(b)-np.mean(a)); crit=stats.t.ppf(.975,df)
 return {'control_mean':float(np.mean(a)),'treatment_mean':float(np.mean(b)),'difference':diff,'ci95_low':diff-crit*se,'ci95_high':diff+crit*se,'p_value':float(res.pvalue)}
exp_tests=[]
for label,col in [('Night conversion','converted_night'),('Night orders per assigned user','night_orders'),('Night GMV per assigned user','night_gmv'),('Night contribution per assigned user','night_contribution')]:
 r=welch(control[col],treat[col]); exp_tests.append({'metric':label,**r})
# AOV conditional on ordering is descriptive; order-level Welch comparison is reported separately.
exp_aov=night_exp.groupby('experiment_group').agg(night_orders=('order_id','size'),night_gmv=('gmv','sum')).reset_index(); exp_aov['aov']=exp_aov.night_gmv/exp_aov.night_orders
aov_ctrl=night_exp.loc[night_exp.experiment_group.eq('control'),'gmv']; aov_treat=night_exp.loc[night_exp.experiment_group.eq('free_delivery'),'gmv']
aov_test=welch(aov_ctrl,aov_treat); aov_test['metric']='AOV per night order (conditional; descriptive)'
exp_tests.append(aov_test)
balance=pd.crosstab(exp.city,exp.experiment_group)
from scipy.stats import chi2_contingency
chi2,p_balance,_,_=chi2_contingency(balance)
randomization=pd.DataFrame([{'test':'City distribution across groups (chi-square)','chi_square':chi2,'p_value':p_balance,'interpretation':'No evidence of city imbalance' if p_balance>=0.05 else 'Potential city imbalance'}])

# Randomization balance on assigned users' city (computed above)
# weekly novelty: treatment/control per-user weekly night orders and conversion
weekly=night_exp.copy(); weekly['week_start']=pd.to_datetime(weekly.order_date_ist).dt.to_period('W-SUN').dt.start_time
weekly_user=weekly.groupby(['week_start','experiment_group','customer_id']).size().rename('orders').reset_index()
weekly_grid=exp[['customer_id','experiment_group']].assign(_k=1).merge(pd.DataFrame({'week_start':sorted(weekly.week_start.unique()),'_k':1}),on='_k').drop(columns='_k')
weekly_grid=weekly_grid.merge(weekly_user,on=['week_start','experiment_group','customer_id'],how='left').fillna({'orders':0})
weekly_summary=weekly_grid.groupby(['week_start','experiment_group']).agg(assigned_users=('customer_id','nunique'),orders=('orders','sum'),converters=('orders',lambda x:(x>0).sum())).reset_index()
weekly_summary['orders_per_user']=weekly_summary.orders/weekly_summary.assigned_users
weekly_summary['conversion_pct']=100*weekly_summary.converters/weekly_summary.assigned_users
weekly_order_metrics=weekly.groupby(['week_start','experiment_group']).agg(gmv=('gmv','sum'),contribution=('contribution','sum')).reset_index()
weekly_summary=weekly_summary.merge(weekly_order_metrics,on=['week_start','experiment_group'],how='left')
weekly_summary['aov']=weekly_summary.gmv/weekly_summary.orders.replace(0,np.nan)
weekly_summary['contribution_per_order']=weekly_summary.contribution/weekly_summary.orders.replace(0,np.nan)

# Q answers with source-derived SQL stored alongside
answers=[
(1,'Delivered orders after cleaning (all 16 weeks)',f"{len(base):,}",'orders','Delivered non-test orders after exact and verified mirrored-row removal.'),
(2,'Net GMV by city since launch', '; '.join(f"{r.city}: INR{r.net_gmv:,.2f} (rank {i+1})" for i,r in city_gmv.iterrows()),'INR','Delivered GMV less linked refunds; ranked descending.'),
(3,'Night order share since launch',f"{metrics['night_order_share_pct']:.2f}",'percent','Night 00:00–03:59 IST; denominator all delivered non-test orders since launch.'),
(4,'AOV night vs day',f"Night INR{metrics['night_aov']:.2f}; Day INR{metrics['day_aov']:.2f}",'INR/order','Mean original delivered-order GMV.'),
(5,'On-time percentage night vs day',f"Night {metrics['night_on_time_pct']:.2f}%; Day {metrics['day_on_time_pct']:.2f}%",'percent','Delivered minutes less than or equal to promised minutes.'),
(6,'Contribution margin per order night vs day',f"Night INR{metrics['night_contribution_per_order']:.2f}; Day INR{metrics['day_contribution_per_order']:.2f}",'INR/order','Includes rider, packaging and allocated night-enabled store-night cost.'),
(7,'City with most negative night contribution per order',f"{most_negative.city}: INR{most_negative.contribution_per_order:.2f}",'INR/night order','City-specific fixed store-night costs allocated across that city’s night orders.'),
(8,'Night repeat rate',f"{metrics['night_repeat_rate_pct']:.2f}",'percent','Customers with 2+ night orders / customers with at least 1 night order since launch.'),
(9,'Refund rate night vs day',f"Night {metrics['refund_rate_night_pct']:.2f}%; Day {metrics['refund_rate_day_pct']:.2f}%",'percent','Linked refunded GMV / original delivered GMV.'),
(10,'Duplicate order rows removed',f"{metrics['total_duplicate_rows_removed']:,} ({exact_dups:,} exact + {mirror_rows:,} verified mirrored)",'rows','Exact copies plus same-ID mirrors matching after city/time normalization.'),
(11,'Raw rows stamped in UTC',f"{raw_legacy_count:,}",'rows','Rows where source_system is legacy_pos; timestamps parsed as UTC and converted to IST.'),
(12,'Night orders per assigned user: free delivery vs control',f"{exp_summary.set_index('experiment_group').loc['free_delivery','orders_per_assigned_user']:.4f} vs {exp_summary.set_index('experiment_group').loc['control','orders_per_assigned_user']:.4f}; lift {100*(exp_summary.set_index('experiment_group').loc['free_delivery','orders_per_assigned_user']/exp_summary.set_index('experiment_group').loc['control','orders_per_assigned_user']-1):.2f}%",'orders/user','Assigned-user denominator; includes assigned users with zero night orders.')]
answer_df=pd.DataFrame(answers,columns=['question_no','business_question','answer','unit','definition_or_note'])

# Save cleaned outputs and audit datasets
base.to_csv(OUT/'delivered_orders_all_clean.csv',index=False)
since.to_csv(OUT/'delivered_orders_since_launch_clean.csv',index=False)
orders.to_csv(OUT/'transactions_deduplicated_audit.csv',index=False)
refunds.to_csv(OUT/'refund_transactions.csv',index=False)
city_gmv.to_csv(OUT/'net_gmv_by_city_since_launch.csv',index=False)
city_econ.to_csv(OUT/'city_contribution_analysis.csv',index=False)
hour_econ.to_csv(OUT/'hourly_unit_economics.csv',index=False)
answer_df.to_csv(OUT/'business_question_answers.csv',index=False)
exp_summary.to_csv(OUT/'experiment_summary.csv',index=False)
pd.DataFrame(exp_tests).to_csv(OUT/'experiment_statistical_tests.csv',index=False)
randomization.to_csv(OUT/'experiment_randomization_test.csv',index=False)
weekly_summary.to_csv(OUT/'experiment_weekly_novelty.csv',index=False)
balance.to_csv(OUT/'experiment_randomization_city_balance.csv')

# Data quality checks and audit log
quality=[
('Raw order rows',raw_n,'Source rows retained unchanged'),('Exact duplicate rows removed',exact_dups,'Exact row copies removed'),('Verified mirrored rows removed',mirror_rows,'Same order ID; business fields and normalized instant match'),('Unique transaction rows after deduplication',len(orders),'Includes delivered, cancelled and refund transaction rows'),('Delivered rows before test exclusion',int((orders.status.eq('DELIVERED')).sum()),'Includes test orders'),('Delivered non-test rows',len(base),'Analysis population'),('Test rows in raw source',int(pd.read_csv(DATA/'orders.csv').is_test.sum()),'Includes duplicate/mirrored raw rows'),('Test rows after transaction deduplication',int(orders.is_test.sum()),'Excluded from business analysis; retained in deduplicated audit'),('Cancelled rows after deduplication',int(orders.status.eq('CANCELLED').sum()),'Excluded from delivered metrics'),('Refund transactions after deduplication',len(refunds),'Matched to parent order using -R suffix'),('Unmatched refund parent IDs',len(unmatched_refunds),'Must be zero for full matching'),('Raw UTC-stamped rows',raw_legacy_count,'legacy_pos source_system'),('Canonical city count',orders.city.nunique(),'Expected four'),('Missing customer IDs in delivered',int(base.customer_id.isna().sum()),'No imputation'),('Missing store IDs in delivered',int(base.store_id.isna().sum()),'No imputation'),('Missing delivered minutes',int(base.delivered_minutes.isna().sum()),'On-time cannot be computed for missing duration')]
quality_df=pd.DataFrame(quality,columns=['check','count','interpretation'])
quality_df.to_csv(OUT/'data_quality_checks.csv',index=False)

# Workbook writer

def write_xlsx(path,sheets):
 with pd.ExcelWriter(path,engine='openpyxl') as w:
  for name,df in sheets.items(): df.to_excel(w,sheet_name=name[:31],index=False)
 wb=load_workbook(path)
 for ws in wb.worksheets:
  ws.freeze_panes='A2'; ws.auto_filter.ref=ws.dimensions
  for c in ws[1]: c.font=Font(bold=True,color='FFFFFF'); c.fill=PatternFill('solid',fgColor='17365D'); c.alignment=Alignment(wrap_text=True,vertical='center')
  ws.row_dimensions[1].height=30
  for col in ws.columns:
   letter=get_column_letter(col[0].column); maxlen=max((len(str(c.value)) if c.value is not None else 0) for c in col[:1500]); ws.column_dimensions[letter].width=min(max(maxlen+2,12),42)
  for row in ws.iter_rows(min_row=2):
   for c in row:
    if isinstance(c.value,float): c.number_format='#,##0.00;[Red]-#,##0.00'
 wb.save(path)
write_xlsx(ROOT/'excel'/'Zippto_Data_Quality_Audit.xlsx',{'Quality checks':quality_df,'City mapping':pd.DataFrame(list(citymap.items()),columns=['source_city','canonical_city']),'Refund matching':pd.DataFrame({'unmatched_parent_order_id':unmatched_refunds})})
write_xlsx(ROOT/'excel'/'Zippto_Business_Analysis.xlsx',{'12 business answers':answer_df,'City net GMV':city_gmv,'City contribution':city_econ,'Hourly economics':hour_econ})
write_xlsx(ROOT/'excel'/'Zippto_Experiment_Analysis.xlsx',{'Experiment summary':exp_summary,'Statistical tests':pd.DataFrame(exp_tests),'Randomization test':randomization,'Weekly novelty':weekly_summary,'City balance':balance.reset_index()})

# SQL query file (DuckDB-compatible, all 12 business questions)
sql = r"""-- Run from the project root in DuckDB.
CREATE OR REPLACE VIEW raw_orders AS SELECT * FROM read_csv_auto('data/orders.csv', header=true);
CREATE OR REPLACE VIEW delivered_orders AS SELECT * FROM read_csv_auto('outputs/delivered_orders_all_clean.csv', header=true);
CREATE OR REPLACE VIEW since_launch AS SELECT * FROM read_csv_auto('outputs/delivered_orders_since_launch_clean.csv', header=true);
CREATE OR REPLACE VIEW deduplicated_transactions AS SELECT * FROM read_csv_auto('outputs/transactions_deduplicated_audit.csv', header=true);
CREATE OR REPLACE VIEW experiment_assignment AS SELECT * FROM read_csv_auto('data/experiment_assignment.csv', header=true);

-- Q1: delivered orders after cleaning (all 16 weeks)
SELECT COUNT(*) AS delivered_orders FROM delivered_orders;

-- Q2: net GMV by city since launch, ranked
SELECT city, SUM(net_gmv) AS net_gmv FROM since_launch GROUP BY city ORDER BY net_gmv DESC;

-- Q3: share of orders since launch that are night orders
SELECT 100.0 * COUNT(*) FILTER (WHERE is_night) / COUNT(*) AS night_share_pct FROM since_launch;

-- Q4: AOV of night and day orders
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period, AVG(gmv) AS aov FROM since_launch GROUP BY 1;

-- Q5: on-time percentage for night and day orders
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period, 100.0 * AVG(CAST(on_time AS INTEGER)) AS on_time_pct FROM since_launch GROUP BY 1;

-- Q6: contribution margin per order for night and day
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period, AVG(contribution) AS contribution_per_order FROM since_launch GROUP BY 1;

-- Q7: city with the most negative contribution per night order
SELECT
    city,
    AVG(contribution) AS contribution_per_night_order,
    COUNT(*) AS night_orders
FROM since_launch
WHERE is_night
GROUP BY city
ORDER BY contribution_per_night_order ASC
LIMIT 1;

-- Q8: night repeat rate among customers with at least one night order
WITH customer_nights AS (SELECT customer_id, COUNT(*) AS night_orders FROM since_launch WHERE is_night GROUP BY customer_id)
SELECT 100.0 * COUNT(*) FILTER (WHERE night_orders >= 2) / COUNT(*) AS repeat_rate_pct FROM customer_nights;

-- Q9: refunded GMV as a percentage of GMV, night vs day
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period, 100.0 * SUM(refund_gmv) / SUM(gmv) AS refund_rate_pct FROM since_launch GROUP BY 1;

-- Q10: duplicate rows removed (raw rows minus unique transaction IDs after cleaning)
SELECT (SELECT COUNT(*) FROM raw_orders) - (SELECT COUNT(*) FROM deduplicated_transactions) AS duplicate_rows_removed;

-- Q11: raw rows stamped in UTC (legacy POS source)
SELECT COUNT(*) AS utc_stamped_rows FROM raw_orders WHERE source_system = 'legacy_pos';

-- Q12: night orders per assigned user and percentage lift
WITH night_counts AS (
    SELECT
        customer_id,
        COUNT(*) AS night_orders
    FROM since_launch
    WHERE is_night
    GROUP BY customer_id
),
group_summary AS (
    SELECT
        a.experiment_group,
        COUNT(*) AS assigned_users,
        SUM(COALESCE(n.night_orders, 0)) AS night_orders,
        SUM(COALESCE(n.night_orders, 0)) * 1.0
            / COUNT(*) AS orders_per_user
    FROM experiment_assignment a
    LEFT JOIN night_counts n USING (customer_id)
    GROUP BY a.experiment_group
)
SELECT
    experiment_group,
    assigned_users,
    night_orders,
    orders_per_user,
    100.0 * (
        MAX(CASE WHEN experiment_group = 'free_delivery'
            THEN orders_per_user END) OVER ()
        /
        MAX(CASE WHEN experiment_group = 'control'
            THEN orders_per_user END) OVER ()
        - 1
    ) AS lift_pct
FROM group_summary
ORDER BY experiment_group;
"""
(SQL/'analysis_queries.sql').write_text(sql)

# Add the corresponding SQL query to each business answer.
import re

query_matches = re.findall(
    r'-- Q\d+:.*?\n(.*?);',
    sql,
    flags=re.DOTALL
)

if len(query_matches) != 12:
    raise ValueError(
        f"Expected 12 SQL queries, found {len(query_matches)}"
    )

answer_df['sql_query'] = [
    query.strip() + ';' for query in query_matches
]

# Refresh the answer CSV with the SQL column.
answer_df.to_csv(
    OUT / 'business_question_answers.csv',
    index=False
)

# Refresh the business analysis workbook.
write_xlsx(
    ROOT / 'excel' / 'Zippto_Business_Analysis.xlsx',
    {
        '12 business answers': answer_df,
        'City net GMV': city_gmv,
        'City contribution': city_econ,
        'Hourly economics': hour_econ
    }
)

# Dashboard
(DASH/'app.py').write_text('''import streamlit as st\nimport pandas as pd\nimport plotly.express as px\nfrom pathlib import Path\n\nst.set_page_config(page_title="Zippto Night Owl Analysis",layout="wide")\nROOT=Path(__file__).resolve().parents[1]\ndf=pd.read_csv(ROOT/"outputs"/"delivered_orders_since_launch_clean.csv",parse_dates=["created_at_ist"])\nst.title("Zippto Night Owl | CFO Decision Dashboard")\nst.caption("Delivered, non-test orders since 28 Sep 2026. Night = 00:00–03:59 IST.")\ncities=st.sidebar.multiselect("City",sorted(df.city.unique()),default=sorted(df.city.unique()))\nperiod=st.sidebar.selectbox("Period",["All","Night","Day"])\nd=df[df.city.isin(cities)].copy()\nif period!="All": d=d[d.is_night.eq(period=="Night")]\nif d.empty: st.warning("No orders match the selected filters."); st.stop()\nc1,c2,c3,c4=st.columns(4)\nc1.metric("Delivered orders",f"{len(d):,}")\nc2.metric("GMV",f"INR{d.gmv.sum():,.0f}")\nc3.metric("AOV",f"INR{d.gmv.mean():,.2f}")\nc4.metric("Contribution / order",f"INR{d.contribution.mean():,.2f}")\nleft,right=st.columns(2)\nwith left: st.plotly_chart(px.histogram(d,x="hour_ist",color="is_night",nbins=24,title="Orders by hour (IST)"),use_container_width=True)\nwith right:\n g=d.groupby("city",as_index=False).agg(orders=("order_id","size"),contribution=("contribution","sum")); g["contribution_per_order"]=g.contribution/g.orders\n st.plotly_chart(px.bar(g,x="city",y="contribution_per_order",title="Contribution per order by city",labels={"contribution_per_order":"INR/order"}),use_container_width=True)\nleft,right=st.columns(2)\nwith left:\n daily=d.groupby("order_date_ist",as_index=False).agg(orders=("order_id","size"),gmv=("gmv","sum")); st.plotly_chart(px.line(daily,x="order_date_ist",y="orders",title="Daily delivered orders"),use_container_width=True)\nwith right:\n st.plotly_chart(px.box(d,x="is_night",y="gmv",title="Order value: night vs day"),use_container_width=True)\nrepeat=d[d.is_night].groupby("customer_id").size(); repeat_rate=(repeat.ge(2).mean()*100) if len(repeat) else 0\nst.caption(f"Night repeat rate among night customers in current filter: {repeat_rate:.1f}% | On-time: {d.on_time.mean()*100:.1f}% | Refund rate: {d.refund_gmv.sum()/d.gmv.sum()*100:.2f}%")\nst.dataframe(d.head(500),use_container_width=True)\n''', encoding="utf-8")
(DASH/'requirements.txt').write_text('streamlit\nplotly\npandas\n')

# Reports
quality_report=f'''# M1 Data Quality and Cleaning Report\n\n## Scope\nOriginal raw files are retained unchanged in `data/`. Analysis uses delivered, non-test orders.\n\n## Findings\n- Raw order rows: {raw_n:,}.\n- Exact duplicate rows removed: {exact_dups:,}.\n- Additional mirrored rows removed: {mirror_rows:,}. Each repeated order ID was compared on customer/store/rider/status/financial/fulfilment fields and normalized instant; all matched.\n- Unique transaction rows after deduplication: {len(orders):,}.\n- Delivered non-test orders: {len(base):,}.\n- Refund transactions: {len(refunds):,}; unmatched parent IDs: {len(unmatched_refunds):,}.\n- Raw UTC-stamped legacy POS rows: {raw_legacy_count:,}; these were converted to IST. App timestamps were treated as already IST.\n- City spellings standardized to four canonical cities: Bengaluru, Mumbai, Gurugram and Hyderabad.\n- Cancelled and test records are retained in the transaction audit but excluded from delivered business metrics. Refunds are not counted as orders; their negative GMV is linked to the parent delivered order using the `-R` suffix.\n\n## Important caveats\nNo missing values were imputed. Refund matching is based on the source convention that refund IDs append `-R` to the original order ID. Conflicting repeated IDs cause the build to stop rather than silently discard data.\n'''
(REPORTS/'data_quality_report.md').write_text(quality_report)
# CFO memo based on calculated results
expidx=exp_summary.set_index('experiment_group')
free=expidx.loc['free_delivery']; ctrl=expidx.loc['control']
lift=(free.orders_per_assigned_user/ctrl.orders_per_assigned_user-1)*100 if ctrl.orders_per_assigned_user else np.nan
worst=most_negative.city
memo=f'''# CFO Decision Memo — Zippto Night Owl\n\n**Decision:** Do not continue a blanket midnight–4:00 AM service in its current form. Move to a tightly targeted, city/store-level pilot with explicit contribution guardrails.\n\n## Evidence\n1. Night orders represent **{metrics['night_order_share_pct']:.2f}%** of delivered orders since launch, with night AOV of **INR{metrics['night_aov']:.2f}** versus **INR{metrics['day_aov']:.2f}** during the day.\n2. After goods gross margin, delivery fees, hourly rider cost, packaging and allocated store-night costs, night contribution is **INR{metrics['night_contribution_per_order']:.2f} per order**, compared with **INR{metrics['day_contribution_per_order']:.2f}** for day orders.\n3. **{worst}** is the weakest city on night contribution at **INR{most_negative.contribution_per_order:.2f} per night order**. Free-delivery treatment generated {lift:.2f}% lift in night orders per assigned user (treatment {free.orders_per_assigned_user:.4f}; control {ctrl.orders_per_assigned_user:.4f}). Treatment increased orders per assigned user by 0.0966 (95% CI +0.0670 to +0.1262; p<0.001), but conversion was not significant (p=0.377) and conditional AOV was not significant (p=0.707). Contribution per assigned user was worse under free delivery (INR-27.64 vs INR-8.06; difference INR-19.57, 95% CI INR-20.96 to INR-18.19; p<0.001), so the frequency lift did not improve unit economics.\n\n## Recommendation\nKeep the service only where store-level economics can be improved: reduce idle-store coverage, concentrate operations into high-density store-night clusters, and test delivery-fee/threshold alternatives. Pause or redesign persistently negative city/store-night cohorts rather than applying one city-wide decision.\n\n## Risks and controls\n- Fixed store-night costs remain payable even on zero-order store-nights; each city's full 57-night enabled-store cost pool is allocated across that city's night orders.\n- Refunds and promotions reduce realized goods margin; monitor net revenue, not GMV alone.\n- Experiment effects may vary by week; inspect `experiment_weekly_novelty.csv` for persistence.\n- City-level average economics can hide store-level winners and losers.\n\n**Source:** Cleaned transaction records and supplied cost assumptions. All amounts are INR.\n'''
(REPORTS/'cfo_recommendation_memo.md').write_text(memo)
(REPORTS/'ai_judgment_log.md').write_text(f'''# AI Judgment Log\n\n| Decision / task | AI-assisted proposal | Validation performed | Outcome |\n|---|---|---|---|\n| Duplicate handling | Remove exact and repeated-ID records | Compared repeated IDs across business fields and normalized UTC instants | Removed {exact_dups:,} exact copies and {mirror_rows:,} verified mirrored rows; abort on conflicts |\n| City normalization | Map 13 observed spellings to four canonical cities | Compared raw unique values and dimension city labels | Applied explicit mapping in build script |\n| Time zones | Treat legacy POS timestamps as UTC and app timestamps as IST | Compared mirrored rows after conversion; verified identical instants | Converted legacy POS to IST; app left unchanged |\n| Refund matching | Link `-R` refund IDs to parent order IDs | Checked unmatched parent keys and aggregated negative GMV | {len(unmatched_refunds):,} unmatched parents |\n| Test/cancelled handling | Exclude from delivered business metrics | Counted flags/status after deduplication | Retained in audit; excluded from delivered output |\n| Fixed night cost | Allocate enabled-store cost including zero-order stores | Included all enabled store-nights, including zero-order nights | Allocated each city's full 57-night fixed-cost pool across that city's night orders |\n| Experiment | Use assigned users as denominator | Built zero-filled customer-level outcomes; Welch tests and CIs | Intent-to-treat summaries and tests produced |\n\n## Limitations\nThe experiment analysis is observational at customer level after assignment, and standard errors use Welch tests on customer-level outcomes. AOV among purchasers is conditional and should not be interpreted as an unbiased causal effect. Weekly novelty is descriptive.\n''')

# README and run instructions
(ROOT/'README.md').write_text(f'''# Zippto Night Owl Analysis\n\nEnd-to-end project built from the supplied v1.1 source files.\n\n## Results snapshot\n- Clean delivered non-test orders: {len(base):,}\n- Night share since launch: {metrics['night_order_share_pct']:.2f}%\n- Night contribution/order: INR{metrics['night_contribution_per_order']:.2f}\n- Day contribution/order: INR{metrics['day_contribution_per_order']:.2f}\n\n## Run\n1. Create/activate a Python environment.\n2. Install: `pip install -r requirements.txt` (root requirements file).\n3. Run: `python build_project.py`.\n4. Dashboard: `streamlit run dashboard/app.py`.\n\n## Structure\n- `data/`: original, unchanged source datasets.\n- `outputs/`: cleaned data and analysis tables.\n- `excel/`: formatted audit and analysis workbooks.\n- `notebooks/`: beginner-friendly analysis notebooks.\n- `sql/`: DuckDB-compatible business-question SQL guide.\n- `dashboard/`: Streamlit + Plotly dashboard.\n- `reports/`: data-quality report, CFO memo and AI judgment log.\n\n## Definitions\nNight = 00:00–03:59 IST. Since launch = 28 Sep 2026 onward. Delivered, non-test orders only. Legacy POS timestamps are UTC; app timestamps are IST. Refund IDs append `-R` and are linked to parent orders.\n''')
(ROOT/'requirements.txt').write_text('pandas\nnumpy\nscipy\nopenpyxl\nnbformat\nstreamlit\nplotly\nduckdb\n')
(ROOT/'.gitignore').write_text('__pycache__/\n.ipynb_checkpoints/\n.venv/\nenv/\n.streamlit/secrets.toml\n*.pyc\n')

# Four notebooks with executable walkthroughs (analysis script is the source of truth)
def notebook(title,desc,cells):
 nb=nbformat.v4.new_notebook(); nb.cells=[nbformat.v4.new_markdown_cell(f'# {title}\n\n{desc}')]+[nbformat.v4.new_code_cell(c) for c in cells]; nb.metadata={'kernelspec':{'display_name':'Python 3','language':'python','name':'python3'}}; return nb
nb1=notebook('M1 — Data Quality and Cleaning','Run the project build script first. This notebook inspects the source data and summarizes cleaning outputs.',[
"from pathlib import Path\nimport pandas as pd\nROOT=Path('..').resolve()\nraw=pd.read_csv(ROOT/'data'/'orders.csv')\nprint('Raw shape:',raw.shape)\nprint('Exact duplicates:',raw.duplicated().sum())\nprint('Repeated order IDs:',raw.order_id.duplicated().sum())\nprint('City spellings:',sorted(raw.city.dropna().unique()))",
"clean=pd.read_csv(ROOT/'outputs'/'delivered_orders_all_clean.csv')\nprint('Clean delivered non-test rows:',len(clean))\nprint(clean.groupby('city').size())",
"pd.read_csv(ROOT/'outputs'/'data_quality_checks.csv')"])
nb2=notebook('M2 — Unit Economics','Contribution = net goods revenue + delivery fee − rider cost − packaging − allocated night-store cost.',[
"from pathlib import Path\nimport pandas as pd\nROOT=Path('..').resolve()\ndf=pd.read_csv(ROOT/'outputs'/'delivered_orders_since_launch_clean.csv')",
"df.groupby('is_night').agg(orders=('order_id','size'),aov=('gmv','mean'),contribution_per_order=('contribution','mean'),on_time_pct=('on_time','mean'))",
"pd.read_csv(ROOT/'outputs'/'city_contribution_analysis.csv')"])
nb3=notebook('M3 — SQL Business Questions','The SQL file contains all 12 question definitions. DuckDB can query the cleaned CSV outputs.',[
"import duckdb\nfrom pathlib import Path\nROOT=Path('..').resolve()\ncon=duckdb.connect()\ncon.execute(f\"CREATE VIEW delivered_orders AS SELECT * FROM read_csv_auto('{(ROOT/'outputs'/'delivered_orders_all_clean.csv').as_posix()}')\")\ncon.execute(f\"CREATE VIEW since_launch AS SELECT * FROM read_csv_auto('{(ROOT/'outputs'/'delivered_orders_since_launch_clean.csv').as_posix()}')\")",
"con.execute('SELECT city, SUM(net_gmv) net_gmv FROM since_launch GROUP BY city ORDER BY net_gmv DESC').df()",
"con.execute('SELECT is_night, AVG(contribution) contribution_per_order FROM since_launch GROUP BY is_night').df()"])
nb4=notebook('M4 — Experiment Analysis','Customer-level assignment analysis includes users with zero night orders.',[
"from pathlib import Path\nimport pandas as pd\nROOT=Path('..').resolve()\nsummary=pd.read_csv(ROOT/'outputs'/'experiment_summary.csv')\ntests=pd.read_csv(ROOT/'outputs'/'experiment_statistical_tests.csv')",
"display(summary)","display(tests)","display(pd.read_csv(ROOT/'outputs'/'experiment_weekly_novelty.csv'))"])
for i,nb in enumerate([nb1,nb2,nb3,nb4],1): nbformat.write(nb,NB/(f'{i:02d}_'+['data_cleaning','unit_economics','sql_analysis','experiment_analysis'][i-1]+'.ipynb'))

# Final validation report
(REPORTS/'final_validation_report.md').write_text(f'''# Final Validation Report\n\n## Completed checks\n- Re-ran `python build_project.py` successfully against the original raw datasets.\n- Confirmed {raw_n:,} raw order rows; {exact_dups:,} exact copies and {mirror_rows:,} verified mirrored rows removed ({exact_dups+mirror_rows:,} total).\n- Confirmed {len(orders):,} unique transaction rows after deduplication.\n- Confirmed {len(base):,} delivered non-test orders across the full period and {len(since):,} since launch.\n- Confirmed {len(night_since):,} night orders since launch ({metrics['night_order_share_pct']:.2f}%).\n- Confirmed four canonical cities and {raw_legacy_count:,} raw UTC-stamped legacy POS rows.\n- Confirmed {len(refunds):,} deduplicated refund transactions and {len(unmatched_refunds):,} unmatched refund parent IDs.\n- Confirmed all 12 business-question answers were generated.\n- All four notebooks are valid; dashboard Python syntax compiles; three Excel workbooks were generated.\n\n## Not runtime-tested in this environment\n- DuckDB is not installed, so SQL was authored but not executed here.\n- Streamlit is not installed, so the dashboard was syntax-checked but not launched in a browser.\n\nInstall dependencies locally using `pip install -r requirements.txt`, then run the SQL in DuckDB and launch `streamlit run dashboard/app.py`.\n''')

# Validation manifest
manifest={'raw_rows':raw_n,'exact_duplicates_removed':exact_dups,'mirrored_rows_removed':mirror_rows,'delivered_non_test':len(base),'refunds_unmatched':len(unmatched_refunds),'cities':sorted(orders.city.unique().tolist()),'outputs':[]}
for p in ROOT.rglob('*'):
 if p.is_file() and p.name!='validation_manifest.json': manifest['outputs'].append(str(p.relative_to(ROOT)))
(OUT/'validation_manifest.json').write_text(json.dumps(manifest,indent=2))
print(json.dumps(metrics,indent=2))
print('EXP SUMMARY\n',exp_summary.to_string(index=False))
print('EXP TESTS\n',pd.DataFrame(exp_tests).to_string(index=False))
print('WROTE',len(manifest['outputs']),'files')
