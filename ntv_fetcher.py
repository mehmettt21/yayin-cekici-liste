#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ntv_fetcher.py — ntv.cx (NTVSTREAM) kanal kataloğunu çeker.

ntv.cx tamamen tarayıcı-içi yüklenen bir SPA olduğundan klasik tarama 0 kanal
döndürür. Bu modül sitenin kendi API'sini kullanır:
  GET /api/get-channels?limit=100&offset=..&q=   → kanal kataloğu (1300+)
  GET /api/channel-embed?server=..&id=..&name=.. → kanalın oynatıcı bağlantısı
  GET /api/get-watch-streams?server=..&match=..  → direkt m3u8 (müsaitse)

Üretir:
  ntv.m3u   → tüm ntv.cx kanalları (grup: ntv.cx | NTVSTREAM | <server>)
  ntv.json  → {kanallar:[{ad,grup,tvg,url}]}  (Pages "📡 NTV" modu okur)

Not: stream çözücü (get-watch-streams) anlık "upstream_busy" verdiğinde
kanal bağlantısı ntv.cx'in KENDİ oynatıcı sayfası (embed) olarak yazılır —
web sayfasında "▶ Tarayıcıda dene" ile açılır; resolver düzeldiğinde
sonraki turlar kanal URL'lerini otomatik m3u8'e yükseltir.
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from urllib.parse import quote
from urllib.request import Request, urlopen

TABAN = "https://ntv.cx"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120"


def istek(yol, sn=15):
    req = Request(TABAN + yol, headers={
        "User-Agent": UA, "Accept": "application/json",
        "Referer": TABAN + "/channels", "X-Requested-With": "XMLHttpRequest"})
    with urlopen(req, timeout=sn) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def tum_kanallari_cek(log=print):
    kanallar, offset, limit = [], 0, 100
    while True:
        d = istek("/api/get-channels?limit=%d&offset=%d" % (limit, offset))
        if not d.get("success"):
            break
        part = d.get("channels") or []
        kanallar += part
        log("   … ntv.cx katalog: %d kanal (toplam bildirilen: %s)" % (
            len(kanallar), d.get("total")))
        if not d.get("has_more") or not part:
            break
        offset += limit
        if len(kanallar) >= 5000:
            break
    return kanallar


BUSY = {"hata": 0, "kilitli": False}


def kanal_baglantisi(c):
    """Kanal için en iyi bağlantı: m3u8 (çözülürse) → embed → player.
    Resolver 'upstream_busy' verirse 3 denemeden sonra devre kesilir ve
    bu turda sadece embed ucu kullanılır (rate-limit dostu)."""
    server = c.get("server") or "dlhd"
    cid = quote(str(c.get("channel_id") or ""))
    ad = quote(str(c.get("channel_name") or ""))
    kod = quote(str(c.get("channel_code") or "us"))
    if not BUSY["kilitli"]:
        try:
            d = istek("/api/get-watch-streams?server=%s&match=%s&source=0" % (server, cid), sn=6)
            if d.get("success"):
                BUSY["hata"] = 0
                for k in ("url", "stream", "streamUrl"):
                    if isinstance(d.get(k), str) and d[k].startswith("http"):
                        return d[k]
                sts = d.get("streams")
                if isinstance(sts, list) and sts:
                    u = (sts[0] or {}).get("url")
                    if isinstance(u, str) and u.startswith("http"):
                        return u
            elif d.get("upstream_busy"):
                BUSY["hata"] += 1
                if BUSY["hata"] >= 3:
                    BUSY["kilitli"] = True
        except Exception:
            pass
    try:
        d = istek("/api/channel-embed?server=%s&id=%s&name=%s&code=%s" % (
            server, cid, ad, kod), sn=8)
        if d.get("success") and isinstance(d.get("embedUrl"), str):
            return TABAN + d["embedUrl"]
    except Exception:
        pass
    cu = c.get("channel_url")
    return cu if isinstance(cu, str) and cu.startswith("http") else None

def eski_url_oku(ROOT):
    """Mevcut ntv.json'dan ad→url haritası (yeniden çözmemek için)."""
    for base in (ROOT, os.path.join(ROOT, "cikti")):
        try:
            with open(os.path.join(base, "ntv.json"), encoding="utf-8") as f:
                ks = json.load(f).get("kanallar", [])
            return {k["ad"]: k["url"] for k in ks if k.get("ad") and k.get("url")}
        except Exception:
            continue
    return {}


def cek(log=print, max_workers=16, ROOT=None):
    """ntv.cx kanal listesini çeker → (entries, rapor) döndürür.
    Önbellek: önceki ntv.json'daki ad→url eşlemeleri anında kullanılır;
    sadece eksik kanallar çözülür (rate-limit + hız için şart)."""
    t0 = time.time()
    kanallar = tum_kanallari_cek(log)
    if not kanallar:
        return [], [{"site": "https://ntv.cx", "yontem": "NTVSTREAM API", "kanal": 0}]
    cache = eski_url_oku(ROOT) if ROOT else {}
    cozilecek = len([c for c in kanallar
                     if str(c.get("channel_name") or "") not in cache])
    log("   → %d kanal alındı (%d önbellekten hazır); %d çözülecek…" % (
        len(kanallar), len(cache), cozilecek))
    gorulen, out = set(), []

    def isi(c):
        ad = str(c.get("channel_name") or "Kanal")
        if ad in cache:
            return c, cache[ad]
        try:
            return c, kanal_baglantisi(c)
        except Exception:
            return c, None

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for i, (c, url) in enumerate(ex.map(isi, kanallar), 1):
            if i % 200 == 0:
                log("   … %d/%d bağlantı" % (i, len(kanallar)))
            if not url or url in gorulen:
                continue
            gorulen.add(url)
            ad = str(c.get("channel_name") or "Kanal").replace('"', "'")
            grp = "ntv.cx | NTVSTREAM | %s" % (c.get("server") or "dlhd")
            out.append({"name": ad, "group": grp, "tvg": "", "url": url})
    rapor = [{"site": "https://ntv.cx", "yontem": "NTVSTREAM API (embed)",
              "kanal": len(out)}]
    log("   ✔ ntv.cx: %d kanal hazir (%.0f sn)" % (len(out), time.time() - t0))
    return out, rapor

def yaz_cikti(ROOT, ent):
    """ntv.m3u + ntv.json üretir (repo köküne / cikti klasörüne)."""
    satir = ["#EXTM3U"]
    for e in ent:
        satir.append('#EXTINF:-1 tvg-id="%s" tvg-name="%s" tvg-logo="" '
                     'group-title="%s",%s' % (e["tvg"], e["name"].replace('"', "'"),
                                              e["group"], e["name"]))
        satir.append(e["url"])
    m3u = ("\n".join(satir) + "\n").encode("utf-8")
    js = json.dumps({"olusturma": datetime.now().isoformat(timespec="seconds"),
                     "toplam": len(ent),
                     "kanallar": [{"ad": e["name"], "grup": e["group"],
                                   "tvg": e["tvg"], "url": e["url"]} for e in ent]},
                    ensure_ascii=False).encode("utf-8")
    for base in (ROOT, os.path.join(ROOT, "cikti")):
        try:
            with open(os.path.join(base, "ntv.m3u"), "wb") as f:
                f.write(m3u)
            with open(os.path.join(base, "ntv.json"), "wb") as f:
                f.write(js)
        except Exception:
            pass
    return m3u, js


if __name__ == "__main__":
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ROOT = os.path.dirname(os.path.abspath(__file__))
    ent, rapor = cek()
    yaz_cikti(ROOT, ent)
    print("✔ ntv.m3u + ntv.json yazildi —", len(ent), "kanal")
