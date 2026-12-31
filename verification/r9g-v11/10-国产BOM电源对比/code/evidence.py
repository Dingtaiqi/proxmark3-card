from pathlib import Path
import hashlib,json,csv,openpyxl,collections,re,sys,urllib.request,concurrent.futures as cf,ssl
import pymupdf as pdf
o=Path(__file__).resolve().parents[1];sim=o.parent;w=sim.parents[1]
p=w/'交付/R9G-PROTO-Neon/R9G';src=w/'outputs/r9g-v11-smt-20261214'
c=src/'checks1215';q=src/'晚成鸟-1215-按参数复核'/'R9G-v11-正确BOM-直接按此重新核价.xlsx'
def get(f):return json.loads(f.read_text(encoding='utf8'))
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def save(f,v):f.write_text(json.dumps(v,ensure_ascii=False,indent=1),encoding='utf8')
j=get(sim/'01-版图输入/输入核对.json')
assert all(sha(p/f)==h for f,h in j['sha256'].items())
wb=openpyxl.load_workbook(q,read_only=True,data_only=True)
orig={k:r for r in csv.DictReader((p/'SMT-BOM.csv').read_text(encoding='utf-8-sig').splitlines()) for k in r['Designator'].split(',')}
b=list(wb.active.values)[1:]
new={k:r for r in b for k in r[1].split(',')}
assert len(new)==len(orig)==280 and set(new)==set(orig) and sum(r[5]for r in b)==280
net={v['props']['Designator']:{p:s['net'] for p,s in v['pinInfoMap'].items()}for v in get(p/'schematic-netlist.json')['components'].values()}
catalog={rec.get('productCode'):rec for f in c.glob('p[0-9]*.json') if (rec:=get(f))}
codes=set();diff=[]
for ref,old in orig.items():
 if ref[0] not in 'CLR': continue
 n=new[ref];rails=sorted(set(net[ref].values())-{'GND'})
 if not (set(rails)&{'CORE_1V0','AUX_1V8','IO_3V3','AFE_5V','NRF_3V3','SYS_5V','VBUS','CORE_FB','AUX_FB','AFE_FB','CORE_SS','AUX_SS','IO_SS','AFE_SS','SOFT_CT','AUX_SW','CORE_SW','IO_SW','AFE_L1','AFE_L2','VIO_MON','AFE_MON','LF_VP','LF_VN','REF_TOP','REF_BOT','ADC_CM'} or ref in ['C34','C35','C60','C103','C104','C112','C125','L2','L3','L4','L5','R97','R98','R102','R18','R95','R81']):continue
 if ref[0]=='R' and ref not in ['R6','R7','R18','R81','R95','R97','R102','R98','R17','R94','R101','R82','R107']:continue
 if ref[0]=='C' and len(rails)>1 and ref not in ['C103','C104','C112']:continue
 diff.append(dict(ref=ref,orig=old['Manufacturer Part'],old_code=old['Supplier Part'],new=n[2],code=n[3],value=old['Value'],desc=n[7],power_nets=rails,changed=n[2]!=old['Manufacturer Part'],sheet_row=int(n[0])+1))
 codes.update((old['Supplier Part'],n[3]))
save(o/'input/power_parts.json',diff)
save(o/'input/input_digests.json',dict(design=j['sha256'],quote=sha(q),quote_matches_old_record=sha(q)==get(sim/'01-版图输入/核价BOM一致性.json')['sha256'],sheet=wb.active.title,rows=len(b),placements=len(new),cap_totals_uF=j['cap_totals_uF']))
for (old,newm),v in sorted(collections.defaultdict(list,{(r['orig'],r['new']):[j['ref']for j in diff if j['orig']==r['orig']and j['new']==r['new']]for r in diff if r['changed']}).items()):print(old,newm,','.join(v))
def grab(k):
 record=catalog.get(k,{})
 name=k[1:]+'.pdf'
 path=o/'sources'/name
 origfile=c/name
 if origfile.is_file():path=origfile
 url=record.get('pdf','')
 item=dict(id=k,part=record.get('productModel',''),link=record.get('url',''),pdf=url,params=record.get('param',''))
 try:
  if not path.exists() and url.startswith('https://atta.szlcsc.com/'):
    raw=urllib.request.urlopen(url,timeout=23).read(32*1024*1024)
    if raw.startswith(b'%PDF') and len(raw)<32*1024*1024:path.write_bytes(raw)
  if not path.is_file():return item
  a=pdf.open(path);txt=[' '.join(page.get_text().split())for page in a]
  item.update(sha256=sha(path),source_path=str(path.relative_to(w)),pages=len(a),match=[i+1 for i,t in enumerate(txt)if re.search(r'dc[ -]?bias|bias voltage|直流偏[压置]|等效串联|impedance|esr\\b|[偏直]压特性',t,re.I)],text_chars=sum(map(len,txt)))
 except Exception as ex:item['status']=str(ex)[:94]
 return item
if __name__=='__main__':
 with cf.ThreadPoolExecutor(4)as pool: refs=list(pool.map(grab,sorted(codes)))
 save(o/'sources/index.json',refs)
 print('records',len(refs),'pdf',sum('sha256'in v for v in refs))
