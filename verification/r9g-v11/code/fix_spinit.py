"""Relocate absolute paths in a user-owned extracted copy only."""
from pathlib import Path
base=Path(__file__).resolve().parents[1]
p=base/'tools/usr/share/ngspice/scripts/spinit'
old=p.read_text()
for t in ('spice2poly','analog','digital','xtradev','xtraevt','table'):
    file=base/f'tools/usr/lib/x86_64-linux-gnu/ngspice/{t}.cm'
    assert file.is_file()
src=old.replace('codemodel /usr/lib/x86_64-linux-gnu/ngspice/','codemodel '+str(base/'tools/usr/lib/x86_64-linux-gnu/ngspice')+'/')
p.write_text(src)
