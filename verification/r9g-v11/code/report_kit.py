from pathlib import Path
import numpy as np,math,json,csv,sys,os
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
o=Path(__file__).resolve().parents[1];A=o/'input/art'
dest=o/'output/pdf';dest.mkdir(parents=True,exist_ok=True)
doc=dest/'R9G-v11-硬件仿真复核.pdf'
W,H=A4;x0=38;xr=W-x0;span=xr-x0
F=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
for name,ft in [('R','msyh.ttc'),('B','msyhbd.ttc'),('M','consola.ttf'),('MB','consolab.ttf')]:
 pdfmetrics.registerFont(TTFont(name,str(F/ft),subfontIndex=0))
C=canvas.Canvas(str(doc),pagesize=A4,pageCompression=1)
C.setTitle('R9G v11｜首板硬件仿真复核');C.setAuthor('R9G · Hardware verification')
ink='#0C2B34';sub='#3F5D64';muted='#55727A';green='#006D67';moss='#388572';orange='#C04B28';amber='#9D4F13';gold='#DDA434';linecolor='#CCDAD8';pale='#E9F4F0';fog='#F3F6F5';pink='#FFF0E6';white='#FFFFFF';blue='#25659B';bad=[]
def load(p):return json.loads(p.read_text(encoding='utf8'))
def csvrows(p):return list(csv.DictReader(p.read_text(encoding='utf-8-sig').splitlines()))
def col(q):return colors.HexColor(q)
def box(x,y,w,h,fill=fog,r=5):
 C.setFillColor(col(fill));C.roundRect(x,H-y-h,w,h,r,fill=1,stroke=0)
def line(x,y,a,b,color=linecolor,width=.65,dash=None):
 C.saveState();C.setStrokeColor(col(color));C.setLineWidth(width)
 if dash:C.setDash(dash)
 C.line(x,H-y,a,H-b);C.restoreState()
def circle(x,y,r,fill,edge=None,sw=1):
 C.setFillColor(col(fill))
 if edge:C.setStrokeColor(col(edge));C.setLineWidth(sw)
 C.circle(x,H-y,r,fill=1,stroke=1 if edge else 0)
def txt(x,y,s,size=10,style='R',color=ink,align='left',width=None):
 s=str(s);fw=pdfmetrics.stringWidth(s,style,size)
 if width and fw>width:
    old=size;size*=width/fw;fw=width
    if size<old*.88:bad.append(('tight',C.getPageNumber(),round(size,2),s))
 if align=='center':x-=fw/2
 if align=='right':x-=fw
 if x+fw>W-19 or x<16 or y>H-15:bad.append(('edge',C.getPageNumber(),s))
 C.setFont(style,size);C.setFillColor(col(color));C.drawString(x,H-y,s)
def wrap(x,y,text,width=span,sz=10,leading=16,font='R',color=sub,limit=0):
 # Preserve numeric values and part identifiers as a unit where possible.
 import re
 s=''
 lines=[]
 tokens=re.findall(r'[a-zA-Z0-9_./+*µΩ%°±·=<>~\-]+|.',text)
 for a in tokens:
    if s and pdfmetrics.stringWidth(s+a,font,sz)>width and a not in '。，；、）”]！':
        lines.append(s.rstrip());s=''
    if a!=' ' or s:s+=a
 if s:lines.append(s.rstrip())
 if limit and len(lines)>limit:bad.append(('long',C.getPageNumber(),len(lines),text[:20]))
 for j,l in enumerate(lines): txt(x,y+j*leading,l,sz,font,color,width=width+6)
 return y+len(lines)*leading
def imagefile(x,y,w,h,p):
 C.drawImage(str(p),x,H-y-h,width=w,height=h,mask='auto')
def page(n,sec,title,desc):
 C.bookmarkPage('s'+str(n));C.addOutlineEntry(title,'s'+str(n))
 line(x0,48,xr,48)
 box(x0,25,13,13,green,3);box(x0+3,28,7,7,white,1);box(x0+5,30,3,3,green,0)
 txt(x0+21,36,'SI3    /    R9G v11',10.8,'MB',green)
 txt(xr,36,sec,9,'B',muted,'right')
 txt(x0,84,title,22,'B',ink,width=span)
 wrap(x0,108,desc,sz=10.5,leading=16,color=sub,limit=2)
 line(x0,794,xr,794)
 txt(x0,813,'R9G-PROTO   /   2026-12-29',8.8,'M',muted);txt(W/2,813,'硬件工程复核   ·   数值结果待首板验证',8.4,'R',muted,'center')
 txt(xr,813,f'{n:02d}   /   09',9.3,'MB',green,'right')
def subhead(y,s,tag=None):
 box(x0,y-10,3.4,12.3,green,1)
 txt(x0+10,y,s,12.2,'B')
 if tag:txt(xr,y,tag,8.6,'R',muted,'right',width=217)
def call(y,title,text,h=67,w=span,x=x0,alert=False):
 box(x,y,w,h,pink if alert else pale,6)
 txt(x+12,y+19,title,10.8,'B',orange if alert else green,width=w-23)
 wrap(x+12,y+36,text,width=w-25,sz=9.5,leading=14.5,limit=1+int((h-40)/14.5),color=ink)
def metrics(y,blocks):
 bw=(span-14)/3
 for i,(s,detail,alert) in enumerate(blocks):
    x=x0+i*(bw+7)
    box(x,y,bw,59,pink if alert else fog)
    txt(x+10,y+25,s,16.0,'B',orange if alert else green,width=bw-20)
    txt(x+10,y+44,detail,8.7,'R',sub,width=bw-20)
def table(y,widths,header,rows,h=24,size=9.3,em=False):
 widths=np.array(widths,float);widths=widths*span/widths.sum()
 for i,row in enumerate([header]+list(rows)):
    y0=y+i*h
    if i==0:box(x0,y0,span,h,ink,2)
    elif i%2==1:box(x0,y0,span,h,fog,0)
    x=x0
    for j,(text,width) in enumerate(zip(row,widths)):
        hi=bool(i>0 and em and (i==em if isinstance(em,int)else i in em))
        txt(x+6,y0+h/2+size*.35,text,size if i else size-.2,'B' if not i or (j==0 or hi) else 'R',white if i==0 else green if hi else ink,width=width-11)
        x+=width
 line(x0,y+(len(rows)+1)*h,xr,y+(len(rows)+1)*h)
 return y+(len(rows)+1)*h
def source(y,labels):
 x=x0
 for l,url in labels:
    s=pdfmetrics.stringWidth(l,'R',8.1)
    if x+s>xr:y+=13;x=x0
    txt(x,y,l,8.1,'R',green)
    if url:
        C.linkURL(url,(x,H-y-2,x+s,H-y+10),relative=0,thickness=0);line(x,y+2,x+s,y+2,'#97BCB6',.45)
    x+=s+14
 if y>785:bad.append(('linkoverflow',C.getPageNumber(),y))
def chart(y,h,series,xt,yt,unitx,unity,threshold=None,logx=False):
 x=x0+35;y1=y+20;w=span-49;hh=h-44
 xcov=lambda a:np.log10(a) if logx else a
 def xpix(t):return x+(xcov(t)-xcov(xt[0]))/(xcov(xt[-1])-xcov(xt[0]))*w
 def ypix(t):return y1+(yt[-1]-t)/(yt[-1]-yt[0])*hh
 for q in yt:
    a=ypix(q);line(x,a,x+w,a,'#D8E2E0',.45)
    txt(x-6,a+2.75,f'{q:g}',8,'M',muted,'right')
 for q in xt:
    a=xpix(q);line(a,y1,a,y1+hh,'#E5EAE9',.42);txt(a,y1+hh+12,f'{q:g}',8,'M',muted,'center')
 txt(x0,y+6,unity,8.1,'B',sub)
 txt(xr,h+y-1,unitx,8.2,'R',sub,'right')
 xx=x+47
 for label,t,v,cc in series:
    t=np.asarray(t);v=np.asarray(v);m=(t>=xt[0])&(t<=xt[-1])&np.isfinite(v);t=t[m];v=v[m]
    line(xx,y+3,xx+14,y+3,cc,1.7)
    txt(xx+18,y+6,label,8.2,'R',sub);xx+=pdfmetrics.stringWidth(label,'R',8.2)+34
    C.saveState();r=C.beginPath();r.rect(x,H-y1-hh,w,hh);C.clipPath(r,fill=0,stroke=0)
    pp=C.beginPath();prev=None
    for k,(tx,vy) in enumerate(zip(xpix(t),ypix(v))):
        if prev and abs(tx-prev[0])<.38 and abs(vy-prev[1])<.13: continue
        if prev:pp.lineTo(tx,H-vy)
        else:pp.moveTo(tx,H-vy)
        prev=(tx,vy)
    C.setLineWidth(1.36);C.setStrokeColor(col(cc));C.setLineJoin(1);C.drawPath(pp,fill=0,stroke=1);C.restoreState()
 if threshold:
    for val,label in threshold:
        line(x,ypix(val),x+w,ypix(val),orange,.8,[4,2])
        txt(x+w-2,ypix(val)-4,label,8.3,'B',orange,'right')
def ti(k):return 'https://www.ti.com/lit/ds/symlink/'+k+'.pdf'
amd='https://docs.amd.com/r/en-US/ds189-spartan-7-data-sheet/'
nrf='https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/abs_max_ratings.html'
I=o/'01-版图输入'; Q=o/'02-模拟链'; P=o/'03-电源';R=o/'04-三维与截面';D=o/'05-铜面压降';L=o/'06-限流寄生';T=o/'07-温升';K=o/'08-时钟耦合'
def read(p):return np.loadtxt(p,skiprows=1,delimiter=',').T
def end():C.showPage()
def finish():
 C.save(); print('PDF written',doc,doc.stat().st_size);print('layout',bad)

