import re, json, sys
def parse(path):
    atts=[]; cur=None
    for line in open(path):
        line=line.strip()
        if line.startswith('BEGIN LAUNDERING ATTEMPT'):
            m=re.match(r'BEGIN LAUNDERING ATTEMPT - ([A-Z\-]+)(?::\s*(.*))?',line)
            cur={'pattern':m.group(1),'note':(m.group(2) or '').strip(),'tx':[]}
        elif line.startswith('END LAUNDERING'):
            cur['idx']=len(atts); atts.append(cur); cur=None
        elif line and cur is not None:
            p=line.split(',')
            cur['tx'].append({'ts':p[0],'fb':p[1],'fa':p[2],'tb':p[3],'ta':p[4],'amt_r':float(p[5]),'cur_r':p[6],'amt_p':float(p[7]),'cur_p':p[8],'fmt':p[9]})
    return atts
if __name__=='__main__':
    a=parse(sys.argv[1]); json.dump(a,open('ibm_attempts.json','w'))
    import collections,statistics as st, datetime as dt
    by=collections.defaultdict(list)
    for x in a: by[x['pattern']].append(x)
    for p,L in sorted(by.items()):
        n=[len(x['tx']) for x in L]
        acc=[len({t['fa'] for t in x['tx']}|{t['ta'] for t in x['tx']}) for x in L]
        def span(x):
            ts=[dt.datetime.strptime(t['ts'],'%Y/%m/%d %H:%M') for t in x['tx']]; return (max(ts)-min(ts)).total_seconds()/86400
        sp=[span(x) for x in L]
        multi=sum(1 for x in L if len({t['cur_p'] for t in x['tx']}|{t['cur_r'] for t in x['tx']})>1)
        conv=sum(1 for x in L for t in x['tx'] if t['cur_r']!=t['cur_p'])
        notes=collections.Counter(x['note'] for x in L).most_common(3)
        print(f"{p:15} n={len(L)} tx med={st.median(n)} max={max(n)} acc med={st.median(acc)} span med={st.median(sp):.1f}d max={max(sp):.0f} multi_ccy={multi} conv_tx={conv} notes={notes}")
