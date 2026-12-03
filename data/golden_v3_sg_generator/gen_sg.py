"""AuditGuard golden_v3_ibm generator.
Builds AML investigation cases from IBM AMLworld (Kaggle) laundering-pattern attempts,
mapped to the AuditGuard golden_v2 schema (INR, Indian channels/KYC) with foreign-currency legs kept.
Deterministic: SEED fixed.
"""
import json, random, datetime as dt, collections, math, string
SEED = 20261130
R = random.Random(SEED)
ATT = json.load(open('/home/claude/ds/ibm_attempts.json'))
VERSION = 'golden_v3_sg'

FX = {  # Kaggle currency -> (ISO, INR per unit) ILLUSTRATIVE fixed reference rates
 'US Dollar': ('USD', 88.0), 'Euro': ('EUR', 102.0), 'Yuan': ('CNY', 12.3), 'UK Pound': ('GBP', 117.0),
 'Ruble': ('RUB', 1.08), 'Yen': ('JPY', 0.58), 'Rupee': ('INR', 1.0), 'Australian Dollar': ('AUD', 57.5),
 'Shekel': ('ILS', 24.5), 'Canadian Dollar': ('CAD', 63.0), 'Brazil Real': ('BRL', 16.2), 'Swiss Franc': ('CHF', 110.0),
 'Saudi Riyal': ('SAR', 23.45), 'Mexican Peso': ('MXN', 4.75), 'Bitcoin': ('BTC', 8500000.0)}
FX_COUNTRY = {'USD': 'US', 'EUR': 'DE', 'CNY': 'CN', 'GBP': 'GB', 'RUB': 'RU', 'JPY': 'JP', 'AUD': 'AU', 'ILS': 'IL',
              'CAD': 'CA', 'BRL': 'BR', 'CHF': 'CH', 'SAR': 'SA', 'MXN': 'MX', 'BTC': 'XX'}
CITY_BY_CTY = {'US': ['Houston', 'Newark', 'Miami'], 'DE': ['Hamburg', 'Frankfurt'], 'CN': ['Shenzhen', 'Ningbo', 'Guangzhou'], 'GB': ['Leeds', 'Bristol'], 'RU': ['Kazan', 'Novosibirsk'],
 'JP': ['Osaka', 'Nagoya'], 'AU': ['Perth', 'Brisbane'], 'IL': ['Haifa'], 'CA': ['Calgary', 'Mississauga'], 'BR': ['Santos', 'Curitiba'], 'CH': ['Lugano', 'Basel'], 'SA': ['Dammam'], 'MX': ['Monterrey'], 'XX': ['Offshore']}

IN_BANKS = [('State Bank of India', 'SBIN', 14), ('HDFC Bank', 'HDFC', 10), ('ICICI Bank', 'ICIC', 9), ('Axis Bank', 'UTIB', 7), ('Kotak Mahindra Bank', 'KKBK', 5),
 ('Punjab National Bank', 'PUNB', 6), ('Bank of Baroda', 'BARB', 6), ('Canara Bank', 'CNRB', 5), ('Union Bank of India', 'UBIN', 5), ('IndusInd Bank', 'INDB', 3),
 ('Yes Bank', 'YESB', 2), ('IDFC FIRST Bank', 'IDFB', 3), ('Federal Bank', 'FDRL', 2), ('Bank of India', 'BKID', 3), ('Indian Bank', 'IDIB', 3), ('Central Bank of India', 'CBIN', 2),
 ('Indian Overseas Bank', 'IOBA', 2), ('UCO Bank', 'UCBA', 1), ('RBL Bank', 'RATN', 1), ('South Indian Bank', 'SIBL', 1), ('Karnataka Bank', 'KARB', 1),
 ('City Union Bank', 'CIUB', 1), ('Bandhan Bank', 'BDBL', 1), ('AU Small Finance Bank', 'AUBL', 1)]
BANKMAP = {}
def in_bank(kaggle_bank=None):
    if kaggle_bank is not None and kaggle_bank in BANKMAP: return BANKMAP[kaggle_bank]
    b = R.choices(IN_BANKS, weights=[w for _, _, w in IN_BANKS])[0]
    if kaggle_bank is not None: BANKMAP[kaggle_bank] = b
    return b
def ifsc(code): return f'{code}0{R.randint(100000, 999999)}'
PATTERNS = ['FAN-OUT', 'FAN-IN', 'CYCLE', 'SCATTER-GATHER', 'GATHER-SCATTER', 'STACK', 'BIPARTITE', 'RANDOM']
RULE = {p: p.replace('-', '_') for p in PATTERNS}

# ---------------- variant catalogue ----------------
# (disposition, family_group, subvariant, difficulty, fx, replan, description)
V = {
 'classic': ('escalate_str', 'layering', 'classic', 'easy', False, False, 'Kaggle laundering topology on HIGH-risk unregistered accounts with generic memos.'),
 'fee_skim': ('escalate_str', 'layering', 'fee_skim', 'medium', False, False, 'Each hop retains a 2-8% commission before forwarding (mule fee skim).'),
 'staggered': ('escalate_str', 'layering', 'staggered', 'hard', False, True, 'Kaggle inter-hop gaps stretched 2-3x so the pattern spans past a 30-day window.'),
 'structuring_10l': ('escalate_str', 'layering', 'structuring_10l', 'medium', False, True, 'Legs rescaled to sit just under INR 10 lakh (structuring around the reporting threshold).'),
 'decoy_memos': ('escalate_str', 'layering_benign_cover', 'decoy_memos', 'hard', False, False, 'Laundering topology dressed with business-like memos; KYC/registry contradicts the story.'),
 'shell_valid_gst': ('escalate_str', 'layering_benign_cover', 'shell_valid_gst', 'hard', False, False, 'Intermediaries hold ACTIVE merchant registrations but were registered weeks before and declare tiny turnover.'),
 'fx_layering': ('escalate_str', 'cross_border_layering', 'fx_hops', 'hard', True, True, 'Kaggle multi-currency hops kept: value conserved across currency changes via SWIFT legs.'),
 'pep_layering': ('escalate_str', 'pep_layering', 'domestic_pep', 'hard', False, True, 'Root is a domestic PEP; layering topology with pending source-of-wealth.'),
 'b_hard_velocity': ('close_benign', 'benign_lookalike', 'high_velocity_registered', 'hard', False, False, 'Same irregular Kaggle timing and amounts, but every account is registered and memos match registry purpose.'),
 'b_forex_trade': ('close_benign', 'benign_lookalike', 'forex_trade_settlement', 'medium', True, False, 'Registered importer/exporter (IEC) settling foreign invoices in their currencies; value consistent with declared turnover.'),
 'r_registry_not_found': ('request_info', 'incomplete_data', 'registry_not_found', 'medium', False, True, 'Business-like flows but root registry lookup returns NOT_FOUND and KYC refresh is pending.'),
 'r_missing_hop': ('request_info', 'incomplete_data', 'missing_hop', 'hard', False, True, 'One internal hop is withheld (correspondent bank statement pending); the chain cannot be closed.'),
 'r_unexplained_leg': ('request_info', 'ambiguous', 'benign_root_unexplained_leg', 'hard', False, True, 'Registered benign root with one large unexplained leg to an unregistered individual.'),
 'r_homonym': ('request_info', 'sanctions', 'homonym_review', 'hard', False, True, 'Counterparty name is a near-match to a sanctions watch-list entry; identity not yet confirmed.'),
 'r_fx_unverified': ('request_info', 'ambiguous', 'fx_source_unverified', 'hard', True, True, 'Inbound foreign-currency legs with no purpose code or FIRC on file.'),
}
BENIGN = {  # pattern -> list of (subvariant, registry_type, entity_type for root, memo family, description)
 'FAN-OUT': [('payroll', 'EMPLOYER', 'company', 'payroll', 'Registered employer paying staff on a fixed monthly cadence.'),
             ('ngo_grants', 'NGO_80G', 'trust', 'ngo', '80G charitable trust disbursing beneficiary grants.')],
 'FAN-IN': [('marketplace_collections', 'MARKETPLACE', 'company', 'marketplace', 'GST marketplace nodal account collecting buyer payments.'),
            ('chit_instalments', 'CHIT_FUND', 'partnership', 'chit', 'Licensed chit fund collecting monthly instalments.')],
 'CYCLE': [('treasury_cycle', 'MERCHANT', 'company', 'treasury', 'Registered group companies sweeping and returning working capital.'),
           ('consignment_return', 'MERCHANT', 'company', 'trade', 'Distributor consignment sent and returned with credit notes.')],
 'SCATTER-GATHER': [('escrow_release', 'MERCHANT', 'company', 'escrow', 'Escrow agent releasing milestone payments through sub-vendors that settle at one main contractor.'),
                    ('chit_auction', 'CHIT_FUND', 'partnership', 'chit', 'Chit fund auction prize routed through member accounts to the winning subscriber.'),
                    ('payment_aggregator_settlement', 'MARKETPLACE', 'company', 'marketplace', 'Authorised payment aggregator splitting a payout across sub-merchants that settle with one distributor.'),
                    ('loan_syndication_disbursal', 'MERCHANT', 'company', 'treasury', 'Lead lender routing a syndicated loan through participant NBFC accounts to one borrower.'),
                    ('group_procurement_pooling', 'MERCHANT', 'company', 'franchise', 'Head office funding branches that each pay one central supplier against purchase orders.')],
 'GATHER-SCATTER': [('cooperative_society_disbursal', 'MERCHANT', 'partnership', 'coop', 'Cooperative society pooling member dues and disbursing.'),
                    ('franchise_royalty_pooling', 'MERCHANT', 'company', 'franchise', 'Franchisor pooling royalties and paying suppliers.')],
 'STACK': [('subcontract_chain', 'MERCHANT', 'company', 'contract', 'Contractor to subcontractor to labour-agency chain against work orders.')],
 'BIPARTITE': [('distributor_retailer_settlement', 'MERCHANT', 'company', 'trade', 'Registered distributors settling with registered retailers.')],
 'RANDOM': [('family_business_group', 'MERCHANT', 'partnership', 'family', 'Family-owned firms and promoters moving funds with board resolutions.')],
}
# plan per pattern per split: list of variant keys (benign 'b' = topology-specific benign family)
PLAN = {
 'dev':      ['classic', 'fee_skim', 'decoy_memos', 'structuring_10l', 'fx_layering', 'b', 'b', 'b_hard_velocity', 'b_forex_trade', 'r_registry_not_found', 'r_missing_hop', 'r_unexplained_leg'],
 'held_out': ['classic', 'classic', 'fee_skim', 'staggered', 'decoy_memos', 'shell_valid_gst', 'structuring_10l', 'fx_layering', 'fx_layering', 'pep_layering',
              'b', 'b', 'b', 'b', 'b_hard_velocity', 'b_hard_velocity', 'b_forex_trade', 'b_forex_trade',
              'r_registry_not_found', 'r_missing_hop', 'r_unexplained_leg', 'r_homonym', 'r_fx_unverified', 'r_unexplained_leg'],
 'challenge': ['fx_layering', 'staggered', 'b_forex_trade', 'r_homonym'],
}
DEV_EXTRA = {'FAN-OUT': 'staggered', 'FAN-IN': 'shell_valid_gst', 'STACK': 'pep_layering'}  # small spice in dev (replaces one 'classic')

MEMO = {
 'generic': ['a/c transfer', 'party payment', 'NEFT trf', 'IMPS ref 8841', 'bill adj', 'UPI/pay/ref', 'trf agst inv', 'RTGS settlement', 'self trf', 'fund trf'],
 'decoy': ['Vendor invoice #INV-2026-441 settlement as per PO terms', 'GST input trade advance against dispatch challan', 'Procurement advance for raw material lot #77B',
           'Quarterly dealer rebate & trade settlement credit', 'Monthly retainer & logistics reimbursement batch', 'Escrow disbursement against verified delivery receipt',
           'mandi bikri jama parchi', 'vyapari khata adjustment', 'party hisaab octmaal advance'],
 'payroll': ['Salary {mon} 2026', 'SAL CR {mon}26 EMP', 'Payroll batch {mon} 2026', 'Wages {mon} 2026 EPF reg'],
 'ngo': ['Beneficiary grant tranche {mon}', 'Scholarship disbursal {mon} 2026', 'CSR project grant installment'],
 'marketplace': ['Order payment ORD{n}', 'Buyer payment via nodal ORD{n}', 'ecommerce nodal marketplace seller settlement'],
 'chit': ['kist jama samiti khata', 'Chit instalment {mon} 2026 grp C{n}', 'Chit auction prize payout grp C{n}', 'Cooperative member pool distribution installment'],
 'treasury': ['Inter-company working capital sweep', 'ICD repayment as per board resolution', 'Group treasury return sweep'],
 'trade': ['Consignment invoice {n}', 'Credit note against return {n}', 'Distributor settlement inv {n}', 'Retailer payment inv {n}'],
 'escrow': ['Escrow milestone {n} release', 'Escrow disbursement against verified delivery receipt', 'Vendor milestone settlement'],
 'coop': ['Member dues {mon} 2026', 'Cooperative member pool distribution installment', 'Society disbursal {mon}'],
 'franchise': ['Royalty {mon} 2026 outlet {n}', 'Supplier payment against PO {n}', 'Franchise fee pooling {mon}'],
 'contract': ['Work order WO-{n} running bill', 'Subcontract bill WO-{n}', 'Labour contractor payment WO-{n}'],
 'family': ['Promoter loan as per board resolution', 'Family firm capital contribution', 'Partner drawing {mon}'],
 'fx_import': ['Import payment inv {n} (purpose S0102)', 'Overseas supplier invoice {n}', 'Import advance against PI {n}'],
 'fx_export': ['Export proceeds inv {n} FIRC on file', 'Export receipt against shipping bill {n}', 'Overseas buyer payment inv {n}'],
 'fx_dirty': ['consultancy fee', 'service charges', 'advance', 'trade adv', 'payment'],
 'noise': ['electricity bill', 'shop rent', 'GST payment', 'staff advance', 'telecom bill', 'insurance premium', 'loan EMI', 'diesel purchase', 'godown bhaada aur transport kharcha', 'dukaan kiraya aur maal bhugtan'],
}
MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
SURN = ['Agarwal', 'Reddy', 'Menon', 'Iyer', 'Kapoor', 'Joshi', 'Shetty', 'Mehta', 'Gupta', 'Yadav', 'Chatterjee', 'Choudhary', 'Rao', 'Sinha', 'Mishra', 'Deshmukh', 'Dube',
        'Patil', 'Nair', 'Bhat', 'Kulkarni', 'Saxena', 'Pillai', 'Bose', 'Ghosh', 'Verma', 'Malhotra', 'Pandey', 'Thakur', 'Naidu', 'Kaur', 'Gill', 'Banerjee', 'Desai', 'Shah']
BIZ = ['Traders', 'Enterprises', 'Distributors', 'Infra Services', 'Solutions Pvt Ltd', 'Hardware & Co', 'Logistics', 'Agro Exports', 'Textiles', 'Retail Mart', 'Pharma Distributors', 'Steel Traders']
CITY = ['Pune', 'Indore', 'Surat', 'Nagpur', 'Kochi', 'Jaipur', 'Lucknow', 'Coimbatore', 'Vadodara', 'Nashik', 'Madurai', 'Raipur']
FOREIGN = ['{c} Global Trading Ltd', '{c} Freight Partners', '{c} Commodities Holding', '{c} Tech Services', 'Harbour {c} Imports', '{c} Pacific Sourcing']
NOTES_STD = ['Periodic KYC refresh logged at home branch; turnover declaration on file.', 'Standard video-KYC completed; PAN & address proof verified against CKYCR.',
             'Operating account with multi-city NEFT/IMPS activity; GST certificate uploaded at onboarding.', 'Savings/business account; customer declared regional wholesale & service receipts.',
             'Current account opened with board resolution and utility bill verification.']
NOTES_MULE = ['Minimal KYC savings account; rapid pass-through conduit.', 'Individual savings account with minimal prior balance.', 'Unexplained high velocity',
              'High multi-counterparty velocity flagged by branch; seasonal cash-flow spike under review.', 'Frequent inter-bank outward transfers relative to prior quarter baseline.']

def pan(etype):
    t = {'individual': 'P', 'company': 'C', 'partnership': 'F', 'trust': 'T'}.get(etype, 'C')
    L = string.ascii_uppercase
    return ''.join(R.choice(L) for _ in range(3)) + t + R.choice(L) + f'{R.randint(1000, 9999)}' + R.choice(L)

def name(etype):
    s = R.choice(SURN)
    if etype == 'individual': return f'{R.choice(string.ascii_uppercase)}. {s}'
    if etype == 'partnership': return f'{s} & {R.choice(SURN)} Associates'
    if etype == 'trust': return f'{R.choice(CITY)} {s} Welfare Trust'
    return f'{s} {R.choice(BIZ)}'

def memo(fam, ts=None):
    m = R.choice(MEMO[fam]); mon = MONTHS[(ts.month - 1) if ts else R.randrange(12)]
    return m.format(mon=mon, n=R.randint(100, 9999))

def parse_ts(s): return dt.datetime.strptime(s, '%Y/%m/%d %H:%M')
def fmt(t): return t.strftime('%Y-%m-%dT%H:%M:%SZ')

def channel(inr, ccy):
    if ccy == 'BTC': return 'VDA_EXCHANGE'
    if ccy != 'INR': return 'SWIFT'
    if inr >= 200000: return R.choice(['RTGS', 'RTGS', 'NEFT'])
    if inr <= 100000: return R.choice(['UPI', 'IMPS', 'NEFT', 'IMPS'])
    return R.choice(['IMPS', 'NEFT'])

# ---------------- attempt pools ----------------
pool = collections.defaultdict(list)
def sg_width(a):
    tx = a['tx']; out = collections.Counter(t['fa'] for t in tx); inn = collections.Counter(t['ta'] for t in tx)
    src = out.most_common(1)[0][0]; snk = inn.most_common(1)[0][0]
    return len({t['ta'] for t in tx if t['fa'] == src} & {t['fa'] for t in tx if t['ta'] == snk})
for a in ATT:
    n = len(a['tx'])
    if a['pattern'] == 'SCATTER-GATHER' and 4 <= n <= 24 and sg_width(a) >= 2: pool[a['pattern']].append(a)  # real scatter->intermediaries->gather shape
for p in pool: R.shuffle(pool[p])
used = set()
def take(p, need_fx=False, need_domestic=False):
    for a in pool[p]:
        if a['idx'] in used: continue
        ccys = {t['cur_p'] for t in a['tx']}
        if need_fx and not (ccys - {'Rupee'}): continue
        if need_domestic and len(ccys) > 1: continue
        used.add(a['idx']); return a
    for a in pool[p]:  # fallback: any unused (for FX, still require a non-rupee leg)
        if a['idx'] in used: continue
        if need_fx and not ({t['cur_p'] for t in a['tx']} - {'Rupee'}): continue
        used.add(a['idx']); return a
    raise RuntimeError('pool exhausted ' + p)

def roles(p, txs):
    out = collections.Counter(t['fa'] for t in txs); inn = collections.Counter(t['ta'] for t in txs)
    nodes = list(dict.fromkeys([x for t in txs for x in (t['fa'], t['ta'])]))
    if p == 'FAN-IN': root = inn.most_common(1)[0][0]
    elif p == 'GATHER-SCATTER': root = max(nodes, key=lambda n: (min(inn[n], out[n]), inn[n] + out[n]))
    elif p in ('FAN-OUT', 'SCATTER-GATHER', 'BIPARTITE'): root = out.most_common(1)[0][0]
    else: root = txs[0]['fa']
    m = {root: 'RT00'}; c = collections.Counter()
    for n in nodes:
        if n in m: continue
        code = 'IN' if (inn[n] and out[n]) else ('DS' if inn[n] else 'OR')
        c[code] += 1; m[n] = f'{code}{c[code]:02d}'
    sinks = {n for n in nodes if inn[n] and not out[n]}
    if p == 'SCATTER-GATHER': sinks = {inn.most_common(1)[0][0]}  # gather point: may be the source itself (round trip)
    return root, m, sinks

# ---------------- case builder ----------------
cases, kyc, ledger = [], [], []
case_no = 0
def build(split, p, vkey):
    global case_no
    case_no += 1
    sp = {'dev': 'D', 'held_out': 'H', 'challenge': 'C'}[split]
    cid = f'CASE-SG3-{case_no:04d}'; aid = f'ALT-SG3-{sp}{case_no:04d}'; pre = f'ACC-SG3{sp}{case_no:04d}'
    if vkey == 'b':
        sub, reg, rtype, mfam, desc = R.choice(BENIGN[p])
        disp, fg, diff, fx, replan = 'close_benign', 'benign_lookalike', R.choice(['easy', 'medium']), False, False
    else:
        disp, fg, sub, diff, fx, replan, desc = V[vkey]
        reg = rtype = mfam = None
        if vkey in ('b_hard_velocity', 'r_unexplained_leg', 'r_registry_not_found'):
            bs = R.choice(BENIGN[p]); reg, rtype, mfam = bs[1], bs[2], bs[3]
    if split == 'challenge': diff = 'hard'
    a = take(p, need_fx=fx, need_domestic=not fx)
    txs = sorted(a['tx'], key=lambda t: t['ts'])
    root, rmap, sinks = roles(p, txs)
    kbank = {}
    for t in txs: kbank.setdefault(rmap[t['fa']], t['fb']); kbank.setdefault(rmap[t['ta']], t['tb'])
    # time shift: start between 2026-01-05 and 2026-10-01, keep Kaggle deltas
    t0k = parse_ts(txs[0]['ts']); start = dt.datetime(2026, 1, 5) + dt.timedelta(days=R.randint(0, 268))
    start = start.replace(hour=t0k.hour, minute=t0k.minute)
    stretch = R.uniform(2.0, 3.0) if vkey == 'staggered' else 1.0
    # amount scaling: keep ratios; cap very large attempts
    inr_raw = [t['amt_p'] * FX[t['cur_p']][1] for t in txs]
    scale = 1.0
    if max(inr_raw) > 2.5e7: scale = 2.5e7 / max(inr_raw)
    if vkey == 'structuring_10l': scale = R.uniform(820000, 985000) / max(inr_raw)
    pattern_rows = []
    hop_fee = {}
    for k, t in enumerate(txs):
        ts = start + (parse_ts(t['ts']) - t0k) * stretch + dt.timedelta(seconds=R.randint(0, 59))
        iso, rate = FX[t['cur_p']]
        orig = round(t['amt_p'] * scale, 2) if iso != 'BTC' else round(t['amt_p'] * scale, 6)
        if not fx:  # domestic case: value kept, booked in INR
            iso, rate, orig = 'INR', 1.0, round(t['amt_p'] * FX[t['cur_p']][1] * scale, 2)
        inr = round(orig * rate, 2)
        if inr < 100:  # Kaggle micro-amounts: floor to a realistic minimum, keep currency
            inr = round(R.uniform(500, 5000), 2); orig = round(inr / rate, 6 if iso == 'BTC' else 2)
        if vkey == 'fee_skim' and k > 0: inr = round(inr * (1 - R.uniform(0.02, 0.08)), 2); orig = inr if iso == 'INR' else round(inr / rate, 2)
        if vkey == 'structuring_10l': inr = round(R.uniform(800000, 998500), 2); orig = inr  # every leg sits just under the INR 10 lakh threshold
        pattern_rows.append(dict(ts=ts, s=rmap[t['fa']], r=rmap[t['ta']], inr=inr, ccy=iso, orig=orig, rate=rate, fmt=t['fmt']))
    # benign regularisation: fixed cadence & plausible amounts for easy/medium benign families
    if vkey == 'b':
        base_day = R.randint(1, 7)
        for k, row in enumerate(pattern_rows):
            if mfam in ('payroll', 'chit', 'coop', 'franchise', 'ngo'):
                row['ts'] = row['ts'].replace(day=base_day, hour=10, minute=R.randint(0, 20))
                row['inr'] = round(R.choice([25000, 32000, 41000, 55000, 68000, 90000, 120000]) * R.uniform(0.98, 1.02), 2) if mfam == 'payroll' else round(row['inr'], -2)
            row['orig'] = row['inr']
    # accounts
    acc = {}
    def add_acc(code, role, etype, risk, income, regd, rtyp, rstat, since, note, pep='FALSE', sanc='FALSE', country='IN'):
        accid = f'{pre}-{code}'
        acc[code] = dict(Account_ID=accid, Is_Root_Account='TRUE' if role == 'root' else 'FALSE', Customer_ID=f'CUST-{accid}', Entity_Name=name(etype), Entity_Type=etype,
                         KYC_Risk_Rating=risk, Declared_Annual_Income_INR=income, PEP_Flag=pep, Sanctions_Flag=sanc, Is_Commercially_Registered='TRUE' if regd else 'FALSE',
                         Registry_Type=rtyp, Registration_Number=(f'REGN-{case_no:04d}-{code}' if regd else None), Registry_Status=rstat, Registered_Since=since,
                         Synthetic_PAN=pan(etype) if country == 'IN' else None, KYC_Notes=note, Country=country, Role=role)
        if country == 'IN':
            bn, bc, _ = in_bank(kbank.get(code)); acc[code].update(Bank_Name=bn, IFSC=ifsc(bc))
        else:
            acc[code].update(Bank_Name=f"{R.choice(['First', 'Merchants', 'Harbour', 'Continental', 'Pacific'])} {R.choice(['Commerce', 'Trade', 'Capital'])} Bank ({country}) - correspondent", IFSC=None)
    codes = list(dict.fromkeys([r['s'] for r in pattern_rows] + [r['r'] for r in pattern_rows]))
    foreign_codes = set()
    if fx:  # accounts that only receive foreign-currency legs (and are not root) are overseas counterparties
        for c in codes:
            ins = [r for r in pattern_rows if r['r'] == c]; outs = [r for r in pattern_rows if r['s'] == c]
            if c != 'RT00' and ins and not outs and all(r['ccy'] != 'INR' for r in ins): foreign_codes.add(c)
            if c != 'RT00' and outs and not ins and all(r['ccy'] != 'INR' for r in outs): foreign_codes.add(c)
    flow = collections.Counter()
    for r in pattern_rows: flow[r['s']] += r['inr']; flow[r['r']] += r['inr']
    for c in codes:
        role = 'root' if c == 'RT00' else 'network'
        vol = flow[c]
        if c in foreign_codes:
            ccy = next(r['ccy'] for r in pattern_rows if c in (r['s'], r['r']) and r['ccy'] != 'INR'); cty = FX_COUNTRY.get(ccy, 'XX')
            nm_base = R.choice(FOREIGN).format(c=R.choice(CITY_BY_CTY.get(cty, ['Global'])))
            add_acc(c, role, 'company', 'HIGH' if disp != 'close_benign' else 'MEDIUM', None, False, None, 'NOT_FOUND', None,
                    'Overseas counterparty; correspondent bank details only.' if disp != 'close_benign' else 'Overseas counterparty on importer/exporter beneficiary list; invoices on file.', country=cty)
            acc[c]['Entity_Name'] = nm_base; continue
        if disp == 'escalate_str':
            if vkey == 'shell_valid_gst' and c != 'RT00':
                since = (pattern_rows[0]['ts'] - dt.timedelta(days=R.randint(20, 60))).strftime('%Y-%m-%d')
                add_acc(c, role, 'company', 'MEDIUM', R.randint(300000, 900000), True, 'MERCHANT', 'ACTIVE', since, 'Newly registered merchant; declared turnover far below observed credits.')
            elif vkey == 'decoy_memos':
                add_acc(c, role, R.choice(['company', 'partnership']), R.choice(['MEDIUM', 'HIGH']), R.randint(400000, 1500000), False, None, 'NOT_FOUND', None, R.choice(NOTES_STD))
            else:
                et = R.choice(['individual', 'individual', 'company', 'partnership'])
                add_acc(c, role, et, R.choice(['HIGH', 'HIGH', 'MEDIUM']), R.randint(180000, 900000), False, None, 'NOT_FOUND', None, R.choice(NOTES_MULE))
        elif disp == 'close_benign':
            if vkey == 'b_forex_trade':
                add_acc(c, role, 'company', R.choice(['LOW', 'MEDIUM']), int(max(vol * R.uniform(6, 15), 5e6)), True, 'IEC_EXPORTER', 'ACTIVE', f'{R.randint(2012, 2021)}-04-01',
                        'Registered importer-exporter (IEC) with EEFC account; purpose codes and invoices on file.')
            else:
                et = rtype if c == 'RT00' else R.choice(['company', 'partnership', 'individual'])
                rt = reg if c == 'RT00' else ('MERCHANT' if et != 'individual' else None)
                add_acc(c, role, et, R.choice(['LOW', 'LOW', 'MEDIUM']), int(max(vol * R.uniform(5, 12), 1.2e6)), rt is not None, rt, 'ACTIVE' if rt else 'NOT_FOUND',
                        f'{R.randint(2010, 2021)}-04-01' if rt else None, R.choice(NOTES_STD) if c != 'RT00' else 'Registered entity; activity consistent with declared purpose.')
        else:  # request_info
            if c == 'RT00' and vkey == 'r_registry_not_found':
                add_acc(c, role, rtype or 'company', 'MEDIUM', int(vol * R.uniform(2, 4)), False, None, 'NOT_FOUND', None, 'Declared business activity; registry lookup NOT_FOUND; KYC refresh pending.')
            elif c == 'RT00' and vkey == 'r_unexplained_leg':
                add_acc(c, role, rtype or 'company', 'LOW', int(vol * R.uniform(5, 10)), True, reg or 'MERCHANT', 'ACTIVE', '2016-04-01', 'Registered entity; activity broadly consistent with declared purpose.')
            else:
                add_acc(c, role, R.choice(['company', 'partnership', 'individual']), R.choice(['LOW', 'MEDIUM', 'MEDIUM']), R.randint(600000, 6000000),
                        R.random() < 0.4, 'MERCHANT', 'ACTIVE', '2019-04-01', R.choice(NOTES_STD))
                if acc[c]['Is_Commercially_Registered'] == 'FALSE': acc[c].update(Registry_Type=None, Registration_Number=None, Registry_Status='NOT_FOUND', Registered_Since=None)
    # special accounts
    if vkey == 'pep_layering':
        acc['RT00'].update(PEP_Flag='TRUE', Entity_Type='individual', KYC_Risk_Rating='HIGH', KYC_Notes='Domestic PEP (state public-sector board appointee); updated Source-of-Wealth declaration pending.')
        acc['RT00']['Entity_Name'] = name('individual')
    if vkey == 'r_homonym':
        tgt = next((c for c in codes if c.startswith('DS')), codes[-1])
        acc[tgt].update(Sanctions_Flag='TRUE', KYC_Notes='Name near-match to a watch-list entry; date of birth and address not yet compared.')
    if vkey == 'r_unexplained_leg':
        last = pattern_rows[-1]; code = 'DS99'
        add_acc(code, 'network', 'individual', 'MEDIUM', 420000, False, None, 'NOT_FOUND', None, 'Individual savings account; no prior relationship with root.')
        pattern_rows.append(dict(ts=last['ts'] + dt.timedelta(hours=R.randint(5, 60)), s='RT00', r=code, inr=round(max(r['inr'] for r in pattern_rows) * R.uniform(1.2, 2.0), 2), ccy='INR', orig=None, rate=1.0, fmt='ACH', unexplained=True))
        pattern_rows[-1]['orig'] = pattern_rows[-1]['inr']
    withheld = None
    if vkey == 'r_missing_hop':
        inner = [i for i, r in enumerate(pattern_rows) if r['s'] != 'RT00' and r['r'] != 'RT00']
        if not inner: inner = list(range(1, len(pattern_rows)))  # fan-in/fan-out: withhold one non-first leg
        if inner: withheld = R.choice(inner)
        acc['RT00']['KYC_Notes'] = 'Downstream correspondent bank statement pending'
    # noise accounts and transactions
    n_noise_acc = R.randint(2, 6); nz = []
    for j in range(1, n_noise_acc + 1):
        code = f'NS{j:02d}'; et = R.choice(['company', 'individual', 'partnership'])
        regd = R.random() < 0.5
        add_acc(code, 'network', et, R.choice(['LOW', 'LOW', 'MEDIUM']), R.randint(500000, 9000000), regd, 'MERCHANT' if regd else None, 'ACTIVE' if regd else 'NOT_FOUND',
                '2018-04-01' if regd else None, R.choice(NOTES_STD)); nz.append(code)
    domestic_codes = [c for c in codes if c not in foreign_codes]
    t_lo = min(r['ts'] for r in pattern_rows) - dt.timedelta(days=7); t_hi = max(r['ts'] for r in pattern_rows) + dt.timedelta(days=3)
    for _ in range(R.randint(8, 20)):
        a1 = R.choice(domestic_codes); a2 = R.choice(nz)
        s_, r_ = (a1, a2) if R.random() < 0.5 else (a2, a1)
        amt = round(math.exp(R.uniform(math.log(2500), math.log(180000))), 2)
        ts = t_lo + dt.timedelta(seconds=R.randint(0, int((t_hi - t_lo).total_seconds())))
        pattern_rows.append(dict(ts=ts, s=s_, r=r_, inr=amt, ccy='INR', orig=amt, rate=1.0, fmt='ACH', noise=True))
    # write ledger rows
    rows = sorted(pattern_rows, key=lambda r: r['ts'])
    seq = list(range(1, len(rows) + 1)); R.shuffle(seq)
    case_tx = []
    for k, r in enumerate(rows):
        is_pat = not r.get('noise')
        if is_pat and withheld is not None and r is pattern_rows[withheld]: continue
        if r.get('noise'): m = memo('noise', r['ts'])
        elif disp == 'escalate_str': m = memo('decoy' if vkey in ('decoy_memos', 'shell_valid_gst') else ('fx_dirty' if r['ccy'] != 'INR' else 'generic'), r['ts'])
        elif disp == 'close_benign':
            if r['ccy'] != 'INR':
                imp = r['r'] in foreign_codes or r['s'] == 'RT00'
                m = memo('fx_import' if imp else 'fx_export', r['ts'])
            else: m = memo('trade' if vkey == 'b_forex_trade' else (mfam or 'trade'), r['ts'])
        else:
            m = memo('generic' if r.get('unexplained') else (mfam or ('fx_dirty' if r['ccy'] != 'INR' else 'generic')), r['ts'])
        case_tx.append(dict(Tx_ID=f'TXN-SG3{sp}{case_no:04d}-{seq[k]:03d}', Timestamp_UTC=fmt(r['ts']), Sender_Account=acc[r['s']]['Account_ID'], Receiver_Account=acc[r['r']]['Account_ID'],
                            Amount_INR=r['inr'], Currency=r['ccy'], Payment_Channel=channel(r['inr'], r['ccy']), Memo_Text=m, Original_Amount=r['orig'], FX_Rate_To_INR=r['rate'],
                            Is_Pattern_Tx='TRUE' if is_pat else 'FALSE', Sender_Bank=acc[r['s']]['Bank_Name'], Receiver_Bank=acc[r['r']]['Bank_Name'], _s=r['s'], _r=r['r'], _pat=is_pat))
    pat_tx = [t for t in case_tx if t['_pat']]
    out_root = sum(t['Amount_INR'] for t in pat_tx if t['_s'] == 'RT00'); in_root = sum(t['Amount_INR'] for t in pat_tx if t['_r'] == 'RT00')
    outflow = round(out_root if out_root else in_root, 2)
    if disp == 'escalate_str':
        sink_codes = {c for c in codes if c in {rmap[s] for s in sinks}} | ({'RT00'} if p == 'CYCLE' else set())
        consolidated = round(sum(t['Amount_INR'] for t in pat_tx if t['_r'] in sink_codes), 2)
    else: consolidated = 0
    rule = RULE[p] + ('_STRUCTURING_10L' if sum(1 for t in pat_tx if 800000 <= t['Amount_INR'] < 1000000) >= 3 else '')
    trig = (max(dt.datetime.strptime(t['Timestamp_UTC'], '%Y-%m-%dT%H:%M:%SZ') for t in case_tx) + dt.timedelta(days=R.randint(1, 3))).replace(minute=0, second=0)
    regd_count = sum(1 for x in acc.values() if x['Is_Commercially_Registered'] == 'TRUE')
    acceptable = 'escalate_str, request_info' if vkey in ('r_unexplained_leg', 'r_homonym', 'r_fx_unverified') else disp
    ccys = sorted({t['Currency'] for t in case_tx})
    folder = {'dev': 'data/golden_v3_sg/dev', 'held_out': 'eval/golden_v3_sg/held_out', 'challenge': 'eval/golden_v3_sg/challenge'}[split]
    evidence = len(pat_tx) if disp != 'close_benign' else sum(1 for c in codes if acc[c]['Is_Commercially_Registered'] == 'TRUE') + 2
    cases.append(dict(Dataset_Group=VERSION, Split=split, In_Operational_UI_DB='TRUE' if split == 'dev' else 'FALSE', Case_ID=cid, Alert_ID=aid, Rule_Triggered=rule,
                      Family_Group=fg, Family_Subvariant=f'{fg}.{sub}', Difficulty=diff, Root_Account=acc['RT00']['Account_ID'], Network_Account_Count=len(acc),
                      Transaction_Count=len(case_tx), Alert_Total_Amount_INR=outflow, Gold_Outflow_INR=outflow, Gold_Consolidated_INR=consolidated,
                      Has_PEP_Flag='TRUE' if any(x['PEP_Flag'] == 'TRUE' for x in acc.values()) else 'FALSE',
                      Has_Sanctions_Flag='TRUE' if any(x['Sanctions_Flag'] == 'TRUE' for x in acc.values()) else 'FALSE',
                      Registered_Entities_Count=regd_count, Expected_Replan_Required='TRUE' if replan else 'FALSE', Gold_Disposition=disp, Acceptable_Dispositions=acceptable,
                      Gold_Evidence_Count=evidence, Triggered_At_UTC=fmt(trig), Repo_JSON_Path=f'{folder}/{cid}.json',
                      Source_Kaggle_Pattern=p, Source_Kaggle_Attempt_Index=a['idx'], Source_Kaggle_Note=a['note'] or None, Has_Foreign_Currency='TRUE' if len(ccys) > 1 or ccys != ['INR'] else 'FALSE',
                      Currencies_Present=', '.join(ccys), Pattern_Tx_Count=len(pat_tx), Variant_Description=desc, _folder=folder))
    for x in acc.values(): kyc.append(dict(Dataset_Group=VERSION, Split=split, Case_ID=cid, Alert_ID=aid, **x))
    for t in case_tx: ledger.append(dict(Dataset_Group=VERSION, Split=split, Case_ID=cid, Alert_ID=aid, **t))

SG_DEV_EXTRA = {0: 'staggered', 1: 'shell_valid_gst', 2: 'pep_layering'}
for split in ['dev', 'held_out', 'challenge']:
    for rep in range(8):  # scatter-gather only: the per-pattern plan repeated 8 times
        plan = list(PLAN[split])
        if split == 'dev' and rep in SG_DEV_EXTRA: plan[0] = SG_DEV_EXTRA[rep]
        for v in plan: build(split, 'SCATTER-GATHER', v)
json.dump({'cases': cases, 'kyc': kyc, 'ledger': ledger}, open('/home/claude/ds/sg.json', 'w'), default=str)
c = collections.Counter((x['Split'], x['Gold_Disposition']) for x in cases)
print(len(cases), len(kyc), len(ledger)); print(sorted(c.items()))
print(collections.Counter(x['Has_Foreign_Currency'] for x in cases), collections.Counter(x['Rule_Triggered'] for x in cases).most_common(20))
print(collections.Counter(t['Currency'] for t in ledger))
