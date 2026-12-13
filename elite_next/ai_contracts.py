"""Resolve evidence references against the exact transmitted JSON, never a root allowlist."""
import re

SCHEMA_VERSION='NEXT3_AI_DOSSIER_V1'


def resolve(document, reference):
    if not isinstance(reference,str) or not reference or len(reference)>500:
        return False,None
    if reference.startswith('/'):
        parts=[p.replace('~1','/').replace('~0','~') for p in reference[1:].split('/')]
    else:
        ref=reference[2:] if reference.startswith('$.') else reference
        if not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+|\[\d+\])*',ref):
            return False,None
        parts=re.findall(r'[A-Za-z0-9_]+',ref)
    value=document
    for part in parts:
        if isinstance(value,dict) and part in value:
            value=value[part]
        elif isinstance(value,list) and part.isdigit() and int(part)<len(value):
            value=value[int(part)]
        else:
            return False,None
    return True,value


def validate_references(answer,document):
    refs=answer.get('evidence_refs') or []
    valid=[];invalid=[];null=[]
    for ref in refs:
        exists,value=resolve(document,ref)
        (valid if exists else invalid).append(ref)
        if exists and value is None:null.append(ref)
    errors=[]
    if not refs:errors.append('NO_EVIDENCE_REFERENCE')
    if invalid:errors.append('REFERENCE_PATH_NOT_IN_TRANSMITTED_DOSSIER')
    if refs and len(null)==len(refs) and answer.get('status')=='CONSISTENT':
        errors.append('NULL_ONLY_REFERENCES_CANNOT_CONFIRM_CONSISTENCY')
    return {'valid':not errors,'valid_paths':valid,'invalid_paths':invalid,'null_paths':null,
            'errors':errors,'scope':'EXACT_TRANSMITTED_JSON',
            'semantic_truth_verified':False}


EVENT_DEFINITIONS={
    'GOALS_OVER':'Al menos un gol adicional hasta el fin reglamentario con añadido.',
    'NO_MORE_GOALS':'Ningún gol adicional: debe conservarse exactamente el marcador de entrada.',
    'UNDER_LINE':'Total de goles inferior a la línea. Puede acertar aunque cambie el marcador.',
    'CORNERS_OVER':'Total final de córners superior a la línea del contrato. Usa los córners adicionales requeridos de esa línea.',
    'horizon':'REGULATION_90_PLUS. Excluye prórroga y tanda de penaltis.',
    'observation_vs_prediction':'Pocos remates observados y riesgo futuro alto no son, por sí solos, una contradicción.'}
