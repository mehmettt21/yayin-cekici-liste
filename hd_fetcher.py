#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hd_fetcher.py — hdfilmcehennemi.nl (TR dublajlı/altyazılı film sitesi) çıkarıcı.

Zincir (mum-plugins/Nuvio HDFilmCehennemi provider algoritmasının Python portu):
  1) Katalog: ana sayfa + kategori sayfalarından film linkleri (slug + başlık + poster)
  2) Film sayfası → iframe "video/embed" bağlantısı
  3) Embed sayfasındaki gizlenmiş JS → node ile değerlendirilir (sahte
     location=hdfilmcehennemi.mobi/video/embed/) → m3u8 ana linki çıkar
  4) Altyazı track'leri (tracks:[...]) toplanır

Çıktılar: cikti/hd.json + hd.m3u (+ kök) ve filmler.json/m3u'ya TR-dublaj
grubu olarak MERGE. Yayınlar AES-128 HLS (Referer: hdfilmcehennemi.mobi) —
tarayıcıda açılmazsa kart → "Sitenin Oynatıcısı" çipi (site sayfası iframe).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from html import unescape as _un
from urllib.request import Request, urlopen

KOK = "https://www.hdfilmcehennemi.nl"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")
BASLIKLAR = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "tr-TR,tr;q=0.9",
    "Referer": KOK + "/",
}
STREAM_BASLIKLAR = {"User-Agent": UA, "Referer": "https://hdfilmcehennemi.mobi/"}

KATALOG_SAYFA = [
    KOK + "/",
    KOK + "/imdb-7-puan-uzeri-filmler-2/",
    KOK + "/en-cok-yorumlananlar-2/",
]
KAPALI_SLUG = ("category", "yil", "imdb", "yorum", "begeni", "robotu",
               "apk", "iletisim", "dizi/", "tur/", "dil/", "serifilmlerim",
               "film-istek", "site-hakkinda", "terms", "hdfilmcehennemi")
LINK_RE = re.compile(
    r'<a[^>]+href="https://www\.hdfilmcehennemi\.nl/([^"/]+)/"[^>]*title="([^"]*)"',
    re.I)
EMBED_RE = [
    re.compile(r'data-src="([^"]*video/embed[^"]*)"', re.I),
    re.compile(r'<iframe[^>]+src="([^"]*video/embed[^"]*)"', re.I),
]
FILEVAR_RE = re.compile(r'sources:\s*\[\{\s*file:\s*([a-zA-Z0-9_$]+)', re.I)
TRACKS_RE = re.compile(r'tracks:\s*(\[[^\]]+\])', re.I)
CONTENTURL_RE = re.compile(r'"contentUrl"\s*:\s*"(https?://[^"]+)"', re.I)


def istek(url, sn=15, basliklar=None):
    req = Request(url, headers=basliklar or BASLIKLAR)
    with urlopen(req, timeout=sn) as r:
        return r.read().decode("utf-8", "replace")


def temizle(t):
    t = _un(t or "")
    t = re.sub(r"\s*-\s*Hdfilmcehennemi.*$", "", t, flags=re.I)
    return t.strip()


def katalog(log=print, limit=120):
    """Ana sayfa + kategoriler → [(slug, ad, poster)]."""
    gor, out = set(), []
    for sayfa in KATALOG_SAYFA:
        if len(out) >= limit:
            break
        try:
            html = istek(sayfa)
        except Exception as e:
            log("   ⚠ katalog sayfası açılamadı %s: %s" % (sayfa, e))
            continue
        for m in LINK_RE.finditer(html):
            slug, ad = m.group(1).strip("/"), temizle(m.group(2))
            if not slug or slug in gor:
                continue
            dusuk = slug.lower()
            if any(x in dusuk for x in KAPALI_SLUG):
                continue
            gor.add(slug)
            # poster: link çevresindeki ilk /images/ görseli
            pencere = html[max(0, m.start() - 300): m.end() + 700]
            pm = re.search(r'(https://www\.hdfilmcehennemi\.nl/images/[^"\s]+?\.(?:webp|jpg|jpeg|png))',
                           pencere)
            out.append((slug, ad or slug, pm.group(1) if pm else ""))
            if len(out) >= limit:
                break
        log("   … %s → toplam %d film" % (sayfa.rsplit("/", 2)[-2][:30], len(out)))
    return out


NODE_ONYUK = """
var _loc = { hostname: %(host)s, host: %(host)s, origin: %(origin)s,
  href: %(href)s, protocol: "https:", pathname: "/video/embed/" };
var window = { location: _loc };
var self = window, top = window, parent = window;
var location = _loc;
var document = { location: _loc, referrer: %(href)s };
var navigator = (typeof globalThis.navigator !== "undefined") ? globalThis.navigator : { userAgent: "Mozilla/5.0" };
"""


def js_degerlendir(script, hedef_var, embed_host):
    """Gizlenmiş embed JS'ini node ile sahte ortamda çalıştır → stream URL."""
    if not hedef_var:
        return None
    host = json.dumps(embed_host)
    origin = json.dumps("https://" + embed_host)
    kod = (NODE_ONYUK % {"host": host, "origin": origin, "href": origin + "/"}
           + script + "\n;return (typeof " + hedef_var +
           " !== 'undefined') ? " + hedef_var + " : null;")
    # node Function(...) gövdesi olarak sarmala
    tam = "try{ var f=new Function(" + json.dumps(kod) + ");" \
          "console.log(String(f()||''));}catch(e){console.log('')}"
    try:
        r = subprocess.run(["node", "-e", tam], capture_output=True,
                           text=True, timeout=20)
        cik = (r.stdout or "").strip()
        return cik if cik.startswith("http") else None
    except Exception:
        return None


def cozumle(slug, log=print):
    """Film sayfası → (m3u8_url, altyazilar[], sitede_url) veya None."""
    try:
        html = istek(KOK + "/" + slug + "/")
    except Exception as e:
        log("   ⚠ sayfa 404/hata %s: %s" % (slug, e))
        return None
    embed = None
    for rx in EMBED_RE:
        m = rx.search(html)
        if m:
            embed = m.group(1)
            break
    if not embed:
        return None
    if embed.startswith("//"):
        embed = "https:" + embed
    if embed.startswith("/"):
        embed = KOK + embed
    try:
        ehos = re.match(r"https?://([^/]+)/", embed).group(1)
    except Exception:
        ehos = "hdfilmcehennemi.mobi"
    ehtml = ""
    for deneme, eua in (("Mozilla/5.0", UA), ("boş UA", "Mozilla/5.0")):
        try:
            ehtml = istek(embed, basliklar={"User-Agent": eua, "Referer": KOK + "/"})
            if ehtml:
                break
        except Exception:
            continue
    if not ehtml:
        return None
    fv = FILEVAR_RE.search(ehtml)
    hedef = fv.group(1) if fv else None
    scripts = []
    for sm in re.finditer(r'<script\b([^>]*)>([\s\S]*?)</script>', ehtml, re.I):
        oz, govde = sm.group(1) or "", (sm.group(2) or "").strip()
        if not govde or re.search(r'\bsrc\s*=', oz, re.I):
            continue
        if "application/ld+json" in oz.lower():
            continue
        if "__CF$cv$params" in govde or "jwplayer(" in govde:
            continue
        scripts.append(govde)
    stream = None
    for sc in scripts:
        if "var " in sc and ("([" in sc or (hedef and hedef in sc)):
            stream = js_degerlendir(sc, hedef, ehos)
            if stream:
                break
    if not stream and scripts and hedef:
        stream = js_degerlendir("\n;\n".join(scripts), hedef, ehos)
    if not stream:
        cu = CONTENTURL_RE.search(ehtml)
        stream = cu.group(1) if cu else None
    altyazi = []
    tm = TRACKS_RE.search(ehtml)
    if tm:
        try:
            for t in json.loads(tm.group(1)):
                if t.get("file") and t.get("kind") == "captions":
                    altyazi.append({"ad": t.get("label") or "Altyazı",
                                    "url": t.get("file")})
        except Exception:
            pass
    if not stream:
        return None
    return {"url": stream, "altyazilar": altyazi, "embed": embed,
            "sayfa": KOK + "/" + slug + "/"}


def cek(ROOT, log=print, film_limit=120, cozum_limit=60):
    """Katalog + çözümleme → filmler.json'a TR-dublaj grubu olarak ekler.
    (hd.json/hd.m3u ayrı dosya.)"""
    t0 = time.time()
    kataloglar = katalog(log, film_limit)
    if not kataloglar:
        log("✗ hdfilmcehennemi: katalog boş (WAF engeli?)")
        return 0
    log("   → %d film bulundu; %d tanesi çözülecek…" % (
        len(kataloglar), min(cozum_limit, len(kataloglar))))
    kayit = []
    for i, (slug, ad, poster) in enumerate(kataloglar[:cozum_limit], 1):
        r = cozumle(slug, log)
        if not r:
            continue
        kayit.append({
            "ad": ad, "grup": "🎬 Filmler | HD Cehennemi | TR Dublaj",
            "tvg": "", "url": r["url"],
            "poster": poster, "yil": "", "kalite": "1080p",
            "diller": ["tr", "en"],
            "sunucular": [
                {"ad": "HD Cehennemi · TR Dublaj", "url": r["url"],
                 "kalite": "1080p", "diller": ["tr", "en"]},
                {"ad": "🎬 Sitenin Oynatıcısı", "url": r["sayfa"],
                 "kalite": "", "diller": []},
            ],
        })
        log("   ✔ %d/%d «%s» → m3u8 ✓" % (i, min(cozum_limit, len(kataloglar)), ad[:40]))
    # ── EMBED KATALOĞU MERGE (hd_embed.json — fetch_page harvest'ı; her turda korunur) ──
    def _norm_ad(s):
        return "".join(ch for ch in (s or "").lower() if ch.isalnum())
    embed_kayit = []
    try:
        ep = os.path.join(ROOT, "hd_embed.json")
        if os.path.exists(ep):
            with open(ep, encoding="utf-8") as f:
                gomulu = json.load(f).get("kanallar", [])
        else:
            gomulu = []
    except Exception:
        gomulu = []
    if gomulu:
        mevcut_ad = {_norm_ad(k.get("ad")) for k in kayit}
        mevcut_url = {k.get("url") for k in kayit}
        for k in gomulu:
            u = k.get("url", "")
            if not u or u in mevcut_url or _norm_ad(k.get("ad")) in mevcut_ad:
                continue  # m3u8 çözülmüşse direkt kayıt kazanır
            mevcut_ad.add(_norm_ad(k.get("ad")))
            mevcut_url.add(u)
            embed_kayit.append(k)
        if embed_kayit:
            log("   ➕ embed katalog: +%d film (hd_embed.json)" % len(embed_kayit))
    hd_tumu = kayit + embed_kayit
    if not kayit and not embed_kayit:
        log("✗ hdfilmcehennemi: çözümlenen film yok (embed değişmiş/WAF)")
        return 0
    # hd.json + hd.m3u yaz
    js = json.dumps({"olusturma": datetime.now().isoformat(timespec="seconds"),
                     "toplam": len(hd_tumu), "kanallar": hd_tumu},
                    ensure_ascii=False).encode("utf-8")
    sat = ["#EXTM3U"]
    for e in hd_tumu:
        sat.append('#EXTINF:-1 tvg-id="" tvg-name="%s" tvg-logo="%s" '
                   'group-title="%s",%s' % (e["ad"].replace('"', "'"),
                                            e["poster"], e["grup"], e["ad"]))
        sat.append(e["url"])
    m3u = ("\n".join(sat) + "\n").encode("utf-8")
    for base in (ROOT, os.path.join(ROOT, "cikti")):
        try:
            with open(os.path.join(base, "hd.json"), "wb") as f:
                f.write(js)
            with open(os.path.join(base, "hd.m3u"), "wb") as f:
                f.write(m3u)
        except Exception:
            pass
    # filmler.json + filmler.m3u'ya MERGE (TR grubu öne)
    try:
        fp = os.path.join(ROOT, "cikti", "filmler.json")
        fm = json.load(open(fp, encoding="utf-8"))
        eski = [k for k in fm.get("kanallar", [])
                if "HD Cehennemi" not in (k.get("grup") or "")]
        # diziler filmler.json'a sızmasın (tarihsel kirlilik guard'ı)
        eski = [k for k in eski if "Diziler" not in (k.get("grup") or "")]
        adlar = {k["url"] for k in hd_tumu}
        eski = [k for k in eski if k.get("url") not in adlar]
        birlesik = hd_tumu + eski
        fm["kanallar"] = birlesik
        fm["toplam"] = len(birlesik)
        fm["olusturma"] = datetime.now().isoformat(timespec="seconds")
        import vod_fetcher
        vod_fetcher.yaz_cikti(ROOT, birlesik, _dizileri_oku(ROOT))
        log("✔ filmler.json güncellendi: %d TR-dublaj + %d diğer = %d" % (
            len(hd_tumu), len(eski), len(birlesik)))
    except Exception as e:
        log("⚠ filmler.json merge atlandı: %s" % e)
    log("✔ hdfilmcehennemi: %d film (%.0f sn)" % (len(hd_tumu), time.time() - t0))
    return len(hd_tumu)


def _dizileri_oku(ROOT):
    ks = []
    try:
        ks = json.load(open(os.path.join(ROOT, "cikti", "diziler.json"),
                            encoding="utf-8")).get("kanallar", [])
    except Exception:
        ks = []
    # embed dizi kataloğu (hd_embed_dizi.json) — her turda korunur
    try:
        ed = json.load(open(os.path.join(ROOT, "hd_embed_dizi.json"),
                            encoding="utf-8")).get("kanallar", [])
    except Exception:
        ed = []
    urls = {str(k.get("url") or "").rstrip("/").lower() for k in ks}
    for k in ed:
        u = str(k.get("url") or "").rstrip("/").lower()
        if u and u not in urls:
            ks.append(k); urls.add(u)
    return ks


if __name__ == "__main__":
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ROOT = os.path.dirname(os.path.abspath(__file__))
    n = cek(ROOT, log=print)
    print("bitti —", n, "film")
