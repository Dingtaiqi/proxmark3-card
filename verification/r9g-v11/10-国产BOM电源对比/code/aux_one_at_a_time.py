"""Paired sensitivities for remote C16 and local C52 using the existing AUX electrical window.
No dynamic capacitor model is claimed for the alternate parts.
"""
from pathlib import Path
import itertools,os,csv,json,sys,concurrent.futures as cf,hashlib
import aux_step as u
from aux_step import d
original=u.pars
def run(task):
    f16,f52,e16,e52,load=task
    def pick(part,volts,mode,sc):
        if sc=='fixture' and part['ref']=='C16' and f16>0:return part['uF']*f16,e16,'separate sensitivity'
        if sc=='fixture' and part['ref']=='C52' and f52>0:return part['uF']*f52,e52,'separate sensitivity'
        return original(part,volts,mode,'Aref')
    u.pars=pick
    a=u.aux(('step','fixture','nom',load,10,25))
    a.update(f16=f16,f52=f52,R16_mohm=e16 if f16 else 'ref',R52_mohm=e52 if f52 else 'ref')
    return a
if __name__=='__main__':
    levels=[(.0,.0)]+list(itertools.product([.35,.50,.6,.70,.85,1.],[2.,10.,35.]))
    args=[(a,c,b,e,i)for (a,b),(c,e),i in itertools.product(levels,levels,[.30,.448])]
    with cf.ProcessPoolExecutor(12)as pool:rows=list(pool.map(run,args))
    u.write('aux_independent',rows)
    summary=[]
    for load in [300,448]:
        sel=[a for a in rows if a['Ifinal_mA']==load]
        req=lambda fc,ec,ff,ee:next(x for x in sel if x['f16']==fc and x['f52']==ff and x['R16_mohm']==ec and x['R52_mohm']==ee)
        for v in [(.0,'ref',.0,'ref'),(.35,10.,.0,'ref'),(.85,10.,.0,'ref'),(.0,'ref',.35,10.),(.0,'ref',.85,10.),(.6,2.,.6,35.),(.6,35.,.6,2.)]:
            a=req(*v)
            print(load,v,round(a['drop_at_5us_mV'],4),round(a['V_at_10us'],4))
            summary.append(a)
    u.write('aux_independent_key',summary)
    print('DONE',len(rows))
