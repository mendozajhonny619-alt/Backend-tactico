"""Local read-only summary for NEXT32, no provider calls or keys."""
from pathlib import Path
import sys,argparse,json
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from elite_next.audit_v32 import read_source,overview,audit_temporal
from elite_next.recovery_runtime_v31 import folder_for
from elite_next.evaluation_v32 import read as evaluation_read
import sqlite3

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--db',type=Path,required=True);parser.add_argument('--output',type=Path,default=ROOT/'REPORTES_NEXT32');args=parser.parse_args()
    with read_source(args.db) as c:
        cohort=evaluation_read(c)
        if cohort is None:
            raise SystemExit('Inicia NEXT 3.2 R2 una vez antes de generar el informe de la nueva evaluacion.')
        result={'overview':overview(c,cohort=cohort,cohort_scope='current'),'temporal':audit_temporal(c,cohort=cohort,cohort_scope='current'),'historical_archive':{'overview':overview(c,cohort=cohort,cohort_scope='archive'),'temporal':audit_temporal(c,cohort=cohort,cohort_scope='archive')},'observer_files':{}}
    for name in ('sample_1b.sqlite','policy_1c.sqlite','temporal_v32.sqlite'):
        path=folder_for(args.db)/name
        result['observer_files'][name]={'exists':path.is_file()}
    args.output.mkdir(parents=True,exist_ok=True)
    out=args.output/('RESUMEN_NEXT32_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    with out.open('x',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False)
    print('Resumen generado:',out.name,'| Sin consultas externas ni cambios a la base.')
    return 0
if __name__=='__main__':raise SystemExit(main())
