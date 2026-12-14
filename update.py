"""Actualiza videos.json leyendo los feeds RSS de las fuentes de sources.json.
Sin claves ni APIs: solo feeds públicos de YouTube y Vimeo.
Genera también report.json con cuántos vídeos aporta cada fuente."""
import json, re, time, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone

UA = {"User-Agent": "Mozilla/5.0 (dado-referencias; +https://github.com)", "Accept-Language": "en"}
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}

def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "replace")

def excluded(title, words):
    t = title.lower()
    return any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", t) for w in words)

def guess_tipo(title, default):
    t = title.lower()
    if re.search(r"music video|official video|videoclip|\(official|ft\.|feat\.", t):
        return "Videoclip"
    if re.search(r"fashion|ss\d\d|fw\d\d|aw\d\d|collection|campaign film", t):
        return "Fashion film"
    if re.search(r"short film|cortometraje|documentary|documental", t):
        return "Corto"
    return default

def discover(web):
    """Busca en la web de la productora sus enlaces a Vimeo y YouTube."""
    html = get(web)
    vimeo = youtube = None
    m = re.search(r"vimeo\.com/(?!video/|channels/staffpicks)([A-Za-z][\w\-]{2,})", html)
    if m and m.group(1).lower() not in {"user", "upgrade", "join", "log_in", "api", "about", "terms"}:
        vimeo = m.group(1)
    m = re.search(r"youtube\.com/(@[\w.\-]+|channel/UC[\w\-]{22}|c/[\w.\-]+|user/[\w.\-]+)", html)
    if m:
        youtube = m.group(1)
    return vimeo, youtube

def youtube_channel_id(ref):
    if ref.startswith("UC") and len(ref) == 24:
        return ref
    if ref.startswith("channel/"):
        return ref.split("/", 1)[1]
    html = get("https://www.youtube.com/" + ref)
    m = re.search(r"feeds/videos\.xml\?channel_id=(UC[\w\-]{22})", html) or \
        re.search(r'"(?:channelId|externalId)":"(UC[\w\-]{22})"', html)
    return m.group(1) if m else None

def read_youtube(ref, src, words):
    cid = youtube_channel_id(ref)
    if not cid:
        raise RuntimeError("no se encontró el ID del canal de YouTube " + ref)
    # UULF = vídeos del canal sin Shorts
    xml = get("https://www.youtube.com/feeds/videos.xml?playlist_id=UULF" + cid[2:])
    root = ET.fromstring(xml)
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
                    "source": src["name"], "tipo": guess_tipo(title, src.get("tipo", "Varios"))})
    return out

def read_vimeo(ref, src, words):
    xml = get(f"https://vimeo.com/{ref}/videos/rss")
    root = ET.fromstring(xml)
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
                    "source": src["name"], "tipo": guess_tipo(title, src.get("tipo", "Varios"))})
    return out

def main():
    cfg = json.load(open("sources.json", encoding="utf-8"))
    words = [w.lower() for w in cfg.get("excluir_palabras", [])]
    try:
        catalog = {v["id"]: v for v in json.load(open("videos.json", encoding="utf-8"))}
    except Exception:
        catalog = {}
    report = []
    for src in cfg["sources"]:
        entry = {"fuente": src["name"], "nuevos": 0, "total": 0, "canales": [], "errores": []}
        vimeo, youtube = src.get("vimeo"), src.get("youtube")
        if src.get("web") and not (vimeo and youtube):
            try:
                dv, dy = discover(src["web"])
                vimeo, youtube = vimeo or dv, youtube or dy
            except Exception as ex:
                entry["errores"].append(f"web: {ex}")
        found = []
        for kind, ref, fn in (("vimeo", vimeo, read_vimeo), ("youtube", youtube, read_youtube)):
            if not ref:
                continue
            entry["canales"].append(f"{kind}: {ref}")
            try:
                found += fn(ref, src, words)
            except Exception as ex:
                entry["errores"].append(f"{kind} {ref}: {ex}")
            time.sleep(1)
        if not vimeo and not youtube:
            entry["errores"].append("no se encontró canal de Vimeo ni de YouTube")
        for v in found:
            if v["id"] not in catalog:
                entry["nuevos"] += 1
            old = catalog.get(v["id"], {})
            v["added"] = old.get("added") or datetime.now(timezone.utc).strftime("%Y-%m-%d")
            catalog[v["id"]] = v
        entry["total"] = sum(1 for v in catalog.values() if v["source"] == src["name"])
        report.append(entry)
    videos = sorted(catalog.values(), key=lambda v: v.get("date") or "", reverse=True)
    json.dump(videos, open("videos.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({"actualizado": datetime.now(timezone.utc).isoformat(timespec="minutes"),
               "total_videos": len(videos), "fuentes": report},
              open("report.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(videos)} vídeos en el catálogo")
    for r in report:
        print(f"- {r['fuente']}: {r['total']} ({r['nuevos']} nuevos) {r['canales']} {r['errores']}")

if __name__ == "__main__":
    main()
