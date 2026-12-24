# -*- coding: utf-8 -*-
"""v115 WAF-GEÇİŞ-İNFRASI — kullanıcı-kuralı: eklenen HER sitenin arşivine ve
güncel-eklentilerine ulaş.
Merdiven (sırayla, ilk-başarılı-kullanılır; kanal-loglanır):
 1. curl_cffi chrome124  — TLS-parmak-izi-taklidi (HTTP/2, cookie-session)
 2. cloudscraper         — eski-tip Cloudflare-JS-challenge
 3. r.jina.ai render     — headless-render-proxy (X-Return-Format: html)
 4. urllib-direkt        — klasik-davranış
 5. uc-Chrome (yalnız-Actions: runner'da-Chrome-var) — managed-challenge denemesi
Çıktı şeması yayin_cekici.mk_entry-uyumlu: {extinf,url,name,group,tvg,embed?}
"""
import re
import time
import json as _json
from urllib.request import Request, urlopen
from urllib.parse import quote as _urlquote

UA = ("Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124 Mobile Safari/537.36")

_SESSIONS = {}


def _curl_get(url, sn):
    from curl_cffi import requests as creq
    from urllib.parse import urlparse
    h = urlparse(url).hostname or ""
    s = _SESSIONS.get(h)
    if s is None:
        s = creq.Session(impersonate="chrome124")
        _SESSIONS[h] = s
    # v119v: verify=False — kırık-sertifika-siteleri (dizimom-tipi) de-açılır
    r = s.get(url, timeout=sn, verify=False, headers={"Accept-Language": "tr,tr;q=0.9,en;q=0.7"})
    return r.status_code, r.text


def _scraper_get(url, sn):
    import cloudscraper
    from urllib.parse import urlparse
    h = urlparse(url).hostname or ""
    s = _SESSIONS.get("cs:" + h)
    if s is None:
        s = cloudscraper.create_scraper(
            browser={"browser": "chrome", "platform": "android", "mobile": True})
        _SESSIONS["cs:" + h] = s
    r = s.get(url, timeout=sn)
    return r.status_code, r.text


def _jina_get(url, sn):
    r = urlopen(Request("https://r.jina.ai/" + url,
                        headers={"User-Agent": UA,
                                 "X-Return-Format": "html"}), timeout=sn)
    return r.status, r.read(3_000_000).decode("utf-8", "replace")


def _allorigins_get(url, sn):
    r = urlopen(Request("https://api.allorigins.win/raw?url="
                        + _urlquote(url, safe=""), headers={"User-Agent": UA}),
                timeout=sn)
    return r.status, r.read(3_000_000).decode("utf-8", "replace")


def _codetabs_get(url, sn):
    r = urlopen(Request("https://api.codetabs.com/v1/proxy?quest="
                        + _urlquote(url, safe=""), headers={"User-Agent": UA}),
                timeout=sn)
    return r.status, r.read(3_000_000).decode("utf-8", "replace")


def _urllib_get(url, sn):
    import ssl as _ssl
    _ctx = _ssl.create_default_context()
    _ctx.check_hostname = False
    _ctx.verify_mode = _ssl.CERT_NONE
    r = urlopen(Request(url, headers={"User-Agent": UA,
                                      "Accept": "*/*",
                                      "Accept-Language": "tr,en;q=0.8"}),
                timeout=sn, context=_ctx)
    return r.status, r.read(3_000_000).decode("utf-8", "replace")


_KANALLAR = ()


def get(url, sn=25, log=None):
    """(ok, metin, kanal-adı) — v121-MOTOR: cache → çok-tur-merdiven
    (2-tur·jitter-backoff·sağlık-kaydı) → eski-tek-tur-fallback."""
    global _KANALLAR
    try:
        import motor as _m
        _c = _m.cache_oku(url)
        if _c:
            if log:
                log("  ⚙️ [motor-cache] %s" % url[:70])
            return True, _c, "motor-cache"

        def _corsproxy_get(url, sn):
            r = urlopen(Request("https://corsproxy.io/?url=" + _urlquote(url, safe=""),
                                headers={"User-Agent": UA}), timeout=sn)
            return r.status, r.read(3_000_000).decode("utf-8", "replace")

        _gates = (("curl_cffi", _curl_get), ("cloudscraper", _scraper_get),
                  ("jina-render", _jina_get),
                  ("allorigins", _allorigins_get), ("codetabs", _codetabs_get),
                  ("corsproxy", _corsproxy_get), ("urllib", _urllib_get))
        return _m.cok_dene(url, _gates, sn, log=log, turlar=2)
    except ImportError:
        pass

    def _corsproxy_get(url, sn):
        r = urlopen(Request("https://corsproxy.io/?url=" + _urlquote(url, safe=""),
                            headers={"User-Agent": UA}), timeout=sn)
        return r.status, r.read(3_000_000).decode("utf-8", "replace")

    for ad, fn in (("curl_cffi", _curl_get), ("cloudscraper", _scraper_get),
                   ("jina-render", _jina_get),
                   ("allorigins", _allorigins_get), ("codetabs", _codetabs_get),
                   ("corsproxy", _corsproxy_get), ("urllib", _urllib_get)):
        try:
            st, metin = fn(url, sn)
            _bas = (metin or "")[:2500].lower()
            if st == 200 and metin and len(metin) > 500 \
                    and "just a moment" not in _bas \
                    and "captcha" not in _bas \
                    and "challenge-platform" not in _bas:
                if log:
                    log("  🧱 [%s] %s" % (ad, url[:80]))
                return True, metin, ad
            elif st == 200 and log:
                log("  🧱 %s: CAPTCHA-sayfası-elendi (%s)" % (ad, url[:60]))
        except Exception as e:
            if log:
                log("  🧱 %s-hatası: %s" % (ad, str(e)[:60]))
    return False, "", ""


def uc_var_mi():
    """undetected-chromedriver + Chrome sadece-Actions-runner'da."""
    try:
        import undetected_chromedriver  # noqa
        import shutil
        return bool(shutil.which("google-chrome") or shutil.which("chromium"))
    except Exception:
        return False


def pw_var_mi():
    try:
        import playwright  # noqa
        return True
    except Exception:
        return False


def _pw_tara(site, log=print, butce_sn=170, max_sayfa=20):
    """🧠 gerçek-Chromium (playwright) — kendi-tarayıcısını-indirir; patcher-
    race-yok, paralel-güvenli. Challenge'i-real-Chrome-çözer."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        log("  🧠 playwright-yok: %s" % str(e)[:50])
        return []
    ent, t0 = [], time.time()
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(headless=True,
                                  args=["--no-sandbox", "--disable-dev-shm-usage"])
        except Exception as e:
            log("  🧠 chromium-launch-hatası: %s" % str(e)[:70])
            return []
        ctx = b.new_context(user_agent=UA, locale="tr-TR",
                            viewport={"width": 1280, "height": 1600})
        pg = ctx.new_page()
        try:
            import playwright_stealth as _ps
            _ps.Stealth().apply_stealth_sync(pg)
        except Exception:
            pass  # stealth-yok → düz-pw
        try:
            pg.goto(site, timeout=45000, wait_until="domcontentloaded")
        except Exception as e:
            log("  🧠 açılamadı: %s" % str(e)[:60])
            try:
                b.close()
            except Exception:
                pass
            return []
        # v115e: sabırlı-challenge-beklemesi (Turnstile-auto-çözüm ~30s'ye-dek;
        # başlıkta-challenge-işareti-kalkarsa-geçti; 2.reload-pass)
        for _pas in range(2):
            for _i in range(3):
                time.sleep(10)
                ana = pg.content() or ""
                if not any(k in ana[:6000].lower() for k in
                           ("just a moment", "bir dakika", "challenge-platform",
                            "turnstile")):
                    break
            if not any(k in ana[:6000].lower() for k in
                       ("just a moment", "bir dakika", "challenge-platform",
                        "turnstile")):
                break
            try:
                pg.reload(timeout=30000, wait_until="domcontentloaded")
            except Exception:
                pass
        else:
            ana = pg.content() or ""
        log("  🧠 sayfa: %d-byte %s" % (len(ana),
            "(challenge-hâlâ)" if any(k in ana[:6000].lower() for k in
            ("just a moment", "bir dakika", "challenge-platform", "turnstile"))
            else "(gerçek-içerik)"))
        log("  🧠 [playwright] sayfa: %d-byte" % len(ana))
        ent += _html_ent(ana, site)
        from urllib.parse import urljoin, urlparse
        h0 = urlparse(site).hostname or ""
        linkler = []
        for m in re.findall(r'href=["\']([^"\']+)["\']', ana):
            u = urljoin(site, m.split("#")[0])
            if (urlparse(u).hostname or "").endswith(h0.replace("www.", "")) \
                    and re.search(r"(dizi|film|bolum|sezon|izle|episod)", u, re.I) \
                    and u not in linkler:
                linkler.append(u)
        if not linkler:
            for m in re.findall(r'href=["\']([^"\']+)["\']', ana):
                u = urljoin(site, m.split("#")[0])
                if (urlparse(u).hostname or "").endswith(h0.replace("www.", "")) \
                        and u.rstrip("/") != site.rstrip("/"):
                    linkler.append(u)
            seen = set()
            linkler = [u for u in linkler if not (u in seen or seen.add(u))][:40]
        log("  🧠 katalog-link: %d" % len(linkler))
        for u in linkler[:max_sayfa]:
            if (time.time() - t0) > butce_sn:
                break
            try:
                pg.goto(u, timeout=30000, wait_until="domcontentloaded")
                time.sleep(2)
                ent += _html_ent(pg.content() or "", u)
            except Exception:
                continue
        try:
            b.close()
        except Exception:
            pass
    gor, tek = set(), []
    for e in ent:
        if e["url"] not in gor:
            gor.add(e["url"])
            tek.append(e)
    log("  🧠 hasat: %d yayın (embed=%d)" % (
        len(tek), sum(1 for e in tek if e.get("embed"))))
    return tek


def browser_tara(site, log=print, butce_sn=170, max_sayfa=20):
    """🧠 BROWSER-SEÇİCİ: playwright-chromium → (yoksa) uc-Chrome."""
    if pw_var_mi():
        try:
            _e = _pw_tara(site, log, butce_sn, max_sayfa)
            if _e:
                return _e
            log("  🧠 playwright-0 — uc-fallback…")
        except Exception as e:
            log("  🧠 playwright-hatası: %s" % str(e)[:60])
    return uc_tara(site, log, butce_sn, max_sayfa)


def uc_tara(site, log=print, butce_sn=170, max_sayfa=20):
    """🧠 Tarayıcı-Ajanı: gerçek-Chrome (uc) ile CAPTCHA-challenge'i geç,
    katalog/bölüm-sayfalarından iframe-embed + direkt-media topla."""
    try:
        import undetected_chromedriver as uc
    except Exception as e:
        log("  🧠 uc-yok: %s" % str(e)[:50])
        return []
    ent, t0 = [], time.time()
    import shutil
    _exe = shutil.which("google-chrome") or shutil.which("chromium") \
        or shutil.which("google-chrome-stable") or ""
    drv = None
    _hatalar = []
    # uc options-objesini-bozar → HER-denemede-TAZE-options (v115b-fix)
    for _deneme in (0, 1):
        try:
            opts = uc.ChromeOptions()
            for a in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
                      "--disable-blink-features=AutomationControlled",
                      "--window-size=1280,1600"):
                opts.add_argument(a)
            if _exe:
                opts.binary_location = _exe
            drv = (uc.Chrome(options=opts) if _deneme == 0
                   else uc.Chrome(options=opts, use_subprocess=True,
                                  version_main=None))
            break
        except Exception as e:
            _hatalar.append(str(e)[:70])
            drv = None
    if drv is None:
        log("  🧠 Chrome-başlatılamadı: %s | %s" % (
            "; ".join(_hatalar)[:110], _exe or "chrome-YOK"))
        return []

    def _html():
        return drv.page_source or ""

    try:
        drv.get(site)
        time.sleep(8)
        ana = _html()
        if len(ana) < 1500:
            time.sleep(6)
            ana = _html()
        log("  🧠 sayfa: %d-byte" % len(ana))
        ent += _html_ent(ana, site)
        from urllib.parse import urljoin, urlparse
        h0 = urlparse(site).hostname or ""
        linkler = []
        for m in re.findall(r'href=["\']([^"\']+)["\']', ana):
            u = urljoin(site, m.split("#")[0])
            if (urlparse(u).hostname or "").endswith(h0.replace("www.", "")) \
                    and re.search(r"(dizi|film|bolum|sezon|izle|episod)", u, re.I) \
                    and u not in linkler:
                linkler.append(u)
        log("  🧠 katalog-link: %d" % len(linkler))
        for u in linkler[:max_sayfa]:
            if (time.time() - t0) > butce_sn:
                break
            try:
                drv.get(u)
                time.sleep(3)
                ent += _html_ent(_html(), u)
            except Exception:
                continue
    finally:
        try:
            drv.quit()
        except Exception:
            pass
    gor, tek = set(), []
    for e in ent:
        if e["url"] not in gor:
            gor.add(e["url"])
            tek.append(e)
    return tek


def mk(name, group, url, embed=False):
    name = re.sub(r"\s+", " ", (name or "").strip()).replace('"', "'") or "Yayın"
    group = (group or "").strip().replace('"', "'") or "WAF-geçiş"
    ext = '#EXTINF:-1 tvg-name="%s" group-title="%s",%s' % (name, group, name)
    e = {"extinf": ext, "url": url, "name": name, "group": group, "tvg": name}
    if embed:
        e["embed"] = 1
    return e


# v118 LEXER-V2: A'dan-Z'ye-format-desteği (eklenen-HER-siteden-direkt-yayın)
MEDIA_RX = re.compile(
    r'((?:https?:)?//[^\s"\'<>\\]{4,400}?\.(?:m3u8|mp4|mkv|avi|webm|flv|mpd)'
    r'(?:\?[^\s"\'<>\\]{0,200})?)', re.I)
RT_RX = re.compile(r'\b((?:rtmps?|rtsps?|udp|rtp)://[^\s"\'<>]{4,200})', re.I)
JSFILE_RX = re.compile(
    r'(?:file|source|src|url|hlsloadsource|playsource)\s*[=:]\s*["\']'
    r'([^"\']{8,300}\.(?:m3u8|mp4|mkv|webm|mpd)[^"\']{0,140})["\']', re.I)
_SRCADLARI = r"(googletagmanager|googleads|doubleclick|facebook|twitter|youtube\.com|adservice|googlesyndication)"


def _uzun_tag(u, grp):
    """URL'den-okunur-başlık + format-grubu ile mk_entry."""
    return mk(u.rsplit("/", 1)[-1].split("?")[0][:44] or grp, grp, u)


def _html_ent(html, sayfa):
    """v118 lexer-v2: iframe-embed + TÜM-direkt-media-formatları
    (m3u8/mp4/mkv/avi/webm/flv/mpd/rtmp/rtsp/udp) + JS-file/source-patterns
    + <video>/<source>-tag'leri + base64/urlencoded-çözümlü-av + embed=1."""
    ent = []
    from urllib.parse import urljoin, unquote as _uq
    import base64 as _b64

    def _eski(u):
        return u.startswith("//")

    def _ekle(u, grp, embed=False):
        if _eski(u):
            u = "https:" + u
        if not u.startswith(("http", "rtmp", "rtsp", "udp", "rtp")):
            return
        if re.search(_SRCADLARI, u, re.I):
            return
        ent.append(_uzun_tag(u, grp) if not embed else
                   mk(u.rsplit("/", 1)[-1][:40] or "Embed", grp, u, embed=True))

    # 1) iframe-embed (site-player'da-oynar)
    for src in re.findall(r'<iframe[^>]+(?:data-)?src=["\']([^"\']+)["\']', html, re.I):
        u = urljoin(sayfa, src.strip())
        if u.startswith("http") and not re.search(_SRCADLARI, u, re.I):
            ent.append(mk(u.rsplit("/", 1)[-1][:40] or "Embed", "WAF-embed", u, embed=True))
    # 2) <video>/<source>-tag'leri
    for at in ("video", "source"):
        for src in re.findall(r'<%s[^>]+(?:src|data-src)=["\']([^"\']+)["\']' % at, html, re.I):
            _ekle(urljoin(sayfa, src.strip()), "WAF-Video")
    # 3) düz-media-URL'leri (sayfa-çoğunda)
    for u in MEDIA_RX.findall(html):
        _u = u if u.startswith("http") else "https:" + u
        _ekle(_u, "WAF-HLS" if ".m3u8" in _u.lower() else
              ("WAF-DASH" if ".mpd" in _u.lower() else "WAF-Direkt"))
    # 4) JS-config-patterns (jwplayer/hls.js/videojs file/source)
    for u in JSFILE_RX.findall(html):
        _ekle(urljoin(sayfa, u.strip()), "WAF-JS-Stream")
    # 5) RTMP/RTSP/UDP
    for u in RT_RX.findall(html):
        _ekle(u, "WAF-RTMP" if u.lower().startswith("rtmp") else "WAF-RT/UDP")
    # 6) URL-encoded-pass (çift-encode-stream-avı)
    try:
        _uq_html = _uq(html[:800000])
        for u in MEDIA_RX.findall(_uq_html):
            _ekle(u if u.startswith("http") else "https:" + u, "WAF-HLS"
                  if ".m3u8" in u.lower() else "WAF-Direkt")
    except Exception:
        pass
    # 7) base64-blob-pass (ilk-6-aday; çözümde-media-aranır)
    try:
        for _b in re.findall(r'["\']([A-Za-z0-9+/=]{32,6000})["\']', html)[:6]:
            try:
                _d = _b64.b64decode(_b + "=" * (-len(_b) % 4),
                                    validate=False).decode("utf-8", "replace")
                for u in MEDIA_RX.findall(_d):
                    _ekle(u if u.startswith("http") else "https:" + u, "WAF-Base64")
            except Exception:
                continue
    except Exception:
        pass
    gor, tek = set(), []
    for e in ent:
        if e["url"] not in gor:
            gor.add(e["url"])
            tek.append(e)
    return tek


def site_tara(site, log=print, butce_sn=110, max_sayfa=30):
    """Merdiven-ile-ARŞİV+tarama: ana-sayfa → sitemap.xml → içerik-sayfaları
    → iframe-embed (embed=1) + direkt-media. Merdiven-200-veremeyen-site → []."""
    ent, t0 = [], time.time()
    ok, ana, kanal = get(site, sn=25, log=log)
    if not ok:
        log("  🧱 merdiven-200-veremedi: %s" % site[:70])
        return []
    log("  🧱 geçiş-kanalı: %s" % kanal)
    ent += _html_ent(ana, site)
    from urllib.parse import urljoin, urlparse
    h0 = (urlparse(site).hostname or "").replace("www.", "")
    linkler = []
    for m in re.findall(r'href=["\']([^"\']+)["\']', ana):
        u = urljoin(site, m.split("#")[0])
        if (urlparse(u).hostname or "").endswith(h0) \
                and re.search(r"(dizi|film|bolum|sezon|izle|episod)", u, re.I) \
                and u not in linkler:
            linkler.append(u)
    # sitemap → ARŞİV-erişimi (kullanıcı-kuralı: arşivine-ulaşsın)
    for sm in ("/sitemap.xml", "/sitemap_index.xml", "/wp-sitemap.xml"):
        u = site.rstrip("/") + sm
        ok2, smx, _ = get(u, sn=20, log=None)
        if ok2 and ("<loc>" in smx or "<urlset" in smx or "<sitemapindex" in smx):
            urls = re.findall(r"<loc>\s*([^<]+)</loc>", smx)
            log("  🗺 sitemap: %d-url (%s)" % (len(urls), sm))
            if urls and urls[0].endswith(".xml"):
                for _x in urls[:3]:
                    ok3, smx2, _ = get(_x, sn=20, log=None)
                    if ok3:
                        urls += re.findall(r"<loc>\s*([^<]+)</loc>", smx2)
            for u2 in urls:
                u2 = u2.strip()
                if h0 in u2 and re.search(r"(dizi|film|bolum|sezon|izle|episod)", u2, re.I):
                    linkler.append(u2)
            break
    gor = set()
    linkler = [u for u in linkler if not (u in gor or gor.add(u))]
    if not linkler:
        # v115b: anahtar-kelime-0 → genel-same-host-linkler (SPA/panel-siteleri)
        for m in re.findall(r'href=["\']([^"\']+)["\']', ana):
            u = urljoin(site, m.split("#")[0])
            if (urlparse(u).hostname or "").endswith(h0) and u.rstrip("/") != site.rstrip("/"):
                linkler.append(u)
        gor = set()
        linkler = [u for u in linkler if not (u in gor or gor.add(u))][:40]
        if linkler and log:
            log("  🧱 genel-link-fallback: %d" % len(linkler))
    log("  🧱 içerik-sayfa: %d → süpürülüyor…" % len(linkler))
    for u in linkler[:max_sayfa]:
        if (time.time() - t0) > butce_sn:
            log("  ⏱ bütçe-dolu — %d sayfa" % max_sayfa)
            break
        ok2, h2, _ = get(u, sn=18, log=None)
        if ok2:
            ent += _html_ent(h2, u)
    gor, tek = set(), []
    for e in ent:
        if e["url"] not in gor:
            gor.add(e["url"])
            tek.append(e)
    log("  🧱 WAF-geçiş-hasat: %d yayın (embed=%d)" % (
        len(tek), sum(1 for e in tek if e.get("embed"))))
    return tek


if __name__ == "__main__":
    import sys
    s = sys.argv[1] if len(sys.argv) > 1 else "https://ddizimom.biz/"
    E = site_tara(s, log=print, butce_sn=60, max_sayfa=12)
    print("SONUÇ:", len(E))
