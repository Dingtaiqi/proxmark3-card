from pathlib import Path
import json,base64
o=Path(__file__).resolve().parents[1]
a=o/'input'/'art'
p=Path(__file__).with_name('probe_template.html').read_text(encoding='utf8')
f={s:'data:image/png;base64,'+base64.b64encode((a/('pcb'+s+'.png')).read_bytes()).decode()for s in ['T','B']}
p=p.replace('__DATA__',(a/'targets.json').read_text(encoding='utf8')).replace('__MAPS__',json.dumps(f))
(o/'R9G-v11-测点定位.html').write_text(p,encoding='utf8')
print(len(p))

