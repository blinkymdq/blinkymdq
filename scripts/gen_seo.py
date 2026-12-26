#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Genera una pagina SEO estatica por producto a partir de producto.html
Se ejecuta en GitHub Actions (o localmente). Lee los productos en vivo desde
Supabase (clave anon, solo lectura) y escribe:
  - /p/<slug>-<codigo>.html   (una pagina por producto, con meta/OG/JSON-LD horneado)
  - /producto.css  /producto.js   (estilos y logica compartidos)
  - /sitemap.xml   /robots.txt
No modifica producto.html (lo usa solo como plantilla).
"""
import re, json, os, sys, shutil, unicodedata, urllib.request, html, time

SITE   = 'https://blinkymdq.com'
SUPA   = 'https://fcaytkwcypktvrmerexp.supabase.co'
ANON   = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImZjYXl0a3djeXBrdHZybWVyZXhwIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODE4MDU1OTYsImV4cCI6MjA5NzM4MTU5Nn0.7GiUl0o_B3dAnpE2x98sBqtC0eY9HoM6p67fOBghoJY'
# Marcas que se muestran en /perfumes-arabes/ (en minuscula, como figuran en Supabase).
# Para sumar o sacar una marca, editar esta lista.
MARCAS_ARABES = ['lattafa', 'maison alhambra', 'armaf', 'afnan', 'al haramain',
                 'al wataniah', 'asdaaf', 'rasasi']
ROOT   = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # raiz del repo
TEMPLATE = os.path.join(ROOT, 'producto.html')

def fetch_productos():
    url = (f"{SUPA}/rest/v1/productos?select=codigo,nombre,marca,categoria,"
           f"precio_publico,stock,descripcion,foto,estado&order=codigo")
    req = urllib.request.Request(url, headers={'apikey': ANON, 'Authorization': 'Bearer ' + ANON})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)

def img_url(foto, sz=1200):
    if not foto or not str(foto).strip(): return ''
    f = str(foto).split(',')[0].strip()
    if f.upper() in ('#N/A', 'N/A', 'NULL'): return ''
    if f.startswith('http'): return f
    if 'id=' in f: return f"https://drive.google.com/thumbnail?id={f.split('id=')[1].split('&')[0]}&sz={sz}"
    return f"https://blinkymdq.com/Productos/{f}.jpg"

def slug(s):
    s = unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode()
    s = re.sub(r'[^a-zA-Z0-9]+', '-', s).strip('-').lower()
    return re.sub(r'-+', '-', s)[:60].strip('-') or 'producto'

def esc(s):
    return (str(s if s is not None else '').replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))

def fmt_precio(v):
    try: return '$' + format(int(round(float(v))), ',d').replace(',', '.')
    except Exception: return ''

def _cortar(s, n):
    # Corta en el ultimo espacio antes de n caracteres (sin dejar palabras partidas)
    s = s.strip()
    if len(s) <= n: return s
    s = s[:n].rsplit(' ', 1)[0].rstrip(' ,.;:-|')
    return s

def nombre_seo(nombre):
    # Nombre para titulos: saca prefijos de categoria que nadie busca ("Cosmético ...")
    # y los guiones sueltos ("Afnan 9 PM - Night Out" -> "Afnan 9 PM Night Out")
    n = re.sub(r'\s+', ' ', str(nombre or '')).strip()
    n = re.sub(r'(?i)^cosm[eé]tico\s+', '', n)
    n = re.sub(r'\s+[-–]\s+', ' ', n)
    return n or str(nombre or '')

def es_alternativo(nombre, desc=''):
    # Productos "tipo X", "simil", "inspirado en": no se les dice "original"
    t = str(nombre or '').lower()   # solo el nombre: la descripcion de un perfume original
                                    # puede decir "inspirado en..." refiriendose al aroma
    return bool(re.search(r'\b(tipo|s[ií]mil|r[ée]plica|inspirad[oa]s?|alternativ[oa]|clon)\b', t))

def titulo_seo(nombre):
    # Producto primero (es lo que busca la gente), despues precio + ciudad + tienda,
    # sacando partes hasta que entre en ~70 caracteres.
    n = nombre_seo(nombre)
    for t in (f"{n} | Precio en Mar del Plata | Blinky MDQ",
              f"{n} | Precio en Mar del Plata | Blinky",
              f"{n} | Precio en Mar del Plata",
              f"{n} | Mar del Plata | Blinky",
              f"{n} | Mar del Plata",
              f"{n} | Blinky MDQ"):
        if len(t) <= 70: return t
    return f"{n} | Blinky MDQ"

def desc_seo(nombre, precio, instock, desc_raw):
    # Descripcion para Google (~155 caracteres): gancho comercial primero,
    # despues un pedacito del texto del producto (sin repetir el nombre).
    n = nombre_seo(nombre)
    orig = '' if es_alternativo(nombre, desc_raw) else 'Producto original, '
    cola = (f"{orig}envíos a todo el país y retiro en Mar del Plata.")
    cola = cola[0].upper() + cola[1:]
    if instock and precio:
        base = f"{n} a {precio}. {cola}"
    else:
        base = f"{n}: consultá disponibilidad. {cola}"
    extra = desc_raw or ''
    for cand in (str(nombre or ''), n):          # saca el nombre repetido al inicio
        if cand and extra.lower().startswith(cand.lower()):
            extra = extra[len(cand):].lstrip(' .,:-')
            break
    if len(base) > 155:
        return _cortar(base, 155)
    if extra and len(base) + 1 + 25 <= 155:      # solo si entra algo que valga la pena
        return base + ' ' + _cortar(extra, 155 - len(base) - 1)
    return base

def strip_html(s):
    # Convierte la descripción (que viene con HTML) en texto plano para meta/JSON-LD
    s = str(s or '')
    s = re.sub(r'(?i)<br\s*/?>', ' ', s)
    s = re.sub(r'(?i)</(p|div|li|ul|ol|h[1-6]|tr)>', ' ', s)
    s = re.sub(r'<[^>]+>', ' ', s)      # quitar cualquier etiqueta restante
    s = html.unescape(s)                # &amp; -> &, &nbsp; -> espacio, etc.
    s = re.sub(r'\s+', ' ', s).strip()
    return s

# Shim: si la pagina define window.__COD__, hacemos que cualquier lectura de
# ?cod= / ?codigo= devuelva ese codigo, SIN modificar la URL (queda limpia).
SHIM = ("(function(){try{if(!window.__COD__)return;var g=URLSearchParams.prototype.get;"
        "URLSearchParams.prototype.get=function(k){var v=g.call(this,k);"
        "if((v==null||v==='')&&(k==='cod'||k==='codigo'))return window.__COD__;return v;};}catch(e){}})();\n")

def main():
    if not os.path.exists(TEMPLATE):
        print("ERROR: no se encontro producto.html en la raiz del repo", file=sys.stderr); sys.exit(1)
    h = open(TEMPLATE, encoding='utf-8').read()

    # Version de cache-busting: cambia en cada corrida del robot (UTC AAAAMMDDHHMM).
    # Se agrega como ?v=VER a producto.css / producto.js para que, apenas se publica
    # una version nueva, el navegador la baje al instante en la proxima carga.
    VER = time.strftime('%Y%m%d%H%M', time.gmtime())

    # extraer estilos y scripts inline (todos, en orden)
    css = '\n'.join(re.findall(r'<style[^>]*>(.*?)</style>', h, re.S))
    inline = re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', h, re.S)
    js = SHIM + '\n;\n'.join(inline)
    # Navegaciones internas relativas (breadcrumb, menu de marcas/categorias, buscador,
    # login, carrito) deben apuntar a la raiz, no a /p/. Cubrimos las formas usadas:
    #   href="index.html...", 'index.html', `index.html?...`
    js = (js
          .replace('href="index.html', 'href="/index.html')
          .replace("href='index.html", "href='/index.html")
          .replace("'index.html'", "'/index.html'")
          .replace('"index.html"', '"/index.html"')
          .replace('`index.html?', '`/index.html?')
          .replace("'index.html?", "'/index.html?"))

    open(os.path.join(ROOT, 'producto.css'), 'w', encoding='utf-8').write(css)
    open(os.path.join(ROOT, 'producto.js'), 'w', encoding='utf-8').write(js)

    # armar shell: css -> link, sacar styles restantes, sacar scripts inline, marcar preview
    shell = re.sub(r'<style[^>]*>.*?</style>', f'<link rel="stylesheet" href="../producto.css?v={VER}">', h, count=1, flags=re.S)
    shell = re.sub(r'<style[^>]*>.*?</style>', '', shell, flags=re.S)
    shell = re.sub(r'<script(?![^>]*\bsrc=)[^>]*>.*?</script>', '', shell, flags=re.S)
    shell = re.sub(r'(<div id="contenido">).*?(</div>\s*</div>)', r'\1__PREVIEW__</div></div>', shell, count=1, flags=re.S)
    if '__PREVIEW__' not in shell:
        shell = shell.replace('<div id="contenido">', '<div id="contenido">__PREVIEW__', 1)
    # insertar los scripts compartidos antes de </body>
    shell = shell.replace('</body>', '__INLINE_JS__\n</body>', 1)
    # Como las paginas viven en /p/, todo lo relativo (logo, back.webp, favicon, menu
    # de marcas/categorias, etc.) debe resolver desde la raiz. <base href="/"> lo hace
    # de forma universal, incluidas las navegaciones por JS.
    if re.search(r'<meta charset', shell, re.I):
        shell = re.sub(r'(<meta charset[^>]*>)', r'\1\n<base href="/">', shell, count=1, flags=re.I)
    else:
        shell = re.sub(r'(<head[^>]*>)', r'\1\n<base href="/">', shell, count=1, flags=re.I)

    pdir = os.path.join(ROOT, 'p')
    os.makedirs(pdir, exist_ok=True)
    for old in os.listdir(pdir):
        if old.endswith('.html'):
            os.remove(os.path.join(pdir, old))

    prods = fetch_productos()

    # carpetas de categoria y marca (se limpian y regeneran en cada corrida)
    cats = {}; marcas = {}
    cdir = os.path.join(ROOT, 'categoria'); mdir = os.path.join(ROOT, 'marca')
    for d in (cdir, mdir):
        if os.path.isdir(d):
            shutil.rmtree(d)
        os.makedirs(d, exist_ok=True)

    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
          f'  <url><loc>{SITE}/</loc><priority>1.0</priority></url>',
          f'  <url><loc>{SITE}/quienes-somos.html</loc><changefreq>monthly</changefreq></url>']
    seen = set(); count = 0; arabes = []
    for p in prods:
        if (p.get('estado') or '').lower() == 'inactivo': continue
        if (p.get('nombre') or '').strip().upper() in ('PRUEBA', 'TEST'): continue
        cod = str(p['codigo']); nombre = p['nombre']; marca = p.get('marca') or ''
        precio = fmt_precio(p.get('precio_publico'))
        instock = bool(p.get('stock')) and int(p.get('stock') or 0) > 0
        img = img_url(p.get('foto')) or f"{SITE}/blinkysinfondo.png"
        desc_raw = strip_html(p.get('descripcion') or '')
        meta_desc = desc_seo(nombre, precio, instock, desc_raw)
        sg = slug(nombre); fname = f"{sg}-{cod}.html"
        if fname in seen: fname = f"{sg}-{cod}-x.html"
        seen.add(fname)
        canonical = f"{SITE}/p/{fname}"; titulo = titulo_seo(nombre)

        ld = {"@context": "https://schema.org/", "@type": "Product", "name": nombre,
              "image": [img], "description": (desc_raw or nombre), "sku": cod, "mpn": cod}
        if marca: ld["brand"] = {"@type": "Brand", "name": marca}
        try: price = str(int(round(float(p.get('precio_publico') or 0))))
        except Exception: price = '0'
        ld["offers"] = {"@type": "Offer", "url": canonical, "priceCurrency": "ARS", "price": price,
                        "availability": "https://schema.org/InStock" if instock else "https://schema.org/OutOfStock",
                        "itemCondition": "https://schema.org/NewCondition",
                        "seller": {"@type": "Organization", "name": "Blinky MDQ"}}
        ldjson = json.dumps(ld, ensure_ascii=False)

        head_extra = (
            f'<link rel="canonical" href="{canonical}">\n'
            f'<meta name="description" content="{esc(meta_desc)}">\n'
            f'<meta property="product:price:amount" content="{price}">\n'
            f'<meta property="product:price:currency" content="ARS">\n'
            f'<meta name="twitter:card" content="summary_large_image">\n'
            f'<meta name="twitter:title" content="{esc(titulo)}">\n'
            f'<meta name="twitter:description" content="{esc(meta_desc)}">\n'
            f'<meta name="twitter:image" content="{esc(img)}">\n'
            f'<script type="application/ld+json">{ldjson}</script>')
        preview = (
            f'<div class="layout"><div class="galeria-wrap"><div class="galeria">'
            f'<img src="{esc(img)}" alt="{esc(nombre)}" style="width:100%;height:100%;object-fit:contain;"></div></div>'
            f'<div class="info-card">'
            + (f'<div class="marca">{esc(marca)}</div>' if marca else '')
            + f'<h1 class="nombre">{esc(nombre)}</h1>'
            + (f'<div class="codigo-row">Cod. {esc(cod)}</div>' if cod else '')
            + (f'<div class="precio">{precio}</div>' if (instock and precio) else '')
            + f'<div class="{ "en-stock" if instock else "sin-stock" }">{"Disponible" if instock else "Sin stock"}</div>'
            + (f'<div class="descripcion-texto" style="margin-top:14px;">{esc(desc_raw)}</div>' if desc_raw else '')
            + '</div></div>')

        page = shell
        page = page.replace('<title>Blinky MDQ</title>', f'<title>{esc(titulo)}</title>\n{head_extra}')
        page = page.replace('content="Blinky MDQ"', f'content="{esc(nombre)}"')
        page = page.replace('content="Perfumes, cosméticos y electrónica en Mar del Plata"', f'content="{esc(meta_desc)}"')
        page = page.replace('content="https://blinkymdq.com/blinkysinfondo.png"', f'content="{esc(img)}"')
        page = page.replace('content="https://blinkymdq.com"', f'content="{canonical}"')
        page = page.replace('__PREVIEW__', preview)
        page = page.replace('__INLINE_JS__', f'<script>window.__COD__="{cod}";</script>\n<script src="../producto.js?v={VER}"></script>')

        open(os.path.join(pdir, fname), 'w', encoding='utf-8').write(page)
        sm.append(f'  <url><loc>{canonical}</loc><changefreq>weekly</changefreq></url>')
        count += 1

        # acumular para las paginas de categoria / marca
        _it = {'nombre': nombre, 'precio': precio, 'img': img, 'fname': fname, 'instock': instock, 'marca': marca.strip()}
        if marca.strip().lower() in MARCAS_ARABES and (p.get('categoria') or '').strip().lower() == 'perfumes':
            arabes.append(_it)
        _cat = (p.get('categoria') or '').strip()
        if _cat:
            cats.setdefault(slug(_cat), {'name': _cat, 'items': []})['items'].append(_it)
        _mk = (p.get('marca') or '').strip()
        if _mk:
            marcas.setdefault(slug(_mk), {'name': _mk, 'items': []})['items'].append(_it)

    # ---- Paginas de categoria y marca: COPIA del index, ya filtrada ----
    # Cada pagina es el index completo (mismo encabezado, menu, carrito) pero
    # arranca filtrado por esa categoria/marca, en una URL limpia /categoria/<slug>/.
    INDEX_TEMPLATE = os.path.join(ROOT, 'index.html')
    idx_html = open(INDEX_TEMPLATE, encoding='utf-8').read() if os.path.exists(INDEX_TEMPLATE) else None

    def build_index_clone(kind, sg, name, items):
        disp = name if kind == 'marca' else name.title()
        canonical = f"{SITE}/{kind}/{sg}/"
        titulo = f"{disp} - Blinky MDQ"
        n = len(items)
        desc = (f"Compra {disp} en Blinky MDQ, Mar del Plata. {n} productos con envios a "
                f"todo el pais y retiro en Punto Blinky.")[:160]
        first_img = next((it['img'] for it in items if it['img']), f"{SITE}/blinkysinfondo.png")
        var = ('window.__CAT__=' + json.dumps(name.lower())) if kind == 'categoria' \
              else ('window.__MARCA__=' + json.dumps(name.lower()))
        # base (para rutas relativas) + prefiltro + URL limpia (neutraliza reescrituras)
        inject = ('<base href="/">\n<script>' + var + ';'
                  '(function(){var g=URLSearchParams.prototype.get;'
                  'URLSearchParams.prototype.get=function(k){var v=g.call(this,k);'
                  'if(v==null||v===""){if(k==="cat"&&window.__CAT__)return window.__CAT__;'
                  'if(k==="marca"&&window.__MARCA__)return window.__MARCA__;}return v;};'
                  'history.replaceState=function(){};history.pushState=function(){};})();</script>')
        head_extra = (f'<link rel="canonical" href="{canonical}">'
                      f'<meta name="description" content="{esc(desc)}">'
                      f'<meta property="og:type" content="website">'
                      f'<meta property="og:title" content="{esc(titulo)}">'
                      f'<meta property="og:description" content="{esc(desc)}">'
                      f'<meta property="og:image" content="{esc(first_img)}">'
                      f'<meta property="og:url" content="{canonical}">'
                      f'<meta name="twitter:card" content="summary_large_image">')
        page = idx_html
        page = re.sub(r'\s*<link rel="canonical"[^>]*>', '', page)  # la pagina define su propia canonica
        page = page.replace('<meta charset="UTF-8">', '<meta charset="UTF-8">\n' + inject, 1)
        page = re.sub(r'<title>.*?</title>',
                      lambda m: f'<title>{esc(titulo)}</title>{head_extra}', page, count=1, flags=re.S)
        outdir = os.path.join(ROOT, kind, sg)
        os.makedirs(outdir, exist_ok=True)
        open(os.path.join(outdir, 'index.html'), 'w', encoding='utf-8').write(page)
        return canonical

    def build_ofertas_clone():
        # Clon del index que arranca en modo OFERTAS (productos con descuento) con URL limpia /ofertas/
        canonical = f"{SITE}/ofertas/"
        titulo = "Ofertas - Blinky MDQ"
        desc = ("Todas las ofertas y productos con descuento de Blinky MDQ, Mar del Plata. "
                "Envios a todo el pais y retiro en Punto Blinky.")[:160]
        inject = ('<base href="/">\n<script>window.__OFERTAS__=true;'
                  '(function(){var g=URLSearchParams.prototype.get;'
                  'URLSearchParams.prototype.get=function(k){var v=g.call(this,k);'
                  'if((v==null||v==="")&&k==="ofertas"&&window.__OFERTAS__)return "1";return v;};'
                  'history.replaceState=function(){};history.pushState=function(){};})();</script>')
        head_extra = (f'<link rel="canonical" href="{canonical}">'
                      f'<meta name="description" content="{esc(desc)}">'
                      f'<meta property="og:type" content="website">'
                      f'<meta property="og:title" content="{esc(titulo)}">'
                      f'<meta property="og:description" content="{esc(desc)}">'
                      f'<meta property="og:image" content="{SITE}/blinkysinfondo.png">'
                      f'<meta property="og:url" content="{canonical}">'
                      f'<meta name="twitter:card" content="summary_large_image">')
        page = idx_html
        page = re.sub(r'\s*<link rel="canonical"[^>]*>', '', page)  # la pagina define su propia canonica
        page = page.replace('<meta charset="UTF-8">', '<meta charset="UTF-8">\n' + inject, 1)
        page = re.sub(r'<title>.*?</title>',
                      lambda m: f'<title>{esc(titulo)}</title>{head_extra}', page, count=1, flags=re.S)
        outdir = os.path.join(ROOT, 'ofertas')
        if os.path.isdir(outdir):
            shutil.rmtree(outdir)
        os.makedirs(outdir, exist_ok=True)
        open(os.path.join(outdir, 'index.html'), 'w', encoding='utf-8').write(page)
        return canonical

    def build_perfumes_arabes(items):
        # Pagina /perfumes-arabes/: clon del index filtrado (categoria perfumes + marcas
        # arabes) con un texto fijo visible para Google y la lista de productos en HTML.
        canonical = f"{SITE}/perfumes-arabes/"
        titulo = "Perfumes Árabes Originales en Mar del Plata | Blinky MDQ"
        con_stock = [it for it in items if it['instock']]
        marcas_pres = {}
        for it in items:
            mk = it['marca'].title() if it['marca'].isupper() else it['marca']   # AFNAN -> Afnan
            marcas_pres.setdefault(mk, 0); marcas_pres[mk] += 1
        marcas_ord = sorted(marcas_pres, key=lambda k: -marcas_pres[k])
        lista_marcas = ', '.join(marcas_ord[:-1]) + (' y ' + marcas_ord[-1] if len(marcas_ord) > 1 else (marcas_ord[0] if marcas_ord else ''))
        desc = (f"Perfumes árabes originales en Mar del Plata: {', '.join(marcas_ord[:4])} y más. "
                f"Envíos a todo el país y retiro en Punto Blinky.")
        desc = _cortar(desc, 158)
        first_img = next((it['img'] for it in con_stock if it['img']), f"{SITE}/blinkysinfondo.png")
        inject = ('<base href="/">\n<script>window.__CAT__="perfumes";'
                  'window.__MARCAS__=' + json.dumps(MARCAS_ARABES) + ';'
                  'window.__TITULO_GRUPO__="Perfumes árabes";'
                  '(function(){var g=URLSearchParams.prototype.get;'
                  'URLSearchParams.prototype.get=function(k){var v=g.call(this,k);'
                  'if((v==null||v==="")&&k==="cat")return window.__CAT__;return v;};'
                  'history.replaceState=function(){};history.pushState=function(){};})();</script>')
        head_extra = (f'<link rel="canonical" href="{canonical}">'
                      f'<meta name="description" content="{esc(desc)}">'
                      f'<meta property="og:type" content="website">'
                      f'<meta property="og:title" content="{esc(titulo)}">'
                      f'<meta property="og:description" content="{esc(desc)}">'
                      f'<meta property="og:image" content="{esc(first_img)}">'
                      f'<meta property="og:url" content="{canonical}">'
                      f'<meta name="twitter:card" content="summary_large_image">')
        chips = ''.join(
            f'<a href="/marca/{slug(mk)}/" style="display:inline-block;margin:3px 4px 3px 0;padding:5px 12px;'
            f'border-radius:999px;background:#f3e8ff;color:#6d28d9;font-size:12px;font-weight:700;text-decoration:none;">'
            f'{esc(mk)}</a>' for mk in marcas_ord)
        intro = (
            '<section id="intro-arabes" style="margin:16px 16px 0;padding:18px 20px;background:#fff;'
            'border:1px solid #f1f5f9;border-radius:16px;">'
            '<h1 style="font-size:22px;font-weight:900;color:#0f172a;margin:0 0 8px;line-height:1.2;">'
            'Perfumes árabes originales en Mar del Plata</h1>'
            '<p style="font-size:14px;color:#475569;margin:0 0 10px;line-height:1.55;">'
            f'En Blinky MDQ tenés perfumes árabes originales de {esc(lista_marcas)}: fragancias intensas, '
            'de larga duración y a un precio mucho más accesible que las marcas de diseñador. '
            'Hacemos envíos a todo el país y podés retirar en Mar del Plata.</p>'
            f'<div>{chips}</div></section>')
        filas = ''.join(
            f'<li style="padding:3px 0;"><a href="/p/{it["fname"]}" style="color:#334155;text-decoration:none;">'
            f'{esc(it["nombre"])}</a>'
            + (f' <span style="color:#7c3aed;font-weight:700;">{it["precio"]}</span>' if it['instock'] and it['precio']
               else ' <span style="color:#94a3b8;">(sin stock)</span>')
            + '</li>'
            for it in sorted(items, key=lambda x: (not x['instock'], x['marca'], x['nombre'])))
        faq = (
            '<h2 style="font-size:17px;font-weight:900;color:#0f172a;margin:22px 0 8px;">Preguntas frecuentes</h2>'
            '<h3 style="font-size:14px;font-weight:800;color:#1e293b;margin:10px 0 2px;">¿Los perfumes árabes son originales?</h3>'
            '<p style="margin:0;">Sí. Todos los perfumes que vendemos son originales de cada marca.</p>'
            '<h3 style="font-size:14px;font-weight:800;color:#1e293b;margin:10px 0 2px;">¿Hacen envíos?</h3>'
            '<p style="margin:0;">Sí, enviamos a todo el país. Si estás en Mar del Plata, también podés retirar en Punto Blinky.</p>'
            '<h3 style="font-size:14px;font-weight:800;color:#1e293b;margin:10px 0 2px;">¿Qué marcas de perfumes árabes tienen?</h3>'
            f'<p style="margin:0;">Trabajamos {esc(lista_marcas)}. Hoy tenemos {len(con_stock)} perfumes árabes con stock.</p>')
        catalogo = (
            '<section id="catalogo-arabes" style="margin:0 16px 24px;padding:18px 20px;background:#fff;'
            'border:1px solid #f1f5f9;border-radius:16px;font-size:13px;color:#475569;line-height:1.5;">'
            '<h2 style="font-size:17px;font-weight:900;color:#0f172a;margin:0 0 8px;">Todos nuestros perfumes árabes</h2>'
            f'<ul style="list-style:none;margin:0;padding:0;columns:2 260px;column-gap:24px;">{filas}</ul>'
            f'{faq}</section>')
        page = idx_html
        page = re.sub(r'\s*<link rel="canonical"[^>]*>', '', page)
        page = page.replace('<meta charset="UTF-8">', '<meta charset="UTF-8">\n' + inject, 1)
        page = re.sub(r'<title>.*?</title>',
                      lambda m: f'<title>{esc(titulo)}</title>{head_extra}', page, count=1, flags=re.S)
        # el h1 oculto del index se reemplaza por el texto visible de esta pagina
        page = re.sub(r'<h1 class="sr-only">.*?</h1>', lambda m: intro, page, count=1, flags=re.S)
        page = page.replace('</main>', catalogo + '\n    </main>', 1)
        outdir = os.path.join(ROOT, 'perfumes-arabes')
        if os.path.isdir(outdir):
            shutil.rmtree(outdir)
        os.makedirs(outdir, exist_ok=True)
        open(os.path.join(outdir, 'index.html'), 'w', encoding='utf-8').write(page)
        return canonical

    if idx_html:
        if arabes:
            loc = build_perfumes_arabes(arabes)
            sm.append(f'  <url><loc>{loc}</loc><changefreq>daily</changefreq><priority>0.9</priority></url>')
        for sg, info in sorted(cats.items()):
            loc = build_index_clone('categoria', sg, info['name'], info['items'])
            sm.append(f'  <url><loc>{loc}</loc><changefreq>weekly</changefreq></url>')
        for sg, info in sorted(marcas.items()):
            loc = build_index_clone('marca', sg, info['name'], info['items'])
            sm.append(f'  <url><loc>{loc}</loc><changefreq>weekly</changefreq></url>')
        loc = build_ofertas_clone()
        sm.append(f'  <url><loc>{loc}</loc><changefreq>daily</changefreq><priority>0.8</priority></url>')
    else:
        print("   (aviso: no encontre index.html en la raiz; salteo categoria/marca/ofertas)")

    sm.append('</urlset>')
    open(os.path.join(ROOT, 'sitemap.xml'), 'w', encoding='utf-8').write('\n'.join(sm))
    open(os.path.join(ROOT, 'robots.txt'), 'w', encoding='utf-8').write(
        f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n")
    print(f"OK - {count} productos, {len(cats)} categorias, {len(marcas)} marcas")

if __name__ == '__main__':
    main()
