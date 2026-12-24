#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
github_yayinci.py — Yayın listelerini GitHub'a (global CDN) yayınlar.

Ne verir?
  SONSUZ SABİT adres: https://raw.githubusercontent.com/<kullanici>/<repo>/main/yayinlar.m3u
  → Bu URL hiçbir zaman değişmez; bot her tazelemede İÇERİĞİ günceller.
  → Tüm IPTV uygulamaları (Smart IPTV, VLC, TiviMate, TV oynatıcıları…)
     bu tek URL'yi bir kez ekler, sonsuza kadar kullanır.

Token:
  GH_TOKEN ortam değişkeni  →  veya  /tmp/gh_token dosyası
  (Sadece 'repo' yetkili classic token; istenildiği an GitHub'dan iptal edilebilir.)

Kullanım:
  python github_yayinci.py --test    → token + bağlantı testi
  python github_yayinci.py           → cikti/yayinlar.* dosyalarını CDN'e pushlar
"""

import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

KLASOR = os.path.dirname(os.path.abspath(__file__))
CIKTI = os.path.join(KLASOR, "cikti")
AYAR = os.path.join(KLASOR, ".github_yayin.json")

REPO_ADI = "yayin-cekici-liste"
API = "https://api.github.com"


def token_oku():
    t = os.environ.get("GH_TOKEN", "").strip()
    if t:
        return t
    try:
        with open("/tmp/gh_token", encoding="utf-8") as f:
            t = f.read().strip()
        if t:
            return t
    except Exception:
        pass
    try:
        with open(AYAR, encoding="utf-8") as f:
            t = json.load(f).get("token", "").strip()
        if t:
            return t
    except Exception:
        pass
    return ""


def api(method, yol, token, data=None):
    req = urllib.request.Request(
        API + yol,
        method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "User-Agent": "yayin-cekici",
            "Content-Type": "application/json",
        },
        data=json.dumps(data).encode("utf-8") if data is not None else None,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            govde = r.read()
            return r.status, json.loads(govde) if govde else {}
    except urllib.error.HTTPError as e:
        govde = e.read()
        try:
            j = json.loads(govde)
        except Exception:
            j = {"mesaj": govde.decode("utf-8", "replace")[:200]}
        return e.code, j


TR_FILTRE = True  # Sadece Türkiye yayınları (kullanıcı isteği)


def _tr_mi(grup):
    g = (grup or "").lower()
    return (g.startswith("tr ") or g.startswith("tr |")
            or "turkey" in g or "türkiye" in g or "turkiye" in g
            or "| tr |" in g or g.endswith("| tr")
            or "tvvoo" in g or "elfhosted" in g
            or "beyazelma" in g or "ntv.cx" in g or "bigbull" in g)


KAYNAK_GORUNUR = {
    "ntv.cx": "NTV", "tvvoo": "TvVoo",
    "freedomx.alwaysdata.net": "FreedomX", "bigbullapp.com": "BigBull",
    "beyazelma78.com": "Beyaz TV", "92.5.19.59": "92.5",
    "hdfilmcehennemi.nl": "HD Cehennemi", "geil.to": "Geil",
    "wiospor": "WioSpor",
}
KAYNAK_RANK = {"TvVoo": 0, "NTV": 1, "FreedomX": 2, "BigBull": 3,
               "Beyaz TV": 4, "92.5": 5, "WioSpor": 6, "HD Cehennemi": 0,
               "Geil": 1, "Diğer": 7, "APK": 7, "Nuvio": 7, "Cloudstream": 7,
               "Dosya": 7, "Arşiv": 9}
BASLIK_DUS = ("tvvoo   elfhosted", "tvvoo elfhosted", "bigbullapp katalog",
              "beyazelma78", "beyazelma", "tr", "ntv", "92.5")


def _hostname(u):
    try:
        from urllib.parse import urlparse
        return (urlparse(str(u)).hostname or "").lower().replace("www.", "")
    except Exception:
        return ""


def _kaynak_gorunur(u, g):
    an = _bilinen_kaynak(u, _hostname(u), g)
    if an in KAYNAK_GORUNUR:
        return KAYNAK_GORUNUR[an]
    return an if an and an != "bilinmeyen" else "Diğer"


CANLI_KATEGORI = (
    ("Spor", r"(spor|sport|futbol|football|basket|\bnba\b|ufc|dazn|tivibu|eurosport|arena.?sport|goal|sporx|fanatik|ma[cç]\b)"),
    ("Haber", r"(haber|news|cnn|euronews|bloomberg|\bntv\b|tgrt|halk\s?tv|tele\s?1|son.?dakika|ulusal\s?kanal|trt.?world)"),
    ("Belgesel", r"(belgesel|docu|discovery|nat.?geo|national.?geograph|history|animal.?planet|bbc.?earth|viasat|davinci|dkiss|wild)"),
    ("Müzik", r"(müzik|muzik|music|dream.?t.?rk|power.?tv|number.?1|number1|mtv|viva|kral|radyo|radio)"),
    ("Çocuk", r"(çocuk|cocuk|kids|child|cartoon|nick|minika|baby|disney|boomerang|pikaboo|toy)"),
    ("Sinema", r"(sinema|movie|cinema|filmbox|bein.?movies|imax|\bfilm\b)"),
    ("Ulusal", r"(trt\s?1|trt\s?2|trt2|\batv\b|show\s?tv|showtv|\bfox\b|star\s?tv|\bstar\b|tv8|kanal\s?d|kanald|\bnow\b|tv2|\ba2\b|tvem|ulke\s?tv|beyaz\s?tv|flash\s?tv|\b360\b|kon\s?tv|tv4|teve2|\be2\b|\btrt\b)"),
    ("Yerel", r"(yerel|kanal\s?\d\d|city\s?tv|bursa|izmir|antalya|eski[sş]ehir|konya|kayseri|adana|trabzon|samsun|denizli|mersin|malatya|hatay|kocaeli)"),
)


def _canli_kategori(ad, g=""):
    """Canlı-kanal-ADINDAN içerik-kategorisi (v110, kullanıcı-istegi):
    Spor/Belgesel/Haber/Ulusal/Müzik/Çocuk/Sinema/Yerel — sıra önemli
    (NTV Spor→Spor, TRT Haber→Haber, TRT 1→Ulusal, TRT Müzik→Müzik…)."""
    m = ((ad or "") + " " + (g or "")).lower()
    for kat, rx in CANLI_KATEGORI:
        try:
            if re.search(rx, m):
                return kat
        except Exception:
            pass
    return "Diğer"


def kategori_grubu(k):
    """Profesyonel kaynak-başlığı: her yayın kendi kaynak sitesinin başlığı
    altında, sabit öncelik sırasıyla listelenir.
    📡 Canlı Yayınlar | TvVoo | Sport · 📡 Canlı Yayınlar | FreedomX | BEIN SPORTS
    🎬 Filmler | HD Cehennemi | TR Dublaj · 🎬 Filmler | Arşiv | Aksiyon | TR Dublaj
    (IDEMPOTENT: zaten profesyonel başlık → aynen döner; çift-uygulama olmaz)"""
    g = (k.get("grup") or "").strip()
    if g.startswith(("📡 Spor", "📡 Belgesel", "📡 Haber",
                     "📡 Ulusal", "📡 Müzik", "📡 Çocuk", "📡 Sinema", "📡 Yerel",
                     "📡 Diğer",
                     "Filmler", "Diziler")):
        return g
    u = str(k.get("url") or "")
    if "Diziler" in g:
        baslik = "Diziler"
    elif "Filmler" in g:
        baslik = "Filmler"
    else:
        baslik = "📡 Canlı Yayınlar"
    parca = [p.strip() for p in g.split("|")]
    if baslik != "📡 Canlı Yayınlar":
        # VOD: ilk parça üst-etiket ('🎬 VOD Filmler'/'Filmler'…) → at
        while parca:
            p0 = re.sub(r"^[^A-Za-zÇĞİÖŞÜçğıöşü0-9]+", "", parca[0]).strip()
            if p0 in ("VOD Filmler", "VOD Diziler", "Filmler", "Diziler"):
                parca = parca[1:]
            else:
                break
        if "HD Cehennemi" in g:
            kaynak = "HD Cehennemi"
            if parca and parca[0].startswith("HD Cehennemi"):
                parca = parca[1:]
        else:
            kk = _kaynak_gorunur(u, g)
            kaynak = kk if kk in KAYNAK_GORUNUR.values() else "Arşiv"
        alt = " | ".join(p for p in parca if p)
    else:
        # APK / Nuvio / Cloudstream paket-kanalları: kendi kaynak-başlıklarıyla
        paket = None
        if g.startswith("APK") or "📦 apk" in g.lower() or "| apk |" in g.lower():
            paket = "APK"
        elif g.lower().startswith("nuvio"):
            paket = "Nuvio"
        elif g.lower().startswith("cloudstream"):
            paket = "Cloudstream"
        elif g.lower().startswith("dosya"):
            paket = "Dosya"
        elif g.startswith("Vavoo |") or g.startswith("📡 Canlı Yayınlar | Vavoo"):
            paket = "Vavoo"  # v119o+s: eski/yeni Vavoo-formatları-ikisi-de
        if paket:
            # v119s: KATEGORİ-DAĞITIM — paket-kanalları (Vavoo/APK/Nuvio/Dosya/Cloudstream)
            # içerik-kategorisine gider: 📡 Spor | Vavoo | Turkey · 📡 Haber | APK | app
            _bkat = ("📡 " + _canli_kategori(k.get("ad") or "", g)
                     if baslik == "📡 Canlı Yayınlar" else baslik)
            parca = [p for p in parca
                     if p.lower() not in ("apk", "📦 apk", "nuvio",
                                          "cloudstream", "dosya", "📁 dosya",
                                          "vavoo", "📡 canlı yayınlar")]
            alt = " | ".join(p for p in parca if p)
            return ("%s | %s | %s" % (_bkat, paket, alt)) if alt else ("%s | %s" % (_bkat, paket))
        # v110 İÇERİK-KATEGORİSİ (kullanıcı-istegi): canlı yayınlar
        # Spor/Belgesel/Haber/Ulusal/Müzik/Çocuk/Sinema/Yerel/Diğer başlıklarına
        # ayrılır; kaynak-bilgisi hostname'den görünür, chip'ler sade kategori
        return "📡 " + _canli_kategori(k.get("ad") or "", g)
    return "%s | %s" % (baslik, kaynak) if not alt else "%s | %s | %s" % (baslik, kaynak, alt)


def _satir_kategori(satir, url=""):
    """EXTINF satırının group-title'ını üst-kategoriye çevirir (VOD satırları).
    v110: url de geçirilir → kaynak-başlığı (Geil vs) doğru bulunur."""
    if satir.startswith("#EXTINF"):
        m = re.search(r'group-title="([^"]*)"', satir)
        if m:
            yeni = kategori_grubu({"grup": m.group(1), "url": url})
            return satir[:m.start()] + 'group-title="%s"' % yeni + satir[m.end():]
    return satir


def _profesyonel_sirali(kanallar, vod_cift=None):
    """Profesyonel sıralı kayıt listesi: kategori + kaynak başlığı + sabit
    öncelik + URL-dedup. m3u ve JSON çıktıları bu TEK listeden üretilir."""
    kayit = []
    for k in (kanallar or []):
        gg = kategori_grubu(k)
        e = {"ad": k.get("ad") or "Kanal", "grup": gg,
             "tvg": k.get("tvg") or "", "url": k.get("url") or "",
             "logo": k.get("logo") or ""}
        if k.get("embed"):
            e["embed"] = 1
        kayit.append(e)
    for e_line, u in (vod_cift or []):
        m = re.search(r'group-title="([^"]*)"', e_line)
        ml = re.search(r'tvg-logo="([^"]*)"', e_line)
        ad = e_line[e_line.rfind(",") + 1:].strip() if "," in e_line else "İçerik"
        kayit.append({"ad": ad, "grup": (m.group(1) if m else "VOD"),
                      "tvg": "", "url": u,
                      "logo": (ml.group(1) if ml else "")})
    gor, tek = set(), []
    for e in kayit:
        if e["url"] and e["url"] in gor:
            continue
        if e["url"]:
            gor.add(e["url"])
        tek.append(e)
    tek.sort(key=lambda e: (
        0 if e["grup"].startswith("📡") else
        (1 if e["grup"].startswith(("📺", "Diziler")) else 2),
        KAYNAK_RANK.get(e["grup"].split(" | ")[1] if e["grup"].count(" | ") >= 1 else "", 6),
        e["grup"]))
    return tek


BOLUM_BASLIK = {"📡": "# === 📡 CANLI YAYINLAR ===",
                "📺": "# === 📺 DİZİLER (VOD) ===",
                "🎬": "# === 🎬 FİLMLER (VOD) ===",
                "D": "# === 📺 DİZİLER ===",
                "F": "# === 🎬 FİLMLER ==="}


def m3u_profesyonel(kanallar, vod_cift=None):
    """Profesyonel playlist: kategori + KAYNAK BAŞLIĞI + sabit öncelik sırası.
    (EXTINF, URL) çiftleri üretir; URL-dedup; aynı başlık içinde orijinal sıra.
    Bölüm-değişiminde (canlı→dizi→film) görünür ayrım-yorumu ekler."""
    out = ["#EXTM3U"]
    onceki = None
    for e in _profesyonel_sirali(kanallar, vod_cift):
        ust = e["grup"][:1]
        if ust != onceki and ust in BOLUM_BASLIK:
            out.append(BOLUM_BASLIK[ust])
            onceki = ust
        ad = (e["ad"] or "Kanal").replace('"', "'")
        out.append('#EXTINF:-1 tvg-id="%s" tvg-name="%s" tvg-logo="%s" '
                   'group-title="%s",%s' % (e.get("tvg") or "", ad,
                                            e.get("logo") or "", e["grup"], ad))
        out.append(e["url"])
    return ("\n".join(out) + "\n").encode("utf-8")


def json_playlist(sirali, etiket=""):
    """Profesyonel playlist'in JSON hâli — aynı içerik, aynı sıra.
    IPTV araçları + player + harici script'ler için: hepsi.json."""
    d = {"olusturma": time.strftime("%Y-%m-%dT%H:%M:%S"),
         "format": "yayin-cekici-json-playlist-v1",
         "toplam": len(sirali)}
    if etiket:
        d["kaynak"] = etiket
    d["kanallar"] = sirali
    return json.dumps(d, ensure_ascii=False).encode("utf-8")


def _m3u_plus(kanallar):
    satir = ["#EXTM3U"]
    for k in kanallar:
        ad = (k.get("ad") or "Kanal").replace('"', "'")
        g = (k.get("grup") or "Diger").replace('"', "'")
        tvg = k.get("tvg") or ""
        satir.append('#EXTINF:-1 tvg-id="%s" tvg-name="%s" tvg-logo="%s" '
                     'group-title="%s",%s' % (tvg, ad, k.get("logo") or "", g, ad))
        satir.append(k.get("url") or "")
    return ("\n".join(satir) + "\n").encode("utf-8")


def _xtream_dosyalari(kimlik=None):
    """TR-filtreli Xtream uyumluluk dosyaları üretir.
    Döndürür: get.php/liste.m3u (m3u_plus) + player_api.php (login).
    kimlik None → kökteki kimlik.json okunur (UI'dan değiştirilebilir)."""
    kim = {"kullanici": "yayin", "sifre": "cekici6703", "baglanti": 25}
    if isinstance(kimlik, dict) and kimlik.get("kullanici"):
        kim.update({k: kimlik[k] for k in ("kullanici", "sifre", "baglanti")
                    if kimlik.get(k) is not None})
    else:
        try:
            p = os.path.join(os.path.dirname(CIKTI) or ".", "kimlik.json")
            if os.path.exists(p):
                d = json.load(open(p, encoding="utf-8"))
                if isinstance(d, dict) and d.get("kullanici"):
                    kim["kullanici"] = str(d["kullanici"])
                    kim["sifre"] = str(d.get("sifre") or kim["sifre"])
                    kim["baglanti"] = int(d.get("baglanti") or 25)
        except Exception:
            pass
    try:
        kim["baglanti"] = max(1, min(25, int(kim.get("baglanti") or 25)))
    except Exception:
        kim["baglanti"] = 25
    jp = os.path.join(CIKTI, "yayinlar.json")
    kanallar = []
    try:
        with open(jp, encoding="utf-8") as f:
            kanallar = json.load(f).get("kanallar", [])
    except Exception:
        pass
    if TR_FILTRE:
        kanallar = [k for k in kanallar if _tr_mi(k.get("grup"))]
    # VOD çiftleri: canlı → diziler → filmler (TR Dublaj; _vod_hazirla önce çalışır)
    vod_cift = []
    for ad in ("diziler.m3u", "filmler.m3u"):
        p = os.path.join(CIKTI, ad)
        try:
            sat = [s.strip() for s in open(p, encoding="utf-8").read().splitlines()]
        except Exception:
            continue
        i = 0
        while i + 1 < len(sat):
            if sat[i].startswith("#EXTINF") and sat[i + 1] and not sat[i + 1].startswith("#"):
                vod_cift.append((_satir_kategori(sat[i], sat[i + 1]), sat[i + 1]))
                i += 2
            else:
                i += 1
    sirali = _profesyonel_sirali(kanallar, vod_cift)
    m3u = m3u_profesyonel(kanallar, vod_cift)
    hepsi_json = json_playlist(sirali, "hepsi (canli+dizi+film, profesyonel kaynak sirasi)")
    login = json.dumps({
        "user_info": {"username": kim["kullanici"], "password": kim["sifre"],
                      "message": "", "auth": 1, "status": "Active",
                      "exp_date": "1893456000", "is_trial": "0",
                      "active_conns": "0", "created_at": "1577836800",
                      "max_connections": str(kim["baglanti"]),
                      "allowed_output_formats": ["m3u8", "ts"]},
        "server_info": {"url": "mehmettt21.github.io", "port": "443",
                        "https_port": "443", "server_protocol": "https",
                        "rtmp_port": "0", "timezone": "Europe/Istanbul",
                        "timestamp_now": int(time.time()), "time_offset": "0"},
    }, ensure_ascii=False).encode("utf-8")
    # v119k: APP-UYUMLULUK —
    #  get.m3u = get.php-ile-birebir AMA .m3u uzantısıyla DOĞRU-MIME
    #  (GitHub-Pages .php'yi application/x-httpd-php verir — çok-app-bunda
    #   liste-ayrıştırıp-spin'e-takılır; .m3u audio/x-mpegurl döner)
    #  panel_api.php = bazı-appler-login-oncesi-bunu-çağırır (login-aynı)
    #  xmltv.php = minimal-geçerli-EPG — app-EPG-adımında-404'te-takılmasın
    xmltv = (b'<?xml version="1.0" encoding="UTF-8"?>\n'
             b'<tv generator-info-name="YayinCekici"></tv>\n')
    # liste.m3u: uzantısı .m3u — TÜM IPTV programlarının direkt kabul ettiği form
    # canli.m3u: SADECE canlı yayınlar — dizi/film canlıdan AYRI playlist
    return {"get.php": m3u, "get.m3u": m3u, "liste.m3u": m3u,
            "player_api.php": login, "panel_api.php": login,
            "xmltv.php": xmltv,
            "canli.m3u": m3u_profesyonel(kanallar, []),
            "hepsi.json": hepsi_json}


BILINEN_HOST = [("ntv.cx", "ntv.cx"),
                ("freedomx", "freedomx.alwaysdata.net"),
                ("beyazelma", "beyazelma78.com"),
                ("bigbull", "bigbullapp.com"),
                ("92.5.19.59", "92.5.19.59"),
                ("elfhosted", "tvvoo"),
                ("tvvoo", "tvvoo"),
                ("hdfilmcehennemi", "hdfilmcehennemi.nl"),
                ("geil", "geil.to"),
                # v110: VOD-embed-oyuncu-domainleri → Geil (film-grubu "Diğer" olmasın)
                ("dood", "geil.to"), ("filemoon", "geil.to"),
                ("luluvdo", "geil.to"), ("mixdrop", "geil.to"),
                ("supervideo", "geil.to"), ("veev", "geil.to"),
                ("vidoza", "geil.to"), ("vidsonic", "geil.to"),
                ("voe", "geil.to"),
                ("mxcontent", "geil.to"), ("streamtape", "geil.to")]
BILINEN_GRUP = [("apk", "apk"), ("wiospor", "WioSpor"), ("geil", "geil.to"), ("tvvoo", "tvvoo"),
                ("ntv.cx", "ntv.cx"), ("beyazelma", "beyazelma78.com"),
                ("bigbull", "bigbullapp.com"),
                ("elfhosted", "tvvoo"), ("hdfilmcehennemi", "hdfilmcehennemi.nl")]


def _bilinen_kaynak(u, h, grup):
    """URL host + grup adından kanonik site adı (arayüz sayacı bununla eşleşir)."""
    gl = (grup or "").lower()
    for ana, ad in BILINEN_HOST:
        if ana in (h or ""):
            return ad
    for ana, ad in BILINEN_GRUP:
        if gl.startswith(ana) or ("| " + ana) in gl:
            return ad
    if gl.startswith("tr ") or gl.startswith("tr |") or gl == "tr":
        return "freedomx.alwaysdata.net"
    return h or gl.split(" | ")[0] or "bilinmeyen"


def _kaynak_durumu():
    """Her kaynağın kaç yayın indirdiğini çıktılardan sayar.
    Sıra: açık kaynak alanı → bilinen host → bilinen grup → hostname/grup."""
    from urllib.parse import urlparse

    def hostname(u):
        try:
            h = (urlparse(str(u)).hostname or "").lower().replace("www.", "")
            return h
        except Exception:
            return ""

    say = {}
    for ad in ("tum.json", "ntv.json", "filmler.json", "diziler.json"):
        try:
            with open(os.path.join(CIKTI, ad), encoding="utf-8") as f:
                ks = json.load(f).get("kanallar", [])
        except Exception:
            continue
        _KAYNAK_SITELERI = {"geil.to", "ntv.cx", "freedomx.alwaysdata.net",
                            "beyazelma78.com", "digitaliptvx.com",
                            "hdfilmcehennemi.nl", "ddizimom.biz",
                            "bigbullapp.com", "tvvoo", "wiospor",
                            "dizisol.com", "dizifilmizle.to", "dizibox.live"}
        for k in ks:
            u = str(k.get("url") or "")
            h = hostname(u)
            src = k.get("kaynak") or _bilinen_kaynak(u, h, k.get("grup"))
            # v119g: kaynak alanı stream-HOST olabilir (filemoon/mxcontent/…)
            # → GERÇEK-kaynak-site'a kanonlaştır (geil-VOD-fleet = geil.to)
            # v119h3: ama TAM-URL'ler (manifest.json / direkt-M3U / kaynak-sayfası)
            # KORUNUR — panel-o-URL-ile-birebir-eşleşir (sadece BARE-host normalize)
            if (src not in _KAYNAK_SITELERI
                    and "manifest.json" not in src
                    and "://" not in src
                    and ".m3u" not in src):
                src = _bilinen_kaynak(u, h, k.get("grup")) or src
            say[src] = say.get(src, 0) + 1
    return {"guncelleme": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "kaynaklar": [{"site": s, "kanal": n}
                          for s, n in sorted(say.items(),
                                             key=lambda x: -x[1])]}


def _vod_hazirla():
    """VOD listelerini KULLANICI KURALI'na göre hazırlar:
    - SADECE 'TR Dublaj' grupları kalır (altyazılı/yabancı-dilliler arşive)
    - öncelik: en yeni (yıl desc), sonra puan desc
    - hepsi.m3u = TR canlı yayınlar + filmler + diziler (TEK link)
    """
    def filtre(kan):
        dub = [k for k in kan if "TR Dublaj" in (k.get("grup") or "")]

        def anahtar(k):
            yil = k.get("yil") or "0"
            puan = k.get("puan")
            return (-(int(yil) if str(yil).isdigit() else 0),
                    -(puan if isinstance(puan, (int, float)) else 0))
        dub.sort(key=anahtar)
        return dub

    def kaynak_tahmin(u):
        u = str(u or "").lower()
        if "hdfilmcehennemi" in u:
            return "hdfilmcehennemi.nl"
        if "ntv.cx" in u:
            return "ntv.cx"
        if "tvvoo" in u or "stremio-italia" in u:
            return "tvvoo"
        if "92.5.19.59" in u:
            return "92.5.19.59"
        if "geil" in u or "sunshine" in u or "fu8oefd4v2dvlmaarur6crfp" in u:
            return "geil.to"
        try:
            from urllib.parse import urlparse
            h = urlparse(u).hostname or ""
            return h.replace("www.", "")
        except Exception:
            return "bilinmeyen"

    for ad in ("filmler", "diziler"):
        p = os.path.join(CIKTI, ad + ".json")
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            continue
        kan = filtre(d.get("kanallar", []))
        for k in kan:
            k["kaynak"] = kaynak_tahmin(k.get("url"))
        d["kanallar"], d["toplam"] = kan, len(kan)
        d["olusturma"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        sat = ["#EXTM3U"]
        for e in kan:
            sat.append('#EXTINF:-1 tvg-id="%s" tvg-name="%s" tvg-logo="%s" '
                       'group-title="%s",%s' % (e.get("tvg", ""),
                                                e["ad"].replace('"', "'"),
                                                e.get("poster", ""),
                                                e["grup"], e["ad"]))
            sat.append(e["url"])
        with open(os.path.join(CIKTI, ad + ".m3u"), "w", encoding="utf-8") as f:
            f.write("\n".join(sat) + "\n")
        # hepsi.m3u — TEK LINK: canlı + film + dizi (get.php ile birebir aynı)
        try:
            gp = os.path.join(KLASOR, "get.php")
            if os.path.exists(gp):
                with open(gp, "rb") as a:
                    bayt = a.read()
                with open(os.path.join(CIKTI, "hepsi.m3u"), "wb") as b:
                    b.write(bayt)
        except Exception:
            pass


def yayinla():
    """cikti/yayinlar.m3u + .json + Xtream dosyaları → GitHub repo."""
    token = token_oku()
    if not token:
        raise RuntimeError("GitHub token yok — /tmp/gh_token veya GH_TOKEN")

    kod, ben = api("GET", "/user", token)
    if kod != 200:
        raise RuntimeError("Token geçersiz (HTTP %s): %s" % (kod, ben.get("mesaj", "")))
    kullanici = ben["login"]

    repo_yolu = "/repos/%s/%s" % (kullanici, REPO_ADI)
    kod, repo = api("GET", repo_yolu, token)
    if kod == 404:
        kod, repo = api("POST", "/user/repos", token, {
            "name": REPO_ADI,
            "description": "Yayin Cekici — otomatik tazelenen IPTV listesi (bot yayini)",
            "private": False,
            "auto_init": True,
        })
        if kod not in (200, 201):
            raise RuntimeError("Repo olusturulamadi: %s" % repo.get("mesaj", ""))
        print("☁ GitHub deposu olusturuldu: %s/%s" % (kullanici, REPO_ADI), flush=True)
    elif kod != 200:
        raise RuntimeError("Repo erisilemedi: %s" % repo.get("mesaj", ""))

    dal = repo.get("default_branch") or "main"
    taban = "/repos/%s/%s/contents/" % (kullanici, REPO_ADI)
    try:
        _vod_hazirla()
        print("✔ VOD hazir: TR-dublaj filtre + hepsi.m3u", flush=True)
    except Exception as e:
        print("⚠ VOD hazirlama atlandi:", e, flush=True)
    try:
        with open(os.path.join(CIKTI, "kaynak_durum.json"), "w",
                  encoding="utf-8") as f:
            json.dump(_kaynak_durumu(), f, ensure_ascii=False)
        print("✔ kaynak_durum.json yazildi", flush=True)
    except Exception as e:
        print("⚠ kaynak_durum atlandi:", e, flush=True)
    gonderilecek = {}
    for yerel, yol in (("yayinlar.m3u", "yayinlar.m3u"),
                       ("yayinlar.json", "yayinlar.json"),
                       ("tum.json", "tum.json"),
                       ("ntv.m3u", "ntv.m3u"),
                       ("ntv.json", "ntv.json"),
                       ("filmler.m3u", "filmler.m3u"),
                       ("filmler.json", "filmler.json"),
                       ("diziler.m3u", "diziler.m3u"),
                       ("diziler.json", "diziler.json"),
                       ("hd.m3u", "hd.m3u"),
                       ("hd.json", "hd.json"),
                       ("hepsi.m3u", "hepsi.m3u"),
                       ("kaynak_durum.json", "kaynak_durum.json")):
        p = os.path.join(CIKTI, yerel)
        if os.path.exists(p):
            with open(p, "rb") as f:
                gonderilecek[yol] = f.read()
    gonderilecek.update(_xtream_dosyalari())
    # TÜM kanalların m3u'su (tum.json varsa üret)
    tp = os.path.join(CIKTI, "tum.json")
    if os.path.exists(tp):
        try:
            with open(tp, encoding="utf-8") as f:
                tum_kan = json.load(f).get("kanallar", [])
            gonderilecek["tum.m3u"] = _m3u_plus(tum_kan)
        except Exception:
            pass

    sonuc = {}
    for yol, icerik in gonderilecek.items():
        kod, eski = api("GET", taban + yol, token)
        veri = {
            "message": "bot yayini %s" % time.strftime("%d.%m.%Y %H:%M"),
            "content": base64.b64encode(icerik).decode("ascii"),
            "branch": dal,
        }
        if kod == 200 and isinstance(eski.get("sha"), str):
            veri["sha"] = eski["sha"]
        kod, yaz = api("PUT", taban + yol, token, veri)
        if kod not in (200, 201):
            raise RuntimeError("Dosya yazilamadi %s: %s" % (yol, yaz.get("mesaj", "")))
        sonuc[yol] = len(icerik)

    # güncellik bilgisi (opsiyonel küçük dosya)
    bilgi = json.dumps({"guncelleme": time.strftime("%Y-%m-%dT%H:%M:%S")}).encode()
    kod, eski = api("GET", taban + "guncellik.json", token)
    veri = {"message": "guncellik", "content": base64.b64encode(bilgi).decode("ascii"),
            "branch": dal}
    if kod == 200 and isinstance(eski.get("sha"), str):
        veri["sha"] = eski["sha"]
    api("PUT", taban + "guncellik.json", token, veri)

    url = "https://raw.githubusercontent.com/%s/%s/%s/yayinlar.m3u" % (
        kullanici, REPO_ADI, dal)
    print("☁ CDN push OK — " + ", ".join(
        "%s %s B" % (k, v) for k, v in sorted(sonuc.items())), flush=True)
    return url


def main():
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if "--test" in sys.argv:
        token = token_oku()
        if not token:
            print("✗ Token yok — GH_TOKEN ortam değişkeni veya /tmp/gh_token")
            sys.exit(1)
        kod, ben = api("GET", "/user", token)
        if kod == 200:
            print("✓ Token geçerli — GitHub kullanıcısı:", ben["login"])
        else:
            print("✗ Token geçersiz (HTTP %s): %s" % (kod, ben.get("mesaj", "")))
            sys.exit(1)
        return
    try:
        url = yayinla()
        print("📌 SABİT LİSTE ADRESİ:", url)
    except Exception as e:
        print("✗ Yayinlama hatası:", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
