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
    # TAM ARŞİV YÜZEYLERİ — bot her turda hepsini tarar (WAF yüzeyi tek tek dener)
    KOK + "/",                                          # son eklenenler
    KOK + "/category/film-izle-2/",                     # tüm filmler arşivi
    KOK + "/yil/2026-filmleri-izle/",
    KOK + "/yil/2025-filmleri-izle-3/",
    KOK + "/yil/2024-filmleri-izle-2/",
    KOK + "/yil/2023-filmleri-izle-2/",
    KOK + "/imdb-7-puan-uzeri-filmler-4/",
    KOK + "/en-cok-yorumlananlar-4/",
    KOK + "/en-cok-begenilen-filmleri-izle-5/",
    KOK + "/tur/aksiyon-filmleri-izleyin-9/",
    KOK + "/tur/dram-filmlerini-izle-4/",
    KOK + "/tur/gerilim-filmlerini-izle-5/",
    KOK + "/tur/korku-filmlerini-izle-12/",
    KOK + "/tur/macera-filmlerini-izleyin-6/",
    KOK + "/tur/fantastik-filmlerini-izleyin-10/",
    KOK + "/tur/animasyon-filmlerini-izleyin-5/",
    KOK + "/tur/aile-filmleri-izleyin-11/",
    KOK + "/tur/suc-filmleri-izle-3/",
    KOK + "/tur/science-fiction/",
]
KAPALI_SLUG = ("category", "yil", "imdb", "yorum", "begeni", "robotu",
               "apk", "iletisim", "dizi/", "tur/", "dil/", "serifilmlerim",
               "film-istek", "site-hakkinda", "terms", "hdfilmcehennemi")
LINK_RE = re.compile(
    r'<a[^>]+href="https://www\.hdfilmcehennemi\.nl/([^"/]+)/"[^>]*title="([^"]*)"(.*?)</a>',
    re.I | re.S)
DIZI_LINK_RE = re.compile(
    r'<a[^>]+href="https://www\.hdfilmcehennemi\.nl/dizi/([^"/]+)/"[^>]*title="([^"]*)"(.*?)</a>',
    re.I | re.S)
EMBED_RE = [
    re.compile(r'data-src="([^"]*video/embed[^"]*)"', re.I),
    re.compile(r'<iframe[^>]+src="([^"]*video/embed[^"]*)"', re.I),
]
FILEVAR_RE = re.compile(r'sources:\s*\[\{\s*file:\s*([a-zA-Z0-9_$]+)', re.I)
TRACKS_RE = re.compile(r'tracks:\s*(\[[^\]]+\])', re.I)
CONTENTURL_RE = re.compile(r'"contentUrl"\s*:\s*"(https?://[^"]+)"', re.I)


def istek(url, sn=15, basliklar=None):
    """Direkt istek; WAF engelinde proxy-hop zinciri (allorigins → codetabs).
    Bot-check/boş yanıtlar boyut-guard'ı ile elenir."""
    try:
        req = Request(url, headers=basliklar or BASLIKLAR)
        with urlopen(req, timeout=sn) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:
        pass
    from urllib.parse import quote
    for hop in ("https://api.allorigins.win/raw?url=",
                "https://api.codetabs.com/v1/proxy?quest="):
        try:
            req = Request(hop + quote(url, safe=""), headers={"User-Agent": UA})
            with urlopen(req, timeout=sn + 10) as r:
                icerik = r.read().decode("utf-8", "replace")
            if len(icerik) > 3000:
                return icerik
        except Exception:
            continue
    raise Exception("direkt + 2 hop başarısız (WAF)")


def temizle(t):
    t = _un(t or "")
    t = re.sub(r"\s*-\s*Hdfilmcehennemi.*$", "", t, flags=re.I)
    return t.strip()


def _etiket_uygun(blok):
    """TR-Dublaj kuralı: yalnız 'Dublaj *' (Dublaj & Altyazılı / Türkçe Dublaj)
    ve 'Yerli' etiketliler; 'Türkçe Altyazılı'-yalnız, 'Yabancı Dizi' ve
    etiketsiz kayıtlar elenir. blok = kartın kendi <a>…</a> içeriği."""
    if "Yabancı Dizi" in blok:
        return False
    return ("Dublaj" in blok) or ("Yerli" in blok)


def katalog(log=print, limit=400):
    """Tüm arşiv yüzeyleri → ([(slug, ad, poster)…film], [(slug, ad, poster)…dizi]).
    Kart-başına tam <a>…</a> bloğu parse edilir (etiket/poster komşu-kart sızmaz);
    etiket filtresi: yalnız Dublaj/Yerli (TR-dublaj kuralı)."""
    gor, diz_gor = set(), set()
    film_out, dizi_out = [], []
    arka_arka_hata = 0
    for sayfa in KATALOG_SAYFA:
        if len(film_out) >= limit:
            break
        try:
            html = istek(sayfa)
            arka_arka_hata = 0
        except Exception as e:
            arka_arka_hata += 1
            log("   ⚠ katalog sayfası açılamadı %s: %s" % (sayfa.rsplit("/", 2)[-2][:34], e))
            if arka_arka_hata >= 4:
                log("   ⛔ %d yüzey üst üste engellendi — WAF kapalı; kalan yüzeyler atlanıyor" % arka_arka_hata)
                break
            continue
        for m in LINK_RE.finditer(html):
            slug, ad, blok = m.group(1).strip("/"), temizle(m.group(2)), m.group(3) or ""
            if not slug or slug in gor:
                continue
            dusuk = slug.lower()
            if any(x in dusuk for x in KAPALI_SLUG):
                continue
            gor.add(slug)
            if not _etiket_uygun(blok):
                continue
            pm = re.search(r'(https://www\.hdfilmcehennemi\.nl/images/[^"\s]+?\.(?:webp|jpg|jpeg|png))',
                           blok)
            film_out.append((slug, ad or slug, pm.group(1) if pm else ""))
            if len(film_out) >= limit:
                break
        # dublajlı diziler (ayrı akış — site-sayfası embed olarak eklenir)
        for m in DIZI_LINK_RE.finditer(html):
            slug, ad, blok = m.group(1).strip("/"), temizle(m.group(2)), m.group(3) or ""
            if not slug or slug in diz_gor:
                continue
            diz_gor.add(slug)
            if not _etiket_uygun(blok):
                continue
            pm = re.search(r'(https://www\.hdfilmcehennemi\.nl/images/[^"\s]+?\.(?:webp|jpg|jpeg|png))',
                           blok)
            dizi_out.append((slug, ad or slug, pm.group(1) if pm else ""))
        log("   … %s → film %d / dizi %d" % (sayfa.rsplit("/", 2)[-2][:34], len(film_out), len(dizi_out)))
    return film_out, dizi_out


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


def cek(ROOT, log=print, film_limit=400, cozum_limit=120):
    """TAM ARŞİV taraması: m3u8 çözümlenenler + KEŞFEDİLEN HER ŞEY kalıcı katalog.
    Dublaj/Yerli etiketli her keşif hd_embed.json'a (film) / hd_embed_dizi.json'a
    (dizi) kalıcı yazılır — sonraki turlarda WAF/limit ne olursa olsun kayıp olmaz.
    m3u8 çözümü saatlik turlarla kademeli yükselir; m3u8-direkt her zaman kazanır.
    (hd.json/hd.m3u ayrı dosya; filmler.json'a MERGE.)"""
    t0 = time.time()

    def _norm_ad(s):
        return "".join(ch for ch in (s or "").lower() if ch.isalnum())

    GRUP_F = "🎬 VOD Filmler | HD Cehennemi Web | TR Dublaj"
    filmler_bulunan, diziler_bulunan = katalog(log, film_limit)
    if not filmler_bulunan and not diziler_bulunan:
        log("✗ hdfilmcehennemi: katalog boş (WAF engeli?) — embed katalog korunur")
        return 0
    log("   → %d film + %d dizi keşfedildi; %d tanesi m3u8'e çözülecek…" % (
        len(filmler_bulunan), len(diziler_bulunan),
        min(cozum_limit, len(filmler_bulunan))))

    kayit = []
    for i, (slug, ad, poster) in enumerate(filmler_bulunan[:cozum_limit], 1):
        r = cozumle(slug, log)
        if not r:
            continue
        kayit.append({
            "ad": ad, "grup": GRUP_F, "tvg": "", "url": r["url"],
            "poster": poster, "yil": "", "kalite": "1080p",
            "diller": ["tr", "en"],
            "sunucular": [
                {"ad": "HD Cehennemi · TR Dublaj", "url": r["url"],
                 "kalite": "1080p", "diller": ["tr", "en"]},
                {"ad": "🎬 Sitenin Oynatıcısı", "url": r["sayfa"],
                 "kalite": "", "diller": []},
            ],
        })
        log("   ✔ %d/%d «%s» → m3u8 ✓" % (i, min(cozum_limit, len(filmler_bulunan)), ad[:40]))

    # ── EMBED KATALOG (kalıcı + kendi-büyüyen) ──
    ep = os.path.join(ROOT, "hd_embed.json")
    try:
        gomulu = json.load(open(ep, encoding="utf-8")).get("kanallar", [])
    except Exception:
        gomulu = []
    ad_index = {}
    for i, k in enumerate(gomulu):
        ad_index.setdefault(_norm_ad(k.get("ad")), i)
    url_set = {str(s.get("url") or "").rstrip("/").lower()
               for k in gomulu for s in k.get("sunucular", [])}
    # 1) m3u8 çözülenler: embed'de METADATA KORUNARAK yükselt, yoksa ekle
    for k in kayit:
        n = _norm_ad(k.get("ad"))
        ix = ad_index.get(n)
        if ix is not None:
            e = gomulu[ix]
            e["url"] = k["url"]
            e["sunucular"] = k["sunucular"]
            e["kalite"] = k.get("kalite") or e.get("kalite")
            e["grup"] = k.get("grup", e.get("grup"))
            if not e.get("poster") and k.get("poster"):
                e["poster"] = k["poster"]
            if not e.get("yil") and k.get("yil"):
                e["yil"] = k["yil"]
        else:
            gomulu.append(k)
            ad_index[n] = len(gomulu) - 1
        for s in k.get("sunucular", []):
            url_set.add(str(s.get("url") or "").rstrip("/").lower())
    # 2) KEŞFEDİLEN ama henüz çözülmeyen her film → embed kayıt (site-sayfası)
    yeni_say = 0
    for slug, ad, poster in filmler_bulunan:
        n = _norm_ad(ad)
        url = KOK + "/" + slug + "/"
        if n in ad_index or url.rstrip("/").lower() in url_set:
            continue
        gomulu.append({"ad": ad, "grup": GRUP_F, "tvg": "", "url": url,
                       "yil": "", "puan": None, "poster": poster,
                       "kalite": "HD", "diller": ["tr"],
                       "sunucular": [{"ad": "🎬 HD Cehennemi Web", "url": url,
                                      "kalite": "", "diller": ["tr"]}]})
        ad_index[n] = len(gomulu) - 1
        yeni_say += 1
    # 3) dublajlı diziler → hd_embed_dizi.json (site-sayfası; tüm bölümler)
    dp = os.path.join(ROOT, "hd_embed_dizi.json")
    try:
        dizi_emb = json.load(open(dp, encoding="utf-8")).get("kanallar", [])
    except Exception:
        dizi_emb = []
    eski_dizi = len(dizi_emb)
    dizi_ix = {}
    for i, k in enumerate(dizi_emb):
        dizi_ix.setdefault(_norm_ad(k.get("ad")), i)
    dizi_url = {str(s.get("url") or "").rstrip("/").lower()
                for k in dizi_emb for s in k.get("sunucular", [])}
    for slug, ad, poster in diziler_bulunan:
        n = _norm_ad(ad)
        url = KOK + "/dizi/" + slug + "/"
        if n in dizi_ix or url.rstrip("/").lower() in dizi_url:
            continue
        dizi_emb.append({"ad": ad, "grup": "📺 VOD Diziler | HD Cehennemi Web | TR Dublaj",
                         "tvg": "", "url": url, "yil": "", "puan": None,
                         "poster": poster, "kalite": "HD", "diller": ["tr"],
                         "sunucular": [{"ad": "🎬 HD Cehennemi Web", "url": url,
                                        "kalite": "", "diller": ["tr"]}]})
        dizi_ix[n] = len(dizi_emb) - 1
    if yeni_say or len(dizi_emb) > eski_dizi:
        log("   ➕ embed katalog: +%d yeni film, +%d yeni dizi (KALICI)" % (
            yeni_say, len(dizi_emb) - eski_dizi))
    try:
        json.dump({"olusturma": datetime.now().isoformat(timespec="seconds"),
                   "kaynak": "bot tam-arşiv taraması (self-growing)",
                   "toplam": len(gomulu), "kanallar": gomulu},
                  open(ep, "w", encoding="utf-8"), ensure_ascii=False)
        json.dump({"toplam": len(dizi_emb), "kanallar": dizi_emb},
                  open(dp, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception as e:
        log("⚠ embed katalog yazılamadı: %s" % e)
    hd_tumu = gomulu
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
    # v109: boş hdf-turu ASLA 0-yazmaz — eski filmler KORUNUR
    try:
        if not hd_tumu:
            raise RuntimeError("hd_tumu boş — eski filmler korunur")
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
