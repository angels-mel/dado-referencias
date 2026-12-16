"""Prueba (no toca el catálogo): lee desde los servidores de GitHub las páginas nuevas con el mismo código que update.py
y guarda probe.json con lo que ve cada una."""
import json, os, sys, tempfile, urllib.request
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import update as u

cfg = json.load(open(os.path.join(here, "sources.json"), encoding="utf-8"))
names = ("Creative Bloq", "Lemonado", "The Drum")
os.chdir(tempfile.mkdtemp())      # los artículos de prueba se escriben aquí, no en el repo
u.AOTW_STATE["catalogo"] = {}
res = {}
for src in cfg["sources"]:
    if not src["name"].startswith(names):
        continue
    s = {**src, "max": 3, "max_por_noche": 6, "max_paginas": 1}
    s.pop("sublistas", None)
    entry = {}
    # Lo que devuelve la lista, tal cual
    try:
        req = urllib.request.Request(src["web_lista"], headers=u.BROWSER)
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode("utf-8", "replace")
            entry["lista"] = {"estado": r.status, "tipo": r.headers.get("content-type"), "caracteres": len(body),
                              "titulo": u.re.sub(r"\s+", " ", (u.re.search(r"<title>(.*?)</title>", body, u.re.S) or [None, ""])[1])[:90],
                              "inicio": u.re.sub(r"\s+", " ", body[:200])}
    except Exception as ex:
        entry["lista"] = {"error": f"{getattr(ex, 'code', type(ex).__name__)} {str(ex)[:100]}"}
    try:
        items = u.read_web(src["web_lista"], s, [], False)
        entry["items"] = [{"id": i["id"], "tipo": i["platform"], "titulo": i["title"][:70], "fecha": i["date"]} for i in items]
    except Exception as ex:
        entry["items_error"] = str(ex)[:200]
    entry["diagnostico"] = u.WEB_DIAG.get(src["name"])
    res[src["name"]] = entry
    print(src["name"], json.dumps(entry, ensure_ascii=False)[:600])
# Anonymous Content y Academy Films (vídeos que solo están en su web)
for src in cfg["sources"]:
    if src["name"] in ("Anonymous Content", "Academy Films"):
        try:
            if src.get("web_vimeo"):
                items = u.read_web_vimeo(src["web_vimeo"], src, [], False)
                for it in items[:4]:
                    it["embebible"] = u.embeddable(it)
            else:
                items = u.read_academy(src["academy"], {**src, "max_directores": 4, "por_director": 1, "max_por_noche": 4}, [], False)
            res[src["name"]] = {"total": len(items), "items": [{"id": i["id"], "titulo": i["title"][:80], "video": i["vid"],
                                "embebible": i.get("embebible"), "h": i.get("h")} for i in items[:6]],
                                "diagnostico": u.WEB_DIAG.get(src["name"])}
        except Exception as ex:
            res[src["name"]] = {"error": str(ex)[:200], "diagnostico": u.WEB_DIAG.get(src["name"])}
        print(src["name"], json.dumps(res[src["name"]], ensure_ascii=False)[:500])
# The New Yorker: la lista de reproducción de documentales
for src in cfg["sources"]:
    if src["name"] == "The New Yorker Documentary":
        try:
            items = u.read_youtube(src["youtube"], src, [w.lower() for w in cfg.get("excluir_palabras", [])], False)
            res[src["name"]] = {"items": [{"id": i["id"], "titulo": i["title"][:70], "fecha": i["date"]} for i in items]}
        except Exception as ex:
            res[src["name"]] = {"error": str(ex)[:200]}
        print(src["name"], json.dumps(res[src["name"]], ensure_ascii=False)[:400])
json.dump(res, open(os.path.join(here, "probe.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
