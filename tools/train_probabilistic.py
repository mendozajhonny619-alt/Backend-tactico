#!/usr/bin/env python3
"""Fit NEXT3 models on an explicit as-of JSONL dataset. Never calls a network.

A valid artifact is not a permission to publish. It retains prospective_validated
false. Invalid inputs and insufficient chronological partitions produce a report
and no new artifact, preserving any existing model file.
"""
import argparse
from pathlib import Path
import json
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from elite_next.learned_models import DEFAULT_PATH, train,save_artifact,validate_rows,SCHEMA,DATA_SCHEMA


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset',type=Path)
    parser.add_argument('--output',type=Path,default=ROOT/'models'/'laboratorio'/'probabilistic_model.json')
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--l2',type=float,default=1.)
    parser.add_argument('--iterations',type=int,default=350)
    args=parser.parse_args()
    if args.output.resolve()==DEFAULT_PATH.resolve():
        parser.error('Utiliza una ruta del laboratorio para conservar el modelo histórico')
    result={'dataset_schema':DATA_SCHEMA,'artifact_schema':SCHEMA,'official_signals':False,
            'prospective_validated':False,'source':str(args.dataset)}
    code=0
    try:
        rows=[]
        with args.dataset.open(encoding='utf-8-sig') as handle:
            for line in handle:
                if line.strip():rows.append(json.loads(line))
        valid,errors=validate_rows(rows)
        result.update({'input_rows':len(rows),'valid_rows':len(valid),'excluded_rows':len(errors),'exclusions':errors})
        artifact=train(rows,l2=args.l2,iterations=args.iterations)
        save_artifact(artifact,args.output)
        result.update({'status':'FITTED_OFFLINE_NOT_PROSPECTIVELY_VALIDATED',
            'artifact_id':artifact['artifact_id'],'artifact_path':str(args.output),
            'training_scope':artifact['training_scope'],'split':artifact['split'],
            'heads':{head:{branch:{k:v for k,v in model.items() if k!='coefficients'}
                           for branch,model in branches.items()}
                     for head,branches in artifact['heads'].items()}})
    except (OSError,ValueError,TypeError,KeyError,OverflowError) as exc:
        result.update({'status':'NOT_FITTED','reason':str(exc),
                       'existing_artifact_unchanged':True})
        code=2
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps({k:result.get(k) for k in ('status','valid_rows','excluded_rows','artifact_id','reason')},ensure_ascii=False))
    return code

if __name__=='__main__':raise SystemExit(main())
