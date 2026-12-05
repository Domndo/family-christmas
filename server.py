import os,json,secrets,hmac,base64,ipaddress,socket,urllib.parse,urllib.request
import psycopg
from flask import Flask,request,jsonify,send_from_directory,Response,session,redirect,render_template_string
app=Flask(__name__); password=os.environ.get('FAMILY_PASSWORD'); db=os.environ['DATABASE_URL']; people={'Mum','Shana','Dominic','Tatiana','Dad'}
if not password: raise RuntimeError('Set FAMILY_PASSWORD before starting')
with psycopg.connect(db) as c:c.execute('CREATE TABLE IF NOT EXISTS wishes(id TEXT PRIMARY KEY, data TEXT NOT NULL, seq BIGINT GENERATED ALWAYS AS IDENTITY)')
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
  if request.method=='GET':return jsonify([json.loads(r[0]) for r in c.execute('SELECT data FROM wishes ORDER BY seq')])
  x=request.get_json(); fields=['id','person','name','price','url','image']
  if not isinstance(x,dict) or any(not isinstance(x.get(k),str) or len(x[k])>3000 for k in fields) or x['person'] not in people or not x['name'].strip():return ('Invalid gift',400)
  c.execute('INSERT INTO wishes (id,data) VALUES (%s,%s) ON CONFLICT (id) DO UPDATE SET data=EXCLUDED.data',(x['id'],json.dumps({**{k:x[k] for k in fields},"priority":x.get("priority") is True})));return jsonify(ok=True)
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
 providers=('shopify','microlink','independent') if p.hostname in _SHOPIFY_HOSTS else ('microlink','independent')
 for provider in providers:
  try:
   result=_shopify_metadata(url) if provider=='shopify' else (_independent_metadata(url) if provider=='independent' else _metadata(url,True))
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
