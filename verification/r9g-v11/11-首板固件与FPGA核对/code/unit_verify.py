from pathlib import Path
import re,hashlib,json
o=Path(__file__).resolve().parents[1];log=o/'logs'
r=o/'results'
stim=[bytes.fromhex(s)for s in (o/'input/unit_stimulus.txt').read_text().splitlines()]
assert len(stim)==19
def check(rate):
 f=r/('trace'+str(rate)+'.txt')
 trace=f.read_text().strip().splitlines()
 assert len(trace)==len(stim)
 rx=[]
 for line,tx in zip(trace,stim):
    left,right=zip(*[v.split(':') for v in line.split()])
    assert bytes.fromhex(' '.join(left))==tx
    rx.append(bytes.fromhex(' '.join(right)))
 for i in range(8):
    assert rx[i]==bytes.fromhex('20504d01000400')
    assert rx[9+i]==bytes.fromhex('30504d01010400')
 assert rx[8]==bytes([0x20])
 assert rx[17]==rx[18] and rx[17][:6]==bytes.fromhex('300101000000') and len(rx[17])==22
 assert any(rx[17][6:]) and len(set(rx[17][6:]))>=4
 msg=(log/f'run{rate}.log').read_text()
 assert 'FATAL:'not in msg and 'isolated synthetic selftest_port: PASS, 19 transactions' in msg
 count=sum(len(t)*8 for t in stim)
 assert f'{count} sampling edges watched' in msg and '0 in a window' in msg
 patterns=re.search(r'setup side ([\d.]+) ns .+?hold side ([\d.]+) ns',msg)
 assert patterns
 return rx,dict(clock_MHz=rate,transactions=len(trace),sampled_bits=count,window_changes=0,sim_only_setup_ns=float(patterns[1]),sim_only_hold_ns=float(patterns[2]))
v,s=check(4);w,t=check(8);assert v==w
print('PASS: identical read-only signature, status phases, synthetic buffer repeatability, all input echoes and response bytes at both rates.')
(r/'digital-only.json').write_text(json.dumps(dict(dut='selftest_port only',not_included='Board top, PLL, carrier, acquisition, glitch injection, routed timing',series=[s,t]),indent=2))
