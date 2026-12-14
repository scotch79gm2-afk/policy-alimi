"""Public pages only. No credentials, no API, no access-control bypass."""
import json, re, time, hashlib, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit, parse_qs, urlencode, urlunsplit
from urllib.robotparser import RobotFileParser
import requests
from bs4 import BeautifulSoup

ROOT=Path(__file__).resolve().parent
UA='PolicyAlimi/1.0 (public policy notice reader)'
S=requests.Session(); S.headers['User-Agent']=UA
ROBOTS={}; LAST={}; browser=None; pw=None
KST=timezone(timedelta(hours=9)); NOW=datetime.now(KST).isoformat(timespec='seconds')
DOMAINS={'korea':'korea.kr','biz':'bizinfo.go.kr','baro':'gyeongnam.go.kr','changwon':'changwon.go.kr','gyeongnam':'gyeongnam.go.kr','gov':'gov.kr','sbiz':'sbiz24.kr','work':'work24.go.kr'}
PROVINCES={'서울':'서울특별시','부산':'부산광역시','대구':'대구광역시','인천':'인천광역시','광주':'광주광역시','대전':'대전광역시','울산':'울산광역시','세종':'세종특별자치시','경기':'경기도','강원':'강원특별자치도','충북':'충청북도','충남':'충청남도','전북':'전북특별자치도','전남':'전라남도','경북':'경상북도','경남':'경상남도','제주':'제주특별자치도'}
CITIES='창원시 김해시 진주시 통영시 사천시 밀양시 거제시 양산시 의령군 함안군 창녕군 고성군 남해군 하동군 산청군 함양군 거창군 합천군'.split()
def clean(t): return re.sub(r'\s+',' ',t or '').strip()
def allowed(sid,url):
    p=urlsplit(url); h=p.hostname or ''; d=DOMAINS[sid]
    return p.scheme=='https' and (h==d or h.endswith('.'+d)) and not p.username and not p.password and p.port in (None,443)
def throttle(url):
    h=urlsplit(url).netloc; wait=1.1-(time.monotonic()-LAST.get(h,0)); time.sleep(max(0,wait)); LAST[h]=time.monotonic()
def check_robots(sid,url):
    if not allowed(sid,url): raise ValueError('허용 도메인 아님')
    p=urlsplit(url); origin=f'{p.scheme}://{p.netloc}'
    if origin not in ROBOTS:
        throttle(url); r=S.get(origin+'/robots.txt',timeout=12,allow_redirects=False)
        if r.status_code in (404,410): ROBOTS[origin]=None
        elif r.status_code==200:
            rp=RobotFileParser(); rp.parse(r.text.splitlines()); ROBOTS[origin]=rp
        else: raise RuntimeError(f'robots.txt 확인 불가 HTTP {r.status_code}')
    rp=ROBOTS[origin]
    if rp and (not rp.can_fetch('PolicyAlimi',url) or not rp.can_fetch('*',url)): raise RuntimeError('robots.txt 수집 제한')
def read(sid,url,render=False):
    global browser,pw
    check_robots(sid,url); throttle(url)
    if render:
        from playwright.sync_api import sync_playwright
        if not browser: pw=sync_playwright().start(); browser=pw.chromium.launch(headless=True)
        page=browser.new_page(user_agent=UA,accept_downloads=False)
        def route(r):
            try:
                if not allowed(sid,r.request.url) or r.request.resource_type in ('image','font','media') or r.request.method!='GET': return r.abort()
                if r.request.is_navigation_request(): check_robots(sid,r.request.url)
                return r.continue_()
            except Exception: return r.abort()
        page.route('**/*',route)
        try:
            res=page.goto(url,wait_until='domcontentloaded',timeout=25000)
            if not res or res.status>=400: raise RuntimeError('브라우저 HTTP 오류')
            page.wait_for_timeout(1800); check_robots(sid,page.url)
            return BeautifulSoup(page.content(),'html.parser'),page.url
        finally: page.close()
    for _ in range(4):
        r=S.get(url,timeout=(10,18),allow_redirects=False,stream=True)
        if r.is_redirect:
            new=urljoin(url,r.headers['Location']); r.close(); check_robots(sid,new); throttle(new); url=new; continue
        try:
            r.raise_for_status(); raw=bytearray()
            if 'html' not in r.headers.get('Content-Type','').lower(): raise RuntimeError('HTML 아님')
            for chunk in r.iter_content(65536):
                raw.extend(chunk)
                if len(raw)>5_000_000: raise RuntimeError('HTML 크기 제한')
            return BeautifulSoup(bytes(raw),'html.parser'),url
        finally: r.close()
    raise RuntimeError('리디렉션 제한')
def canonical(sid,url):
    if not allowed(sid,url): return None
    p=urlsplit(url); q=parse_qs(p.query); path=p.path
    key=None; value=None
    rules={'korea':('policyNewsView.do','newsId'),'biz':('selectSIIA200Detail.do','pblancId'),'baro':('serviceView.es','service_no'),'changwon':('OfrAction.do','not_ancmt_mgt_no'),'work':('selectBbttInfo.do','ntceStno')}
    if sid in rules:
        suffix,key=rules[sid]; value=q.get(key,[''])[0]
        if not path.endswith(suffix) or not re.fullmatch(r'[\w-]{1,100}',value): return None
        if sid=='changwon' and q.get('method',[''])[0]!='selectOfrNotAncmt': return None
        if sid=='korea': url='https://www.korea.kr/news/policyNewsView.do?newsId='+value
        elif sid=='biz': url='https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId='+value
        elif sid=='baro': url='https://baro.gyeongnam.go.kr/baro/serviceView.es?mid=a10202000000&service_no='+value
        if sid=='work': value=q.get('bbsClCd',[''])[0]+':'+value
    else:
        # Experimental: require a detail-like URL and a distinct record identifier.
        if not re.search(r'detail|view|select.*(info|ancmt)|serviceView',path,re.I): return None
        for k,v in q.items():
            if re.fullmatch(r'(service_?id|svc_?id|srvc_?id|ntt_?id|bbs_?seq|ntt_?sn|ntce_?sn|not_ancmt_mgt_no|pblanc_?id|pbanc_?id|biz_?id|biz_?no|seq|sn|id)',k,re.I) and re.fullmatch(r'[\w-]{1,100}',v[0]): key=k;value=v[0];break
        if not value: return None
        value=path+':'+key+':'+value
    return sid+':'+(value if len(value)<180 else hashlib.sha256(value.encode()).hexdigest()[:24]),url.split('#')[0]
def candidates(sid,doc,base):
    found={}
    for a in doc.select('a[href]'):
        href=a['href'].strip(); title=clean(a.get_text(' ',strip=True))
        if len(title)<6 or len(title)>500 or href.startswith(('#','javascript:','mailto:')): continue
        try: c=canonical(sid,urljoin(base,href))
        except ValueError: continue
        if not c: continue
        if sid in ('work','gyeongnam','changwon','gov','sbiz') and not re.search('지원|모집|신청|혜택|수당|보조|장려|교육|복지|훈련|정책|공고|융자|대출|보증',title): continue
        if re.search('채용|입찰|공매|시스템 점검|서비스 일시중단|용역|개인정보 처리방침',title): continue
        found.setdefault(c[0],(c[1],title))
    return found
def section(doc,labels):
    for n in doc.select('th,dt,strong,b,h3,h4,span,label'):
        if clean(n.get_text(' ',strip=True)).rstrip(':：') not in labels: continue
        for x in (n.find_next_sibling(), n.parent.find_next_sibling() if n.parent else None):
            if x:
                t=clean(x.get_text(' ',strip=True));
                if 2<=len(t)<=2500: return t[:600]
    return ''
def region(sid,title,agency):
    if sid=='korea': return '전국'
    if sid=='changwon': return '경남 창원시'
    tag=re.match(r'^\s*\[([^\]]+)\]',title); tag=tag.group(1) if tag else ''
    for c in CITIES:
        if tag==c or title.startswith(c+' ') or (sid in ('baro','gyeongnam') and agency.startswith(c)): return '경남 '+c
    for short,full in PROVINCES.items():
        if tag in (short,full) or title.startswith(full+' ') or title.startswith(short+' '):
            tail=re.sub(r'^\[[^\]]+\]\s*','',title)
            c=re.match(r'^([가-힣]{1,7}[시군구])\s',tail)
            return short+(' '+c.group(1) if c and c.group(1)!=full else '')
    if sid in ('baro','gyeongnam'): return '미확인'
    if tag in ('전국','전국공통') or re.search(r'전국\s*(소상공인|기업|대상|민)',title): return '전국'
    return '미확인'
def detail(src,pid,url,title):
    sid=src['id']; doc,actual=read(sid,url,render=sid in ('gov','sbiz','work') and src.get('render_detail',False))
    text=clean(doc.get_text(' ',strip=True)); headline=clean(doc.title.get_text() if doc.title else '')
    if len(text)<100 or re.search('접근.?차단|로그인.?필요|페이지를 찾을 수 없|Access Denied',headline,re.I): raise RuntimeError('상세페이지 확인 실패')
    # Require actual article title or stable portion to appear in the page, not just a generic home page.
    token=re.sub(r'[^\w]','',re.sub(r'^\[[^\]]+\]\s*','',title))[:15]
    if len(token)<5 or token not in re.sub(r'[^\w]','',text): raise RuntimeError('상세 제목 일치 확인 실패')
    agency=section(doc,{'소관부처·지자체','소관부처','담당부서','담당기관'}) or src['name']
    period=section(doc,{'신청기간','접수기간','접수일정','사업신청 기간'})
    dates=re.findall(r'(20\d{2})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})',period)
    deadline=''
    if len(dates)==2:
        try: deadline=datetime(*map(int,dates[-1])).date().isoformat()
        except ValueError: pass
    benefit=section(doc,{'지원내용','사업개요','사업소개'})
    if sid=='korea':
        meta=doc.select_one('meta[name=description],meta[property="og:description"]'); benefit=clean(meta.get('content',''))[:350] if meta else ''
    return {'id':pid,'source':sid,'url':url,'title':title,'region':region(sid,title,agency),'agency':agency,'category':'정책발표' if sid=='korea' else '지원사업','target':section(doc,{'지원대상','신청대상','신청자격','자격요건'}) or '원문 확인 필요','benefit':benefit or '원문 확인 필요','period':period or '미확인','deadline':deadline,'posted':'','checked':NOW[:10],'detailStatus':'상세 제목 확인 · 지원 조건은 원문 대조','method':section(doc,{'신청방법','사업신청 방법','지원방법'}),'documents':section(doc,{'구비서류','제출서류'})}
def main():
    file=ROOT/'policies.json'; old=json.loads(file.read_text()); records={p['id']:p for p in old.get('policies',[])}; logs={}; sources=json.loads((ROOT/'sources.json').read_text())
    for src in sources:
        sid=src['id']; count=failed=0; issues=[]; found={}
        try:
            # Known list sources: at most two pages; others only a verified configured entry page.
            for i in range(1,3 if sid in ('korea','biz','baro') else 2):
                u=src['url']
                if i>1: u+=('&' if '?' in u else '?')+('page_no' if sid=='baro' else 'pageIndex')+'='+str(i)
                doc,base=read(sid,u); new=candidates(sid,doc,base)
                if not new and i==1 and sid in ('gov','sbiz','work','gyeongnam','changwon'):
                    doc,base=read(sid,u,True); new=candidates(sid,doc,base)
                if not new: break
                found.update(new)
            if not found: raise RuntimeError('상세 링크 0건 · 구조/동적 화면 확인 필요')
            # Bound requests, don't aggressively scrape. Refresh existing records only once per day.
            for pid,(url,title) in list(found.items())[:20]:
                if records.get(pid,{}).get('checked')==NOW[:10]: count+=1;continue
                try:
                    p=detail(src,pid,url,title); prev=records.get(pid,{})
                    for k in ('benefit','target','period','deadline','posted','method','documents','region'):
                        if p.get(k) in ('','미확인','원문 확인 필요') and prev.get(k): p[k]=prev[k]
                    records[pid]=p;count+=1
                except Exception as e:
                    failed+=1
                    if len(issues)<2: issues.append(str(e)[:150])
            logs[sid]=f'{NOW} · 링크 {len(found)}건 / 확인 {count}건 / 상세 실패 {failed}건'+(' · '+'; '.join(issues) if issues else '')
        except Exception as e: logs[sid]=f'{NOW} · 수집 실패: {str(e)[:220]}'
        print(src['name'],logs[sid],flush=True)
    if browser: browser.close();pw.stop()
    if any(p.get('checked')==NOW[:10] for p in records.values()) and any('확인 ' in x for x in logs.values()): last=NOW if any(re.search(r'확인 [1-9]\d*건',x) for x in logs.values()) else old.get('updated','')
    else: last=old.get('updated','')
    data={'updated':last,'attempted':NOW,'logs':logs,'policies':list(records.values())}; tmp=file.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(file)
if __name__=='__main__': main()
