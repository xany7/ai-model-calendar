"""Deterministic, auditable collection and RFC 5545 publication. No LLM API key."""
from __future__ import annotations
import argparse, hashlib, html, json, os, re, shutil, sys, unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode
from zoneinfo import ZoneInfo
import feedparser
import requests
from bs4 import BeautifulSoup
from dateutil import parser as dateparser
from icalendar import Calendar, Event
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent
CST = ZoneInfo('Asia/Shanghai')
PENDING_RECHECK_LIMIT = 3
VENDORS = ['OpenAI','Anthropic','Google','xAI','DeepSeek','阿里千问','月之暗面 Kimi','智谱 GLM','字节豆包','小米 MiMo','MiniMax','阶跃星辰']
PATTERNS = {
 '阶跃星辰': r'\bStep[ -]?\d+(?:\.\d+)*(?:[ -](?:Preview|Pro|Flash))?\b',
 'MiniMax': r'\bMiniMax[ -]M[0-9]+(?![\w.-]|\s+Flash\b)',
 'OpenAI': r'\b(?:GPT[ -]?\d+(?:\.\d+)*(?:[ -](?:Astra|Sol|Codex|Cyber))?|OpenAI\s+o\d+)\b',
 'Anthropic': r'\bClaude\s+(?:(?:Opus|Sonnet|Haiku|Fable|Mythos)\s+)?\d+(?:\.\d+)*\b',
 'Google': r'\bGemini[ -]?\d+(?:\.\d+)*(?:[ -]+(?:Argon|Carbon|Hydrogen|Neon)(?:[ -]+Cyber[ -]+Permissive)?|\s+(?:Flash(?:\s+Cyber)?|Pro|Deep Think))?\b',
 'xAI': r'\bGrok[ -]?\d+(?:\.\d+)*\b',
 'DeepSeek': r'(?<![A-Za-z0-9])DeepSeek[ -]?(?:V|R)\d+(?:\.\d+)*(?:[ -](?:Exp|Flash|Pro))?(?![A-Za-z0-9]|\.\d)',
 '阿里千问': r'\bQwen[ -]?\d+(?:\.\d+)*(?:-(?:Coder|Max(?:-Thinking|-Preview)?|Flash-Next|\d+B-A\d+B))?\b',
 '月之暗面 Kimi': r'\bKimi[ -]?K\d+(?:\.\d+)*(?:\s+Thinking)?\b',
 '智谱 GLM': r'\bGLM[ -]?\d+(?:\.\d+)*\b',
 '字节豆包': r'(?:\bSeed[ -]?\d+(?:\.\d+)*(?![A-Za-z0-9]|\.\d)|(?:豆包|Doubao)(?:大模型)?\s*\d+(?:\.\d+)*)',
 '小米 MiMo': r'(?<![A-Za-z0-9])MiMo[ -](?:V\d+(?:\.\d+)*(?:[ -](?:Pro(?:-Ultraspeed)?|Omni|Flash|TTS|ASR))?|\d+B(?:-[A-Za-z]+)?)(?![A-Za-z0-9]|\.\d)',
}
LAUNCH = re.compile(r'introduc(?:e|es|ing)|announc(?:e|es|ing)|launch(?:ed|es)?|releas(?:e|ed|ing)|available (?:today|now)|officially live|正式发布|正式上线|现已上线|全新发布|开源|发布',re.I)
MILESTONE = re.compile(r'flagship|frontier|next.generation|new generation|most (?:capable|advanced|intelligent|powerful)|best .{0,40} model yet|major leap|significant (?:leap|improvement)|step change|旗舰|新一代|里程碑|全新一代|最强.{0,12}模型|重大(?:能力|性能)跃迁',re.I)
IMPORTANT_MINOR = re.compile(r'new performance frontier|sets? a new standard|state.of.the.art|world.?s most advanced|best .{0,40} model yet|most (?:capable|advanced|agentic|intelligent|powerful).{0,24}model|significant (?:gain|leap|improvement)|substantial (?:gain|improvement|upgrade)|notable improvement|full upgrade|step change|breakthrough|hybrid inference|new architecture|native multimodal|first model to|(?:latest|newest) flagship model|新一代旗舰|性能新前沿|最强.{0,12}模型|重大(?:能力|性能)跃迁|显著(?:提升|进步)|大幅(?:提升|增强)|全面升级|混合推理架构|原生多模态|新架构|突破',re.I)
EXCLUDE = re.compile(r'\b(?:mini|nano|lite|haiku|fast|turbo|ocr|embedding|retire|retirement|deprecat\w*|pricing|price|discount|outage|cookbook|benchmark|system card|safety overview|guide|partnership|integration|watermark|safeguards|in (?:kiro|copilot|foundry))\b|降价|优惠|下线|退役|修复|教程|评测|接入|开放日|技术报告|框架|Seedance|Seedream|Seed Audio',re.I)
RUMOR = re.compile(r'rumou?r|leak|reportedly|coming soon|will launch|will release|plans to|expected to|传闻|据悉|或将|即将|预计|计划发布|预告',re.I)
DATES = re.compile(r'\b20\d{2}[./-]\d{1,2}[./-]\d{1,2}\b|\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+20\d{2}\b',re.I)

def now(): return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
def read(name, default=None):
 p=ROOT/'data'/name
 return json.loads(p.read_text()) if p.exists() else default
def write(name, data):
 p=ROOT/'data'/name; p.parent.mkdir(exist_ok=True)
 tmp=p.with_suffix('.tmp'); tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n'); tmp.replace(p)
def clean(value): return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',str(value)).translate(str.maketrans('‐‑–—','----'))).strip()
def canonical_url(url):
 p=urlsplit(url)
 query=urlencode([(k,v) for k,v in parse_qsl(p.query) if k not in ('fbclid','gclid') and not k.startswith('utm_')])
 return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path.rstrip('/') or '/',query,p.fragment))
def allowed(url, domains):
 p=urlsplit(url); host=p.hostname or ''
 return p.scheme=='https' and any(host==d or host.endswith('.'+d) for d in domains)
def model_key(vendor, model):
 normalized=re.sub(r'[^a-z0-9.]','',clean(model).lower())
 # Seed and Doubao name the same ByteDance foundation model family.
 if vendor=='字节豆包':
  alias=re.fullmatch(r'(?:Seed|Doubao|豆包)(?:大模型)?[ -]?(\d+(?:\.\d+)*)',clean(model),re.I)
  if alias:normalized='seed'+alias[1]
 return hashlib.sha256((vendor+'|'+normalized).encode()).hexdigest()[:20]
def identify(title, vendor=None):
 title=clean(title)
 # Match the title only: a competitor in benchmark tables is never a release.
 for v in ([vendor] if vendor else VENDORS):
  if v=='阶跃星辰' and not vendor and not re.search(r'StepFun|阶跃',title,re.I):continue
  for m in re.finditer(PATTERNS[v], title, re.I):
   # Audience, money and percentage figures are not model versions. Check the
   # whole numeric token so the regex cannot backtrack from 4.19亿 to 4.1.
   if v=='字节豆包' and re.match(r'\s*(?:[万亿千百%％]|(?:million|billion)(?![A-Za-z]))',title[m.end():],re.I):continue
   if v=='Google':
    named=re.fullmatch(r'Gemini[ -]?(\d+(?:\.\d+)*?)[ -]+(Argon|Carbon|Hydrogen|Neon)([ -]+Cyber[ -]+Permissive)?',m.group(),re.I)
    if named:return v,f'Gemini {named[1]} {named[2].title()}'+(' Cyber Permissive' if named[3] else '')
   return v,m.group()
 return vendor,None

def parse_date(raw):
 """Midnight timestamps commonly encode day-only CMS dates; do not invent precision."""
 if not raw:return None,None,'unknown'
 try:
  value=str(raw).strip()
  # dateutil fills missing fields from today; require an explicit, unambiguous
  # calendar day before parsing so year/month strings cannot invent a release.
  if not re.match(r'^20\d{2}-\d{1,2}-\d{1,2}(?:T|\s|$)',value) and not DATES.search(value) and not re.search(r'\b\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+20\d{2}\b',value,re.I):return None,None,'unknown'
  d=dateparser.parse(value)
  has_time=bool(re.search(r'\d{1,2}:\d{2}',value))
  if has_time and d.tzinfo and (d.hour or d.minute or d.second):
   return d.astimezone(CST).date().isoformat(),d.isoformat(),'timestamp'
  return d.date().isoformat(),None,'official-date-only'
 except (ValueError,OverflowError,TypeError):return None,None,'unknown'

def fetch(url):
 s=requests.Session()
 s.mount('https://',HTTPAdapter(max_retries=Retry(total=2,backoff_factor=.6,status_forcelist=[429,500,502,503,504])))
 headers={'User-Agent':'AI-Milestone-Calendar/1.0 (+https://github.com/xany7/ai-model-calendar)'}
 if urlsplit(url).hostname=='api.github.com' and os.getenv('GH_TOKEN'):
  headers['Authorization']='Bearer '+os.environ['GH_TOKEN']
 with s.get(url,headers=headers,timeout=(10,25),stream=True) as r:
  r.raise_for_status(); chunks=[]; total=0
  for chunk in r.iter_content(65536):
   total+=len(chunk)
   if total>6_000_000:raise ValueError('Source exceeds 6 MB limit')
   chunks.append(chunk)
  return b''.join(chunks).decode('utf-8',errors='replace'),r.url

def visible(soup):
 for n in soup.select('script,style,nav,header,footer,table'):n.decompose()
 main=soup.select_one('article,main,#content') or soup
 return clean(main.get_text(' ',strip=True))

def article_details(raw):
 s=BeautifulSoup(raw,'html.parser'); title=s.find('h1')
 title=clean(title.get_text(' ',strip=True)) if title else ''
 values=[]
 def publication_nodes(obj, in_graph=False):
  # Only the page's publication object(s), not nested related-article cards.
  if isinstance(obj,list):
   for v in obj:publication_nodes(v,in_graph=True)
  elif isinstance(obj,dict):
   heading=clean(obj.get('headline') or obj.get('name') or '')
   # Graph nodes need a matching headline; unrelated linked publications are
   # not the current article even when they are the only node with a date.
   matches=bool(title and heading and heading.casefold()==title.casefold())
   primary=(matches if in_graph else not heading or matches)
   if primary and obj.get('datePublished'):values.append(obj['datePublished'])
   if '@graph' in obj:publication_nodes(obj['@graph'],in_graph=True)
 for tag in s.select('script[type="application/ld+json"]'):
  try:publication_nodes(json.loads(tag.string or tag.get_text()))
  except (ValueError,TypeError):pass
 for m in s.select('meta[property="article:published_time"],meta[itemprop="datePublished"]'):
  if m.find_parent(['aside','a','footer','nav']):continue
  scope=m.find_parent(attrs={'itemscope':True})
  heading=scope.find('h1') if scope else None
  if scope and (not heading or clean(heading.get_text(' ',strip=True))!=title):continue
  if m.find_parent('body') and not scope:continue
  values.append(m.get('content'))
 # Only a dedicated byline immediately beside the article heading can supply
 # an unstructured date. Flattened article prose loses related-card ancestry.
 heading=s.find('h1');byline=heading.find_next_sibling() if heading else None
 if not values and byline and byline.name not in ('a','aside','nav','footer') and not byline.find_parent(['a','aside','nav','footer']) and not byline.select('a,aside,nav,footer'):
  label=clean(byline.get_text(' ',strip=True))
  if DATES.fullmatch(label):
   time_node=byline if byline.name=='time' else byline.find('time')
   values.append(time_node.get('datetime') or label if time_node else label)
 text=visible(s)
 dates=[(v,parse_date(v)) for v in values if v]
 # Conflicting publication days are ambiguous; keep the candidate for review.
 raw_days={dateparser.parse(str(v)).date().isoformat() for v,d in dates if d[0]}
 valid=[(v,d) for v,d in dates if d[0]]
 chosen=None if len(raw_days)>1 else next((v for v,d in valid if d[2]=='timestamp'),valid[0][0] if valid else None)
 return title,text[:8000],chosen

def discover(source):
 raw,final=fetch(source['url']); kind=source['kind']; rows=[]
 if kind in ('seed','dated_headings') and not allowed(final,source['domains']):
  raise ValueError('Discovery redirected outside official domains')
 if kind=='rss':
  feed=feedparser.parse(raw)
  for e in feed.entries[:300]:
   if e.get('link') and allowed(e.link,source['domains']):
    rows.append({'title':clean(e.get('title','')),'url':e.link,'raw_date':e.get('published'),
                 'text':clean(BeautifulSoup(e.get('summary',''),'html.parser').get_text(' ',strip=True)),
                 'detail_verified':bool(source.get('trusted_feed_content')),
                 'date_verified':bool(source.get('official') and source.get('trusted_feed_content')),'date_provenance':'official-rss' if source.get('official') else 'news-rss'})
 elif kind=='github_readme':
  for line in raw.splitlines():
   m=re.match(r'^[-*]\s+(20\d{2}-\d{2}-\d{2}):\s*(.+)',line)
   if m:
    rows.append({'title':m[2][:250],'text':m[2],'url':source['page_url']+'#news',
                 'raw_date':m[1],'detail_verified':True,'date_verified':True,'date_provenance':'official-dated-entry'})
 elif kind=='github_org':
  for repo in json.loads(raw):
   if repo.get('fork') or repo.get('archived'):continue
   rows.append({'title':repo['name'],'url':repo['html_url'],'text':repo.get('description') or '',
                'raw_date':None,'discovered_at':repo.get('created_at'),
                'date_note':'仓库创建时间只用于发现窗口，不等于模型发布日期；需核实官方公告。'})
 else:
  s=BeautifulSoup(raw,'html.parser')
  if kind=='seed':
   for script in s.select('script'):
    t=script.string or ''
    if t.startswith('window._ROUTER_DATA = '):
     obj=json.loads(t.split(' = ',1)[1].strip().rstrip(';'))
     for block in obj.get('loaderData',{}).values():
      if not isinstance(block,dict):continue
      for item in block.get('article_list',[]):
       sub=item.get('ArticleSubContentZh') or item.get('ArticleSubContentEn') or {}
       if sub.get('TitleKey'):
        millis=item.get('ArticleMeta',{}).get('PublishDate')
        day=datetime.fromtimestamp(millis/1000,CST).date().isoformat() if millis else None
        rows.append({'title':sub.get('Title',''),'url':urljoin(source.get('article_base_url',source['url']+'/'),sub['TitleKey']),
                     'text':sub.get('Abstract',''),'raw_date':day})
  elif kind=='dated_headings':
   # SSR release logs: use each section's date, never the page's updated date.
   area=s.select_one(source['content_selector'])
   for heading in area.select('h2') if area else []:
    m=re.fullmatch(r'(20\d{2}-\d{2}-\d{2})\s+(.+)',clean(heading.get_text(' ',strip=True)))
    if not m or not heading.get('id'):continue
    date.fromisoformat(m[1])
    body=[]
    for sibling in heading.next_siblings:
     if getattr(sibling,'name',None) in ('h1','h2'):break
     body.append(str(sibling))
    text=visible(BeautifulSoup(''.join(body),'html.parser'))
    if not text:raise ValueError('Dated release section has no body')
    rows.append({'title':m[2],'url':final.split('#',1)[0]+'#'+heading['id'],
                 'text':text[:8000],'raw_date':m[1],'detail_verified':True,'date_verified':True,'date_provenance':'official-dated-entry'})
  elif kind=='changelog':
   for block in s.select('.update-container'):
    ident=block.get('id','')
    if re.fullmatch(r'20\d{2}-\d{1,2}-\d{1,2}',ident):
     text=clean(block.get_text(' ',strip=True)).replace('\u200b','')
     text=re.sub(r'^'+re.escape(ident)+r'\s*','',text)
     rows.append({'title':text[:150],'url':source['url']+'#'+ident,'text':text[:2500],'raw_date':ident,'detail_verified':True,'date_verified':True,'date_provenance':'official-dated-entry'})
  else:
   area=s.find('main') or s
   for a in area.select('a[href]'):
    url=urljoin(final,a['href']); title=clean(a.get_text(' ',strip=True) or a.get('aria-label',''))
    if not allowed(url,source['domains']) or not re.search(source['path_pattern'],url):continue
    h=a.find(re.compile('^h[1-6]$'))
    if h:title=clean(h.get_text(' ',strip=True))
    if not title and a.parent:
     h=a.parent.find(re.compile('^h[1-6]$'))
     if h:title=clean(h.get_text(' ',strip=True))
    if not title:continue
    context=clean(a.get_text(' ',strip=True))
    if not DATES.search(context) and a.parent:context=clean(a.parent.get_text(' ',strip=True))[:600]
    m=DATES.search(context)
    # Only accept a nearby date if this card contains one article, not a whole listing.
    date_value=m.group() if m and len(context)<550 else None
    rows.append({'title':title,'url':url,'text':'','raw_date':date_value})
 if not rows:raise ValueError('No entries parsed (page structure changed, dynamic page, or invalid feed)')
 seen={}
 for row in rows:
  key=canonical_url(row['url'])+('|'+str(row.get('raw_date')) if kind=='github_readme' else '')
  if key not in seen or (row.get('raw_date') and not seen[key].get('raw_date')):seen[key]=row
 return list(seen.values())

def classify(item, source, today):
 title=clean(item['title']); vendor,model=identify(title,source.get('vendor'))
 if not model:
  if source.get('official') and LAUNCH.search(title) and re.search(r'model|模型|Claude|Gemini|Grok|DeepSeek|Qwen|Kimi|GLM|Seed|豆包|MiMo',title,re.I) and not EXCLUDE.search(title):
   day,stamp,precision=parse_date(item.get('raw_date'))
   return {'status':'pending','model':title[:110],'vendor':vendor,'score':40,'title_announcement':False,'reasons':['未知命名：需确认是否为通用旗舰模型及规范模型名。'],'release_date':day,'published_at':stamp,'date_precision':precision}
  return None
 if EXCLUDE.search(title):return None
 if vendor=='OpenAI' and re.search(r'[ -]Cyber$',model,re.I):return None
 # Distinguish openly available frontier models from special-access cyber
 # variants and the standalone efficiency model, which are out of scope.
 if vendor=='Google' and (model=='Gemini 4 Hydrogen' or model.endswith(' Cyber Permissive')
                          or re.search(r'\bGemini[ -]?\d+(?:\.\d+)*[ -]+Live\b',title,re.I)):
  return None
 # Speech-only, small and efficiency variants are outside this flagship calendar.
 if vendor=='小米 MiMo' and re.search(r'\bMiMo[ -](?:\d+B|V\d+(?:\.\d+)*[ -](?:TTS|ASR|Flash|Pro-Ultraspeed))\b',model,re.I):return None
 text=title+' '+item.get('text','')[:2500]
 day,stamp,precision=parse_date(item.get('raw_date'))
 score=40 if source.get('official') else 10; reasons=[]
 launch=bool(LAUNCH.search(text)); milestone=bool(MILESTONE.search(text))
 if launch:score+=20
 else:reasons.append('未确认已经发布/可用。')
 if milestone:score+=15
 else:reasons.append('需确认旗舰级或里程碑意义。')
 major=not any(int(part)!=0 for part in re.findall(r'\.(\d+)',model))
 important_minor=not major and bool(IMPORTANT_MINOR.search(text))
 if major:score+=10
 elif important_minor:score+=10
 else:reasons.append('小版本尚无明确的旗舰定位或重大能力跃迁证据。')
 # Date precision is not release confidence: a verified official calendar day
 # is sufficient for an all-day event, without fabricating a timestamp.
 verified_date=bool(day and precision in ('timestamp','official-date-only') and source.get('official')
                    and item.get('detail_verified') and item.get('date_verified'))
 if verified_date:score+=15
 else:reasons.append('发布日期未核实；需确认官方日期口径。')
 if not source.get('official'):reasons.append('新闻仅作发现线索，必须补充官方来源。')
 if RUMOR.search(title+' '+item.get('text','')[:220]):reasons.append('可能是传闻/预告，不自动收录。')
 if not item.get('detail_verified'):reasons.append('正文未验证或只有目录/仓库信息。')
 if day and date.fromisoformat(day)>today:reasons.append('未来日期：等待正式发布。')
 title_announcement=bool(LAUNCH.search(title) or MILESTONE.search(title) or title.lower().strip()==model.lower())
 if not title_announcement:reasons.append('标题不是明确发布公告，需排除使用案例或后续报道。')
 auto=(score>=95 and source.get('official') and (major or important_minor) and launch and title_announcement and milestone and verified_date
       and item.get('detail_verified') and not RUMOR.search(title+' '+item.get('text','')[:220])
       and day and date.fromisoformat(day)<=today)
 return {'status':'published' if auto else 'pending','model':model,'vendor':vendor,'score':score,'important_minor':important_minor,
         'title_announcement':title_announcement,'reasons':reasons,'release_date':day,'published_at':stamp,'date_precision':precision,
         'date_provenance':item.get('date_provenance'),'date_verified':bool(verified_date)}

def candidate_rank(candidate):
 """Prefer the model's own announcement over later integrations and case studies."""
 return (int(bool(candidate.get('title_announcement'))), candidate.get('score',0))

def stronger_rejection_evidence(old, result, source, evidence):
 # One corroborated release announcement can reopen review, never publish
 # through a rejection. A cosmetic update, news, or the same source seen
 # again is not a fresh decision.
 if old['status']!='rejected' or not source['official'] or result['status']!='published':
  return False
 if old.get('review_required'):
  return False
 previous={canonical_url(old['source_url']),*(canonical_url(e['url']) for e in old.get('evidence',[])),
           *(canonical_url(url) for url in old.get('reviewed_sources',[]))}
 return evidence['url'] not in previous

def event_model_keys(events):
 # Published UIDs may predate corrected names; protect both release UID and
 # normalized model identity so the next crawl cannot emit a duplicate.
 return {key for event in events for key in (event['id'],model_key(event['vendor'],event['model']),
             *(model_key(event['vendor'],alias) for alias in event.get('model_aliases',[])))}

def collect():
 config=read('service.json');
 if not config['enabled']:print('Service offline: collection skipped.');return
 start=now(); today=datetime.now(CST).date(); cutoff=today-timedelta(days=config['lookback_days'])
 sources=read('sources.json'); events=read('events.json',[]); candidates=read('candidates.json',[])
 state=read('state.json',{}); previous=read('health.json',{}); known=event_model_keys(events)
 by_id={c['id']:c for c in candidates}; health=[]; stats={'published':0,'pending':0,'duplicates':0}
 def one(source):
  try:return source,discover(source),None
  except Exception as e:return source,[],str(e)[:220]
 with ThreadPoolExecutor(max_workers=6) as pool: fetched=list(pool.map(one,sources))
 for source,items,error in fetched:
  status={'id':source['id'],'vendor':source.get('vendor'),'url':source['url'],'official':source['official'],
          'status':'error' if error else 'ok','entries':len(items),'checked_at':start,'errors':[error] if error else []}
  attempted=0
  for item in items:
   discovered=parse_date(item.get('discovered_at'))[0]
   if discovered and date.fromisoformat(discovered)<cutoff:continue
   if not identify(item['title'],source.get('vendor'))[1] and not (source['official'] and LAUNCH.search(item['title'])):continue
   parsed=parse_date(item.get('raw_date'))[0]
   if parsed and date.fromisoformat(parsed)<cutoff:continue
   url=canonical_url(item['url']); state_key=source['id']+'|'+url+('|'+str(item.get('raw_date')) if source['kind']=='github_readme' else '')
   # New provenance annotations must not invalidate completed source content
   # and resurrect already-reviewed rumors when rules change.
   fingerprint=hashlib.sha256(json.dumps({k:v for k,v in item.items() if k not in ('date_verified','date_provenance')},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
   cached=state.get(state_key,{})
   # Migrate legacy completed entries only when they still own an unresolved
   # official candidate. Preserve terminal reviews and unrelated completed URLs.
   unresolved=source['official'] and next((c for c in by_id.values() if c['status']=='pending' and
                ((c.get('official') and canonical_url(c['source_url'])==url) or
                 any(e.get('official') and e.get('source_id')==source['id'] and canonical_url(e['url'])==url for e in c.get('evidence',[])))),None)
   unchanged=cached.get('fingerprint')==fingerprint
   rechecks=cached.get('pending_rechecks',0) if unchanged else 0
   if unchanged and unresolved:
    try:checked=datetime.fromisoformat(cached['checked_at']).astimezone(timezone.utc)
    except (KeyError,TypeError,ValueError):checked=None
    if rechecks>=PENDING_RECHECK_LIMIT or (checked and datetime.fromisoformat(start)<checked+timedelta(hours=24*2**rechecks)):
     stats['duplicates']+=1;continue
    rechecks+=1
   elif unchanged and cached.get('completed'):
    stats['duplicates']+=1;continue
   if source['official'] and not item.get('detail_verified') and source['kind']!='github_org':
    if attempted>=12:
     status['errors'].append('Detail budget exceeded; remaining items will retry next run.');break
    attempted+=1
    try:
     raw,final=fetch(item['url'])
     if not allowed(final,source['domains']):raise ValueError('Article redirected outside official domains')
     title,text,raw_date=article_details(raw)
     if len(text)<120:raise ValueError('Article body too short or requires JavaScript')
     if title:item['title']=title
     item['text']=text;item['detail_verified']=True
     # Keep the announcement's trusted RSS date; related article <time> tags
     # in a detail page must not replace it.
     trusted_rss=source['kind']=='rss' and source.get('trusted_feed_content') and item.get('raw_date')
     if trusted_rss:item['date_verified']=True;item['date_provenance']='official-rss'
     elif raw_date:item['raw_date']=raw_date;item['date_verified']=True;item['date_provenance']='official-article'
     else:item['date_verified']=False;item['date_provenance']='unverified-listing'
    except Exception as e:
     item['detail_verified']=False;status['errors'].append(url+': '+str(e)[:120])
   result=classify(item,source,today)
   entry={'fingerprint':fingerprint,'completed':bool(item.get('detail_verified') or not source['official'] or source['kind']=='github_org'),'checked_at':start}
   state[state_key]=entry
   if unresolved:entry.update(completed=False,pending_rechecks=rechecks)
   if not result:continue
   if result['release_date'] and date.fromisoformat(result['release_date'])<cutoff:continue
   # A media article's publication time is discovery evidence, not the
   # model's release time. Keep the original date in evidence, never in the
   # candidate release fields (the lookback above still uses the source date).
   if not source['official']:
    result.update(release_date=None,published_at=None,date_precision='unknown',date_verified=False)
    result['reasons'].append('媒体报道日期只用于发现，不代表模型发布日期。')
   key=model_key(result['vendor'],result['model'])
   if key in known:entry['completed']=True;stats['duplicates']+=1;continue
   old=by_id.get(key)
   evidence={'url':url,'title':item['title'][:250],'official':source['official'],'source_id':source['id'],
             'raw_date':item.get('raw_date'),'date_provenance':item.get('date_provenance'),'date_verified':item.get('date_verified',False),'sha256':hashlib.sha256(item.get('text','').encode()).hexdigest(),
             'excerpt':item.get('text','')[:320],'checked_at':start}
   reopen=bool(old and stronger_rejection_evidence(old,result,source,evidence))
   if old and old['status'] in ('rejected','approved') and not reopen:entry['completed']=True;continue
   if source['official']:
    entry.update(completed=False,pending_rechecks=rechecks)
   # Keep conflicting official dates for review, never silently overwrite them.
   conflict=old and old.get('release_date') and result['release_date'] and old['release_date']!=result['release_date'] and old.get('official') and source['official'] and old['score']>=75 and result['score']>=75
   candidate={**result,'id':key,'official':source['official'],'source_url':url,'source_title':item['title'][:250],
              'summary':(f"{result['vendor']} 发布 {result['model']}；"+("官方将其定位为新一代或旗舰模型。" if MILESTONE.search(item.get('text','')[:2500]) else '具体里程碑意义待审核。')) if source['official'] else f"媒体提及 {result['vendor']} {result['model']}；是否发布及日期待核实。",
              'first_seen':old['first_seen'] if old else start,'last_seen':start,'evidence':(old.get('evidence',[]) if old else [])}
   # A deferred review remains inspectable when fresh official evidence arrives.
   if old:
    for field in ('reviewed_at','reviewed_by','decision_reason','reviewed_sources','review_required','prior_rejection'):
     if field in old:candidate[field]=old[field]
   candidate['evidence']=[e for e in candidate['evidence'] if e['url']!=url]+[evidence]
   if old and old.get('official') and not source['official']:
    old['evidence']=candidate['evidence'];old['last_seen']=start;continue
   if old and not reopen and old.get('official')==source['official'] and candidate_rank(old)>candidate_rank(candidate):
    old['evidence']=candidate['evidence'];old['last_seen']=start;continue
   if reopen:
    candidate['review_required']=True
    candidate['prior_rejection']={k:old[k] for k in ('reviewed_at','reviewed_by','decision_reason','source_url') if k in old}
   if candidate.get('review_required'):
    candidate['status']='pending';candidate['reasons'].append('新的一手正式发布证据，原驳回保留，须重新人工审核。')
   if conflict:
    candidate['status']='pending';candidate['reasons'].append('多个官方来源日期冲突，须人工核实。')
   if candidate['status']=='published' and config['auto_publish']:
    event=event_from_candidate(candidate,'rules-v2-date-only',start)
    events.append(event);known.add(key);candidate['status']='approved';stats['published']+=1
   else:candidate['status']='pending';stats['pending']+=int(not old or reopen)
   if source['official']:
    entry['completed']=candidate['status']=='approved'
   by_id[key]=candidate
  if status['errors'] and not error:status['status']='degraded'
  old_status=next((s for s in previous.get('sources',[]) if s['id']==source['id']),{})
  status['consecutive_failures']=old_status.get('consecutive_failures',0)+1 if status['status']!='ok' else 0
  status['last_success']=start if status['status']=='ok' else old_status.get('last_success')
  health.append(status)
 all_dead=not any(s['status'] in ('ok','degraded') for s in health if s['official'])
 write('events.json',sorted(events,key=lambda e:(e['release_date'],e['id'])))
 write('candidates.json',sorted(by_id.values(),key=lambda e:e['first_seen'],reverse=True))
 write('state.json',state)
 write('health.json',{'checked_at':start,'finished_at':now(),'status':'error' if all_dead else 'degraded' if any(s['status']!='ok' for s in health) else 'ok','sources':health,'stats':stats,'pending':sum(c['status']=='pending' for c in by_id.values())})
 print(json.dumps({'stats':stats,'sources':[{k:s[k] for k in ('id','status','entries')} for s in health]},ensure_ascii=False))

def event_from_candidate(c, reviewer, timestamp):
 return {'id':c['id'],'vendor':c['vendor'],'model':c['model'],'release_date':c['release_date'],
         'published_at':c.get('published_at'),'date_precision':c['date_precision'],
         'date_provenance':c.get('date_provenance'),'date_verified':c.get('date_verified',True),
         'date_note':c.get('date_note') or ('官方发布时间已换算为北京时间。' if c['date_precision']=='timestamp' else '官方仅标日期，按公告标注日记录；无法确定准确的北京时间跨日。'),
         'summary':c['summary'],'source_url':c['source_url'],'sources':list(dict.fromkeys([c['source_url']]+(c.get('reviewed_sources') if 'reviewed_sources' in c else [e['url'] for e in c.get('evidence',[])]))),
         'milestone_reason':c.get('milestone_reason') or '官方明确宣告的新一代/旗舰模型；规则分 '+str(c['score']),
         'reviewed_by':reviewer,'created_at':timestamp,'updated_at':timestamp,'sequence':0,'status':'confirmed'}

def review():
 action=os.environ['REVIEW_ACTION']; ident=os.environ['CANDIDATE_ID'].strip()
 candidates=read('candidates.json',[]); events=read('events.json',[])
 c=next((c for c in candidates if c['id']==ident and c['status']=='pending'),None)
 if not c:raise ValueError('Pending candidate ID not found')
 if action=='reject':
  c.pop('review_required',None)
  c['status']='rejected';c['decision_reason']=os.environ.get('REVIEW_REASON','不符合收录范围')
 elif action=='approve':
  day=os.environ.get('RELEASE_DATE','').strip(); date.fromisoformat(day)
  if day>datetime.now(CST).date().isoformat():raise ValueError('Cannot approve a future release')
  url=os.environ.get('OFFICIAL_URL','').strip() or c['source_url']
  domains=[d for s in read('sources.json') if s.get('vendor')==c['vendor'] and s['official'] for d in s['domains']]
  if not allowed(url,domains):raise ValueError('An official source URL for this vendor is required')
  if urlsplit(url).hostname in ('github.com','raw.githubusercontent.com') and not urlsplit(url).path.lower().startswith('/qwenlm/'):
   raise ValueError('Official GitHub evidence must belong to the configured vendor organization')
  for env in ('MODEL_NAME','REVIEW_SUMMARY','REVIEW_REASON','DATE_NOTE'):
   if not os.environ.get(env,'').strip():raise ValueError(env+' is required to approve')
  # Only preserve exact time backed by the same reviewed official source.
  # A news discovery timestamp is not converted into official release time
  # merely because the reviewer supplied an official URL and calendar day.
  official_time=any(e.get('official') and canonical_url(e['url'])==canonical_url(url)
                    and parse_date(e.get('raw_date'))[1]==c.get('published_at')
                    for e in c.get('evidence',[])) if c.get('published_at') else False
  c.update(model=clean(os.environ['MODEL_NAME']),release_date=day,summary=clean(os.environ['REVIEW_SUMMARY']),
           source_url=url,milestone_reason=clean(os.environ['REVIEW_REASON']),date_note=clean(os.environ['DATE_NOTE']))
  # A manual date override cannot retain an incompatible timestamp.
  if c.get('published_at') and (not official_time or parse_date(c['published_at'])[0]!=day):c['published_at']=None
  c['date_precision']='timestamp' if c.get('published_at') else 'reviewed-date'
  # Preserve discovery evidence in the candidate, but publish only the
  # explicitly reviewed official source, not unverified or other-model news.
  c['reviewed_sources']=[url];c['date_verified']=True
  c['date_provenance']='manual-official-review'
  event_id=model_key(c['vendor'],c['model'])
  if event_id in event_model_keys(events):raise ValueError('Model already exists; edit its event to correct it')
  events.append(event_from_candidate({**c,'id':event_id},os.getenv('GITHUB_ACTOR','maintainer'),now()))
  c.pop('review_required',None)
  c['event_id']=event_id;c['status']='approved'
 else:raise ValueError('Unknown review action')
 c['reviewed_at']=now();c['reviewed_by']=os.getenv('GITHUB_ACTOR','maintainer')
 write('events.json',events);write('candidates.json',candidates)
 health=read('health.json',{});health['pending']=sum(c['status']=='pending' for c in candidates)
 write('health.json',health)

def validate(events):
 ids=set()
 for e in events:
  for key in ('id','vendor','model','release_date','summary','source_url','date_note','milestone_reason','created_at','updated_at'):
   if not e.get(key):raise ValueError('Missing event field: '+key)
  if e['vendor'] not in VENDORS or e['id'] in ids:raise ValueError('Unknown vendor or duplicate UID')
  ids.add(e['id']);date.fromisoformat(e['release_date'])
  if e['release_date']>datetime.now(CST).date().isoformat():raise ValueError('Published future event')
  if e.get('published_at') and parse_date(e['published_at'])[0]!=e['release_date']:raise ValueError('Beijing date disagrees with timestamp')
  if not e['source_url'].startswith('https://'):raise ValueError('HTTPS source required')
  if any(len(e[k])>2000 for k in ('model','summary','date_note')):raise ValueError('Field too long')

def make_ics(events):
 validate(events);cal=Calendar()
 for k,v in [('prodid','-//AI Milestone Calendar//ZH-CN'),('version','2.0'),('calscale','GREGORIAN'),('method','PUBLISH'),('x-wr-calname','头部 AI 大模型里程碑发布'),('x-wr-timezone','Asia/Shanghai'),('x-wr-caldesc','官方来源优先；北京时间日期口径；仅收录旗舰与里程碑。'),('x-published-ttl','PT12H')]:cal.add(k,v)
 cal.add('refresh-interval',timedelta(hours=12))
 for e in sorted(events,key=lambda e:(e['release_date'],e['id'])):
  item=Event();day=date.fromisoformat(e['release_date'])
  item.add('uid',e['id']+'@ai-model-calendar');item.add('dtstart',day);item.add('dtend',day+timedelta(days=1))
  item.add('dtstamp',datetime.fromisoformat(e['created_at']));item.add('created',datetime.fromisoformat(e['created_at']))
  item.add('last-modified',datetime.fromisoformat(e['updated_at']));item.add('sequence',e.get('sequence',0))
  item.add('summary',e['model']+' · '+e['vendor']);item.add('url',e['source_url'])
  desc=f"厂商：{e['vendor']}\n模型：{e['model']}\n发布日期：{e['release_date']}（Asia/Shanghai 日历）\n要点：{e['summary']}\n日期口径：{e['date_note']}\n收录理由：{e['milestone_reason']}\n来源："+'\n'.join(e.get('sources',[e['source_url']]))
  item.add('description',desc);item.add('transp','TRANSPARENT');item.add('status','CANCELLED' if e.get('status')=='cancelled' else 'CONFIRMED')
  cal.add_component(item)
 return cal.to_ical()

def build(out=None):
 config=read('service.json');out=Path(out) if out else ROOT/'site'
 if out.exists():shutil.rmtree(out)
 out.mkdir(parents=True);(out/'.nojekyll').touch()
 if not config['enabled']:
  (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>日历已下线</title><h1>订阅服务已下线</h1><p>ICS 订阅源已移除。请在日历客户端取消订阅以移除已缓存的事件。</p>')
  return
 events=read('events.json',[]);validate(events)
 (out/'calendar.ics').write_bytes(make_ics(events))
 for src in (ROOT/'web').iterdir():shutil.copy2(src,out/src.name)
 pending=[c for c in read('candidates.json',[]) if c['status']=='pending']
 health={**read('health.json',{}),'pending':len(pending)}
 public={'config':config,'events':events,'pending':pending,'health':health,'generated_at':now()}
 (out/'data.json').write_text(json.dumps(public,ensure_ascii=False,indent=2))
 (out/'health.json').write_text(json.dumps(public['health'],ensure_ascii=False,indent=2))
 (out/'events.json').write_text(json.dumps(events,ensure_ascii=False,indent=2))
 (out/'robots.txt').write_text('User-agent: *\nAllow: /\n')
 print(f'Built {len(events)} events, {len(pending)} pending: {out}')

def control(value):
 config=read('service.json');config['enabled']=value=='online';config['changed_at']=now();write('service.json',config)

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('command',choices=['collect','build','review','validate','online','offline']);parser.add_argument('--out')
 args=parser.parse_args()
 if args.command=='collect':collect()
 elif args.command=='build':build(args.out)
 elif args.command=='review':review()
 elif args.command=='validate':validate(read('events.json',[]));print('Event data valid')
 else:control(args.command)
