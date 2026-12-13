"""Compare a past diagnostic's as-of contracts with 3.4 investigation policies."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from elite_next.learned_models import binary_metrics
from elite_next.temporal_v32 import ft_admission_review, hypothesis, timestamp


def records(folder,name):
    path=folder/(name+'.jsonl')
    if not path.is_file():
        return []
    with path.open(encoding='utf-8-sig') as source:
        return [json.loads(line) for line in source if line.strip()]


def obj(value):
    value=json.loads(value) if isinstance(value,str) else value
    return value if isinstance(value,dict) else {}


def paired_metrics(rows):
    return {'entries':len(rows),'unique_fixtures':len({r[0] for r in rows}),
            'reference':binary_metrics([(fid,base,y) for fid,base,_,y in rows]),
            'alternative':binary_metrics([(fid,alt,y) for fid,_,alt,y in rows])}


def replay(evidence, release):
    matches={}
    for row in records(evidence,'decision_events_v3'):
        entry=obj(row['entry_json'])
        if entry.get('engine_version')==release:
            matches[row['event_key']]={**row,'entry':entry}
    groups=defaultdict(list)
    cohorts={}
    for row in sorted(matches.values(),key=lambda r:(r['entry_at'],r['id'])):
        groups[row['brain']].append(row)
    ft_audit=[]
    for brain,rows in groups.items():
        complete=[r for r in rows if r['status'] in ('WON','LOST')]
        cohorts[brain]={'outcomes':dict(Counter(r['status'] for r in rows)),
            'unique_fixtures':len({r['fixture_id'] for r in rows}),
            'reentries':len(rows)-len({r['fixture_id'] for r in rows}),
            'metrics':binary_metrics([(r['fixture_id'],r['entry']['probability'],int(r['status']=='WON')) for r in complete])}
        if brain=='CORNERS':
            cohorts[brain]['entry_quotes']=sum(r['entry'].get('price_at_entry') is not None for r in rows)
        if brain!='FT':
            continue
        for r in rows:
            comparison=obj(obj(r['entry'].get('evidence')).get('context_shadow'))
            verdict=ft_admission_review(comparison) if comparison else {'decision':'UNKNOWN','material_reasons':[]}
            ft_audit.append({'id':r['id'],'fixture_id':r['fixture_id'],'result':r['status'],
                             'probability':r['entry']['probability'],'previous':comparison.get('recommendation'),
                             'tactical':obj(comparison.get('projection')).get('p_stays'),**verdict})
    captures=records(evidence,'temporal_v32_captures')
    analyses=defaultdict(list)
    for row in records(evidence,'decision_samples_decoded'):
        a=obj(row.get('payload'))
        key=(a.get('fixture_id'),obj(a.get('data_provenance')).get('snapshot_id'))
        analyses[key].append((timestamp(row.get('decided_at') or row.get('at')),a))
    goals={span:{'xg':[],'bilateral_pressure':[]} for span in ('5','10','15')}
    for capture in captures:
        row=matches.get(capture['event_key'])
        label=obj(capture.get('label'))
        sealed,closed=timestamp(capture.get('sealed_at')),timestamp(label.get('source_settled_at'))
        if not (row and capture['entry_id']==row['id'] and capture['brain']=='GOLES' and capture['eligible']
                and label.get('status')==row['status'] and label.get('source_settled_at')==row.get('settled_at')
                and sealed and closed and sealed<closed):
            continue
        entry=row['entry']; cutoff=timestamp(row.get('entry_at'))
        snap=obj(entry.get('provenance')).get('snapshot_id')
        eligible=[]
        for at,analysis in analyses[row['fixture_id'],snap]:
            clock=obj(analysis.get('fixture'))
            p=obj(obj(analysis.get('brains')).get('GOLES')).get('probability')
            if at and cutoff and at<=cutoff and clock.get('minute')==entry.get('entry_minute') and clock.get('score')==entry.get('entry_score') and p==entry['probability']:
                eligible.append((at,analysis))
        ref=obj(obj(capture.get('hypothesis_json')).get('horizons'))
        pressure={}
        if eligible:
            source=max(eligible,key=lambda a:a[0])[1]
            context=obj(obj(obj(obj(source.get('brains')).get('FT')).get('observed_evidence')).get('context_shadow'))
            pressure=hypothesis(source,comparison=context)['horizons']
        for span,metrics in goals.items():
            y=obj(obj(label.get('timing')).get('horizons')).get(span)
            baseline=obj(ref.get(span)).get('p_reference')
            if y not in (0,1) or baseline is None:
                continue
            alternatives={'xg':obj(ref.get(span)).get('p_xg_challenger'),
                          'bilateral_pressure':obj(pressure.get(span)).get('p_pressure_challenger')}
            for name,pred in alternatives.items():
                if pred is not None:
                    metrics[name].append((row['fixture_id'],baseline,pred,y))
    frozen_ft=[r for r in ft_audit if r['result'] in ('WON','LOST')]
    comparable=[(r['fixture_id'],r['probability'],r['tactical'],int(r['result']=='WON'))
                for r in frozen_ft if isinstance(r['tactical'],(int,float))]
    return {'release_historica':release,'source':'DIAGNOSTICO_SAVED_AS_OF','training_performed':False,
            'prospective_validated':False,'official_signals':False,'brains':cohorts,
            'ft_paired_tactical':paired_metrics(comparable),'ft_admission_replay':ft_audit,
            'goals_by_horizon':{span:{name:paired_metrics(rows) for name,rows in values.items()}
                                for span,values in goals.items()}}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence',type=Path,help='Carpeta EVIDENCIA del diagnóstico extraído')
    parser.add_argument('--release',default='3.3.0-FINAL-SHADOW')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    result=json.dumps(replay(args.evidence,args.release),indent=2,ensure_ascii=False,allow_nan=False)+'\n'
    if args.output:
        args.output.write_text(result,encoding='utf-8')
    else:
        print(result,end='')


if __name__=='__main__':
    main()
