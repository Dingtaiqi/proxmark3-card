from pathlib import Path
from intelhex import IntelHex
from elftools.elf.elffile import ELFFile
import sys,json,hashlib,struct,subprocess
here=Path(__file__).resolve().parents[1]
base=here/sys.argv[1]/'zephyr'
out=here/'results'
name='R9G-v11-nRF52840-POWER-ONLY'
img=IntelHex(str(base/'zephyr.hex'))
raw=(base/'zephyr.bin').read_bytes()
assert img.minaddr()==0 and img.maxaddr()+1==len(raw) and len(raw)<1048576
assert all(raw[i]==img[i] for i in img.addresses())
gaps=sorted(set(range(len(raw)))-set(img.addresses()))
assert all(raw[i]in (0,255)for i in gaps)
sp,rst=struct.unpack_from('<II',raw)
assert sp%8==0 and 0x20000000<sp<=0x20040000 and (rst&1)==1 and 0<(rst&~1)<len(raw)
with (base/'zephyr.elf').open('rb')as fd:
 e=ELFFile(fd)
 syms={s.name:int(s.entry.st_value) for s in e.get_section_by_name('.symtab').iter_symbols()}
 assert 'a0_bench' in syms and 'power_tick'in syms
 assert all(n not in syms for n in ('adc_bench','analog_tick','adc_window_tick'))
 assert e['e_machine']=='EM_ARM' and (e['e_entry']&~1)==(rst&~1)
 covered=set()
 for seg in e.iter_segments():
    if seg['p_type']=='PT_LOAD' and seg['p_filesz']:
        ix=seg['p_paddr']
        for sec in e.iter_sections():
            if sec['sh_flags']&2 and sec['sh_type']!='SHT_NOBITS' and sec['sh_size'] and seg.section_in_segment(sec):
                pos=ix+sec['sh_offset']-seg['p_offset']
                assert raw[pos:pos+sec['sh_size']]==sec.data(),sec.name
                covered.update(range(pos,pos+sec['sh_size']))
 assert covered==set(img.addresses())
 assert set(gaps)==set(range(39084,39088)) and all(raw[k]==255 for k in gaps)
 rebased=here/'logs'/'roundtrip.bin'
 subprocess.run(['arm-none-eabi-objcopy','-O','binary','--gap-fill=0xFF',str(base/'zephyr.elf'),str(rebased)],check=True)
 assert rebased.read_bytes()==raw
 print('All loadable section addresses match HEX, objcopy --gap-fill=0xFF matches entire BIN')
 for a in ('CONFIG_BT=y','CONFIG_IEEE802154=y','CONFIG_MCUBOOT=y'):
    assert a not in (base/'.config').read_text()
assert 'ADC_ARM' not in (here/'rail_bench/src/main.c').read_text()
txt=[str(a) for a in img.segments()]
print('HEX/ELF/BIN validation PASS')
print('HEX segments',txt,'BIN gaps',[(hex(i),raw[i])for i in gaps])
print('base=0',hex(sp),hex(rst),'a0_bench',hex(syms['a0_bench']))
d=dict(scope='standalone rail bench only; no analog path, FPGA programming, capture or transmit',board='pm3_card_s1f/nrf52840',bin_bytes=len(raw),hex_regions=img.segments(),gap_bytes=len(gaps),MSP=hex(sp),reset=hex(rst),bench_symbol=hex(syms['a0_bench']),sha256={})
for ext in ('hex','bin','elf'):
 content=(base/('zephyr.'+ext)).read_bytes()
 assert content==(here/sys.argv[2]/'zephyr'/('zephyr.'+ext)).read_bytes() or ext=='elf',ext
 path=out/(name+'.'+ext);path.write_bytes(content);d['sha256'][path.name]=hashlib.sha256(content).hexdigest()
(out/'images.json').write_text(json.dumps(d,indent=2))
(out/'SHA256SUMS.txt').write_text(''.join(v+'  '+k+'\n' for k,v in d['sha256'].items()))
print('Clean-build HEX and BIN repeat check PASS')
