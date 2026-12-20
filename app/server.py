"""阿峰提词器 · single asyncio process / UTF-8 JSON / local IPv4 only."""
import asyncio
from bisect import bisect_right
from html import escape
from urllib.parse import parse_qs
import fcntl
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import struct
import time


ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
PORT = int(os.environ.get('AFENG_PORT','8716'))
NETWORK = ipaddress.IPv4Network(os.environ.get('AFENG_NETWORK','127.0.0.0/8'))
DEVICE = os.environ.get('AFENG_INTERFACE','lo').encode()
LOCAL_NAME = socket.gethostname().split('.')[0].lower()+'.local'
if not (1<=PORT<=65535 and 1<=len(DEVICE)<=15):
    raise SystemExit('Check AFENG_PORT and AFENG_INTERFACE')
if not any(NETWORK.subnet_of(ipaddress.IPv4Network(private))
           for private in ('127.0.0.0/8','10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
    raise SystemExit('AFENG_NETWORK must be loopback or a private IPv4 subnet')
PAGES = {'/', '/edit', '/read', '/simple', '/library', '/shelf'}
ASSETS = {
          **{'/'+x:x for x in ['app.css','app.js','qr.js']}}
MIME = {'html':'text/html','css':'text/css','js':'text/javascript'}
os.umask(0o077)


def address():
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        try:
            raw = fcntl.ioctl(sock,0x8915,struct.pack('256s',DEVICE))
            ip = ipaddress.IPv4Address(raw[20:24])
            if ip in NETWORK:
                return str(ip)
        except OSError:
            return None


def encode(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()


def write(name, obj):
    tmp = DATA / (name+'.new')
    with tmp.open('wb') as f:
        f.write(encode(obj))
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(DATA/name)


def load(name, default):
    path = DATA / name
    if not path.exists():
        write(name,default)
    return json.loads(path.read_bytes())


def initial():
    return dict(docs={},live=None,idx=0,pos=0,started=0,speed=4,delay=3,rev=0)


def paragraph(s):
    return s['live']['parts'][s['idx']] if s['live'] else ''


def current(s,now):
    length=len(paragraph(s))
    if s['started']:
        return min(length,s['pos']+max(0,now-s['started'])*s['speed'])
    return min(length,s['pos'])


def freeze(s,now):
    s['pos']=current(s,now)
    s['started']=0


def anchor(old,new,idx,pos):
    # Preserve an unchanged paragraph across insertions, even with duplicate text.
    text=old[idx]
    exact=[i for i,p in enumerate(new) if p==text]
    if exact:
        return min(exact,key=lambda i:abs(idx-i)),pos
    # Try a short unchanged phrase around the cursor before clamping.
    k=int(pos)
    for a,b in [(max(0,k-8),k+8),(k,k+8),(max(0,k-8),k)]:
        phrase=text[a:b]
        if len(phrase)<4:
            continue
        for i in sorted(range(len(new)),key=lambda i:abs(i-idx)):
            at=new[i].find(phrase)
            if at>=0:
                return i,max(0,min(len(new[i]),at+pos-a))
    # A wholesale paste into an existing draft can otherwise skip the first pages
    # of unrelated text. Keep the old offset only with evidence of continuity.
    idx=min(idx,len(new)-1)
    if len(text)>=8 and (text[:8] in new[idx] or text[-8:] in new[idx]):
        return idx,min(pos,len(new[idx]))
    return (idx,0) if not set(old).isdisjoint(new) else (0,0)


class Problem(Exception):
    pass


def require(ok,reason='参数有误',status=400):
    if not ok:
        raise Problem(status,reason)


def number(v,lo,hi):
    require(type(v) in (int,float) and lo<=v<=hi)
    return v


def integer(v,lo,hi):
    require(type(v) is int)
    return number(v,lo,hi)


def paper_grid(size):
    # Conservative shared page sizes for the native HTML-only reader.
    return max(5,600//size),max(2,280//size)


CLOSING='，。！？：；、…,.!?;:）》」』”’】〕％%)]'
OPENING='「『“‘（《【〔(['
MARK=re.compile('｜+')
# Match complete punctuation runs, including the closing quote. A decimal point,
# a thousands separator and the colon in a time are not speech pauses.
STOP=re.compile(r"""(?P<end>[。！？!?]+|…{2,}|\.+(?=\s|$|[”’」』")]))|(?P<pause>[，；：、;]|(?<!\d)[,:]|[,:](?!\d))""")
TRAIL=re.compile(r"""[，。！？：；、…,.!?;:）》」』”’】〕)"’]*\s*""")
LINK=re.compile('但是|可是|不过|因为|所以|然后|而且|或者|接下来|也就是说|换句话说|如果|只要|就能|才能|其实|比如|最后|与此同时|于是|却发现')


def parse_script(raw):
    parts=[]
    cues=[]
    for line in raw.splitlines():
        line=line.strip()
        if not line:
            continue
        text=line.replace('｜','')
        require(len(text)<=5000,'单段最长 5000 字，请换行分段')
        soft,force=[],[]
        skipped=0
        for m in MARK.finditer(line):
            at=m.start()-skipped
            skipped+=len(m[0])
            require(len(m[0])<=2 and 0<at<len(text) and not text[at-1].isspace()
                    and text[at-1] not in OPENING and text[at] not in CLOSING
                    and not (text[at-1].isascii() and text[at-1].isalnum() and text[at].isascii() and text[at].isalnum()),
                    f'第 {len(parts)+1} 段的分隔符应放在两组正文之间，标点之后')
            (force if len(m[0])==2 else soft).append(at)
        parts.append(text)
        cues.append(dict(soft=soft,force=force))
    require(0<len(parts)<=1200,'请写入正文，每篇最多 1200 段')
    return parts,cues if '｜' in raw else None


def plan(text,cues=None):
    # These character offsets are shared by the measured and HTML-only readers.
    result=dict(end=[],pause=[],link=[],soft=[],force=[])
    if cues:
        result.update(cues)
    last=0
    for m in STOP.finditer(text):
        if m.start()<last:
            continue
        last=TRAIL.match(text,m.end()).end()
        if last<len(text):
            result[m.lastgroup].append(last)
    result['link']=[m.start() for m in LINK.finditer(text) if m.start() and text[m.start()-1] not in OPENING]
    return result


def plans_for(live):
    if not live:
        return []
    cues=live.get('cues')
    return [plan(t,cues[i] if cues else None) for i,t in enumerate(live['parts'])]


def plain_cut(text,breaks,start,limit):
    forced=breaks['force']
    k=bisect_right(forced,start)
    if k<len(forced) and forced[k]<=limit:
        return forced[k]
    if limit==len(text):
        return limit
    for kind in ('end','soft','pause','link'):
        points=breaks[kind]
        k=bisect_right(points,limit)
        if k and points[k-1]>start and (kind!='link' or points[k-1]-start>=5):
            return points[k-1]
    # Only an overlong uninterrupted phrase reaches this fallback.
    i=limit
    if len(text)-i<3 and i-start>5:
        i=len(text)-3
    while i>start+1 and (text[i] in CLOSING or text[i-1] in OPENING or
           text[i] in '的了着过吗呢吧啊么们' or text[i-1] in '的把被与和从向对' or
           (text[i-1] in '.,:' and text[i].isdigit() and i>1 and text[i-2].isdigit()) or
           (text[i-1].isascii() and text[i-1].isalnum() and text[i].isascii() and text[i].isalnum())):
        i-=1
    return i if i>start+1 else limit


def plain_starts(text,size,breaks=None):
    cols,rows=paper_grid(size)
    capacity=cols*rows
    breaks=breaks or plan(text)
    starts=[0]
    while True:
        end=plain_cut(text,breaks,starts[-1],min(starts[-1]+capacity,len(text)))
        if end==len(text):
            return starts
        starts.append(end)


def page_info(s,book=None,capacity=None):
    if not s['live']:
        return None
    parts=s['live']['parts']
    idx=s['idx']
    size=s.get('fontSize',52)
    pages=book or [plain_starts(text,size,p) for text,p in zip(parts,s.get('breaks') or plans_for(s['live']))]
    offsets=pages[idx]
    local=bisect_right(offsets,s['pos'])-1
    serial=sum(len(p) for p in pages[:idx])+local
    return dict(start=offsets[local],end=offsets[local+1] if local+1<len(offsets) else len(parts[idx]),
                index=serial+1,count=sum(map(len,pages)),measured=book is not None,
                within=local+1,perParagraph=list(map(len,pages)),
                capacity=capacity if book else math.prod(paper_grid(size)))


class Desk:
    def __init__(self):
        DATA.mkdir(mode=0o700,exist_ok=True)
        self.s=load('state.json',initial())
        if self.s['started']:
            freeze(self.s,time.time())
            write('state.json',self.s)
        self.watchers={}
        self.readers={}
        self.layout=None
        self.book=None
        self.capacity=None
        self.breaks=plans_for(self.s['live'])
        self.end_timer=None
        self.owner=None
        self.session=secrets.token_hex(16)
        self.lan=address()
        self.version=0

    def live_key(self):
        live=self.s['live']
        return [live['updated'] if live else 0,self.s['idx']]

    def presence(self,client,mode,key):
        old=self.readers.get(client)
        if old:
            old[0].cancel()
        def expire():
            self.readers.pop(client,None)
            if self.owner==client:
                self.book=self.owner=None
            self.notify()
        timer=asyncio.get_running_loop().call_later(14,expire)
        # Only remember whether this peer displayed the current revision, not its text.
        acknowledged=self.live_key() if key==self.live_key() else None
        self.readers[client]=(timer,mode,acknowledged)
        if not old or old[1:]!=(mode,acknowledged):
            self.notify()

    def snapshot(self,role):
        s=self.s
        now=time.time()
        d={k:v for k,v in s.items() if k!='docs'}
        if current(s,now)>=len(paragraph(s)):
            freeze(d,now)
        d.update(now=now,session=self.session,version=self.version,
                 readers=len(self.readers))
        d.setdefault('mode','scroll' if d['started'] else 'slides')
        d.setdefault('fontSize',52)
        if d['mode']=='slides' and d['live']:
            d['breaks']=self.breaks
        if role=='editor':
            d['page']=page_info(d,self.book,self.capacity) if d['mode']=='slides' else None
            d.pop('breaks',None)
            d['cueFormat']=1
            d['docs']=list(s['docs'].values())
            d['service']='afeng-prompter/1'
            d['readerURL']=f'http://{self.lan}:{PORT}/read'
            remote=[data for peer,data in self.readers.items() if peer!=self.lan]
            d['screens']=len(remote)
            d['shown']=sum(1 for _,mode,key in remote if key==self.live_key() and mode=='full')
            d['simple']=sum(1 for _,mode,key in remote if mode=='simple' and key==self.live_key())
        return d

    def notify(self):
        self.version+=1
        for event in self.watchers:
            event.set()

    def schedule_stop(self):
        # One timer for the selected paragraph. A jump, pause or retake cancels it.
        if self.end_timer:
            self.end_timer.cancel()
            self.end_timer=None
        s=self.s
        if not s['started']:
            return
        end=s['started']+(len(paragraph(s))-s['pos'])/s['speed']
        def finish():
            self.end_timer=None
            if time.time()<end:
                self.schedule_stop()
                return
            # Finishing a take is not a user edit. A pending "next paragraph"
            # from either screen is still valid, including a native HTML form.
            self.s=dict(self.s,started=0,pos=len(paragraph(self.s)))
            self.notify()
            try:
                write('state.json',self.s)
            except OSError as exc:
                print('Could not persist paragraph end',exc.errno,flush=True)
        self.end_timer=asyncio.get_running_loop().call_later(max(0,end-time.time()),finish)

    def apply(self,role,b,client=None):
        action=b.get('action')
        require(type(action) is str)
        if action in ('save','push','delete','clear'):
            require(role=='editor','仅编辑台可操作',403)
        s=self.s.copy()
        # Documents and on-screen snapshots are replaced wholesale, never mutated.
        cues=None
        if action in ('save','push','delete'):
            s['docs']=s['docs'].copy()
        now=time.time()
        docs=s['docs']
        uid=b.get('id','')
        require(isinstance(uid,str))
        if action in ('push','recall','clear'):
            require(b.get('rev')==s['rev'],'进度已变化，请重试',409)
        if action in ('mode','font'):
            require(b.get('rev')==s['rev'],'进度已变化，请重试',409)
            if action=='mode':
                require(b.get('value') in ('slides','scroll'))
                freeze(s,now)
                if b['value']=='scroll' and s.get('mode','slides')!='scroll':
                    # A page offset is not a starting point for a new take.
                    s['pos']=0
                s['mode']=b['value']
            else:
                s['fontSize']=integer(b.get('value'),26,94)
        elif action=='recall':
            require(uid in docs and b.get('updated')==docs[uid]['updated'],'稿件已更新，请重新选择',409)
            doc=docs[uid]
            parts,cues=parse_script(doc['text'])
            s.update(live=dict(id=uid,title=doc['title'],parts=parts,updated=doc['updated']),
                     idx=0,pos=0,started=0)
        elif action=='delete':
            require(uid in docs and (not s['live'] or s['live']['id']!=uid),'上屏中，请先下屏')
            require(b.get('updated')==docs[uid]['updated'],'版本已变，请刷新',409)
            del docs[uid]
        elif action in ('save','push'):
            title,raw=b.get('title'),b.get('text')
            require(isinstance(title,str) and len(title)<=80 and isinstance(raw,str) and len(raw)<=60000)
            parts,cues=parse_script(raw)
            if not uid:
                require(len(docs)<80,'稿库已满，请先清理旧稿')
                uid=secrets.token_hex(8)
            else:
                require(uid in docs and docs[uid]['updated']==b.get('updated'),'另一窗口有修改，请复制草稿后刷新',409)
            docs[uid]=dict(id=uid,title=title.strip() or parts[0][:20],text=raw,updated=time.time_ns()//1000)
            require(sum(len(x['text']) for x in docs.values())<=600000,'稿库总量已达 60 万字')
            if action=='push':
                freeze(s,now)
                if s['live'] and s['live']['id']==uid:
                    s['idx'],s['pos']=anchor(s['live']['parts'],parts,s['idx'],s['pos'])
                else:
                    s.update(idx=0,pos=0)
                s['live']=dict(id=uid,title=docs[uid]['title'],parts=parts,updated=docs[uid]['updated'])
        elif action=='clear':
            s.update(live=None,started=0,pos=0,idx=0)
        else:
            require(s['live'],'请先推送一篇稿件')
            if action=='pages':
                require(role=='reader','仅提词屏可上报分页',403)
                if (b.get('updated')!=s['live']['updated'] or s.get('mode','slides')!='slides'
                       or b.get('size')!=s.get('fontSize',52)):
                    return {'ignored':True}
                # A Mac preview must not replace a connected tablet's page boundaries.
                if client==self.lan and self.owner not in (None,client) and self.owner in self.readers:
                    return {'ignored':True}
                pages=b.get('pages')
                parts=s['live']['parts']
                require(isinstance(pages,list) and len(pages)==len(parts))
                capacity=integer(b.get('capacity',0),0,1000000)
                for starts,part,points in zip(pages,parts,self.breaks):
                    require(isinstance(starts,list) and 1<=len(starts)<=len(part) and starts[0]==0)
                    for j,x in enumerate(starts):
                        integer(x,0,len(part)-1)
                        require(j==0 or x>starts[j-1])
                    require(set(points['force']).issubset(starts),'请刷新提词屏后重新排版')
                self.owner=client
                if self.book!=pages or self.capacity!=capacity:
                    self.book=pages
                    self.capacity=capacity
                    self.notify()
                return {}
            if action=='layout':
                require(role=='reader','仅提词屏可上报排版',403)
                # Page measurements belong to the displayed text, not to the playback clock.
                if b.get('updated')!=s['live']['updated'] or b.get('idx')!=s['idx']:
                    return {'ignored':True}
                starts=b.get('lines')
                require(isinstance(starts,list) and 1<=len(starts)<=5000 and starts[0]==0)
                for j,x in enumerate(starts):
                    integer(x,0,len(paragraph(s))-1)
                    require(not j or x>starts[j-1])
                self.layout=(starts,integer(b.get('rows'),1,100))
                return {}
            require(b.get('rev')==s['rev'],'进度已变化，请重试',409)
            playing=s['started'] and current(s,now)<len(paragraph(s))
            started=s['started']
            freeze(s,now)
            if action=='play':
                require(b.get('target',self.live_key())==self.live_key(),'段落已切换，请重新播放',409)
                if s.get('mode')!='scroll' or s['pos']>=len(paragraph(s)):
                    s['pos']=0
                s['mode']='scroll'
                s['started']=now+s['delay']
            elif action=='pause':
                pass
            elif action=='speed':
                s['speed']=number(b.get('value'),1,12)
                if playing: s['started']=max(now,started)
            elif action=='delay':
                s['delay']=integer(b.get('value'),0,10)
                if playing: s['started']=max(now,started)
            elif action=='seek':
                s['pos']=number(b.get('value'),0,len(paragraph(s)))
            elif action=='jump':
                s.update(idx=integer(b.get('value'),0,len(s['live']['parts'])-1),pos=0,started=0)
                if 'offset' in b and s.get('mode','slides')=='slides':
                    s['pos']=integer(b['offset'],0,len(paragraph(s))-1)
            elif action in ('back','next') and s.get('mode','slides')=='slides':
                parts=s['live']['parts']
                idx=s['idx']
                book=None if b.get('plain') else self.book
                def offsets(i):
                    return book[i] if book else plain_starts(parts[i],s.get('fontSize',52),self.breaks[i])
                pages=offsets(idx)
                here=bisect_right(pages,s['pos'])-1
                if action=='next':
                    if here+1<len(pages):
                        s['pos']=pages[here+1]
                    elif idx+1<len(parts):
                        s.update(idx=idx+1,pos=0)
                elif here:
                    s['pos']=pages[here-1]
                elif idx:
                    s.update(idx=idx-1,pos=offsets(idx-1)[-1])
            elif action in ('back','next'):
                lines,rows=self.layout or (list(range(0,len(paragraph(s)),12)),5)
                row=sum(x<=s['pos'] for x in lines)-1
                if action=='back':
                    s['pos']=lines[max(0,row-rows)]
                else:
                    s['pos']=lines[row+rows] if row+rows<len(lines) else len(paragraph(s))
            else:
                raise Problem(400,'未知操作')
        if action in ('push','recall') and cues:
            s['live']['cues']=cues
        if action not in ('save','delete'):
            s['rev']+=1
        write('state.json',s)
        if action in ('mode','font','push','recall','clear','play'):
            self.book=self.owner=None
        if action in ('push','recall','clear'):
            self.breaks=plans_for(s['live'])
        if action in ('jump','push','recall','clear','mode','font'):
            self.layout=None
        self.s=s
        self.schedule_stop()
        self.notify()
        return {'id':uid,'state':self.snapshot(role)}


def headers(status,kind,size=None,nonce=None):
    rows=[f'HTTP/1.1 {status} {"OK" if status==200 else "Error"}',
          'Connection: close','Cache-Control: no-store',
          'Referrer-Policy: no-referrer','X-Frame-Options: DENY',
          'X-Content-Type-Options: nosniff','Cross-Origin-Resource-Policy: same-origin',
          "Content-Security-Policy: default-src 'self'; style-src 'self' 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'",
          'Content-Type: '+kind+'; charset=utf-8']
    if nonce:
        rows[-2]+=f"; script-src 'self' 'nonce-{nonce}'"
    if size is not None: rows.append(f'Content-Length: {size}')
    return ('\r\n'.join(rows)+'\r\n\r\n').encode()


async def send(w,body,status=200,kind='application/json',nonce=None):
    w.write(headers(status,kind,len(body),nonce)+body)
    await asyncio.wait_for(w.drain(),6)


async def poll(desk,w,role,b,client):
    # Each response has a finite length, including idle heartbeats.
    if role=='reader':
        desk.presence(client,'full',b.get('shown'))
    def unchanged():
        return b.get('session')==desk.session and b.get('version')==desk.version
    if unchanged():
        require(len(desk.watchers)<32,'连接过多',429)
        event=asyncio.Event()
        desk.watchers[event]=role
        try:
            await asyncio.wait_for(event.wait(),4)
        except TimeoutError:
            pass
        finally:
            del desk.watchers[event]
    await send(w,encode(None if unchanged() else desk.snapshot(role)))


def page_fields(desk):
    return (f'<input type="hidden" name="session" value="{desk.session}">'
            f'<input type="hidden" name="rev" value="{desk.s["rev"]}">')


def basic_panel(desk,s,plain):
    # Always usable in the first response. Only HTML forms, CSS and native links.
    live=s['live']
    stamp=s['now']
    idx=s['idx']
    text=paragraph(s)
    n=len(text)
    p=current(s,stamp)
    playing=bool(s['started'])
    status='已就绪'
    keys=''
    extra=''
    cls=''
    if live:
        status=f'第 {idx+1} / {len(live["parts"])} 段'
        # The simple reader animates only the remaining part of this paragraph.
        # Resuming after a pause keeps the same line still through the countdown.
        progress=p/n
        style=f'font-size:{s["fontSize"]}px;transform:translateY(calc({1.55*progress:.6f}em - {100*progress:.6f}%))'
        if playing:
            duration=(n-p)/s['speed']
            delay=max(0,s['started']-stamp)
            style+=f';animation:linewalk {duration:.4f}s linear {delay:.4f}s both'
        if p>=n:
            status+=' · 段尾已停'
        elif playing:
            status+=' · 本段滚动中' if s['started']<=stamp else ' · 准备播放'
        elif p:
            status+=' · 已暂停'
        else:
            status+=' · 等待播放'
        content=f'<div class="paper markline" style="{style}">{escape(text)}</div>'
        def key(op,label,disabled=False,primary=False):
            return (f'<button type="submit" name="op" value="{op}"'
                    +(' disabled' if disabled else '')+(' class="go"' if primary else '')+
                    f'>{label}</button>')
        play_label='暂停' if playing else '重播本段' if p>=n else '继续本段' if p else '播放本段'
        keys=''.join([key('prev','上一段',idx==0),key('start','回到段首'),
                      key('pause' if playing else 'play',play_label,False,True),
                      key('forward','下一段',idx+1>=len(live['parts']))])
        size=s['fontSize']
        slides=s['mode']=='slides'
        extra=(key('smaller','A−',size<=26)+key('bigger','A＋',size>=94)+
               key('scroll' if slides else 'slides','分段滚动' if slides else '切回翻页'))
        if slides:
            page=page_info(s)
            status=f"{page['index']} / {page['count']} 页 · 第 {idx+1} 段"
            cols,rows=paper_grid(size)
            style=f'font-size:{size}px;font-size:min({size}px,calc((100vw - 100px) / {cols+2}),calc((95vh - 188px) / {rows*1.55:.2f}))'
            content=f'<div class="paper markline" style="{style}">{escape(text[page["start"]:page["end"]])}</div>'
            cls=' slide'
            keys=''.join([key('back','上一页',page['index']==1),key('prev','上一段',idx==0),
                          key('start','本段重来'),key('forward','下一段',idx+1>=len(live['parts'])),
                          key('next','下一页',page['index']==page['count'],True)])
    else:
        content='<div class="markline">等待上屏</div><div class="rest">在 Mac 粘贴后点「推送上屏」，也可以直接从稿库选一篇。</div>'
    alternate='<a href="/read">完整提词</a>' if plain else '<a href="/simple">简洁版</a>'
    return f'''<div id="basic"><div class="reading{cls}">{content}</div>
      <form method="post" action="/simple" class="bottom">{page_fields(desk)}
        <nav><span>{status}</span>{extra}<a href="/library">稿库</a>
        <a href="/simple">同步</a>{alternate}</nav>
        <div class="keys">{keys}</div>
      </form></div>'''


def library_panel(desk,plain):
    entries=[]
    live=desk.s['live']
    for doc in sorted(desk.s['docs'].values(),key=lambda x:-x['updated']):
        label='上屏中 · ' if live and live['id']==doc['id'] and live['updated']==doc['updated'] else ''
        when=time.strftime('%m-%d %H:%M',time.localtime(doc['updated']/1e6))
        count=sum(1 for line in doc['text'].splitlines() if line.strip())
        entries.append(f'''<button name="pick" value="{doc['id']}-{doc['updated']}">{escape(doc['title'])}
        <small>{label}{count} 段 · {when}</small></button>''')
    target='/simple' if plain else '/read'
    return f'''<div id="basic"><div class="history">
        <nav><span>阿峰提词器</span><a href="{target}">返回提词屏</a></nav>
        <h1>选择稿件上屏</h1><p class="rest">点选后从第一段开始，等待你按播放。</p>
        <form action="{target}" method="post">{page_fields(desk)}
        {''.join(entries) or '<p>还没有稿件，请先从 Mac 推送。</p>'}</form></div></div>'''


def simple_html(content,refresh=0):
    timer=f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ''
    css=(ROOT/'www'/'plain.css').read_text()
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
    <meta name="theme-color" content="#000000">{timer}
    <title>阿峰提词器 · 简洁版</title><style>{css}</style></head><body>{content}</body></html>'''.encode()


async def form_action(desk,w,path,raw):
    # Normal browser forms work even with Safari JavaScript disabled.
    data=parse_qs(raw.decode('ascii'),max_num_fields=5,strict_parsing=True)
    require(all(len(x)==1 for x in data.values()))
    params={k:v[0] for k,v in data.items()}
    try:
        require(params.get('session')==desk.session and params.get('rev')==str(desk.s['rev']),
                '上屏内容或进度已经变化，请重新同步',409)
        if 'pick' in params:
            key,stamp=params['pick'].split('-')
            desk.apply('reader',dict(action='recall',id=key,updated=int(stamp),rev=desk.s['rev']))
        else:
            op=params.get('op')
            require(op in ('prev','forward','play','pause','start','next','back','smaller','bigger','slides','scroll'))
            action={'prev':'jump','forward':'jump','start':'seek'}.get(op,op)
            target=desk.s['idx']+(-1 if op=='prev' else 1) if action=='jump' else 0
            if op in ('smaller','bigger'):
                action='font'
                target=max(26,min(94,desk.s.get('fontSize',52)+(4 if op=='bigger' else -4)))
            if op in ('slides','scroll'):
                action='mode'
                target=op
            desk.apply('reader',dict(action=action,rev=desk.s['rev'],value=target,plain=True))
    except Problem as e:
        if e.args[0]!=409:
            raise
    # Prevent double submissions on refresh. Old forms just return to the latest state.
    w.write(f'HTTP/1.1 303 See Other\r\nLocation: {path}\r\nCache-Control: no-store\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'.encode())
    await w.drain()


async def page(desk,w,path,client):
    root=ROOT/'www'
    if path in ('/library','/shelf'):
        return await send(w,simple_html(library_panel(desk,path=='/library')),kind='text/html')
    if path=='/simple':
        desk.presence(client,'simple',desk.live_key())
        s=desk.snapshot('reader')
        interval=4
        if s['mode']=='scroll' and s['live']:
            # Pick up remote starts, and replace Pause with Replay at the end.
            interval=2
            if s['started']:
                remaining=s['started']-s['now']+(len(paragraph(s))-s['pos'])/s['speed']
                interval=max(1,min(4,math.ceil(remaining)))
        return await send(w,simple_html(basic_panel(desk,s,True),interval),kind='text/html')
    nonce=secrets.token_urlsafe(24)
    editor=path=='/edit'
    html=(root/('edit.html' if editor else 'read.html')).read_text()
    html=html.replace('__NONCE__',nonce).replace('__CSS__',(root/'app.css').read_text())
    html=html.replace('__JS__',(root/'reader.bundle.js').read_text())
    # No user-provided text is ever interpolated as executable HTML or template source.
    if editor:
        html=html.replace('__QR__',(root/'qr.js').read_text()).replace('__SESSION__',desk.session)
    else:
        s=desk.snapshot('reader')
        blob=encode(s).decode().replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
        blob=blob.replace('\u2028','\\u2028').replace('\u2029','\\u2029')
        html=html.replace('__PLAIN__',(root/'plain.css').read_text())
        before,after=html.split('__BASIC__')
        html=before+basic_panel(desk,s,False)+after.replace('__FIRST__',blob)
    return await send(w,html.encode(),kind='text/html',nonce=nonce)


async def request(desk,r,w):
    client=w.get_extra_info('peername')[0]
    host=f"{w.get_extra_info('sockname')[0]}:{PORT}"
    require(ipaddress.ip_address(client) in NETWORK,'仅本地网络',403)
    # Speculative browser connections may sit idle with zero bytes. Never send
    # a response on an unused socket. Start the request deadline at byte one.
    try:
        first=await asyncio.wait_for(r.read(1),timeout=8)
    except TimeoutError:
        return
    if not first:
        return
    async with asyncio.timeout(8):
        raw=first+await r.readuntil(b'\r\n\r\n')
        fields=raw[:-4].decode('latin1').split('\r\n')
        verb,path,proto=fields[0].split()
        h={}
        for line in fields[1:]:
            key,sep,val=line.partition(':')
            key=key.lower()
            require(sep and key not in h and key==key.strip())
            h[key]=val.strip()
        require(h.get('host','').lower() in (host,f'{LOCAL_NAME}:{PORT}') or (client==w.get_extra_info('sockname')[0] and h.get('host')==f'127.0.0.1:{PORT}'),'地址不符',403)
        host=h['host']
        if verb=='GET':
            path=path.split('?',1)[0].rstrip('/') or '/'
        require('transfer-encoding' not in h)
        if verb=='GET' and path in PAGES:
            return await page(desk,w,path,client)
        if verb=='GET' and path in ASSETS:
            name=ASSETS[path]
            return await send(w,(ROOT/'www'/name).read_bytes(),kind=MIME[name.split('.')[-1]])
        require(verb=='POST' and path in ('/api/action','/api/poll','/api/state','/simple','/read'),'资源不存在',404)
        origin=h.get('origin','').lower()
        same=origin=='http://'+host.lower()
        require(same or origin in ('','null'),'请求来源不符',403)
        media=h.get('content-type','').split(';')[0].strip().lower()
        n=int(h.get('content-length','-1'))
        require(0<=n<=400000,'内容过长',413)
        if path in ('/simple','/read'):
            require(media=='application/x-www-form-urlencoded' and n<=1024,'表单格式错误',403)
            return await form_action(desk,w,path,await r.readexactly(n))
        # Some WebKit builds omit Origin. Only accept that case with a page-specific
        # same-origin custom header. No CORS preflight or cross-origin POST is allowed.
        if not same:
            require(h.get('x-afeng-page')==desk.session,'请重新载入页面',409)
        require(media=='application/json','请求来源不符',403)
        b=json.loads((await r.readexactly(n)).decode('utf8'))
        require(type(b) is dict)
        role=h.get('x-afeng','')
        require(role in ('editor','reader'),'页面类型错误',403)
    if path=='/api/poll':
        return await poll(desk,w,role,b,client)
    result=desk.snapshot(role) if path=='/api/state' else desk.apply(role,b,client)
    await send(w,encode(result))


async def handle(desk,r,w):
    try:
        try:
            await request(desk,r,w)
        except Problem as ex:
            status,reason=ex.args
            await send(w,encode({'error':reason}),status)
        except (TypeError,ValueError,OverflowError,RecursionError,asyncio.LimitOverrunError):
            await send(w,b'{}',400)
        except (TimeoutError,ConnectionError,asyncio.IncompleteReadError):
            # TimeoutError is an OSError too. No reply to an incomplete request.
            return
        except OSError as exc:
            print('Storage I/O error',exc.errno,flush=True)
            if not w.is_closing():
                await send(w,encode({'error':'读写失败'}),500)
    except (TimeoutError,OSError,asyncio.IncompleteReadError):
        pass
    finally:
        w.close()


async def run():
    desk=Desk()
    loop=asyncio.get_running_loop()
    change=asyncio.Event()
    stop=False
    def finish():
        nonlocal stop
        stop=True
        change.set()
    for sig in (signal.SIGTERM,signal.SIGINT):
        loop.add_signal_handler(sig,finish)
    # Only interface-address changes wake the listener. No polling loop at idle.
    net=socket.socket(socket.AF_NETLINK,socket.SOCK_RAW,socket.NETLINK_ROUTE)
    net.bind((0,0x10))
    net.setblocking(False)
    def update():
        net.recv(65536)
        change.set()
    loop.add_reader(net.fileno(),update)
    if not address():
        print(f'Waiting for {DEVICE.decode()} on {NETWORK}',flush=True)
    active=None
    srv=None
    clients=set()
    async def client(r,w):
        clients.add(w)
        try:
            await handle(desk,r,w)
        finally:
            clients.discard(w)
    try:
        while not stop:
            change.clear()
            ip=address()
            desk.lan=ip
            if ip!=active:
                if srv:
                    srv.close()
                    for w in list(clients): w.close()
                    await srv.wait_closed()
                    srv=None
                if ip:
                    srv=await asyncio.start_server(client,ip,PORT,limit=16384)
                    print(f'Editor http://{ip}:{PORT}/edit   Reader http://{ip}:{PORT}/read',flush=True)
                active=ip
            await change.wait()
    finally:
        if srv: srv.close()
        loop.remove_reader(net.fileno())
        net.close()
        freeze(desk.s,time.time())
        write('state.json',desk.s)


if __name__=='__main__':
    asyncio.run(run())
