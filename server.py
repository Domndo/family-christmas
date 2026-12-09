import os,json,secrets,hmac,base64,ipaddress,socket,urllib.parse,urllib.request
import psycopg
from flask import Flask,request,jsonify,send_from_directory,Response,session,redirect,render_template_string
app=Flask(__name__); password=os.environ.get('FAMILY_PASSWORD'); db=os.environ['DATABASE_URL']; people={'Mum','Shana','Dominic','Tatiana','Dad'}
if not password: raise RuntimeError('Set FAMILY_PASSWORD before starting')
with psycopg.connect(db) as c:
 c.execute('CREATE TABLE IF NOT EXISTS wishes(id TEXT PRIMARY KEY, data TEXT NOT NULL, seq BIGINT GENERATED ALWAYS AS IDENTITY)')
 c.execute('ALTER TABLE wishes ADD COLUMN IF NOT EXISTS bought BOOLEAN NOT NULL DEFAULT FALSE')
app.secret_key=os.environ.get('SESSION_SECRET') or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE='Lax')
GATE="""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Family Christmas | Noël en famille</title><style>body{margin:0;background:#123b2c;color:#fff;font:17px system-ui;min-height:100vh;display:grid;place-items:center}main{text-align:center;width:min(85%,380px)}h1{font-family:Georgia;font-size:36px}input,button{box-sizing:border-box;width:100%;padding:15px;border-radius:8px;border:0;font:inherit;margin:8px 0}button{background:#efd49a;color:#173b2c;font-weight:bold}p{line-height:1.6}small{color:#efd49a}</style></head><body><main><div style="font-size:55px">🎄</div><h1>Family Christmas<br>Noël en famille</h1><p>Enter the family password<br>Entrez le mot de passe de la famille</p><form method="post" action="/unlock"><input type="password" name="password" placeholder="Password / Mot de passe" required autocomplete="current-password"><button>Enter / Entrer</button></form>{% if error %}<p role="alert">Incorrect password / Mot de passe incorrect</p>{% endif %}<small>Private family access · Accès privé à la famille</small></main></body></html>"""
@app.before_request
def auth():
 if request.method in ('POST','DELETE') and request.headers.get('Sec-Fetch-Site')=='cross-site':return ('Forbidden',403)
 if request.path=='/unlock':return
 if not session.get('family'):
  if request.path=='/':return render_template_string(GATE,error=False)
  return ('Family access required',401)
@app.after_request
def private_cache(response):
 response.headers['Cache-Control']='no-store'
 return response
@app.post('/unlock')
def unlock():
 if hmac.compare_digest(request.form.get('password','').encode(),password.encode()):
  session.clear();session['family']=True;return redirect('/')
 return render_template_string(GATE,error=True),401
@app.get('/')
def home():return send_from_directory(os.path.dirname(os.path.abspath(__file__)),'index.html')
@app.route('/api/wishes',methods=['GET','POST'])
def wishes():
 with psycopg.connect(db) as c:
  if request.method=='GET':return jsonify([{**json.loads(r[0]),'bought':r[1]} for r in c.execute('SELECT data,bought FROM wishes ORDER BY seq')])
  x=request.get_json(); fields=['id','person','name','price','url','image']
  if not isinstance(x,dict) or any(not isinstance(x.get(k),str) or len(x[k])>3000 for k in fields) or x['person'] not in people or not x['name'].strip():return ('Invalid gift',400)
  size=x.get("size","")
  if not isinstance(size,str) or len(size)>120:return ("Invalid size",400)
  c.execute('INSERT INTO wishes (id,data) VALUES (%s,%s) ON CONFLICT (id) DO UPDATE SET data=EXCLUDED.data',(x['id'],json.dumps({**{k:x[k] for k in fields},"priority":x.get("priority") is True,"size":size.strip()})));return jsonify(ok=True)
@app.post('/api/wishes/<id>/bought')
def mark_bought(id):
 x=request.get_json(silent=True)
 if not isinstance(x,dict) or not isinstance(x.get('bought'),bool) or not isinstance(x.get('viewer'),str) or x['viewer'] not in people:
  return ('Invalid purchase status',400)
 with psycopg.connect(db) as c:
  row=c.execute("UPDATE wishes SET bought=%s WHERE id=%s AND (data::jsonb->>'person')<>%s RETURNING id",(x['bought'],id,x['viewer'])).fetchone()
  if not row:return ('Gift not found or own wishlist',404)
 return jsonify(ok=True)
@app.delete('/api/wishes/<id>')
def remove(id):
 with psycopg.connect(db) as c:c.execute('DELETE FROM wishes WHERE id=%s',(id,))
 return jsonify(ok=True)
import time, threading
from collections import OrderedDict
_preview_cache=OrderedDict()
_preview_lock=threading.Lock()

def _metadata(url, custom):
 params={'url':url}
 if custom:
  params.update({'data.price.selector':'meta[property="product:price:amount"], meta[itemprop="price"]','data.price.attr':'content','data.currency.selector':'meta[property="product:price:currency"], meta[itemprop="priceCurrency"]','data.currency.attr':'content'})
 key=os.environ.get('MICROLINK_API_KEY','')
 req=urllib.request.Request('https://api.microlink.io/?'+urllib.parse.urlencode(params),headers={'x-api-key':key} if key else {})
 with urllib.request.urlopen(req,timeout=9) as response: payload=json.load(response)
 if payload.get('status')!='success':raise ValueError('Provider unsuccessful')
 d=payload['data']
 def value(v):
  if isinstance(v,dict):v=v.get('value','')
  return str(v or '')[:3000]
 price=value(d.get('price'));currency=value(d.get('currency'));im=d.get('image') or {}
 return dict(name=value(d.get('title')),price=(currency+' '+price).strip() if price else '',image=value(im.get('url')) if isinstance(im,dict) else '')

def _independent_metadata(url):
 endpoint='https://api.linkmetadata.com/v1/metadata?'+urllib.parse.urlencode({'url':url})
 req=urllib.request.Request(endpoint,headers={'Accept':'application/json'})
 with urllib.request.urlopen(req,timeout=10) as response:d=json.load(response)
 if any(tag in ('adult','security_threat') for tag in (d.get('safety_tags') or [])):raise ValueError('Unsafe preview')
 def val(v):return str(v or '')[:3000] if isinstance(v,(str,int,float)) else ''
 og=d.get('og') or {}; im=d.get('image') or {}
 price=val(og.get('product:price:amount') or og.get('og:price:amount') or og.get('price:amount')); currency=val(og.get('product:price:currency') or og.get('og:price:currency') or og.get('price:currency'))
 return dict(name=val(d.get('title')),price=(currency+' '+price).strip() if price else '',image=val(im.get('url')) if isinstance(im,dict) else val(im))

# Direct requests are restricted to explicitly trusted storefront hosts.
# Do not follow redirects to arbitrary destinations.
import re
from decimal import Decimal
class _NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self, req, fp, code, msg, headers, newurl):
  return None

_SHOPIFY_HOSTS={'nosauce.store','www.nosauce.store'}
def _shop_json(host,path):
 if host not in _SHOPIFY_HOSTS:raise ValueError('Unsupported storefront')
 req=urllib.request.Request('https://'+host+path,headers={'User-Agent':'FamilyWishlist/1.0','Accept':'application/json'})
 with urllib.request.build_opener(_NoRedirect()).open(req,timeout=5) as response:
  raw=response.read(2000001)
 if len(raw)>2000000:raise ValueError('Response too large')
 return json.loads(raw)

def _shopify_metadata(url):
 p=urllib.parse.urlparse(url)
 if p.hostname not in _SHOPIFY_HOSTS or p.port not in (None,443):raise ValueError('Unsupported storefront')
 match=re.fullmatch(r'/products/([A-Za-z0-9_-]+)/?',p.path)
 if not match:raise ValueError('Not a product link')
 # Use the canonical HTTPS hostname, and only retain the requested variant.
 host='nosauce.store'
 d=_shop_json(host,'/products/'+match.group(1)+'.js')
 requested=urllib.parse.parse_qs(p.query).get('variant',[''])[0]
 variants=d.get('variants') or []
 v=next((item for item in variants if str(item.get('id'))==requested),None) if requested else None
 if requested and v is None:raise ValueError('Variant unavailable')
 if not requested and variants:
  v=next((item for item in variants if item.get('available')),variants[0])
 v=v or {}
 name=str(d.get('title') or '')[:3000]
 image=v.get('featured_image') or d.get('featured_image') or ''
 if isinstance(image,dict):image=image.get('src') or image.get('url') or ''
 image=urllib.parse.urljoin('https://'+host+'/',image) if isinstance(image,str) and image else ''
 if urllib.parse.urlparse(image).scheme not in ('http','https'):image=''
 price=''
 try:
  currency=_shop_json(host,'/cart.js').get('currency','')
  amount=v.get('price',d.get('price'))
  if re.fullmatch('[A-Z]{3}',currency) and isinstance(amount,int) and amount>=0:
   price=currency+' '+format(Decimal(amount)/100,'.2f')
 except Exception as exc:
  app.logger.warning('Shopify currency lookup error=%s status=%s',type(exc).__name__,getattr(exc,'code','unknown'))
 return dict(name=name,price=price,image=image)

def _cache_read(url):
 try:
  with psycopg.connect(db,connect_timeout=3) as c:
   c.execute("CREATE TABLE IF NOT EXISTS product_preview_cache (url TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())")
   row=c.execute("SELECT data FROM product_preview_cache WHERE url=%s AND updated_at > now() - interval '1 hour'",(url,)).fetchone()
   return json.loads(row[0]) if row else None
 except Exception as exc:
  app.logger.warning('Preview cache read error=%s',type(exc).__name__)
  return None

def _cache_write(url,result):
 try:
  with psycopg.connect(db,connect_timeout=3) as c:
   c.execute("INSERT INTO product_preview_cache(url,data) VALUES (%s,%s) ON CONFLICT(url) DO UPDATE SET data=EXCLUDED.data,updated_at=now()",(url,json.dumps(result)))
 except Exception as exc:
  app.logger.warning('Preview cache write error=%s',type(exc).__name__)

# Generic product extraction, with DNS pinning and public-only HTTPS/HTTP.
import http.client, ssl
from html.parser import HTMLParser

def _public_html(url):
 deadline=time.monotonic()+7
 for _ in range(4):
  p=urllib.parse.urlsplit(url)
  if p.scheme not in ('https','http') or not p.hostname or p.username or p.password or p.port not in (None,80 if p.scheme=='http' else 443):raise ValueError('Unsafe URL')
  host=p.hostname.encode('idna').decode('ascii')
  port=443 if p.scheme=='https' else 80
  addresses=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)
  ips=[ipaddress.ip_address(a[4][0]) for a in addresses]
  if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved or getattr(ip,'ipv4_mapped',None) for ip in ips):raise ValueError('Non-public address')
  remaining=deadline-time.monotonic()
  if remaining<=0:raise TimeoutError('Preview deadline')
  # Connect only to the validated numeric IP; TLS still verifies the original hostname.
  conn=http.client.HTTPSConnection(host,port,timeout=remaining,context=ssl.create_default_context()) if p.scheme=='https' else http.client.HTTPConnection(host,port,timeout=remaining)
  def pinned(address,timeout=None,source_address=None):
   return socket.create_connection((str(ips[0]),port),timeout,source_address)
  conn._create_connection=pinned
  try:
   path=p.path or '/'
   if p.query:path+='?'+p.query
   conn.request('GET',path,headers={'User-Agent':'FamilyWishlist/1.0','Accept':'text/html,application/xhtml+xml','Accept-Encoding':'identity'})
   resp=conn.getresponse()
   if resp.status in (301,302,303,307,308):
    location=resp.getheader('Location')
    if not location:raise ValueError('Missing redirect')
    url=urllib.parse.urljoin(url,location)
    continue
   if resp.status!=200:raise ValueError('Retailer HTTP '+str(resp.status))
   if 'html' not in (resp.getheader('Content-Type') or '').lower():raise ValueError('Not HTML')
   chunks=[]; size=0
   while size<1500000:
    remaining=deadline-time.monotonic()
    if remaining<=0:raise TimeoutError('Preview deadline')
    if conn.sock:conn.sock.settimeout(remaining)
    chunk=resp.read1(min(65536,1500000-size))
    if not chunk:break
    chunks.append(chunk);size+=len(chunk)
   return url,b''.join(chunks).decode('utf-8','replace')
  finally:conn.close()
 raise ValueError('Too many redirects')

class _ProductParser(HTMLParser):
 def __init__(self):
  super().__init__();self.meta={};self.scripts=[];self.script=None;self.title='';self.in_title=False
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='meta':
   key=a.get('property') or a.get('name') or a.get('itemprop')
   if key and a.get('content'):self.meta.setdefault(key.lower(),a['content'])
  if tag=='script' and (a.get('type') or '').lower()=='application/ld+json':self.script=[]
  if tag=='title':self.in_title=True
 def handle_data(self,data):
  if self.script is not None:self.script.append(data)
  if self.in_title:self.title+=data
 def handle_endtag(self,tag):
  if tag=='script' and self.script is not None:self.scripts.append(''.join(self.script));self.script=None
  if tag=='title':self.in_title=False

def _products(x):
 if isinstance(x,list):
  for v in x:yield from _products(v)
 elif isinstance(x,dict):
  t=x.get('@type',[])
  if isinstance(t,str):t=[t]
  if any(v in ('Product','https://schema.org/Product','http://schema.org/Product') for v in t):yield x
  for k in ('@graph','mainEntity','itemListElement','item'):
   if k in x:yield from _products(x[k])

def _plain(x):
 return str(x).strip()[:3000] if isinstance(x,(str,int,float)) else ''

def _direct_metadata(url):
 final,html=_public_html(url)
 parser=_ProductParser();parser.feed(html);m=parser.meta
 products=[]
 for raw in parser.scripts:
  try:products.extend(_products(json.loads(raw)))
  except (ValueError,TypeError,RecursionError):continue
 product=products[0] if len(products)==1 else {}
 name=_plain(product.get('name') or m.get('og:title') or m.get('twitter:title') or parser.title)
 image=product.get('image') or m.get('og:image') or m.get('twitter:image') or ''
 if isinstance(image,list):image=image[0] if image else ''
 if isinstance(image,dict):image=image.get('url') or image.get('contentUrl') or ''
 image=urllib.parse.urljoin(final,_plain(image)) if image else ''
 if urllib.parse.urlsplit(image).scheme not in ('http','https'):image=''
 offers=product.get('offers') or {}
 if isinstance(offers,list):offers=offers[0] if len(offers)==1 else {}
 if not isinstance(offers,dict):offers={}
 amount=_plain(offers.get('price') if offers.get('price') is not None else (m.get('product:price:amount') or m.get('og:price:amount') or m.get('price')))
 currency=_plain(offers.get('priceCurrency') or m.get('product:price:currency') or m.get('og:price:currency') or m.get('pricecurrency'))
 price=currency+' '+amount if amount and re.fullmatch('[A-Z]{3}',currency) else ''
 # Never treat a generic page title alone as a verified product preview.
 if not product and not (m.get('og:type')=='product' or amount or (m.get('og:title') and image)):raise ValueError('No product metadata')
 return dict(name=name,price=price,image=image)

@app.post('/api/preview')
def preview():
 body=request.get_json(silent=True) or {}
 url=body.get('url','') if isinstance(body,dict) else ''
 if not isinstance(url,str) or len(url)>3000:return ('Invalid URL',400)
 try:
  p=urllib.parse.urlparse(url)
  if p.scheme not in ('http','https') or not p.hostname or p.username or p.password:return ('Invalid URL',400)
 except ValueError:return ('Invalid URL',400)
 with _preview_lock:
  hit=_preview_cache.get(url)
  if hit and time.monotonic()-hit[0]<3600:
   _preview_cache.move_to_end(url)
   return jsonify(hit[1])
 cached=_cache_read(url)
 if cached:return jsonify(cached)
 providers=('shopify','direct','microlink') if p.hostname in _SHOPIFY_HOSTS else ('direct','microlink')
 for provider in providers:
  try:
   result=_shopify_metadata(url) if provider=='shopify' else (_direct_metadata(url) if provider=='direct' else _metadata(url,True))
   if not result['name'] and not result['image']:raise ValueError('Empty metadata')
   with _preview_lock:
    _preview_cache[url]=(time.monotonic(),result)
    _preview_cache.move_to_end(url)
    while len(_preview_cache)>256:_preview_cache.popitem(last=False)
   _cache_write(url,result)
   return jsonify(result)
  except Exception as exc:
   app.logger.warning('Product preview provider=%s error=%s status=%s',provider,type(exc).__name__,getattr(exc,'code','unknown'))
 return ('Preview unavailable',502)

if __name__=='__main__':app.run(host='0.0.0.0',port=int(os.environ.get('PORT','8000')))
