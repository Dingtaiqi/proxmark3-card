"""Cut an unambiguous power / JEDEC-only bench copy. Never edit the repository."""
from pathlib import Path
import re, json, shutil,zipfile,hashlib,tarfile,subprocess
out=Path(__file__).resolve().parents[1];ws=out.parents[2]
root=ws/'proxmark3-card';src=root/'firmware/nrf52-bringup'
dest=out/'input/rail_bench';dest.mkdir(parents=True,exist_ok=True)
for n in ['boards','tests','src']:(dest/n).mkdir(exist_ok=True)
def cp(name):
 target=dest/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src/name,target)
hashes={f.relative_to(src).as_posix():hashlib.sha256(f.read_bytes()).hexdigest() for f in src.rglob('*') if f.is_file()}
for name in ['CMakeLists.txt','src/power_sequence.c','src/power_sequence.h','tests/power_sequence_test.c']:
 cp(name)
for f in (src/'boards').rglob('*'):
 if f.is_file() and f.suffix!='.dts':cp(f.relative_to(src))
def text(p):return p.read_text(encoding='utf-8-sig')
def save(p,t):p.write_text(t,encoding='utf8',newline='\n')
board=next((src/'boards').rglob('*.dts'))
dt=text(board)
dt=dt[:dt.index('&pinctrl {\n\ts1f_fpga_spi:')]
dt='\n'.join(t for t in dt.splitlines() if not any(x in t for x in ('fpga-','sam-','muxsel-')))+'\n'
save(dest/board.relative_to(src),dt)
q=json.loads((ws/'交付/R9G-PROTO-Neon/R9G/schematic-netlist.json').read_text(encoding='utf8'))
chip=next(v['pinInfoMap']for v in q['components'].values() if v['props']['Designator']=='U6')
elect={v['net']:v['name']for v in chip.values() if v['net']in ('SYSTEM_EN','AUX_ENABLE','IO_ENABLE','AFE_ENABLE','CORE_PG','FLASH_CS_N','FLASH_SCK','FLASH_IO0','FLASH_IO1')}
assert 'AIN3' in elect['CORE_PG'] and 'NRF_SAADC_AIN3' in dt
for field,k in [('system-en','SYSTEM_EN'),('aux-en','AUX_ENABLE'),('io-en','IO_ENABLE'),('afe-en','AFE_ENABLE'),('flash-cs','FLASH_CS_N')]:
 m=re.search(field+r'-gpios\s*=\s*<&gpio(\d)\s+(\d+)\s+GPIO_ACTIVE_(HIGH|LOW)>',dt)
 assert m and elect[k].split('/')[0]=='P%s.%02d'%(m[1],int(m[2]))
 assert m[3]==('LOW' if k=='FLASH_CS_N' else 'HIGH')
for k,n in [('FLASH_SCK','SCK'),('FLASH_IO0','MOSI'),('FLASH_IO1','MISO')]:
 m=re.search(r'NRF_PSEL\(SPIM_'+n+r',\s*(\d+),\s*(\d+)\)',dt)
 assert m and elect[k].split('/')[0]=='P%s.%02d'%(m[1],int(m[2]))
config=text(src/'prj.conf')+'\nCONFIG_BUILD_OUTPUT_HEX=y\nCONFIG_BUILD_OUTPUT_BIN=y\nCONFIG_MINIMAL_LIBC=y\nCONFIG_PICOLIBC=n\nCONFIG_BOOT_BANNER=n\n'
save(dest/'prj.conf',config)
s=text(src/'src/main.c').replace('#include "adc_window.h"','')
s=s[:s.index('static const struct gpio_dt_spec adc_permit')]+s[s.index('static int read_flash_id'):]
s=s[:s.index('    if (gpio_pin_configure_dt(&adc_permit')]+s[s.index('    bool calibrate = true;'):]
s=s[:s.index('        if ((command==')]+s[s.index('        power_tick(&state,'):]
s=s.replace('        analog_tick(&window,command,state.stage==DIGITAL_READY,now);\n','')
s=s.replace('/* Any analog shutdown is completed before the digital rail transitions. */','/* No analog enable path. Commands outside the digital bench are ignored. */')
s=s.replace('                (void)analog_off();','                (void)gpio_pin_set_dt(&enables[3], 0);')
s=s.replace('for (unsigned i = 0; i < ARRAY_SIZE(enables); i++) {','for (int i = (int)ARRAY_SIZE(enables) - 1; i >= 0; --i) {')
s=s.replace('for (unsigned i = 0; i < 3; i++) {','for (unsigned i = 0; i < 3; i++) {')
s='/* Local safety bench only. Analog supply held inactive. No FPGA programming or receiver functions. */\n'+s
assert 'adc_permit' not in s and 'adc_bench' not in s and 'ADC_ARM' not in s and 'analog_tick' not in s and 'ADC_ARM' not in dt
save(dest/'src/main.c',s)
save(out/'logs/source-check.json',json.dumps({'copy':'rail_bench','unmodified_repo':hashes,'test_signals_count':len(elect),'note':'Power sequence and JEDEC only. Non-power path excluded.'},indent=1))
with tarfile.open(out/'input/rail_bench.tar.gz','w:gz')as tar:tar.add(dest,arcname='rail_bench')
print(len(elect),'electrical signals checked',len(s),'bytes',len(dt),'DTS')
