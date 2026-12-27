"""Summarise results.jsonl."""
import json, os, collections, statistics as st
R=[json.loads(l) for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'results.jsonl'))]
G=collections.OrderedDict()
for r in R:
    if r['kind']=='loop': G.setdefault((r['model'],r['think'],'opt' in r),[]).append(r)
for k,v in G.items():
    ok=collections.Counter(r['case'][:2] for r in v if r['correct'])
    print(k,'n',len(v),'correct',sum(r['correct'] for r in v),dict(ok),'| calls',sum(r['calls'] for r in v),'invalid',sum(len(r['invalid']) for r in v),'badname',sum(r['bad_name'] for r in v),'repeats',sum(r['repeats'] for r in v),
      '| end',dict(collections.Counter(r['end'] for r in v)),'nudged',sum(r.get('nudged',False) for r in v),'trunc',sum(r['truncated'] for r in v),'empty',sum(r['empty'] for r in v),
      '| med s',st.median(r['secs'] for r in v),'max s',max(r['secs'] for r in v),'tok/s',st.median(r['tok_s'] for r in v if r['tok_s']),'maxprompt',max(r['max_prompt'] for r in v))
    for r in v:
        for i in r['invalid']: print('    invalid',r['case'],r['seed'],str(i['errors'])[:160])
        for h in r['http']: print('    http',r['case'],r['seed'],h[:200])
for r in R:
    if r['kind']=='vram': print('vram',r['model'],r['think'],r['peak_mib'],r['gpu_pct'])
    if r['kind'] in('ctx','fill'): print(r['kind'],r['model'],r['ctx'],r.get('prompt'),r.get('peak_mib'),r.get('gpu_pct'),r.get('tok_s'),r.get('error'))
    if r['kind']=='schema': print('schema',r['model'],'think',r['think'],'tools',r['with_tools'],'calls',r.get('tool_calls'),r.get('done'),r.get('out_tokens'),r['errors'],repr(r.get('content'))[:120])
