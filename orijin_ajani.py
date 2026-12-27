# -*- coding: utf-8 -*-
"""ORİJİN-AJANI (v123) — kullanıcının-eklediği-yayının ASIL/ORİJİNAL kaynağını bulur.

Katmanlar-sıyrılır:
  1. proxy-sarmalları: codetabs / allorigins / corsproxy / workers-relay / ?url=
  2. yönlendirme-zinciri (redirect) — son-hedef-gerçek-host
  3. m3u-ise: içindeki-yayın-URL'lerinden-örnek → ortak-orijin-domain
  4. bilinen-aileler: TRT-medya · amagi · xtream-panel(host:port/get.php) · CDN

Sonuç orijin.json'a-kalıcı-yazılır + orijin-kaynak bot havuzuna eklenir →
sonraki-her-tur ASIL kaynaktan beslenir (kullanıcı-isteği-tek-sefer-yeter).
"""
import json, os, re, time
import requests

PROXY_KABUK = [
    (re.compile(r'https?://api\.codetabs\.com/v1/proxy/\?quest='), ''),
    (re.compile(r'https?://api\.allorigins\.win/raw\?url='), ''),
    (re.compile(r'https?://api\.allorigins\.win/get\?url='), ''),
    (re.compile(r'https?://corsproxy\.io/\?'), ''),
    (re.compile(r'https?://[^/]*corsproxy[^/]*/\?url='), ''),
    (re.compile(r'[?&]url=([^&]+)'), None),   # sorgu-içi-url (decode-edilir)
]
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125 Safari/537.36"}


def _kabuk_soyir(u):
    """proxy-sarmalını-teker-teker-soyar → iç-url"""
    for _ in range(4):
        degisti = False
        for rx, deg in PROXY_KABUK:
            m = rx.search(u)
            if m:
                if deg is None:                    # ?url=ENC sorgusu
                    from urllib.parse import unquote
                    u = unquote(m.group(1))
                else:
                    u = rx.sub(deg, u, count=1)
                degisti = True
                break
        if not degisti:
            break
    return u.strip()


def _zincir(u, sn=12):
    """redirect-zinciri → (son-url, adim-listesi)"""
    adimlar = [u]
    cur = u
    for _ in range(6):
        try:
            r = requests.get(cur, headers=UA, timeout=sn, allow_redirects=False, stream=True)
            kod = r.status_code
            kon = r.headers.get("Location", "")
            r.close()
            if kod in (301, 302, 303, 307, 308) and kon:
                cur = kon if kon.startswith("http") else cur.rsplit("/", 1)[0] + "/" + kon
                adimlar.append(cur)
            else:
                break
        except Exception:
            break
    return cur, adimlar


def _m3u_orijin(u, sn=14):
    """m3u-içindeki-yayın-adreslerinin-ortak-orijinini-bulur"""
    try:
        r = requests.get(u, headers=UA, timeout=sn)
        ok = (r.status_code == 200 and "#EXTINF" in r.text[:4000])
        if not ok:
            return None, None
        akislar = [s for s in re.findall(r'^(?!#)(https?://\S+)', r.text, re.M)][:10]
        domlar = []
        for a in akislar:
            a2 = _kabuk_soyir(a)
            a3, _z = _zincir(a2, sn=8)
            try:
                domlar.append(re.match(r'https?://([^/:]+)', a3).group(1).lower())
            except Exception:
                pass
        if not domlar:
            return None, None
        say = {}
        for d in domlar:
            say[d] = say.get(d, 0) + 1
        dom = max(say, key=say.get)
        return dom, akislar[0]
    except Exception:
        return None, None


def orijin_bul(url, log=None, sn=14):
    def L(m):
        if log:
            try:
                log(m)
            except Exception:
                pass
    u = url.strip()
    ic = _kabuk_soyir(u)
    if ic != u:
        L("🧅 proxy-kabuğu-soyuldu → %s" % ic[:90])
    son, zincir = _zincir(ic, sn=sn)
    if son != ic:
        L("↪ yönlendirme: %d-adım → %s" % (len(zincir) - 1, son[:90]))
    tur = "site"
    dom = None
    try:
        dom0 = re.match(r'https?://([^/:]+)', son).group(1).lower()
    except Exception:
        dom0 = ""
    if son.lower().split("?")[0].endswith((".m3u", ".m3u8", ".m3u_plus")) or "get.php" in son:
        tur = "m3u"
        dom, ornek = _m3u_orijin(son, sn=sn)
        if dom:
            L("📡 m3u-örnek-akış-orijini: %s" % dom)
    # xtream-panel-örüntüsü: host:port/get.php — panel-kendisi-orijin
    if re.match(r'https?://[^/]+:\d+/', son) or "/get.php" in son:
        tur = "xtream-panel"
    orijin = son
    guven = "orta"
    if dom and dom != dom0:
        guven = "yuksek"   # akışlar-farklı-gerçek-hosttan-geliyor (iz sürüldü)
    elif son != ic:
        guven = "yuksek"
    sonuc = {
        "girilen": url, "orijin": orijin, "orijin_domain":
        (re.match(r'https?://([^/:]+)', orijin).group(1) if re.match(r'https?://([^/:]+)', orijin) else "?"),
        "araci_domain": dom0, "tur": tur, "zincir": zincir[-4:], "guven": guven,
        "zaman": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if dom and dom != dom0:
        sonuc["akis_orijin"] = "https://" + dom + "/"          # kanal-akışlarının-DOĞDUĞU-asıl-host
        sonuc["akis_ornek"] = (ornek or "")[:200] if dom else "" # örnek-gerçek-akış
        L("🎯 AKIŞ-ORİJİNİ: %s (besleme-kaynağı: %s)" % (dom, sonuc['orijin'][:70]))
    L("🎯 ORİJİN: %s (güven: %s)" % (sonuc["orijin"][:80], guven))
    return sonuc


def kaydet(root, sonuc, dosya="orijin.json"):
    p = os.path.join(root, dosya)
    veri = {}
    if os.path.exists(p):
        try:
            veri = json.load(open(p, encoding="utf-8"))
        except Exception:
            veri = {}
    veri[sonuc["girilen"]] = sonuc
    if len(veri) > 200:
        veri = dict(sorted(veri.items(), key=lambda kv: kv[1].get("zaman", ""), reverse=True)[:200])
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def havuza_ekle(sonuc, log=None, havuz="bot_siteler.txt"):
    """orijin-kaynağı-bot-havuzuna-kalıcı-ekler → hep-oradan-beslenir"""
    o = sonuc.get("orijin", "")
    if not o or o == sonuc.get("girilen"):
        return False
    if not o.lower().split("?")[0].endswith((".m3u", ".m3u8", ".m3u_plus")) and "get.php" not in o:
        return False   # sadece-beslenebilir-(m3u/panel)-orijinler
    if not os.path.exists(havuz):
        return False
    mevcut = open(havuz, encoding="utf-8").read()
    if o in mevcut:
        return False
    with open(havuz, "a", encoding="utf-8") as f:
        f.write(o.rstrip() + "\n")
    if log:
        log("🌱 orijin-havuza-eklendi → her-tur-oradan-beslenecek")
    return True
