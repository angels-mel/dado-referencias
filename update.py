"""Actualiza videos.json leyendo los feeds RSS de las fuentes de sources.json.
Sin claves ni APIs: solo feeds públicos de YouTube y Vimeo.
Genera también report.json con cuántos vídeos aporta cada fuente."""
import json, re, time, urllib.request, urllib.error, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

UA = {"User-Agent": "Mozilla/5.0 (dado-referencias; +https://github.com)", "Accept-Language": "en"}
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}

def get(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as ex:
            if ex.code in (429, 500, 502, 503, 504) and i < tries - 1:
                time.sleep(15 * (i + 1))
                continue
            raise

def excluded(title, words):
    t = title.lower()
    return any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", t) for w in words)

def guess_tipo(title, default):
    t = title.lower()
    if re.search(r"music video|official video|videoclip|\(official|ft\.|feat\.", t):
        return "Music video"
    if re.search(r"fashion|ss\d\d|fw\d\d|aw\d\d|collection|campaign film", t):
        return "Fashion film"
    if re.search(r"short film|cortometraje|documentary|documental", t):
        return "Short film"
    return default

BAD_VIMEO = {"user", "upgrade", "join", "log_in", "api", "about", "terms", "progressive_redirect",
             "external", "player", "embed", "video", "videos", "help", "features", "blog", "ondemand",
             "watch", "channels", "groups", "showcase", "album", "categories", "privacy", "cookie_policy"}

def discover(web):
    """Busca en la web de la productora sus enlaces a su perfil de Vimeo y YouTube."""
    html = ""
    for url in (web, web.replace("://", "://www.", 1) if "://www." not in web else web.replace("://www.", "://", 1)):
        try:
            html = get(url)
            break
        except Exception as ex:
            last = ex
    if not html:
        raise last
    vimeo = youtube = None
    for m in re.finditer(r"(?<![\w.])vimeo\.com/([A-Za-z][\w\-]{2,})(?![\w\-]*/\d)", html):
        if m.group(1).lower() not in BAD_VIMEO:
            vimeo = m.group(1)
            break
    m = re.search(r"youtube\.com/(@[\w.\-]+|channel/UC[\w\-]{22}|c/[\w.\-]+|user/[\w.\-]+)", html)
    if m:
        youtube = m.group(1)
    return vimeo, youtube

def slug_guesses(name):
    base = re.sub(r"[^a-z0-9]", "", name.lower().replace("&", "and").replace("ó", "o"))
    short = re.sub(r"(films|filmworks|pictures|content)$", "", base) or base
    out = []
    for b in (base, short):
        for suf in ("", "films", "tv", "productions", "prod"):
            if b + suf not in out:
                out.append(b + suf)
    return out[:6]

def _norm(t):
    t = t.lower().replace("&", " and ").replace("ó", "o").replace("é", "e").replace("á", "a")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", t)).strip()

def name_ok(feed_title, name):
    """El título del canal tiene que contener el nombre completo de la productora."""
    return _norm(name) in _norm(feed_title)

def youtube_channel_id(ref):
    if ref.startswith("UC") and len(ref) == 24:
        return ref
    if ref.startswith("channel/"):
        return ref.split("/", 1)[1]
    html = get("https://www.youtube.com/" + ref)
    m = re.search(r"feeds/videos\.xml\?channel_id=(UC[\w\-]{22})", html) or \
        re.search(r'"(?:channelId|externalId)":"(UC[\w\-]{22})"', html)
    return m.group(1) if m else None

def read_youtube(ref, src, words, check=False):
    if ref.startswith("PL"):
        # Lista de reproducción: el feed trae sus 15 vídeos más recientes
        xml = get("https://www.youtube.com/feeds/videos.xml?playlist_id=" + ref)
    else:
        cid = youtube_channel_id(ref)
        if not cid:
            raise RuntimeError("no se encontró el ID del canal de YouTube " + ref)
        # UULF = vídeos del canal sin Shorts
        xml = get("https://www.youtube.com/feeds/videos.xml?playlist_id=UULF" + cid[2:])
    root = ET.fromstring(xml)
    title_feed = root.findtext("a:title", default="", namespaces=NS) + " " + (root.findtext("a:author/a:name", default="", namespaces=NS) or "")
    if check and not name_ok(title_feed, src["name"]):
        raise RuntimeError("el canal no parece de " + src["name"] + ": " + title_feed.strip())
    out = []
    for e in root.findall("a:entry", NS):
        vid = e.findtext("yt:videoId", namespaces=NS)
        title = e.findtext("a:title", default="", namespaces=NS)
        if not vid or excluded(title, words):
            continue
        thumb = e.find("media:group/media:thumbnail", NS)
        stats = e.find("media:group/media:community/media:statistics", NS)
        out.append({"id": "yt:" + vid, "platform": "youtube", "vid": vid, "title": title,
                    "url": "https://www.youtube.com/watch?v=" + vid,
                    "thumb": thumb.get("url") if thumb is not None else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                    "views": int(stats.get("views", 0)) if stats is not None else None,
                    "date": (e.findtext("a:published", default="", namespaces=NS) or "")[:10],
                    "source": src["name"], "tipo": guess_tipo(title, src.get("tipo", "Mixed"))})
    return out

def read_vimeo(ref, src, words, check=False):
    xml = get(f"https://vimeo.com/{ref}/videos/rss")
    root = ET.fromstring(xml)
    ch = root.find("channel")
    title_feed = ch.findtext("title", default="") if ch is not None else ""
    if check and not name_ok(title_feed, src["name"]):
        raise RuntimeError("el canal no parece de " + src["name"] + ": " + title_feed.strip())
    out = []
    for it in root.iter("item"):
        title = it.findtext("title", default="")
        link = it.findtext("link", default="")
        m = re.search(r"vimeo\.com/(?:.*/)?(\d{5,})", link)
        if not m or excluded(title, words):
            continue
        vid = m.group(1)
        thumb = it.find("media:content/media:thumbnail", NS)
        if thumb is None:
            thumb = it.find(".//media:thumbnail", NS)
        date = it.findtext("pubDate", default="")
        try:
            date = datetime.strptime(date[:25].strip(), "%a, %d %b %Y %H:%M:%S").strftime("%Y-%m-%d")
        except Exception:
            date = ""
        out.append({"id": "vm:" + vid, "platform": "vimeo", "vid": vid, "title": title,
                    "url": "https://vimeo.com/" + vid,
                    "thumb": thumb.get("url") if thumb is not None else "",
                    "views": None, "date": date,
                    "source": src["name"], "tipo": guess_tipo(title, src.get("tipo", "Mixed"))})
    return out

DIAG = []
CODES = {}

def embeddable(v):
    """True si se puede incrustar, False si no existe o está bloqueado, None si no se sabe."""
    if v.get("platform") in ("image", "x", "mux", "mp4", "article", "slate"):
        return True
    if v.get("platform") == "vimeo":
        url = "https://vimeo.com/api/oembed.json?url=" + urllib.parse.quote("https://vimeo.com/" + v["vid"], safe="")
    else:
        url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote("https://www.youtube.com/watch?v=" + v["vid"], safe="")
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            if r.status != 200:
                return None
            data = json.loads(r.read().decode("utf-8", "replace") or "{}")
            code = data.get("domain_status_code")
            if code and code != 200:
                return False
        if v.get("platform") == "vimeo":
            # Vídeos ocultos ("unlisted"): el reproductor necesita su clave h=..., que viene en el oEmbed
            m = re.search(r"[?&]h=([0-9a-f]+)", data.get("html", ""))
            if m:
                v["h"] = m.group(1)
            # (No se abre el reproductor: Vimeo responde 401 a todo lo que viene de GitHub)
        return True
    except urllib.error.HTTPError as ex:
        return False if ex.code in (401, 403, 404) else None
    except Exception:
        return None

VID_RE = re.compile(r"(?:youtube(?:-nocookie)?\.com/(?:watch\?v=|embed/|shorts/)|youtu\.be/)([\w\-]{11})|player\.vimeo\.com/video/(\d{5,})|vimeo\.com/(\d{5,})")

def read_rss(url, src, words, check=False):
    """Lee el RSS de una web (blog, revista) y saca el primer vídeo de YouTube o Vimeo de cada artículo."""
    xml = get(url)
    # Lectura tolerante: muchas webs publican feeds con pequeños errores, así que no usamos un lector estricto
    items = re.findall(r"<item[\s>].*?</item>", xml, re.S)
    if not items:
        raise RuntimeError("la dirección no devuelve un feed con artículos")
    out = []
    for raw in items:
        blob = raw.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&#8217;", "’").replace("&#8211;", "–")
        mt = re.search(r"<title>(.*?)</title>", blob, re.S)
        title = re.sub(r"<!\[CDATA\[|\]\]>|<[^>]+>", "", mt.group(1) if mt else "").strip()
        mp = re.search(r"<pubDate>(.*?)</pubDate>", blob, re.S)
        it_date = mp.group(1).strip() if mp else ""
        m = VID_RE.search(blob)
        if not m or excluded(title, words):
            continue
        yt, vm1, vm2 = m.groups()
        try:
            date = datetime.strptime(it_date[:25].strip(), "%a, %d %b %Y %H:%M:%S").strftime("%Y-%m-%d")
        except Exception:
            date = ""
        if yt:
            out.append({"id": "yt:" + yt, "platform": "youtube", "vid": yt, "title": title,
                        "url": "https://www.youtube.com/watch?v=" + yt, "thumb": f"https://i.ytimg.com/vi/{yt}/hqdefault.jpg",
                        "views": None, "date": date, "source": src["name"], "tipo": guess_tipo(title, src.get("tipo", "Mixed"))})
        else:
            vid = vm1 or vm2
            out.append({"id": "vm:" + vid, "platform": "vimeo", "vid": vid, "title": title,
                        "url": "https://vimeo.com/" + vid, "thumb": "", "views": None, "date": date,
                        "source": src["name"], "tipo": guess_tipo(title, src.get("tipo", "Mixed"))})
    return out

# ---------- Ads of the World (colecciones) ----------
AOTW_MAX_POR_NOCHE = 90      # campañas nuevas que se abren como máximo en cada ejecución
AOTW_STATE = {"abiertas": 0, "catalogo": {}, "fallos": {}, "campanas_en_lista": 0, "skip": set()}
BROWSER = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.9"}

def get_html(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=BROWSER), timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as ex:
            if ex.code in (429, 500, 502, 503, 504) and i < tries - 1:
                time.sleep(20 * (i + 1))
                continue
            raise

def meta(html, prop):
    m = re.search(r'<meta[^>]+(?:property|name)=["\']' + re.escape(prop) + r'["\'][^>]+content=["\']([^"\']*)', html) \
        or re.search(r'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']' + re.escape(prop) + r'["\']', html)
    return unescape(m.group(1)).strip() if m else ""

def unescape(t):
    import html as _h
    return _h.unescape(t)

def aotw_details(html, slug):
    """Saca de una campaña de Ads of the World: sus imágenes (no las de campañas relacionadas),
    la descripción, los créditos y el medio."""
    imgs, related = [], 0
    for m in re.finditer(r"https://image\.adsoftheworld\.com/[a-z0-9]{20,}", html):
        u = m.group(0)
        before = html[:m.start()]
        a_open, a_close = before.rfind("<a "), before.rfind("</a>")
        if a_open > a_close:   # la imagen está dentro de un enlace: ¿a otra campaña?
            tag = html[a_open: html.find(">", a_open) + 1]
            if f"/campaigns/{slug}" not in tag:
                related += 1
                continue
        if u not in imgs:
            imgs.append(u)
    body = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    body = re.sub(r"(?i)<br\s*/?>|</(p|li|div|h\d|dt|dd|tr|section)>", "\n", body)
    lines = [re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", l))).strip() for l in body.split("\n")]
    lines = [l for l in lines if l]
    stops = ("Credits", "Categories", "Related", "More from", "Sign up for our newsletter")
    def section(name):
        if name not in lines:
            return []
        out = []
        for l in lines[lines.index(name) + 1:]:
            if l in stops or l == "Description" or re.match(r"This (professional|student) campaign", l):
                break
            out.append(l)
        return out
    desc = "\n\n".join(section("Description"))[:2500]
    credits = []
    for l in section("Credits"):
        if ": " in l and len(l) < 200:
            k, v = l.split(": ", 1)
            credits.append([k.strip(), v.strip()])
    mm = re.search(r"This ([A-Za-z &/]+?) medium campaign", re.sub(r"<[^>]+>", " ", html))
    return {"imgs": imgs[:12], "desc": desc, "credits": credits[:14], "medium": mm.group(1).strip() if mm else "", "_related": related}

def read_aotw(url, src, words, check=False):
    """Lee una colección de adsoftheworld.com: recorre sus páginas, abre cada campaña
    y se queda con su vídeo de YouTube/Vimeo o, si no tiene, con su imagen."""
    base = url.split("?")[0].rstrip("/")
    first = get_html(base)
    pages = [int(n) for n in re.findall(r"[?&]page=(\d+)", first)]
    last = max(pages) if pages else 1
    last = min(last, src.get("max_paginas", last))   # en listas enormes solo se leen las primeras páginas (lo más nuevo)
    links = []
    for p in range(1, last + 1):
        html = first if p == 1 else get_html(f"{base}?page={p}")
        for slug in re.findall(r'href=["\'](?:https://www\.adsoftheworld\.com)?/campaigns/([\w\-]+)["\']', html):
            if slug in ("new", "submit", "edit"):
                continue
            if slug not in links:
                links.append(slug)
        if p > 1:
            time.sleep(1.5)
    if not links:
        raise RuntimeError("la colección no muestra campañas (¿bloqueo de la web?)")
    AOTW_STATE["campanas_en_lista"] += len(links)
    AOTW_STATE["paginas"] = last
    # Las ya leídas con la versión actual no se vuelven a abrir (las antiguas se releen una vez para corregir título y fecha)
    # Ya leídas: las de la versión 3, y las de la 2 que no son imagen (las imágenes se releen por si tienen MP4 propio)
    known = {v.get("page") for v in AOTW_STATE["catalogo"].values() if v.get("page") and
             (v.get("leida") == 3 or (v.get("leida") == 2 and v.get("platform") != "image"))
             and not (v.get("platform") == "image" and "desc" not in v)}
    cap, opened, out, counted = src.get("max_por_noche", AOTW_MAX_POR_NOCHE), 0, [], 0
    # Fuentes que separan trabajo profesional y de estudiantes: cada una recuerda lo que no es suyo
    kind = "pro2" if src.get("solo_profesional") else "stu2" if src.get("solo_estudiante") else ""
    skipkey = (lambda sl: f"skip:{kind}:{sl}") if kind else (lambda sl: "skip:" + sl)
    for slug in links:
        page_url = "https://www.adsoftheworld.com/campaigns/" + slug
        if src.get("max") and counted >= src["max"]:
            break   # ya tenemos las N más recientes de la lista
        if skipkey(slug) in AOTW_STATE["skip"]:
            continue
        if page_url in known:
            counted += 1
            continue
        if opened >= cap:
            break
        if AOTW_STATE.get("bloqueos_seguidos", 0) >= 5:
            break   # la web nos está frenando: lo que falte se intenta la noche siguiente
        cache = AOTW_STATE.setdefault("html", {})
        if page_url in cache:          # ya abierta hoy por otra fuente: no se vuelve a pedir
            html = cache[page_url]
        else:
            opened += 1
            AOTW_STATE["abiertas"] += 1
            try:
                html = get_html(page_url)
                AOTW_STATE["bloqueos_seguidos"] = 0
                cache[page_url] = html
            except Exception as ex:
                k = str(getattr(ex, "code", type(ex).__name__))
                AOTW_STATE["fallos"][k] = AOTW_STATE["fallos"].get(k, 0) + 1
                if k in ("403", "429"):
                    AOTW_STATE["bloqueos_seguidos"] = AOTW_STATE.get("bloqueos_seguidos", 0) + 1
                continue
            finally:
                time.sleep(4)
        is_student = bool(re.search(r"This\s+student\s+campaign", re.sub(r"<[^>]+>", " ", html)))   # el texto lleva etiquetas entre medias
        if (kind == "pro" and is_student) or (kind == "stu" and not is_student):
            AOTW_STATE["skip"].add(skipkey(slug))   # no es de esta fuente: no se vuelve a abrir para ella
            continue
        raw_title = meta(html, "og:title") or (re.search(r"<title>(.*?)</title>", html, re.S) or [None, ""])[1]
        title = re.split(r"\s*[•|]\s*Ads of the World", unescape(raw_title))[0].strip() or slug.replace("-", " ")
        if title.lower().startswith(("login", "sign in", "register")):
            continue
        if excluded(title, words):
            continue
        date = ""
        md = re.search(r"was published (?:in [^.,<]*? )?(?:on |in )([A-Z][a-z]+)(?: (\d{1,2}))?, (\d{4})", html)
        if md:
            try:
                date = datetime.strptime(f"{md.group(1)} {md.group(2) or '01'} {md.group(3)}", "%B %d %Y").strftime("%Y-%m-%d")
            except ValueError:
                date = ""
        m = VID_RE.search(html)
        common = {"title": title, "views": None, "date": date, "source": src["name"], "page": page_url, "leida": 3}
        if kind:
            common["clase"] = kind
        mp4 = re.search(r"https://video\.adsoftheworld\.com/[\w\-/]+\.mp4", html)
        if m:
            counted += 1
            yt, vm1, vm2 = m.groups()
            if yt:
                out.append({**common, "id": "yt:" + yt, "platform": "youtube", "vid": yt,
                            "url": "https://www.youtube.com/watch?v=" + yt, "thumb": f"https://i.ytimg.com/vi/{yt}/hqdefault.jpg",
                            "tipo": guess_tipo(title, "Ad")})
            else:
                vid = vm1 or vm2
                out.append({**common, "id": "vm:" + vid, "platform": "vimeo", "vid": vid,
                            "url": "https://vimeo.com/" + vid, "thumb": "", "tipo": guess_tipo(title, "Ad")})
        elif mp4:
            counted += 1
            # Vídeo alojado en la propia web de Ads of the World
            AOTW_STATE["catalogo"].pop("img:" + slug, None)
            img = meta(html, "og:image")
            out.append({**common, "id": "mp4:" + slug, "platform": "mp4", "vid": mp4.group(0),
                        "url": page_url, "thumb": img, "tipo": guess_tipo(title, "Ad")})
        elif src.get("imagenes", True):
            det = aotw_details(html, slug)
            if not AOTW_STATE.get("muestra"):
                AOTW_STATE["muestra"] = {"campana": slug, "imagenes": len(det["imgs"]), "relacionadas_descartadas": det["_related"],
                                         "descripcion_caracteres": len(det["desc"]), "creditos": len(det["credits"]), "medio": det["medium"]}
            img = det["imgs"][0] if det["imgs"] else meta(html, "og:image")
            if img:
                counted += 1
                out.append({**common, "id": "img:" + slug, "platform": "image", "vid": slug,
                            "url": page_url, "thumb": img, "img": img, "imgs": det["imgs"] or [img],
                            "desc": det["desc"], "credits": det["credits"], "medium": det["medium"] or "Print",
                            "tipo": src.get("tipo", "Print / OOH")})
            else:
                AOTW_STATE["skip"].add(skipkey(slug))
    return out

# ---------- Lowkey (vídeos de producto) ----------
LOWKEY_MAX_POR_NOCHE = 150
LOWKEY_STATE = {"abiertas": 0}

def x_post_exists(post_id):
    """oEmbed oficial de X: 200 si el post existe, 404 si no. None si no se puede saber."""
    url = "https://publish.twitter.com/oembed?omit_script=1&url=" + urllib.parse.quote(f"https://twitter.com/i/status/{post_id}", safe="")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=BROWSER), timeout=20) as r:
            return r.status == 200
    except urllib.error.HTTPError as ex:
        return False if ex.code in (403, 404) else None
    except Exception:
        return None

def read_lowkey(url, src, words, check=False):
    """Lee lowkey.so: abre cada página de vídeo y usa el post de X si existe;
    si no, el vídeo de su reproductor (Mux)."""
    home = get_html(url)
    route = r'(?:https:\\?/\\?/lowkey\.so)?\\?/([a-z0-9][\w\-]*)\\?/([a-z0-9][\w\-]*)'
    texts = [home]
    try:
        texts.append(get_html(url.rstrip("/") + "/sitemap.xml"))
    except Exception:
        pass
    paths = []
    skip = {"_next", "static", "api", "images", "fonts", "cdn-cgi", "examples", "blog", "collections", "categories"}
    for t in texts:
        # enlaces normales, rutas dentro de los datos de la página (\"href\":\"/marca/video\") y el sitemap (<loc>)
        for a, b in re.findall(r'(?:href=["\']|\\?"href\\?"\s*:\s*\\?"|<loc>)' + route, t):
            p = f"{a}/{b}"
            if a not in skip and p not in paths:
                paths.append(p)
    if not paths:
        i = home.find("image.mux.com")
        around = re.sub(r"\s+", " ", home[max(0, i - 1500): i + 500]) if i >= 0 else "sin image.mux.com"
        raise RuntimeError(f"la portada no muestra vídeos ({len(home)} bytes). Alrededor de la primera miniatura: {around}")
    known = {v.get("page") for v in AOTW_STATE["catalogo"].values() if v.get("page") and v.get("leida") == 2}
    out = []
    for p in paths:
        page_url = "https://lowkey.so/" + p
        if page_url in known:
            continue
        if LOWKEY_STATE["abiertas"] >= LOWKEY_MAX_POR_NOCHE:
            break
        LOWKEY_STATE["abiertas"] += 1
        try:
            html = get_html(page_url)
        except Exception:
            continue
        finally:
            time.sleep(1.5)
        mux = re.search(r"image\.mux\.com/([A-Za-z0-9]{20,})", html)
        if not mux:
            continue
        raw_title = meta(html, "og:title") or (re.search(r"<title>(.*?)</title>", html, re.S) or [None, ""])[1]
        title = re.split(r"\s*[|•—–]\s*Lowkey\b", unescape(raw_title))[0].strip() or p.split("/")[1].replace("-", " ")
        if excluded(title, words):
            continue
        brand = p.split("/")[0]
        mux_id = mux.group(1)
        thumb = f"https://image.mux.com/{mux_id}/thumbnail.webp?time=5&width=1280"
        common = {"title": title, "views": None, "date": "", "source": src["name"], "page": page_url, "leida": 2,
                  "brand": brand, "thumb": thumb, "mux": mux_id, "tipo": src.get("tipo", "Product video")}
        xm = re.search(r'https://(?:x|twitter)\.com/(\w+)/status/(\d+)', html)
        ok = x_post_exists(xm.group(2)) if xm else False
        if xm:
            time.sleep(1)
        if xm and ok is not False:
            out.append({**common, "id": "x:" + xm.group(2), "platform": "x", "vid": xm.group(2),
                        "url": f"https://x.com/{xm.group(1)}/status/{xm.group(2)}"})
        else:
            out.append({**common, "id": "mux:" + mux_id, "platform": "mux", "vid": mux_id, "url": page_url})
    return out

# ---------- Artículos de blog (se leen enteros dentro del dado) ----------
ARTICULOS_DESDE = "2026-01-01"   # nada anterior a esta fecha
ARTICULOS_MAX = 30               # como mucho los 30 más recientes de cada categoría
ARTICULOS_MAX_PAGINAS = 5        # páginas del feed (10 artículos cada una) que se leen como mucho

def read_articles(url, src, words, check=False):
    """Lee el feed de una categoría de blog (WordPress), página a página como el botón "Load more",
    y guarda cada artículo completo, con sus imágenes y vídeos, en articles/<id>.json."""
    import os
    # En WordPress la página de una categoría no siempre tiene feed propio: se prueban varias direcciones
    base = url.rstrip("/")
    site, slug_cat = base.rsplit("/", 1)
    feed, tried = None, []
    cands = [src["feed"]] if src.get("feed") else [f"{site}/category/{slug_cat}/feed/", f"{base}/feed/", f"{site}/feed/?category_name={slug_cat}"]
    for cand in cands:
        try:
            txt = get(cand)
        except Exception as ex:
            tried.append(f"{cand} → {getattr(ex, 'code', type(ex).__name__)}")
            continue
        if re.search(r"<item[\s>]", txt):
            feed = cand
            break
        tried.append(f"{cand} → sin artículos ({re.sub(r'\s+', ' ', txt[:120])})")
    if not feed:
        raise RuntimeError("ningún feed con artículos: " + " | ".join(tried))
    os.makedirs("articles", exist_ok=True)
    desde = src.get("desde", ARTICULOS_DESDE)
    mx = src.get("max", ARTICULOS_MAX)
    max_pag = src.get("max_paginas", ARTICULOS_MAX_PAGINAS)
    completar_cap = 40
    known = {v.get("page") for v in AOTW_STATE["catalogo"].values() if v.get("source") == src["name"]}
    total = len(known)
    out = []
    for p in range(1, max_pag + 1):
        try:
            sep = "&" if "?" in feed else "?"
            xml = get(feed if p == 1 else f"{feed}{sep}paged={p}")
        except urllib.error.HTTPError as ex:
            if p > 1 and ex.code == 404:
                break   # no hay más páginas
            raise
        items = re.findall(r"<item[\s>].*?</item>", xml, re.S)
        if not items:
            if p == 1:
                raise RuntimeError("la categoría no tiene feed con artículos")
            break
        new_here, oldest = 0, "9999"
        for raw in items:
            def tag(name):
                m = re.search(rf"<{name}>(.*?)</{name}>", raw, re.S)
                return re.sub(r"^\s*<!\[CDATA\[|\]\]>\s*$", "", m.group(1).strip()) if m else ""
            title = unescape(re.sub(r"<[^>]+>", "", tag("title"))).strip()
            link = tag("link").strip()
            try:
                date = datetime.strptime(tag("pubDate")[:25].strip(), "%a, %d %b %Y %H:%M:%S").strftime("%Y-%m-%d")
            except Exception:
                date = ""
            if date:
                oldest = min(oldest, date)
            if date and date < desde:
                continue
            if not title or not link or link in known or excluded(title, words):
                continue
            html = tag("content:encoded") or tag("dc:content") or tag("description")
            if src.get("completar") and len(re.sub(r"<[^>]+>", "", html)) < 1500:
                # El feed solo trae un extracto: se abre la página y se coge el artículo entero
                if completar_cap <= 0:
                    continue   # hoy no caben más páginas: este artículo se guarda otra noche, entero
                completar_cap -= 1
                try:
                    full = extract_article(get_html(link))
                    if full and len(re.sub(r"<[^>]+>", "", full)) > len(re.sub(r"<[^>]+>", "", html)):
                        html = full
                except Exception:
                    continue
                time.sleep(2)
            slug = re.sub(r"[^\w\-]", "", link.rstrip("/").split("/")[-1])[:80] or str(abs(hash(link)))
            img = re.search(r'<img[^>]+src="([^"]+)"', html)
            json.dump({"title": title, "link": link, "date": date, "html": html},
                      open(f"articles/{slug}.json", "w", encoding="utf-8"), ensure_ascii=False)
            out.append({"id": "art:" + slug, "platform": "article", "vid": f"articles/{slug}.json", "title": title,
                        "url": link, "page": link, "thumb": img.group(1) if img else "", "views": None,
                        "date": date, "source": src["name"], "tipo": src.get("tipo", "Article")})
            known.add(link)
            new_here += 1
            total += 1
        # Paramos cuando ya tenemos lo de este año y al menos 50, o cuando una página no trae nada nuevo
        if new_here == 0 and (p > 1 or total >= mx):
            break
        if oldest < desde or total >= mx:
            break
        time.sleep(1.5)
    return out

# ---------- Páginas web sin feed (Creative Bloq, The Drum, Lemonado, Famous Campaigns…) ----------
WEB_DIAG = {}

def balanced(html, m):
    tag = re.match(r"<(\w+)", m.group(0)).group(1)
    depth = 0
    for t in re.finditer(rf"<{tag}\b|</{tag}>", html[m.start():], re.I):
        depth += 1 if t.group(0)[1] != "/" else -1
        if depth == 0:
            return html[m.start(): m.start() + t.end()]
    return html[m.start():]

def clean_for_reader(html):
    html = re.sub(r"(?is)<!--.*?-->", "", html)
    html = re.sub(r"(?is)<(script|style|noscript|form|nav|aside|footer|button|svg|template)\b[^>]*>.*?</\1>", "", html)
    def lazy(m):
        tag = m.group(0)
        real = re.search(r'\sdata-(?:lazy-)?(?:src|original)=["\']([^"\']+)["\']', tag)
        if real:
            tag = re.sub(r'\ssrc=["\'][^"\']*["\']', "", tag, count=1)
            tag = re.sub(r"^<(img|iframe)", lambda mm: f'<{mm.group(1)} src="{real.group(1)}"', tag, count=1)
        return tag
    html = re.sub(r"(?is)<(?:img|iframe)\b[^>]*>", lazy, html)
    # Vídeos de YouTube que la web carga con un "facade" (Creative Bloq): se convierten en un iframe normal
    while True:
        m = re.search(r'<div\b[^>]*class="[^"]*youtube-video[^"]*"[^>]*>', html)
        if not m:
            break
        block = balanced(html, m)
        vid = re.search(r'data-yt-video-token="([\w\-]{11})"', block)
        html = html.replace(block, f'<iframe src="https://www.youtube.com/embed/{vid.group(1)}"></iframe>' if vid else "", 1)
    return html

BODY_RE = re.compile(r'<(?:div|section|article)\b[^>]*(?:id|class)="(?:[^"]*(?:article-body|entry-content|post-content|article__body|body-content|post__content|article-content)[^"]*|entry)"[^>]*>', re.I)

def extract_article(html):
    for pat in (BODY_RE, re.compile(r"<article\b[^>]*>", re.I), re.compile(r"<main\b[^>]*>", re.I)):
        m = pat.search(html)
        if m:
            body = clean_for_reader(balanced(html, m))
            if len(re.sub(r"<[^>]+>", "", body).strip()) > 200:
                return body
    return ""

def page_date(html):
    for pat in (r'article:published_time["\'][^>]+content=["\']([\d\-]{10})', r'content=["\']([\d\-]{10})[^"\']*["\'][^>]+article:published_time',
                r'"datePublished"\s*:\s*"([\d\-]{10})', r'<time[^>]+datetime=["\']([\d\-]{10})'):
        m = re.search(pat, html)
        if m:
            return m.group(1)
    return ""

def clean_title(t):
    t = unescape(t).strip()
    t = re.sub(r"\s*[|•–-]\s*(The Drum|Creative Bloq|Famous Campaigns|Lemonado)[^|]*$", "", t, flags=re.I)
    t = re.sub(r"\s+campaign:\s*every channel.*$", "", t, flags=re.I)
    return re.sub(r"^Ad of the Day:\s*", "", t, flags=re.I).strip()

def read_web(url, src, words, check=False):
    """Lee páginas sin feed: de una lista saca los enlaces (los más nuevos primero), abre cada artículo y lo guarda
    como artículo, o como vídeo de YouTube/Vimeo si lo trae (modo 'video': 'solo', 'si_hay' o 'no')."""
    import os
    from urllib.parse import urljoin
    diag = WEB_DIAG.setdefault(src["name"], {"en_lista": 0, "abiertas": 0, "fallos": {}, "sin_texto": 0, "con_video": 0, "sin_video_descartadas": 0})
    mode = src.get("video", "no")
    os.makedirs("articles", exist_ok=True)
    links = []
    if src.get("enlaces"):
        pat = re.compile(src["enlaces"])
        for p in range(1, src.get("max_paginas", 3) + 1):
            page = url if p == 1 else (src["paginacion"].format(base=url.rstrip("/"), n=p) if src.get("paginacion") else None)
            if not page:
                break
            try:
                html = get_html(page)
            except Exception as ex:
                if p == 1:
                    raise
                break
            before = len(links)
            if p == 1:
                diag["muestra_pagina"] = {"caracteres": len(html), "titulo": re.sub(r"\s+", " ", (re.search(r"<title>(.*?)</title>", html, re.S) or [None, ""])[1])[:80],
                                          "enlaces_news": len(re.findall(r"/news/", html))}
            if src.get("enlace_clase"):
                hrefs = []
                for tg in re.findall(r"<a\b[^>]*>", html):
                    cl = re.search(r'class=["\']([^"\']*)["\']', tg)
                    hr = re.search(r'href=["\']([^"\']+)["\']', tg)
                    if cl and hr and src["enlace_clase"] in cl.group(1).split():
                        hrefs.append(hr.group(1))
            else:
                hrefs = [m.group(1) for m in re.finditer(r'href=["\']([^"\']+)["\']', html)]
            for h in hrefs:
                u = urljoin(page, unescape(h)).split("#")[0].split("?")[0]
                if pat.fullmatch(u) and u not in links:
                    links.append(u)
            if len(links) == before:
                break
            if src.get("max") and len(links) >= src["max"] * 2:
                break
            time.sleep(src.get("pausa", 1.5))
        # Listas secundarias (p. ej. los informes semanales de Lemonado), solo las de los últimos días que interesan
        if src.get("sublistas") and links:
            sub_pat = re.compile(src["sublistas"])
            lim = (datetime.now(timezone.utc).date() - timedelta(days=src.get("dias_max", 90) + 7)).isoformat()
            try:
                first_html = get_html(url)
            except Exception:
                first_html = ""
            subs = []
            for m in re.finditer(r'href=["\']([^"\']+)["\']', first_html):
                u = urljoin(url, unescape(m.group(1))).split("#")[0].split("?")[0]
                d = re.search(r"\d{4}-\d{2}-\d{2}", u)
                if sub_pat.fullmatch(u) and u not in subs and (not d or d.group(0) >= lim):
                    subs.append(u)
            diag["sublistas"] = len(subs)
            for sub in subs:
                try:
                    sh = get_html(sub)
                except Exception:
                    continue
                for m in re.finditer(r'href=["\']([^"\']+)["\']', sh):
                    u = urljoin(sub, unescape(m.group(1))).split("#")[0].split("?")[0]
                    if pat.fullmatch(u) and u not in links:
                        links.append(u)
                time.sleep(1.5)
        if not links:
            raise RuntimeError("la lista no muestra enlaces de artículos (¿bloqueo o cambio de la web?)")
    else:
        links = [url]
    diag["en_lista"] = len(links)
    known = {v.get("page") for v in AOTW_STATE["catalogo"].values() if v.get("source") == src["name"]}
    cap, opened, out, counted = src.get("max_por_noche", 40), 0, [], 0
    tag = re.sub(r"\W+", "", src["name"])[:12].lower()
    for link in links:
        slug = re.sub(r"[^\w\-]", "", link.rstrip("/").split("/")[-1])[:80]
        if src.get("max") and counted >= src["max"]:
            break
        if f"skip:{tag}:{slug}" in AOTW_STATE["skip"]:
            continue
        if link in known:
            counted += 1
            continue
        if opened >= cap:
            break
        opened += 1
        diag["abiertas"] += 1
        try:
            html = get_html(link)
        except Exception as ex:
            k = str(getattr(ex, "code", type(ex).__name__))
            diag["fallos"][k] = diag["fallos"].get(k, 0) + 1
            continue
        finally:
            time.sleep(src.get("pausa", 2))
        title = clean_title(meta(html, "og:title") or (re.search(r"<title>(.*?)</title>", html, re.S) or [None, ""])[1])
        if not title or excluded(title, words):
            continue
        date = page_date(html)
        if src.get("requiere_fecha") and not date:
            AOTW_STATE["skip"].add(f"skip:{tag}:{slug}")   # página sin fecha (guía o recopilatorio): no es una campaña
            diag["sin_fecha_descartadas"] = diag.get("sin_fecha_descartadas", 0) + 1
            continue
        if date and date < src.get("desde", ""):
            AOTW_STATE["skip"].add(f"skip:{tag}:{slug}")
            continue
        body = extract_article(html)
        ids = None
        if mode != "no":
            # El vídeo principal: el de la imagen de la ficha (JSON-LD) y, si no, el primero que aparezca (iframe o marcador de vídeo)
            ld = re.search(r'"image"\s*:\s*"https://i\.ytimg\.com/vi/([\w\-]{11})', html)
            if ld:
                ids = (ld.group(1), None, None)
            else:
                mm = VID_RE.search(html if mode == "solo" else (body or html))
                ids = mm.groups() if mm else None
        common = {"title": title, "views": None, "date": date, "source": src["name"], "page": link, "url": link, "via_lista": True}
        if ids:
            diag["con_video"] += 1
            counted += 1
            yt, vm1, vm2 = ids
            if yt:
                out.append({**common, "id": "yt:" + yt, "platform": "youtube", "vid": yt, "thumb": f"https://i.ytimg.com/vi/{yt}/hqdefault.jpg",
                            "tipo": guess_tipo(title, src.get("tipo", "Ad"))})
            else:
                vid = vm1 or vm2
                out.append({**common, "id": "vm:" + vid, "platform": "vimeo", "vid": vid, "thumb": "", "url": "https://vimeo.com/" + vid,
                            "tipo": guess_tipo(title, src.get("tipo", "Ad"))})
            continue
        if mode == "solo":
            diag["sin_video_descartadas"] += 1
            AOTW_STATE["skip"].add(f"skip:{tag}:{slug}")
            continue
        if not body:
            diag["sin_texto"] += 1
            continue
        img = re.search(r'<img[^>]+src="([^"]+)"', body)
        counted += 1
        json.dump({"title": title, "link": link, "date": date, "html": body},
                  open(f"articles/{slug}.json", "w", encoding="utf-8"), ensure_ascii=False)
        out.append({**common, "id": "art:" + slug, "platform": "article", "vid": f"articles/{slug}.json",
                    "thumb": img.group(1) if img else meta(html, "og:image"), "tipo": src.get("tipo", "Article")})
    return out

# ---------- Productoras que publican sus vídeos solo en su web ----------
def read_web_vimeo(url, src, words, check=False):
    """Anonymous Content: lee los vídeos de Vimeo que muestra su portada, con la marca, el título y el director escritos al lado."""
    html = unescape(get_html(url))
    out, seen = [], set()
    matches = list(re.finditer(r"player\.vimeo\.com/video/(\d+)(?:\?h=([0-9a-f]+))?", html))
    for i, m in enumerate(matches):
        vid = m.group(1)
        if vid in seen:
            continue
        seen.add(vid)
        end = matches[i + 1].start() if i + 1 < len(matches) else m.end() + 3000
        start = html.find(">", m.end()) + 1     # el texto empieza después de la etiqueta del vídeo
        segs = [re.sub(r"\s+", " ", t).strip() for t in re.split(r"<[^>]+>", html[start: min(end, start + 3000)])]
        segs = [t for t in segs if t and '="' not in t and not t.startswith(('"', ">")) and len(t) < 120]
        parts, director = [], ""
        for t in segs[:3]:      # título, subtítulo y director van justo después del vídeo
            if re.match(r"directed by", t, re.I):
                director = re.sub(r"(?i)^directed by:?\s*", "", t).strip()
                break
            parts.append(t)
        title = " — ".join(parts[:2]) or "Anonymous Content"
        if director:
            title += f" · Dir. {director}"
        if excluded(title, words):
            continue
        it = {"id": "vm:" + vid, "platform": "vimeo", "vid": vid, "title": title, "url": "https://vimeo.com/" + vid,
              "page": url, "thumb": "", "views": None, "date": "", "source": src["name"], "tipo": guess_tipo(title, src.get("tipo", "Ad"))}
        if m.group(2):
            it["h"] = m.group(2)
        out.append(it)
    if not out:
        raise RuntimeError("la portada no muestra vídeos de Vimeo (¿cambio de la web?)")
    return out

def read_academy(url, src, words, check=False):
    """Academy Films: de cada director, sus N proyectos más recientes; cada proyecto se reproduce con el reproductor de Slate."""
    from urllib.parse import urljoin
    diag = WEB_DIAG.setdefault(src["name"], {"directores": 0, "abiertas": 0, "fallos": {}, "sin_video": 0})
    home = get_html(url)
    base = "https://www.academyfilms.com"
    dirs = []
    for m in re.finditer(r'href="/([a-z0-9][\w\-]*)"', home):
        sl = m.group(1)
        if sl not in dirs and sl not in ("pages", "portfolio", "us", "music-video-directors"):
            dirs.append(sl)
    known = {v.get("page"): v for v in AOTW_STATE["catalogo"].values() if v.get("source") == src["name"]}
    out, opened, cap, n = [], 0, src.get("max_por_noche", 40), src.get("por_director", 2)
    for d in dirs[:src.get("max_directores", 999)]:
        try:
            dh = get_html(f"{base}/{d}")
        except Exception as ex:
            k = str(getattr(ex, "code", type(ex).__name__)); diag["fallos"][k] = diag["fallos"].get(k, 0) + 1
            continue
        finally:
            time.sleep(1.5)
        dname = re.sub(r"\s*-\s*Academy Films.*$", "", unescape((re.search(r"<title>(.*?)</title>", dh, re.S) or [None, d])[1])).strip()
        projs = []
        for m in re.finditer(r'href="/portfolio/([\w\-]+)"', dh):
            if m.group(1) not in projs:
                projs.append(m.group(1))
        if not projs:
            continue   # fotógrafos y páginas sin proyectos
        diag["directores"] += 1
        for p in projs[:n]:
            page = f"{base}/portfolio/{p}"
            if page in known:
                out.append(dict(known[page]))   # sigue entre los más recientes: se conserva
                continue
            if f"skip:academy:{p}" in AOTW_STATE["skip"] or opened >= cap:
                continue
            opened += 1
            diag["abiertas"] += 1
            try:
                ph = get_html(page)
                time.sleep(1.5)
                title = re.sub(r"\s+", " ", meta(ph, "og:title")).strip() or p.replace("-", " ")
                emb = re.search(r'<a[^>]+href="([^"]+)"[^>]*class="embed"|<a[^>]+class="embed"[^>]*href="([^"]+)"', ph)
                if not emb:
                    diag["sin_video"] += 1
                    AOTW_STATE["skip"].add(f"skip:academy:{p}")
                    continue
                link = emb.group(1) or emb.group(2)
                full = f"{title} · Dir. {dname}" if dname else title
                common = {"title": full, "views": None, "date": "", "source": src["name"], "page": page, "url": page,
                          "tipo": guess_tipo(title, src.get("tipo", "Ad"))}
                ids = VID_RE.search(link)
                if ids:
                    yt, vm1, vm2 = ids.groups()
                    if yt:
                        out.append({**common, "id": "yt:" + yt, "platform": "youtube", "vid": yt, "thumb": f"https://i.ytimg.com/vi/{yt}/hqdefault.jpg"})
                    else:
                        out.append({**common, "id": "vm:" + (vm1 or vm2), "platform": "vimeo", "vid": vm1 or vm2, "thumb": ""})
                    continue
                sh = get_html(link)          # enlace corto (shots.re / slt.re) → página del vídeo en Slate
                time.sleep(1.5)
                wid = re.search(r'"urlWorkId"\s*:\s*(\d+)', sh)
                if not wid:
                    diag["sin_video"] += 1
                    AOTW_STATE["skip"].add(f"skip:academy:{p}")
                    continue
                out.append({**common, "id": "slate:" + wid.group(1), "platform": "slate",
                            "vid": f"https://academy.slateapp.com/embed/clip/{wid.group(1)}",
                            "thumb": meta(sh, "og:image") or meta(ph, "og:image") or meta(ph, "twitter:image")})
            except Exception as ex:
                k = str(getattr(ex, "code", type(ex).__name__)); diag["fallos"][k] = diag["fallos"].get(k, 0) + 1
    if not out:
        raise RuntimeError("no se encontraron proyectos con vídeo (¿cambio de la web?)")
    return out

def main():
    cfg = json.load(open("sources.json", encoding="utf-8"))
    words = [w.lower() for w in cfg.get("excluir_palabras", [])]
    blocked = {b.lower() for b in cfg.get("bloquear", [])}
    try:
        catalog = {v["id"]: v for v in json.load(open("videos.json", encoding="utf-8"))}
    except Exception:
        catalog = {}
    for k in [k for k, v in catalog.items() if v.get("page", "").endswith("/campaigns/new") or v.get("title", "").startswith("Login")
              or "lowkey.so/examples/" in v.get("page", "")]:
        del catalog[k]
    AOTW_STATE["catalogo"] = catalog
    try:
        dead = set(json.load(open("descartados.json", encoding="utf-8")))
    except Exception:
        dead = set()
    # Las marcas antiguas de "esto no es de esta fuente" (pro/stu) se hicieron con un fallo y se descartan
    AOTW_STATE["skip"] = {d for d in dead if d.startswith("skip:") and not d.startswith(("skip:pro:", "skip:stu:"))}
    dead = {d for d in dead if not d.startswith(("skip:pro:", "skip:stu:"))}
    # Creative Bloq: lo guardado desde los feeds (que no filtran por tema) se quita; ahora se lee de sus listas
    for k in [k for k, v in catalog.items() if v.get("source", "").startswith("Creative Bloq") and not v.get("via_lista")]:
        del catalog[k]
    # Lemonado: las guías guardadas como campañas (sin fecha) se quitan; su campaña real se vuelve a leer
    for k in [k for k, v in catalog.items() if v.get("source", "").startswith("Lemonado") and not v.get("date")]:
        del catalog[k]
    # Print volvió a ser una sola fuente: lo guardado con los nombres "(professional)" / "(student)" pasa a ella
    for v in catalog.values():
        if v.get("source", "").startswith("Ads of the World — Print ("):
            v["source"] = "Ads of the World — Print"
            v.pop("clase", None)
    # Vídeos sueltos descartados a mano en sources.json ("vm:123456", "yt:abcDEF")
    dead |= set(cfg.get("bloquear_videos", []))
    report = []
    new_ids = set()
    # Revisión completa (¿siguen disponibles?) solo una vez por semana; a diario solo se revisan los nuevos
    try:
        last_full = json.load(open("report.json", encoding="utf-8")).get("ultima_revision_completa", "")
    except Exception:
        last_full = ""
    today = datetime.now(timezone.utc).date()
    try:
        full_check = (today - datetime.strptime(last_full, "%Y-%m-%d").date()).days >= 7
    except ValueError:
        full_check = True
    for src in cfg["sources"]:
        entry = {"fuente": src["name"], "nuevos": 0, "total": 0, "canales": [], "errores": []}
        vimeo, youtube = src.get("vimeo"), src.get("youtube")
        disc_v = disc_y = None
        if src.get("web") and not (vimeo and youtube):
            try:
                disc_v, disc_y = discover(src["web"])
            except Exception as ex:
                entry["errores"].append(f"web: {ex}")
        found = []
        sources_to_try = [("vimeo", read_vimeo, vimeo, disc_v), ("youtube", read_youtube, youtube, disc_y)]
        if src.get("rss"):
            sources_to_try = [("rss", read_rss, src["rss"], None)] + ([s for s in sources_to_try if s[2]])
        if src.get("aotw"):
            sources_to_try = [("aotw", read_aotw, src["aotw"], None)]
        if src.get("lowkey"):
            sources_to_try = [("lowkey", read_lowkey, src["lowkey"], None)]
        if src.get("articulos"):
            sources_to_try = [("articulos", read_articles, src["articulos"], None)]
        if src.get("web_lista"):
            sources_to_try = [("web", read_web, src["web_lista"], None)]
        if src.get("web_vimeo"):
            sources_to_try = [("webvimeo", read_web_vimeo, src["web_vimeo"], None)]
        if src.get("academy"):
            sources_to_try = [("academy", read_academy, src["academy"], None)]
        for kind, fn, explicit, disc in sources_to_try:
            # Orden de prueba: canal indicado a mano, el encontrado en su web y, si no, nombres probables.
            cands = []
            if explicit:
                cands.append((explicit, False))
            if disc:
                cands.append((disc, True))
            # En YouTube no se adivinan nombres: cualquiera puede tener @mjz o @stinkfilms
            if not explicit and kind == "vimeo" and not src.get("rss") and not src.get("aotw") and not src.get("lowkey") and not src.get("articulos") and not src.get("web_lista") and not src.get("web_vimeo") and not src.get("academy"):
                for g in slug_guesses(src["name"]):
                    cands.append((g if kind == "vimeo" else "@" + g, True))
            for ref, check in cands:
                if f"{kind}:{ref}".lower() in blocked:
                    continue
                try:
                    items = fn(ref, src, words, check)
                    req = [w.lower() for w in src.get("requiere", [])]
                    if req:
                        items = [it for it in items if any(w in it["title"].lower() for w in req)]
                    for it in items:
                        it["channel"] = f"{kind}:{ref}"
                    found += items
                    entry["canales"].append(f"{kind}: {ref}")
                    break
                except Exception as ex:
                    if not check:
                        entry["errores"].append(f"{kind} {ref}: {ex}")
                finally:
                    time.sleep(1.5)
        if not entry["canales"]:
            entry["errores"].append("no se encontró canal de Vimeo ni de YouTube")
        # Quita siempre los vídeos de canales bloqueados, aunque hoy no se encuentre otro canal
        for vid_id in [k for k, v in catalog.items() if (v.get("channel") or "").lower() in blocked]:
            del catalog[vid_id]
        # Un canal que hoy falla (p. ej. YouTube 503) no borra sus vídeos: solo se quitan los bloqueados
        found = [v for v in found if v["id"] not in dead]
        if src.get("solo_actuales") and entry["canales"]:
            # Solo lo que la web muestra hoy: lo que ya no aparece sale del catálogo
            now = {v["id"] for v in found}
            for k in [k for k, v in catalog.items() if v.get("source") == src["name"] and k not in now]:
                del catalog[k]
        for v in found:
            prev = catalog.get(v["id"])
            if prev and v.get("platform") == "article" and prev.get("source") != v["source"] and prev.get("source") in {r["fuente"] for r in report}:
                continue   # el mismo artículo ya lo tiene otra fuente de esta ejecución: no se duplica ni se le quita
            if v["id"] not in catalog:
                entry["nuevos"] += 1
                new_ids.add(v["id"])
            old = catalog.get(v["id"], {})
            v["added"] = old.get("added") or datetime.now(timezone.utc).strftime("%Y-%m-%d")
            catalog[v["id"]] = v
        entry["total"] = sum(1 for v in catalog.values() if v["source"] == src["name"])
        if src["name"] in WEB_DIAG:
            entry["diagnostico"] = WEB_DIAG[src["name"]]
        report.append(entry)
    # Quita vídeos borrados, privados o que no se pueden incrustar (comprobación oEmbed, sin clave)
    removed = 0
    player_fails = []
    for vid_id, v in list(catalog.items()):
        if vid_id in dead:
            del catalog[vid_id]
            continue
        if not full_check and vid_id not in new_ids:
            continue
        ok = embeddable(v)
        if ok is False:
            del catalog[vid_id]
            dead.add(vid_id)
            removed += 1
        elif ok == "player":
            player_fails.append(vid_id)
        time.sleep(0.2)
    # Freno de seguridad: si fallan muchos a la vez, es Vimeo bloqueando a GitHub, no vídeos rotos
    vimeo_total = sum(1 for v in catalog.values() if v.get("platform") == "vimeo")
    if len(player_fails) <= max(5, vimeo_total // 10):
        for vid_id in player_fails:
            catalog.pop(vid_id, None)
            dead.add(vid_id)
            removed += 1
        brake = False
    else:
        brake = True
        print(f"{len(player_fails)} vídeos de Vimeo no abrieron: parece un bloqueo temporal, no se retira ninguno")
    print(f"{removed} vídeos retirados por no poder reproducirse")
    for entry in report:
        entry["total"] = sum(1 for v in catalog.values() if v.get("source") == entry["fuente"])
    names = {x["name"] for x in cfg["sources"]}
    catalog = {k: v for k, v in catalog.items() if v.get("source") in names}
    # Fuentes con límite ("max"): solo las N más recientes
    for src in cfg["sources"]:
        if src.get("max"):
            keys = sorted([k for k, v in catalog.items() if v.get("source") == src["name"]],
                          key=lambda k: catalog[k].get("date") or "", reverse=True)
            for k in keys[src["max"]:]:
                del catalog[k]
    # Fuentes con "dias_max": solo lo de los últimos N días (fecha de la página o, si no tiene, la de cuando se añadió)
    for src in cfg["sources"]:
        if src.get("dias_max"):
            lim = (today - timedelta(days=src["dias_max"])).isoformat()
            for k in [k for k, v in catalog.items() if v.get("source") == src["name"] and (v.get("date") or v.get("added") or "9999") < lim]:
                del catalog[k]
    # Artículos: solo los más recientes de cada fuente, y se borran los ficheros que ya no se usan
    import os
    lim_src = {x["name"]: (x.get("max", ARTICULOS_MAX if x.get("articulos") else 10**6),
                           x.get("desde", ARTICULOS_DESDE if x.get("articulos") else "")) for x in cfg["sources"]}
    by_src = {}
    for k, v in catalog.items():
        if v.get("platform") == "article":
            by_src.setdefault(v["source"], []).append(k)
    for name, keys in by_src.items():
        # Se guardan los N más recientes (desde la fecha de la fuente); si no llegan nuevos, no se borra ninguno
        mx, desde = lim_src.get(name, (ARTICULOS_MAX, ARTICULOS_DESDE))
        keys.sort(key=lambda k: catalog[k].get("date") or "", reverse=True)
        for i, k in enumerate(keys):
            d = catalog[k].get("date") or ""
            if i >= mx or (d and d < desde):
                del catalog[k]
    if os.path.isdir("articles"):
        keep = {v["vid"] for v in catalog.values() if v.get("platform") == "article"}
        for f in os.listdir("articles"):
            if not f.startswith(".") and f"articles/{f}" not in keep:
                os.remove(os.path.join("articles", f))
    videos = sorted(catalog.values(), key=lambda v: v.get("date") or "", reverse=True)
    json.dump(videos, open("videos.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    dead |= AOTW_STATE["skip"]
    json.dump(sorted(dead), open("descartados.json", "w", encoding="utf-8"), indent=0)
    json.dump({"actualizado": datetime.now(timezone.utc).isoformat(timespec="minutes"),
               "total_videos": len(videos), "retirados_no_reproducibles": removed,
               "revision_completa_hoy": full_check,
               "aotw_diagnostico": {"paginas": AOTW_STATE.get("paginas"), "campanas_en_lista": AOTW_STATE["campanas_en_lista"],
                                    "abiertas": AOTW_STATE["abiertas"], "fallos_al_abrir": AOTW_STATE["fallos"],
                                    "muestra_grafica": AOTW_STATE.get("muestra")},
               "ultima_revision_completa": today.isoformat() if full_check else last_full,
               "vimeo_que_no_abren": len(player_fails), "freno_de_seguridad": brake, "muestras_vimeo": DIAG, "codigos_reproductor_vimeo": {str(k): n for k, n in CODES.items()}, "fuentes": report},
              open("report.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(videos)} vídeos en el catálogo")
    for r in report:
        print(f"- {r['fuente']}: {r['total']} ({r['nuevos']} nuevos) {r['canales']} {r['errores']}")

if __name__ == "__main__":
    main()
