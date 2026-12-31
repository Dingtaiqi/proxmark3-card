from pathlib import Path
import os,json
from playwright.sync_api import sync_playwright
o=Path(__file__).resolve().parents[1]
p=o/'R9G-v11-测点定位.html'
tmp=o/'tmp'/'map';tmp.mkdir(exist_ok=True,parents=True)
with sync_playwright() as app:
 b=app.chromium.launch(channel='msedge',headless=True,args=['--no-first-run','--disable-background-networking'])
 page=b.new_page(viewport={'width':1320,'height':900})
 issues=[]
 page.on('pageerror',lambda err:issues.append(str(err)))
 page.set_default_timeout(3000)
 page.goto(p.as_uri(),wait_until='load')
 page.screenshot(path=str(tmp/'index.png'),full_page=True)
 assert page.locator('nav button').count()==7
 inspected=0
 for group in page.locator('nav button').all():
    group.click()
    for pad in page.locator('#rows button').all():
        pad.click()
        assert page.locator('#rows button[aria-pressed=true]').count()==1
        ok=page.evaluate("()=>{let p=P[key],v=B.viewBox.baseVal;return X(p)>=v.x-1e-5&&X(p)<=v.x+v.width+1e-5&&Y(p)>=v.y-1e-5&&Y(p)<=v.y+v.height+1e-5&&p.aperture}")
        assert ok
        inspected+=1
 page.locator('#nav button').nth(2).click()
 page.locator('#rows button').nth(1).click()
 page.locator('#center').click()
 page.screenshot(path=str(tmp/'detail.png'),full_page=True)
 page.locator('#back').click()
 assert page.evaluate("side==='B'")
 page.locator('#fit').click()
 page.screenshot(path=str(tmp/'bottom.png'),full_page=True)
 page.set_viewport_size({'width':394,'height':820})
 page.screenshot(path=str(tmp/'phone.png'),full_page=True)
 assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
 assert not issues,issues;print('local map tested',inspected,'positions, two sides and mobile layout')
 b.close()
