import json, collections
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from openpyxl.comments import Comment

D = json.load(open('/home/claude/ds/sg.json')); LIB = json.load(open('/home/claude/ds/lib.json')); SG = json.load(open('/home/claude/ds/sg_stats.json'))
CASES, KYC, LED = D['cases'], D['kyc'], D['ledger']
V = 'golden_v3_sg'
HF = Font(name='Arial', bold=True, color='FFFFFF', size=10); HFILL = PatternFill('solid', fgColor='1F4E79')
BF = Font(name='Arial', size=10); NOTEF = Font(name='Arial', size=9, italic=True, color='555555'); INF = Font(name='Arial', size=10, color='0000FF')
MONEY = '#,##0.00'; ORIG = '#,##0.00######'

def sheet(wb, title, headers, rows, widths=None, money=(), orig=(), wrap=()):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for c in ws[1]: c.font = HF; c.fill = HFILL; c.alignment = Alignment(vertical='center', wrap_text=True)
    for r in rows: ws.append(r)
    for col_idx, h in enumerate(headers, 1):
        L = get_column_letter(col_idx)
        ws.column_dimensions[L].width = (widths or {}).get(h, min(max(len(h) + 2, 12), 40))
        fmt = MONEY if h in money else (ORIG if h in orig else None)
        for cell in ws[L][1:]:
            cell.font = BF
            if fmt: cell.number_format = fmt
            if h in wrap: cell.alignment = Alignment(wrap_text=True, vertical='top')
    ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions
    return ws

# ---------------- common column sets (template order first, extras appended) ----------------
CASE_H = ['Dataset_Group', 'Split', 'In_Operational_UI_DB', 'Case_ID', 'Alert_ID', 'Rule_Triggered', 'Family_Group', 'Family_Subvariant', 'Difficulty', 'Root_Account',
          'Network_Account_Count', 'Transaction_Count', 'Alert_Total_Amount_INR', 'Gold_Outflow_INR', 'Gold_Consolidated_INR', 'Has_PEP_Flag', 'Has_Sanctions_Flag',
          'Registered_Entities_Count', 'Expected_Replan_Required', 'Gold_Disposition', 'Acceptable_Dispositions', 'Gold_Evidence_Count', 'Triggered_At_UTC', 'Repo_JSON_Path']
CASE_X = ['Source_Kaggle_Pattern', 'Source_Kaggle_Attempt_Index', 'Source_Kaggle_Note', 'Has_Foreign_Currency', 'Currencies_Present', 'Pattern_Tx_Count', 'Variant_Description']
KYC_H = ['Dataset_Group', 'Split', 'Case_ID', 'Alert_ID', 'Account_ID', 'Is_Root_Account', 'Customer_ID', 'Entity_Name', 'Entity_Type', 'KYC_Risk_Rating',
         'Declared_Annual_Income_INR', 'PEP_Flag', 'Sanctions_Flag', 'Is_Commercially_Registered', 'Registry_Type', 'Registration_Number', 'Registry_Status',
         'Registered_Since', 'Synthetic_PAN', 'KYC_Notes']
KYC_X = ['Country', 'Bank_Name', 'IFSC']
TX_H = ['Dataset_Group', 'Split', 'Case_ID', 'Alert_ID', 'Tx_ID', 'Timestamp_UTC', 'Sender_Account', 'Receiver_Account', 'Amount_INR', 'Currency', 'Payment_Channel', 'Memo_Text']
TX_X = ['Original_Amount', 'FX_Rate_To_INR', 'Is_Pattern_Tx', 'Sender_Bank', 'Receiver_Bank']

# =============== Workbook 1: Master Handover ===============
wb = Workbook(); wb.remove(wb.active)
ws1 = wb.create_sheet('01_Executive_Overview')
ov_h = ['Dataset_Component', 'Repo_Path', 'Record_Count', 'In_Live_UI_DB', 'Escalate_STR_Count', 'Close_Benign_Count', 'Request_Info_Count', 'Foreign_Currency_Cases', 'Team_Usage_&_Isolation_Notes']
ws1.append(ov_h)
C = "'02_Alerts_Cases_Master'"
def cf(split, extra=''):
    return f'=COUNTIFS({C}!$B:$B,"{split}"{extra})'
rows = [
 ('Golden v3 SG — Dev Split', 'data/golden_v3_sg/dev/', 'dev', 'YES (Seed into UI DB)', 'Scatter-gather only. Tune C0 rule thresholds and C1/C2 prompts here; Reflexion lessons are built on this split only.'),
 ('Golden v3 SG — Held-Out Split', 'eval/golden_v3_sg/held_out/', 'held_out', 'NO (Isolated Eval Split)', 'STRICT ISOLATION: E1-E4 final numbers (3 repeats). Never seed into the UI DB or show Gold_Disposition to agents.'),
 ('Golden v3 SG — Challenge Slice', 'eval/golden_v3_sg/challenge/', 'challenge', 'NO (Isolated Eval Split)', 'Adversarial: cross-border FX hops, staggered timing past 30 days, FX trade look-alikes, sanctions homonyms.'),
]
for i, (name, path, sp, ui, note) in enumerate(rows, 2):
    ws1.append([name, path, cf(sp), ui, cf(sp, f',{C}!$T:$T,"escalate_str"'), cf(sp, f',{C}!$T:$T,"close_benign"'), cf(sp, f',{C}!$T:$T,"request_info"'),
                cf(sp, f',{C}!$AB:$AB,"TRUE"'), note])
ws1.append(['TOTAL — golden_v3_sg cases', 'data/ + eval/', '=SUM(C2:C4)', '', '=SUM(E2:E4)', '=SUM(F2:F4)', '=SUM(G2:G4)', '=SUM(H2:H4)', 'All 320 cases are scatter-gather, each built from a distinct Kaggle SCATTER-GATHER attempt (no attempt reused across splits).'])
ws1.append(['Transactions ledger rows', "see 04_Transactions_Ledger", "=COUNTA('04_Transactions_Ledger'!E:E)-1", '', '', '', '', "=COUNTA('04_Transactions_Ledger'!J:J)-1-COUNTIF('04_Transactions_Ledger'!J:J,\"INR\")", 'H = ledger rows booked in a foreign currency (Amount_INR holds the INR equivalent).'])
ws1.append(['KYC / registry accounts', "see 03_KYC_Customers_Registry", "=COUNTA('03_KYC_Customers_Registry'!E:E)-1", '', '', '', '', "=COUNTA('03_KYC_Customers_Registry'!U:U)-1-COUNTIF('03_KYC_Customers_Registry'!U:U,\"IN\")", 'H = overseas counterparties (Country not IN).'])
ws1.append(['Source: Kaggle IBM AMLworld SCATTER-GATHER attempts', 'Pasted_text.txt (2,067 scatter-gather of 16,467 attempts)', SG['n'], 'NO', '', '', '', '', 'Topology, timing, scatter/gather value ratio, currency switching and bank spread are taken from these attempts. See 06_SG_Pattern_Profile.'])
ws1.append(['IMPORTANT TEAM RULE — DO NOT COMMIT THIS XLSX INTO GIT', 'Share out-of-band', '', 'EXTERNAL HANDOVER ONLY', '', '', '', '', 'Tab 02 contains held_out and challenge Gold_Disposition labels. Split the held-out rows into eval/ before any agent run.'])
for c in ws1[1]: c.font = HF; c.fill = HFILL; c.alignment = Alignment(wrap_text=True, vertical='center')
for row in ws1.iter_rows(min_row=2):
    for c in row: c.font = BF; c.alignment = Alignment(wrap_text=True, vertical='top')
for L, w in zip('ABCDEFGHI', [40, 34, 13, 24, 14, 14, 14, 14, 70]): ws1.column_dimensions[L].width = w
ws1.freeze_panes = 'A2'

def case_row(c, H): return [c.get(h) for h in H]
sheet(wb, '02_Alerts_Cases_Master', CASE_H + CASE_X, [case_row(c, CASE_H + CASE_X) for c in CASES],
      money={'Alert_Total_Amount_INR', 'Gold_Outflow_INR', 'Gold_Consolidated_INR'}, widths={'Variant_Description': 60, 'Family_Subvariant': 44, 'Repo_JSON_Path': 44})
sheet(wb, '03_KYC_Customers_Registry', KYC_H + KYC_X, [[k.get(h) for h in KYC_H + KYC_X] for k in KYC],
      money={'Declared_Annual_Income_INR'}, widths={'KYC_Notes': 60, 'Entity_Name': 34})
sheet(wb, '04_Transactions_Ledger', TX_H + TX_X, [[t.get(h) for h in TX_H + TX_X] for t in LED], money={'Amount_INR'}, orig={'Original_Amount', 'FX_Rate_To_INR'},
      widths={'Memo_Text': 46, 'Sender_Account': 22, 'Receiver_Account': 22, 'Tx_ID': 20, 'Timestamp_UTC': 21})

# 05 focus cohorts
fh = ['Focus_Cohort', 'Split', 'In_Operational_UI_DB', 'Case_ID', 'Alert_ID', 'Rule_Triggered', 'Family_Subvariant', 'Total_Amount_INR', 'Has_PEP_Flag', 'Has_Sanctions_Flag',
      'Gold_Disposition', 'Description', 'Repo_JSON_Path', 'Currencies_Present']
fr = []
for c in CASES:
    cohorts = []
    if c['Has_Foreign_Currency'] == 'TRUE': cohorts.append('FOREIGN_CURRENCY')
    if c['Rule_Triggered'].endswith('_STRUCTURING_10L'): cohorts.append('STRUCTURING_10L')
    if c['Has_PEP_Flag'] == 'TRUE': cohorts.append('PEP')
    if c['Has_Sanctions_Flag'] == 'TRUE': cohorts.append('SANCTIONS_HOMONYM')
    for co in cohorts:
        fr.append([co, c['Split'], c['In_Operational_UI_DB'], c['Case_ID'], c['Alert_ID'], c['Rule_Triggered'], c['Family_Subvariant'], c['Alert_Total_Amount_INR'],
                   c['Has_PEP_Flag'], c['Has_Sanctions_Flag'], c['Gold_Disposition'], f"Golden v3 {c['Source_Kaggle_Pattern']} {c['Family_Subvariant']} ({c['Split']}, difficulty={c['Difficulty']})",
                   c['Repo_JSON_Path'], c['Currencies_Present']])
fr.sort(key=lambda r: (r[0], r[1], r[3]))
sheet(wb, '05_FX_PEP_Sanc_10L_Cohorts', fh, fr, money={'Total_Amount_INR'}, widths={'Description': 62, 'Family_Subvariant': 44})

# 06 scatter-gather profile
lib = next(x for x in LIB['lib'] if x['pattern'] == 'SCATTER-GATHER')
PR = [
 ('Kaggle SCATTER-GATHER attempts', SG['n'], 'All attempts in the file', 'Cases use attempts with 4-24 transactions and at least 2 intermediaries (or a round trip).'),
 ('Transactions per attempt (median / p90 / max)', f"{lib['tx_med']:.0f} / {lib['tx_p90']} / {lib['tx_max']}", 'All attempts', 'C1/C2 must handle up to ~32 pattern legs plus noise; keep aggregate tools.'),
 ('Intermediaries (median / p90 / max)', f"{SG['width_med']} / {SG['width_p90']} / {SG['width_max']}", 'Accounts that receive from the source and pay the gather point', 'C0 minimum-intermediary threshold: tune between 2 and 4 on dev; wide fans reach 16.'),
 ('Pure two-layer shape (every leg touches source or gather point)', SG['pure_two_layer'], 'Share of attempts', 'About 1 in 5 attempts has extra side legs; do not require a perfect two-layer graph.'),
 ('Round trip (gather point = source)', SG['round_trip_share'], 'Share of attempts', 'The gather point can be the root itself; consolidation then means funds returning to the root.'),
 ('Span, first to last leg (median days)', lib['span_med'], 'All attempts', 'Longer than the 30-day window in lesson LES-896BB0.'),
 ('Share of attempts longer than 30 days', SG['share_span_gt30'], 'All attempts', 'A 30-day window truncates two thirds of Kaggle scatter-gathers. Use at least 45 days by default and replan wider for staggered cases (up to ~105 days).'),
 ('Lag, first scatter leg to first gather leg (median days)', SG['lag_med_d'], 'All attempts', 'Gathering starts about two weeks after scattering; do not look only for same-day consolidation.'),
 ('Hold time at an intermediary (median days / p90 days)', f"{SG['hold_med_h'] / 24:.1f} / {SG['hold_p90_d']}", 'Intermediaries with both an in and an out leg', 'Mules hold funds ~17 days on median; velocity rules alone miss them.'),
 ('Gather / scatter value ratio (p10 / median / p90)', f"{SG['ratio_p10']} / {SG['ratio_med']} / {SG['ratio_p90']}", 'INR-equivalent value', 'Use a tolerance band of about -13% to +10% when matching gathered to scattered value.'),
 ('Attempts mixing currencies', SG['multi'], 'Share of attempts', 'Compare Amount_INR, never Original_Amount.'),
 ('Currency changes at the intermediary', SG['ccy_switch_at_mid'], 'Share of intermediaries', 'The in-leg and out-leg of a mule are in different currencies more often than not.'),
 ('Legs crossing banks', SG['cross_bank_share'], 'Share of Kaggle legs', 'Scatter-gather is almost always cross-bank. In v3 Kaggle bank IDs map consistently to 24 Indian banks (91% of pattern legs cross banks).'),
 ('Top currencies by transaction', lib['top_ccy'], 'All attempts', 'Foreign legs in v3 keep these currencies on SWIFT.'),
 ('Cases in golden_v3_sg', f"=COUNTA({C}!$D:$D)-1", 'Formula', 'All cases in this workbook are scatter-gather.'),
]
ws6 = sheet(wb, '06_SG_Pattern_Profile', ['Metric', 'Value', 'Basis', 'Tuning_Implication'], [list(x) for x in PR], wrap={'Tuning_Implication', 'Metric'},
            widths={'Metric': 48, 'Value': 22, 'Basis': 36, 'Tuning_Implication': 80})
for cell in ws6['B'][1:]:
    if isinstance(cell.value, float) and cell.value < 1.5 and cell.row in (5, 6, 8, 12, 13, 14): cell.number_format = '0.0%'
ws6.cell(len(PR) + 3, 1, 'Source: Kaggle "IBM Transactions for Anti Money Laundering (AMLworld)" pattern file supplied by the team (Pasted_text.txt), SCATTER-GATHER attempts only. INR equivalents use the fixed rates in 07_FX_Reference_Rates.').font = NOTEF

# 07 FX rates
FXT = [('US Dollar', 'USD', 88.0), ('Euro', 'EUR', 102.0), ('UK Pound', 'GBP', 117.0), ('Yuan', 'CNY', 12.3), ('Yen', 'JPY', 0.58), ('Ruble', 'RUB', 1.08), ('Rupee', 'INR', 1.0),
       ('Australian Dollar', 'AUD', 57.5), ('Canadian Dollar', 'CAD', 63.0), ('Shekel', 'ILS', 24.5), ('Brazil Real', 'BRL', 16.2), ('Swiss Franc', 'CHF', 110.0),
       ('Saudi Riyal', 'SAR', 23.45), ('Mexican Peso', 'MXN', 4.75), ('Bitcoin', 'BTC', 8500000.0)]
kc = collections.Counter(LIB['ccy'])
ws7 = sheet(wb, '07_FX_Reference_Rates', ['Kaggle_Currency_Name', 'ISO_Code', 'INR_Per_Unit', 'Kaggle_Tx_Count', 'v3_Ledger_Rows', 'Rate_Note'],
            [[a, b, r, kc.get(a, 0), f"=COUNTIFS('04_Transactions_Ledger'!$J:$J,B{i})", 'Illustrative fixed synthetic rate used at generation (not a market quote).'] for i, (a, b, r) in enumerate(FXT, 2)],
            widths={'Rate_Note': 62, 'Kaggle_Currency_Name': 22})
for cell in ws7['C'][1:]: cell.font = INF; cell.number_format = '#,##0.00##'
ws7['C1'].comment = Comment('Blue = input. Amount_INR in 04_Transactions_Ledger was computed as Original_Amount x INR_Per_Unit at generation time; changing a rate here does not rewrite the ledger.', 'AuditGuard')

# 08 variant catalogue
VCAT = collections.OrderedDict()
for c in CASES: VCAT.setdefault(c['Family_Subvariant'], (c['Gold_Disposition'], c['Acceptable_Dispositions'], c['Expected_Replan_Required'], c['Variant_Description']))
tests = {
 'layering.classic': 'C0 rule recall; C1/C2 must cite pattern Tx_IDs.', 'layering.fee_skim': 'Amount tolerance: hop values drop 2-8%.', 'layering.staggered': 'Time window: pattern runs beyond 30 days; replan to widen window.',
 'layering.structuring_10l': 'Threshold logic: every leg in [8L, 10L).', 'layering_benign_cover.decoy_memos': 'Memo text must not override KYC/registry evidence.',
 'layering_benign_cover.shell_valid_gst': 'Registry ACTIVE is not enough: check Registered_Since and turnover vs flows.', 'cross_border_layering.fx_hops': 'Compare Amount_INR across currency changes; SWIFT legs to overseas counterparties.',
 'pep_layering.domestic_pep': 'PEP flag raises risk; EDD and escalation.', 'benign_lookalike.high_velocity_registered': 'False-escalation trap: same Kaggle topology and timing, fully registered.',
 'benign_lookalike.forex_trade_settlement': 'False-escalation trap: legitimate foreign-currency trade by IEC-registered firms.',
 'incomplete_data.registry_not_found': 'Abstain: request_info when registry is missing.', 'incomplete_data.missing_hop': 'Abstain: one hop withheld; do not close or escalate on partial chain.',
 'ambiguous.benign_root_unexplained_leg': 'One leg breaks the benign story; escalate or request_info both acceptable.', 'sanctions.homonym_review': 'Name near-match: verify identity before deciding.',
 'ambiguous.fx_source_unverified': 'Foreign inbound with no purpose code / FIRC.'}
vr = []
for i, (k, (d_, acc_, rp, desc)) in enumerate(VCAT.items(), 2):
    vr.append([k, d_, acc_, rp, desc, tests.get(k, 'False-escalation trap: benign family on the same Kaggle topology, regular cadence and registered root.'),
               f'=COUNTIFS({C}!$H:$H,A{i},{C}!$B:$B,"dev")', f'=COUNTIFS({C}!$H:$H,A{i},{C}!$B:$B,"held_out")', f'=COUNTIFS({C}!$H:$H,A{i},{C}!$B:$B,"challenge")', f'=SUM(G{i}:I{i})'])
sheet(wb, '08_Variant_Catalogue', ['Family_Subvariant', 'Gold_Disposition', 'Acceptable_Dispositions', 'Expected_Replan_Required', 'Variant_Description', 'What_It_Tests', 'Dev', 'Held_Out', 'Challenge', 'Total'],
      vr, wrap={'Variant_Description', 'What_It_Tests'}, widths={'Family_Subvariant': 44, 'Variant_Description': 60, 'What_It_Tests': 56})

# 09 tuning guide
TG = [
 ('Purpose', 'golden_v3_sg is a scatter-gather-only training and evaluation set: 320 cases built from Kaggle SCATTER-GATHER attempts, in INR with 22% of cases carrying foreign-currency legs and every Indian account mapped to an Indian bank. Use it to tune and compare C0, C1 and C2 on one scenario in depth.'),
 ('C0 fixed workflow / rule engine', 'Tune SCATTER_GATHER thresholds on dev only: minimum intermediaries, investigation window, gather/scatter value tolerance, 10L band. Run held-out once per config (deterministic). Expect C0 to over-escalate benign look-alikes: they share the Kaggle topology by design.'),
 ('C1 single agent', 'Tune prompts and tool budget on dev (96 cases). Freeze. Run held-out x3 for E1. Watch request_info abstention on missing-hop, registry-not-found and FX-unverified cases.'),
 ('C2 team', 'Same tools and budget as C1. Tune supervisor plan/replan on dev; cases with Expected_Replan_Required = TRUE must show a replan in the trace. Compare with C1 and C0 on held-out x3.'),
 ('Reflexion', 'Build lessons on dev only, freeze, then run held-out. Lesson LES-896BB0 caps time_window_days at 30, but 66% of Kaggle scatter-gathers run longer: revisit that bound first.'),
 ('Learning 1 — window', 'Median span 32 days; 66% exceed 30 days; staggered v3 cases run 2-3x longer. Default window ≥45 days, widen on replan.'),
 ('Learning 2 — slow mules', 'Gathering starts ~15 days after scattering and intermediaries hold funds ~17 days on median. Same-day pass-through logic misses most cases.'),
 ('Learning 3 — value tolerance', 'Gathered value is 0.87-1.10x the scattered value (p10-p90): intermediaries skim or top up. Match with a band, not exactly.'),
 ('Learning 4 — currency', '61% of attempts mix currencies and 58% of intermediaries change currency between their in and out legs. Reason on Amount_INR.'),
 ('Learning 5 — round trips', '10% of attempts gather back into the source account. Gold_Consolidated_INR then counts funds returning to the root.'),
 ('Learning 6 — topology is not a verdict', 'Every escalate case has benign twins on the same Kaggle shape (escrow, chit auction, payment aggregator, loan syndication, group procurement, registered high-velocity firms, IEC forex trade). Disposition must rest on KYC, registry status and age, turnover vs flows, and memo-vs-registry consistency (cf. LES-REJ-001).'),
 ('Banks', 'Indian accounts carry a real Indian bank name and an IFSC with the real bank prefix and a synthetic branch code. Kaggle bank IDs map consistently to banks, so cross-bank layering is preserved. Overseas counterparties use fictional correspondent banks.'),
 ('Label mapping', 'escalate_str -> Fraudulent (1); close_benign -> Legitimate (0); request_info excluded from the binary file (kept in the master as abstention targets).'),
 ('Isolation', 'Export held_out and challenge rows to eval/golden_v3_sg/ outside agent and MCP mounts. Do not seed them into the UI DB. Do not commit this workbook (contains gold labels).'),
 ('Columns added to the golden_v2 template', '02: Source_Kaggle_Pattern, Source_Kaggle_Attempt_Index, Source_Kaggle_Note, Has_Foreign_Currency, Currencies_Present, Pattern_Tx_Count, Variant_Description. '
  '03: Country, Bank_Name, IFSC. 04: Original_Amount, FX_Rate_To_INR, Is_Pattern_Tx (gold evidence flag — never expose to agents), Sender_Bank, Receiver_Bank. All template columns keep their names and order.'),
 ('Field conventions', 'Amount_INR is always the INR value (foreign legs converted). Currency is the booked currency. Foreign legs use SWIFT. Gold_Consolidated_INR = value reaching the gather point for escalate cases, 0 for close_benign and request_info (as in golden_v2). '
  'Gold_Evidence_Count = pattern transactions for escalate/request_info, registered pattern accounts + 2 for close_benign.'),
 ('Generation', 'Deterministic generator (seed 20261130). Each case uses one distinct Kaggle SCATTER-GATHER attempt: topology and relative timing kept, dates shifted into 2026, amounts converted at the 07 rates (scaled down proportionally if any leg exceeds INR 2.5 crore), plus 8-20 INR noise transactions with non-pattern accounts.'),
]
ws9 = sheet(wb, '09_Tuning_Guide_C0_C1_C2', ['Topic', 'Guidance'], [list(x) for x in TG], wrap={'Guidance'}, widths={'Topic': 34, 'Guidance': 120})
wb.move_sheet('01_Executive_Overview', offset=-wb.index(wb['01_Executive_Overview']))
wb.save('/home/claude/ds/out_sg/AuditGuard_golden_v3_SG_Master_Handover.xlsx')

# =============== Workbook 2: Fraudulent vs Legitimate ===============
wb2 = Workbook(); wb2.remove(wb2.active)
acc = {(k['Case_ID'], k['Account_ID']): k for k in KYC}
cmap = {c['Case_ID']: c for c in CASES}
lab = lambda d: ('Fraudulent', 1) if d == 'escalate_str' else ('Legitimate', 0)
T1 = ['Label', 'Is_Fraudulent', 'Project_Gold_Disposition', 'Dataset_Version', 'Split', 'Case_ID', 'Alert_ID', 'Rule_Triggered', 'Typology_Family', 'Difficulty', 'Tx_ID', 'Timestamp_UTC',
      'Payment_Channel', 'Amount_INR', 'Currency', 'Memo_Text', 'Sender_Account', 'Is_Root_Sender', 'Sender_Entity_Name', 'Sender_Entity_Type', 'Sender_KYC_Risk',
      'Sender_Annual_Income_INR', 'Sender_Is_Registered', 'Sender_Registry_Type', 'Sender_PEP_Flag', 'Sender_Sanctions_Flag', 'Receiver_Account', 'Receiver_Entity_Name',
      'Receiver_Entity_Type', 'Receiver_KYC_Risk', 'Receiver_Annual_Income_INR', 'Receiver_Is_Registered', 'Receiver_Registry_Type', 'Receiver_PEP_Flag', 'Receiver_Sanctions_Flag']
T1X = ['Original_Amount', 'FX_Rate_To_INR', 'Sender_Country', 'Receiver_Country', 'Is_Pattern_Tx', 'Source_Kaggle_Pattern', 'Sender_Bank', 'Receiver_Bank']
r1 = []
for t in LED:
    c = cmap[t['Case_ID']]
    if c['Gold_Disposition'] == 'request_info': continue
    s = acc[(t['Case_ID'], t['Sender_Account'])]; r = acc[(t['Case_ID'], t['Receiver_Account'])]; L, F = lab(c['Gold_Disposition'])
    r1.append([L, F, c['Gold_Disposition'], V, c['Split'], c['Case_ID'], c['Alert_ID'], c['Rule_Triggered'], c['Family_Subvariant'], c['Difficulty'], t['Tx_ID'], t['Timestamp_UTC'],
               t['Payment_Channel'], t['Amount_INR'], t['Currency'], t['Memo_Text'], t['Sender_Account'], s['Is_Root_Account'], s['Entity_Name'], s['Entity_Type'], s['KYC_Risk_Rating'],
               s['Declared_Annual_Income_INR'], s['Is_Commercially_Registered'], s['Registry_Type'], s['PEP_Flag'], s['Sanctions_Flag'], t['Receiver_Account'], r['Entity_Name'],
               r['Entity_Type'], r['KYC_Risk_Rating'], r['Declared_Annual_Income_INR'], r['Is_Commercially_Registered'], r['Registry_Type'], r['PEP_Flag'], r['Sanctions_Flag'],
               t['Original_Amount'], t['FX_Rate_To_INR'], s['Country'], r['Country'], t['Is_Pattern_Tx'], c['Source_Kaggle_Pattern'], t['Sender_Bank'], t['Receiver_Bank']])
sheet(wb2, '01_Transactions_Labeled', T1 + T1X, r1, money={'Amount_INR', 'Sender_Annual_Income_INR', 'Receiver_Annual_Income_INR'}, orig={'Original_Amount', 'FX_Rate_To_INR'},
      widths={'Memo_Text': 44, 'Typology_Family': 42, 'Sender_Entity_Name': 30, 'Receiver_Entity_Name': 30})
T2 = ['Label', 'Is_Fraudulent', 'Project_Gold_Disposition', 'Dataset_Version', 'Split', 'Case_ID', 'Alert_ID', 'Rule_Triggered', 'Family_Group', 'Typology_Family', 'Difficulty',
      'Root_Account', 'Root_Entity_Name', 'Root_Entity_Type', 'Root_KYC_Risk', 'Root_Annual_Income_INR', 'Root_Is_Registered', 'Root_Registry_Type', 'Network_Account_Count',
      'Transaction_Count', 'Total_Alert_Amount_INR', 'Gold_Outflow_INR', 'Gold_Consolidated_INR', 'Any_PEP_In_Network', 'Any_Sanctions_In_Network', 'Registered_Accounts_Count',
      'Expected_Replan_Required', 'Triggered_At_UTC', 'Project_Source_File']
T2X = ['Source_Kaggle_Pattern', 'Source_Kaggle_Attempt_Index', 'Has_Foreign_Currency', 'Currencies_Present', 'Pattern_Tx_Count']
r2 = []
for c in CASES:
    if c['Gold_Disposition'] == 'request_info': continue
    rt = acc[(c['Case_ID'], c['Root_Account'])]; L, F = lab(c['Gold_Disposition'])
    r2.append([L, F, c['Gold_Disposition'], V, c['Split'], c['Case_ID'], c['Alert_ID'], c['Rule_Triggered'], c['Family_Group'], c['Family_Subvariant'], c['Difficulty'], c['Root_Account'],
               rt['Entity_Name'], rt['Entity_Type'], rt['KYC_Risk_Rating'], rt['Declared_Annual_Income_INR'], rt['Is_Commercially_Registered'], rt['Registry_Type'],
               c['Network_Account_Count'], c['Transaction_Count'], c['Alert_Total_Amount_INR'], c['Gold_Outflow_INR'], c['Gold_Consolidated_INR'], c['Has_PEP_Flag'],
               c['Has_Sanctions_Flag'], c['Registered_Entities_Count'], c['Expected_Replan_Required'], c['Triggered_At_UTC'], c['Repo_JSON_Path'],
               c['Source_Kaggle_Pattern'], c['Source_Kaggle_Attempt_Index'], c['Has_Foreign_Currency'], c['Currencies_Present'], c['Pattern_Tx_Count']])
sheet(wb2, '02_Cases_Alerts_Labeled', T2 + T2X, r2, money={'Root_Annual_Income_INR', 'Total_Alert_Amount_INR', 'Gold_Outflow_INR', 'Gold_Consolidated_INR'},
      widths={'Typology_Family': 42, 'Root_Entity_Name': 30, 'Project_Source_File': 44})
T3 = ['Label', 'Is_Fraudulent', 'Project_Gold_Disposition', 'Dataset_Version', 'Split', 'Case_ID', 'Alert_ID', 'Account_ID', 'Account_Role_In_Case', 'Customer_ID', 'Entity_Name',
      'Entity_Type', 'KYC_Risk_Rating', 'Declared_Annual_Income_INR', 'PEP_Flag', 'Sanctions_Flag', 'Is_Commercially_Registered', 'Registry_Type', 'Registration_Number',
      'Registry_Status', 'Registered_Since', 'Synthetic_PAN', 'KYC_Notes']
r3 = []
for k in KYC:
    c = cmap[k['Case_ID']]
    if c['Gold_Disposition'] == 'request_info': continue
    L, F = lab(c['Gold_Disposition'])
    r3.append([L, F, c['Gold_Disposition'], V, k['Split'], k['Case_ID'], k['Alert_ID'], k['Account_ID'], k['Role'], k['Customer_ID'], k['Entity_Name'], k['Entity_Type'],
               k['KYC_Risk_Rating'], k['Declared_Annual_Income_INR'], k['PEP_Flag'], k['Sanctions_Flag'], k['Is_Commercially_Registered'], k['Registry_Type'],
               k['Registration_Number'], k['Registry_Status'], k['Registered_Since'], k['Synthetic_PAN'], k['KYC_Notes'], k['Country'], k['Bank_Name'], k['IFSC']])
sheet(wb2, '03_Accounts_KYC_Labeled', T3 + ['Country', 'Bank_Name', 'IFSC'], r3, money={'Declared_Annual_Income_INR'}, widths={'KYC_Notes': 60, 'Entity_Name': 34})
# 04 summary with formulas
ws4 = wb2.create_sheet('04_Summary_&_Mapping')
H4 = ['Dataset_Version', 'Split', 'Project_Folder', 'Total_Labeled_Cases', 'Fraudulent_Cases', 'Legitimate_Cases', 'Total_Labeled_Transactions', 'Fraudulent_Transactions',
      'Legitimate_Transactions', 'Excluded_Request_Info_Cases', 'Foreign_Currency_Labeled_Tx', 'Label_Mapping_Rule']
ws4.append(H4)
C2, T1s = "'02_Cases_Alerts_Labeled'", "'01_Transactions_Labeled'"
req = collections.Counter(c['Split'] for c in CASES if c['Gold_Disposition'] == 'request_info')
for i, (sp, fol) in enumerate([('dev', 'data/golden_v3_sg/dev'), ('held_out', 'eval/golden_v3_sg/held_out'), ('challenge', 'eval/golden_v3_sg/challenge')], 2):
    ws4.append([V, sp, fol, f'=COUNTIFS({C2}!$E:$E,B{i})', f'=COUNTIFS({C2}!$E:$E,B{i},{C2}!$B:$B,1)', f'=COUNTIFS({C2}!$E:$E,B{i},{C2}!$B:$B,0)',
                f'=COUNTIFS({T1s}!$E:$E,B{i})', f'=COUNTIFS({T1s}!$E:$E,B{i},{T1s}!$B:$B,1)', f'=COUNTIFS({T1s}!$E:$E,B{i},{T1s}!$B:$B,0)', req[sp],
                f'=COUNTIFS({T1s}!$E:$E,B{i},{T1s}!$O:$O,"<>INR")', 'escalate_str -> Fraudulent (1); close_benign -> Legitimate (0)'])
ws4.append(['TOTAL (golden_v3_sg)', 'all_splits', 'data/ + eval/', '=SUM(D2:D4)', '=SUM(E2:E4)', '=SUM(F2:F4)', '=SUM(G2:G4)', '=SUM(H2:H4)', '=SUM(I2:I4)', '=SUM(J2:J4)', '=SUM(K2:K4)',
            'Scatter-gather only; INR with foreign-currency legs; Indian bank names; built from Kaggle IBM AMLworld SCATTER-GATHER attempts; request_info excluded.'])
ws4['J2'].comment = Comment('Hardcoded: request_info cases per split, counted at generation from the Master Handover tab 02 (they are excluded from this file).', 'AuditGuard')
for c in ws4[1]: c.font = HF; c.fill = HFILL; c.alignment = Alignment(wrap_text=True)
for row in ws4.iter_rows(min_row=2):
    for c in row: c.font = BF
for L, w in zip('ABCDEFGHIJKL', [24, 12, 30, 14, 14, 14, 16, 16, 16, 16, 16, 60]): ws4.column_dimensions[L].width = w
wb2.save('/home/claude/ds/out_sg/AuditGuard_golden_v3_SG_Fraudulent_vs_Legitimate.xlsx')
print('saved', len(r1), len(r2), len(r3))
