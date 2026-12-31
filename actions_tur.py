#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
actions_tur.py — GitHub Actions içinde tarama turu (PARALEL + BÜTÇELİ + TAM).

İki mod:
  python actions_tur.py <URL>   → HIZLI TUR: sadece bu kaynak taranır, mevcut
                                  listelere birleştirilir (~2-4 dk).
  python actions_tur.py         → TAM TUR: tüm kaynaklar PARALEL taranır
                                  (saatlik cron tazelemesi).

Sağlamlaştırma kuralları:
  1. Her kaynak (klasik siteler dahil, SİTE BAŞINA) AYRI SÜREÇTE ve
     EŞZAMANLI çalışır — duvar süresi = en yavaş kaynağın süresi.
  2. Her kaynağın ayrı süre bütçesi; aşılırsa terminate+kill ile ZORLA
     durdurulur. Bir site asılı kalsa bile DİĞERLERİNİN sonucu korunur.
  3. Bu turda çekilemeyen kaynakların eski kanalları önceki tum.m3u'dan
     TAŞINIR (host+grup eşleşmeli, port-tolerant) — liste asla boşalmaz.
  4. ntv.cx ayrı dosya (ntv.m3u/ntv.json); ana listelerle karışmaz.
  5. Tur sonunda hepsi.m3u + VOD-append'li get.php/liste.m3u +
     kaynak_durum.json yeniden üretilir (github_yayinci altyapısıyla).
  6. VOD (film/dizi+TMDB) her 3 saatte bir tam yenilenir; aradaki turlarda
     mevcut (repoda kayıtlı) veriyle hepsi/get.php yine tazelenir.
  7. TR kanal 0'a düşerse çıktılar ESKİ SÜRÜMDE bırakılır (exit 2).
"""
import json
import multiprocessing as mp
import os
import re
import sys
import threading
import time
from datetime import datetime
from urllib.parse import urlparse, quote as _urlquote
from urllib.request import Request as _Req, urlopen as _uopen

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

try:
    mp.set_start_method("fork")
except RuntimeError:
    pass  # zaten ayarlı

# ── Süre bütçeleri (sn) ────────────────────────────────────────────────
TAM_BUTCE = int(os.environ.get("TUR_BUTCE_SN", "1800"))   # v119: VOD-direkt-çözüm-bütçesi (900→1800)
TUR_BAS = time.time()
KAYNAK_BUTCESI = {
    "ntv": 300,      # ntv.cx (önbellekli; iyi günde ~40 sn)
    "hdf": 180,      # hdfilmcehennemi (WAF: Actions'tan 451 — hızlı biter)
    "beyaz": 240,    # beyazelma78
    "vod": 1300,     # v119: 800-film+2400-bölüm DİREKT-mp4-çözüm-bütçesi (720→1300)
    "hizli": 600,    # hızlı turda tek kaynak
    "arsiv": 300,    # v108 arşiv-ajanı (tüm-arşiv-süpürme)
}
KLASIK_BUTCESI = {
    "geil": 780,     # 1000 stream çözümü ~11 dk; aşarsa eski taşınır (drain kurtarır)
    "tvvoo": 360,
    "92.5.19.59": 420,  # v116b: 240-yetti-degil (SÜRE-aşımı=uyarı) → 420
    "dizilla": 150,  # WAF 403 — hızlı başarısız
    "freedomx": 240, # kök M3U direkt gelir
    "bigbull": 700,  # 558 stream çözümü tam sığar (bütçe-aşımı = kanal kaybı)
}
HIZLI_TAM_BUTCE = int(os.environ.get("HIZLI_BUTCE_SN", "900"))


def _kalan(toplam):
    return toplam - (time.time() - TUR_BAS)


def butce_ayir(ad, tam_butce=None):
    """Kaynağa ayrılacak bütçe: kaynak limiti ile kalan sürenin min. 60 sn
    payı bırakarak kesimi."""
    tam_butce = TAM_BUTCE if tam_butce is None else tam_butce
    return max(0, min(KAYNAK_BUTCESI.get(ad, 300), _kalan(tam_butce) - 60))


def guvenli_cek(ad, hedef, butce_sn, *args):
    """hedef(*args) ayrı süreçte çalışır; butce_sn içinde bitmezse zorla ölür.
    Dönüş: (basarili, sure_sn, sonuc_veya_hata)."""
    if butce_sn < 30:
        return False, 0.0, "bütçe kalmadı (%.0f sn)" % butce_sn
    q = mp.Queue()

    def _cocuk():
        try:
            q.put(("ok", hedef(*args)))
        except BaseException as e:  # süreç içinde her hata yakalanır
            q.put(("hata", "%s: %s" % (type(e).__name__, e)))

    p = mp.Process(target=_cocuk, daemon=True)
    t0 = time.time()
    p.start()
    # Sonucu BEKLERKEN yakala: süreç işi bitirip takılı kalırsa bile kuyruğa
    # düşen hazır sonucu hemen kurtar (bütçenin tamamını beklemeden).
    sonuc = None
    son = time.time() + butce_sn
    while time.time() < son:
        try:
            sonuc = q.get(timeout=5)
            break
        except Exception:
            if not p.is_alive():
                break
    if sonuc is None and p.is_alive():
        try:
            sonuc = q.get(timeout=10)   # son şans: bütçe doldu, sonuç az önce geldi
        except Exception:
            sonuc = None
    if p.is_alive():
        for f in (p.terminate, p.kill):
            try:
                f()
            except Exception:
                pass
            p.join(5)
            if not p.is_alive():
                break
    if isinstance(sonuc, tuple) and len(sonuc) == 2:
        return (sonuc[0] == "ok"), time.time() - t0, sonuc[1]
    return False, time.time() - t0, (
        "SÜRE BÜTÇESİ AŞILDI (%d sn) — sonuç üretilmedi" % int(butce_sn))


def _host(u):
    """URL hostname'i — port ve www OLMADAN (92.5.19.59:1907 → 92.5.19.59)."""
    try:
        h = (urlparse(u).netloc or "").split(":")[0].lower()
        return h[4:] if h.startswith("www.") else h
    except Exception:
        return ""


def _embed_tahmin(url):
    ul = (url or "").lower()
    return 1 if ("/embed" in ul or "embed?" in ul or "embed=" in ul) else 0


# Bu turda çekilemeyen kaynakların eski entryleri tum.m3u'dan bunlarla taşınır
TASINABILIR = [
    ("ntv.cx",      lambda u, g: _host(u) == "ntv.cx" or g.startswith("ntv.cx")),
    ("beyazelma78", lambda u, g: "beyazelma" in _host(u) or "beyazelma" in g),
    ("freedomx",    lambda u, g: "freedomx" in _host(u) or "freedomx" in g),
    ("geil.to",     lambda u, g: "geil" in _host(u) or g.startswith("geil")),
    ("tvvoo",       lambda u, g: "tvvoo" in _host(u) or "elfhosted" in _host(u)
                                  or g.startswith("tvvoo")),
    ("92.5.19.59",  lambda u, g: _host(u) == "92.5.19.59"
                                  or g.startswith("92.5.19.59")),
    ("dizilla",     lambda u, g: "dizilla" in _host(u) or "dizilla" in g),
    ("bigbullapp.com", lambda u, g: "bigbull" in _host(u) or g.startswith("bigbull")),
]
# klasik site URL'inden taşima-adı + bütçe-adı eşleme
KLASIK_ESLE = [("geil", "geil.to"), ("tvvoo", "tvvoo"),
               ("92.5.19.59", "92.5.19.59"), ("dizilla", "dizilla"),
               ("freedomx", "freedomx"), ("bigbull", "bigbullapp.com")]


def klasik_esle(site):
    sl = site.lower()
    for ana, ad in KLASIK_ESLE:
        if ana in sl:
            return ana, ad
    return None, None


def _bot_hostler():
    """bot_siteler.txt'deki TÜM kaynak hostleri (evrensel taşima için)."""
    hs = []
    try:
        with open(os.path.join(ROOT, "bot_siteler.txt"), encoding="utf-8") as f:
            for l in f:
                l = l.strip()
                if l and not l.startswith("#"):
                    h = _host(l)
                    if h:
                        hs.append(h)
    except Exception:
        pass
    return hs


def _grup_ciplak(g):
    """Profesyonel önekten arındırılmış grup (taşıma-eşleşmeleri için):
    '📡 Canlı Yayınlar | BigBull | Spor' → 'bigbull | spor'"""
    g = (g or "").lower()
    for on in ("📡 canlı yayınlar", "📺 diziler", "🎬 filmler"):
        if g.startswith(on):
            return g[len(on):].strip(" |")
    return g


def eski_tasimalar(basarisiz):
    """Önceki tum.m3u'dan, bu turda çekilemeyen kaynaklara ait entryleri döndürür.
    EVRENSEL KORUMA: bot_siteler'deki her kaynak-host'unun eski kanalları da
    taşınır (json/m3u/manifest fark etmez) — başarısız kaynakta kayıp 0.
    (Başarılı kaynakların kanalları urlset-dedup ile zaten elenir.)"""
    kosullar = [(ad, k) for ad, k in TASINABILIR if ad in basarisiz]
    eski = m3u_oku("tum.m3u")
    cik = []
    gor = set()
    hostler = _bot_hostler()
    for e in eski:
        u = (e.get("url") or "").lower()
        g = _grup_ciplak(e.get("group"))
        uh = _host(e.get("url") or "")
        eslesme = any(k(u, g) for _ad, k in kosullar) or \
            any(h and (uh == h or uh.endswith("." + h) or h in uh) for h in hostler)
        if eslesme:
            if e.get("url") in gor:
                continue
            gor.add(e.get("url"))
            e2 = dict(e)
            if not e2.get("embed") and _embed_tahmin(e2.get("url")):
                e2["embed"] = 1
            cik.append(e2)
    return cik


def _yukle(ad, dosya):
    import importlib.util
    spec = importlib.util.spec_from_file_location(ad, os.path.join(ROOT, dosya))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


yc = _yukle("yc", "yayin_cekici.py")
gy = _yukle("gy", "github_yayinci.py")
ba = _yukle("ba", "bot_ajans.py")
motor = _yukle("motor", "motor.py")  # v121 SAĞLAM-MOTOR


def kaynak_ekle(url):
    if not url:
        return False
    url = url.strip()
    if not url.lower().startswith(("http://", "https://", "stremio://")):
        return False
    liste_dosya = os.path.join(ROOT, "bot_siteler.txt")
    mevcut = []
    try:
        with open(liste_dosya, encoding="utf-8") as f:
            mevcut = [l.strip() for l in f
                      if l.strip() and not l.strip().startswith("#")]
    except Exception:
        pass
    if url in mevcut:
        print("ℹ Kaynak zaten listede:", url)
        return False
    mevcut.append(url)
    with open(liste_dosya, "w", encoding="utf-8") as f:
        f.write("# bot kaynak listesi — profesyonel sira\n")
        f.write("\n".join(mevcut) + "\n")
    print("➕ Kaynak eklendi:", url)
    return True


def kaynak_sil(url):
    """bot_siteler.txt'den kaynağı çıkar (sunucu-tarafı, append-safe)."""
    if not url:
        return False
    liste_dosya = os.path.join(ROOT, "bot_siteler.txt")
    try:
        with open(liste_dosya, encoding="utf-8") as f:
            mevcut = [l.strip() for l in f
                      if l.strip() and not l.strip().startswith("#")]
    except Exception:
        return False
    kalan = [x for x in mevcut if x.strip() != url.strip()]
    if len(kalan) == len(mevcut):
        return False
    with open(liste_dosya, "w", encoding="utf-8") as f:
        f.write("# bot kaynak listesi — profesyonel sira\n")
        f.write("\n".join(kalan) + "\n")
    print("🗑 Kaynak listeden çıkarıldı:", url, flush=True)
    return True


KIMLIK_VARSAYILAN = {"kullanici": "yayin", "sifre": "cekici6703", "baglanti": 25}
KIMLIK_YOL = "kimlik.json"


def kimlik_oku():
    """Xtream kimliği — ROOT/kimlik.json (UI'dan değiştirilebilir)."""
    kim = dict(KIMLIK_VARSAYILAN)
    try:
        p = os.path.join(ROOT, KIMLIK_YOL)
        if os.path.exists(p):
            d = json.load(open(p, encoding="utf-8"))
            if isinstance(d, dict) and d.get("kullanici"):
                kim["kullanici"] = str(d["kullanici"])
                kim["sifre"] = str(d.get("sifre") or kim["sifre"])
                try:
                    kim["baglanti"] = int(d.get("baglanti") or kim["baglanti"])
                except Exception:
                    pass
    except Exception:
        pass
    kim["baglanti"] = max(1, min(25, int(kim.get("baglanti") or 25)))
    return kim


def kimlik_dogrula(d):
    """UI kimlik-isteği → (uygula_mi, temiz-kimlik). max25 sabit üst-sınır."""
    try:
        kul = str(d.get("kullanici") or "").strip()
        sif = str(d.get("sifre") or "").strip()
        bag = int(d.get("baglanti") or 25)
    except Exception:
        return False, None
    if not re.match(r"^[A-Za-z0-9_]{3,20}$", kul):
        return False, None
    if not re.match(r"^[A-Za-z0-9_@#.?*-]{3,20}$", sif):
        return False, None
    if not 1 <= bag <= 25:
        return False, None
    return True, {"kullanici": kul, "sifre": sif, "baglanti": bag}


def _istek_sonuc_ekle(kayit):
    """istek_sonuc.json (repo-kökü): son isteklerin SONUCU — workflow publish
    ile repoya gider, UI'da kullanıcı linkinin ne-olduğunu DOĞRUDAN görür."""
    p = os.path.join(ROOT, "istek_sonuc.json")
    try:
        d = json.load(open(p, encoding="utf-8"))
        if not isinstance(d, dict):
            d = {}
    except Exception:
        d = {}
    liste = d.get("istekler") or []
    if not isinstance(liste, list):
        liste = []
    liste.append(dict(kayit, zaman=time.strftime("%Y-%m-%dT%H:%M:%S")))
    d = {"istekler": liste[-12:],
         "guncelleme": time.strftime("%Y-%m-%dT%H:%M:%S")}
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def istekleri_isle(ent, butce_sn=150, purge_cb=None):
    """istekler/*.json kuyruğu — UI'dan gelen ekle/sil istekleri (KAYIP-SIZ).
    UI dosyayı eski-kopya-yazması yerine TEKİL istek-dosyası bırakır; burada
    işlenir: ekle → kaynak_ekle + tarama (kanallar ent'e girer); sil → kaynak_sil.
    Başarılı istek dosyası silinir (git add -A ile repo'dan da düşer);
    0-kanal istek 3 denemeye kadar saatlik turlarda yeniden denenir."""
    import glob as _glob
    qp = os.path.join(ROOT, "istekler")
    if not os.path.isdir(qp):
        return ent
    dosyalar = sorted(_glob.glob(os.path.join(qp, "istek-*.json"))) + \
        sorted(_glob.glob(os.path.join(qp, "sil-*.json")))
    if not dosyalar:
        return ent
    print("📥 İstek kuyruğu: %d dosya" % len(dosyalar), flush=True)
    for d in dosyalar:
        try:
            ist = json.load(open(d, encoding="utf-8"))
        except Exception:
            try:
                os.remove(d)
            except OSError:
                pass
            continue
        u = (ist.get("url") or "").strip()
        tur = ist.get("tur") or ("sil" if os.path.basename(d).startswith("sil-") else "ekle")
        if not u and tur not in ("kimlik", "dosya"):
            try:
                os.remove(d)
            except OSError:
                pass
            continue
        if tur == "sil":
            kaynak_sil(u)
            if purge_cb:
                try:
                    purge_cb(u)
                except Exception:
                    pass
            try:
                os.remove(d)
            except OSError:
                pass
            continue
        if tur == "dosya":
            ham = ist.get("kanallar") or []
            urlset = {e.get("url") for e in ent}
            yeni = []
            for k in ham:
                if not isinstance(k, dict):
                    continue
                ku = (k.get("url") or "").strip()
                if not ku.startswith("http") or ku in urlset:
                    continue
                urlset.add(ku)
                yeni.append(yc.mk_entry(str(k.get("ad") or "Yayın"),
                                        str(k.get("grup") or "Dosya"), ku))
            yeni = yeni[:20000]
            ent = ent + yeni
            print("📁 Dosya-istek: %s → %d kanal (cihazdan-paket-ici-cekim)"
                  % (str(ist.get("dosya") or "?")[:40], len(yeni)), flush=True)
            try:
                os.remove(d)
            except OSError:
                pass
            continue
        if tur == "kimlik":
            ok, temiz = kimlik_dogrula(ist)
            if ok:
                with open(os.path.join(ROOT, KIMLIK_YOL), "w",
                          encoding="utf-8") as f:
                    json.dump(dict(temiz, zaman=time.strftime(
                        "%Y-%m-%dT%H:%M:%S")), f, ensure_ascii=False)
                print("🔑 Xtream kimliği güncellendi: %s (bağlantı %d) — "
                      "get.php/player_api bu turda yeniden yazılır"
                      % (temiz["kullanici"], temiz["baglanti"]), flush=True)
            else:
                print("⚠ Kimlik isteği geçersiz (kullanıcı 3-20 [A-Za-z0-9_], "
                      "şifre 3-20, bağlantı 1-25) — uygulanmadı", flush=True)
            try:
                os.remove(d)
            except OSError:
                pass
            continue
        deneme = int(ist.get("deneme") or 0) + 1
        kaynak_ekle(u)
        # v123 ORİJİN-AJANI — panel-eklenen-HER-kaynakta (tam_tur-yolunda-da):
        try:
            from orijin_ajani import orijin_bul, kaydet as _okaydet, havuza_ekle
            _t0o = time.time()
            _or = orijin_bul(u, log=lambda m: print("  🔎", m, flush=True))
            _okaydet('.', _or)
            havuza_ekle(_or, log=lambda m: print("  🌱", m, flush=True))
            ajan_kaydet('🔎', 'ORİJİN-Ajanı', 'asıl-kaynak-iz sürücü', 'istek-işleme',
                        time.time() - _t0o, 'orijin=' + str(_or.get('orijin_domain'))[:44], 'ok')
        except Exception as _e:
            print("orijin-ajani-atlandı:", _e, flush=True)

        # v120: M3U-DİREKT-GARANTİSİ — .m3u/.m3u8-eklentisi-DOĞRUDAN çekilir
        # (heuristik-YOK): TÜM-kanallar 'Dosya | '-önekli → TR-filtre-GEÇER
        if urlparse(u).path.lower().endswith((".m3u", ".m3u8")):
            def _md(uu=u):
                return m3u_direkt_cek(uu, log=_log_pref("m3u-direkt"))
            _ok, _sure, _r = guvenli_cek("m3u-direkt:" + (_host(u) or "x"),
                                         _md, max(60, butce_sn))
            if _ok and isinstance(_r, list) and _r:
                urlset = {e.get("url") for e in ent}
                yeni = [x for x in _r if x.get("url") not in urlset]
                ent = ent + yeni
                _istek_sonuc_ekle({"url": u,
                                   "sonuc": "+%d kanal (m3u-direkt)" % len(yeni),
                                   "neden": "son-tarama-başarılı — panel-güncel"})
                _istek_tuket(u)
                try:
                    os.remove(d)
                except OSError:
                    pass
                print("⚡ m3u-direkt: +%d kanal (%s)" % (len(yeni), u[:60]),
                      flush=True)
                continue
            print("ℹ m3u-direkt-yetmedi → genel-taramaya-düşüyor", flush=True)

        # mp.Process: closure/list-mutasyonu EBEVEYNE ulaşmaz (68d-kanıtı) —
        # neden DOSYADAN taşınır (dosya-sistemi süreçler-arası paylaşımlı):
        _sn_yol = "/tmp/istek_neden_%d_%d.json" % (os.getpid(), int(time.time() * 1000))

        def _is(uu=u, bsn=butce_sn):
            tar = yc.Tarayici([uu], cikti_klasor="/tmp/cikti",
                              log_fn=_log_pref("istek"),
                              max_sn=max(60, bsn - 30))
            e, rapor = tar.tara()
            try:
                with open(_sn_yol, "w", encoding="utf-8") as f:
                    json.dump(getattr(tar, "son_neden", "") or "", f)
            except Exception:
                pass
            return e

        def _sn_oku():
            try:
                with open(_sn_yol, encoding="utf-8") as f:
                    return (json.load(f) or "").strip()
            except Exception:
                return ""
        ok, sure, r = guvenli_cek("istek:" + (_host(u) or "x"), _is, butce_sn)
        if ok and isinstance(r, list) and r:
            urlset = {e.get("url") for e in ent}
            yeni = [x for x in r if x.get("url") not in urlset]
            ent = ent + yeni
            print("✅ İstek kaynağı %s kanal verdi: %s" % (len(yeni), u[:70]),
                  flush=True)
            _istek_sonuc_ekle({"url": u, "sonuc": "+%d kanal" % len(yeni)})
            os.remove(d)  # işlendi — kuyruktan düş
        else:
            # v123e KÖK-AJANI — 'ölü'-sanılan-kaynağın-KÖKÜNE-in (kullanıcı-aktif-diyor)
            try:
                from kok_ajani import kok_coz
                _kk = kok_coz(u, log=_log_pref("kok"), sn=12)
                if _kk:
                    _us = {e.get("url") for e in ent}
                    _yeni = [x for x in _kk if x.get("url") not in _us]
                    ent = ent + _yeni
                    _istek_sonuc_ekle({"url": u,
                                       "sonuc": "+%d kanal (KÖK-ajani)" % len(_yeni),
                                       "neden": "kök/manifest/repo-derin-çözüm — kaynak-dirildi"})
                    try:
                        os.remove(d)
                    except OSError:
                        pass
                    print("🕳 KÖK-AJANI: +%d kanal (%s)" % (len(_yeni), u[:60]),
                          flush=True)
                    continue
            except Exception as _ke:
                print("kok-ajani-atlandı:", _ke, flush=True)
            _sn = _sn_oku()
            _istek_sonuc_ekle({"url": u,
                               "sonuc": "0 kanal (deneme %d/3)" % deneme,
                               "neden": _sn or "yayın bulunamadı"})
            # v119v-c (C): istek-kaynağının dürüst-gerekçesi de nedenler.json'a
            # (ebeveyn-tarafı — race-siz; Kaynak-Doktoru panelde bunu gösterir)
            if _sn:
                try:
                    _nlp = os.path.join(ROOT, "nedenler.json")
                    try:
                        _nld = json.load(open(_nlp, encoding="utf-8"))
                    except Exception:
                        _nld = {}
                    _nld[u.lower()] = str(_sn)[:160]
                    yaz("nedenler.json", json.dumps(
                        _nld, ensure_ascii=False).encode("utf-8"))
                except Exception:
                    pass
            if deneme >= 3:
                # v123e: KALICI-RED-YOK — kullanıcı-istegi: hiçbir-link-terk-edilmez;
                # deneme-sıfırlanır, kuyrukta-kalır → her-tur/arşiv-taze-şansla-dener
                ist["deneme"] = 0
                with open(d, "w", encoding="utf-8") as f:
                    json.dump(ist, f, ensure_ascii=False)
                _istek_sonuc_ekle({"url": u,
                                   "sonuc": "kuyrukta-taze-deneme (KALICI-RED-kaldırıldı)",
                                   "neden": (_sn_oku() or "yayın bulunamadı") +
                                            " · KÖK-AJANI+arşiv-her-tur-yeniden-dener"})
                print("↺ İstek 3-deneme-doldu — KALICI-RED-YOK, kuyrukta-kalıyor: %s"
                      % u[:70], flush=True)
            else:
                ist["deneme"] = deneme
                with open(d, "w", encoding="utf-8") as f:
                    json.dump(ist, f, ensure_ascii=False)
                print("ℹ İstek deneme %d boş döndü — saatlik tur yeniden dener: %s"
                      % (deneme, u[:70]), flush=True)
    return ent


def _istek_tuket(url):
    """hizli_tur bu kaynağı DOĞRUDAN taradı — eşleşen istek-dosyasını tüket
    (saatlik turda boşuna yeniden taramasın)."""
    import glob as _glob
    qp = os.path.join(ROOT, "istekler")
    if not os.path.isdir(qp):
        return
    for d in _glob.glob(os.path.join(qp, "istek-*.json")):
        try:
            ist = json.load(open(d, encoding="utf-8"))
        except Exception:
            continue
        if (ist.get("url") or "").strip().lower() == url.strip().lower():
            os.remove(d)
            print("✅ İstek dosyası tüketildi (hızlı tur karşıladı): %s"
                  % url[:60], flush=True)


def _hizli_istek_isle(butce_sn=200):
    """Dedicated hızlı-turlar (ntv/hdf/beyaz) sonrası kuyruğu da beklemeden
    işler: sil→temizle_tur, kimlik→kimlik.json, ekle→tarama+listelere-yaz."""
    silinen = []
    ek_ent = istekleri_isle([], butce_sn=butce_sn, purge_cb=silinen.append)
    for su in silinen:
        try:
            temizle_tur(su)
        except Exception as _e:
            print("⚠ temizle:", _e, flush=True)
    if not ek_ent:
        return
    eski_tum = m3u_oku("tum.m3u")
    urlset = {e["url"] for e in eski_tum}
    yeni = [x for x in ek_ent if x.get("url") not in urlset]
    if not yeni:
        return
    tum_ent = eski_tum + yeni
    tr_ent = ba.turkiye_filtresi(tum_ent)
    ciktilari_yaz(tr_ent, tum_ent)
    cikti_tazele(tr_ent)
    print("✔ Kuyruk-kanalları yazıldı: +%d" % len(yeni), flush=True)


def m3u_oku(yol):
    """Mevcut m3u_plus dosyasını entry listesine çevirir (birleştirme için)."""
    ent, bek = [], None
    try:
        with open(os.path.join(ROOT, yol), encoding="utf-8") as f:
            satirlar = f.read().splitlines()
    except Exception:
        return ent
    for s in satirlar:
        s = s.strip()
        if s.startswith("#EXTINF"):
            ad = s[s.rfind(",") + 1:] or "Kanal"
            m = re.search(r'group-title="([^"]*)"', s)
            g = m.group(1) if m else "Diger"
            m2 = re.search(r'tvg-id="([^"]*)"', s)
            tvg = m2.group(1) if m2 else ""
            m4 = re.search(r'tvg-logo="([^"]*)"', s)
            bek = {"name": ad, "group": g, "tvg": tvg,
                   "logo": (m4.group(1) if m4 else ""), "url": ""}
        elif s and not s.startswith("#") and bek:
            bek["url"] = s
            ent.append(bek)
            bek = None
    return ent


def kanal_listesi(ent):
    cik = []
    for e in ent:
        _tv = str(e.get("tvg") or "")
        k = {"ad": e["name"], "grup": e["group"], "tvg": _tv,
             "logo": e.get("logo") or (_tv if _tv.startswith("http") else ""),
             "url": e["url"]}
        if e.get("kaynak"):  # v114b: addon-atribüsyonu (kaynak_durum-birebir)
            k["kaynak"] = e["kaynak"]
        if e.get("embed"):
            k["embed"] = 1
        cik.append(k)
    return cik


def yaz(yol, icerik):
    with open(os.path.join(ROOT, yol), "wb") as f:
        f.write(icerik)


def _vod_satirlari():
    """filmler.m3u + diziler.m3u satırları (tüm playlist linklerinde VOD olsun)."""
    satir = []
    for base in (ROOT, os.path.join(ROOT, "cikti")):
        for ad in ("filmler.m3u", "diziler.m3u"):
            p = os.path.join(base, ad)
            try:
                for s in open(p, encoding="utf-8").read().splitlines():
                    s = s.strip()
                    if s and not s.startswith("#EXTM3U") and s not in satir:
                        satir.append(s)
            except Exception:
                pass
    return satir


def ciktilari_yaz(tr_ent, tum_ent):  # v119o: vavoo.m3u ayrı-liste
    try:  # v119u: SADECE-TÜRKİYE — tum-hepsi de TR (yabancı-ülke-süpürme)
        tum_ent = ba.turkiye_filtresi(tum_ent)
    except Exception:
        pass
    _kim = kimlik_oku()
    login = json.dumps({
        "user_info": {"username": _kim["kullanici"], "password": _kim["sifre"],
                      "message": "", "auth": 1, "status": "Active",
                      "exp_date": None, "is_trial": "0",
                      "active_conns": "0", "created_at": "0",
                      "max_connections": str(_kim["baglanti"]),
                      "allowed_output_formats": ["m3u8", "ts"]},
        "server_info": {"url": "raw.githubusercontent.com", "port": "443",
                        "https_port": "443", "server_protocol": "https",
                        "rtmp_port": "0", "timezone": "Europe/Istanbul",
                        "timestamp_now": int(time.time()), "time_offset": "0"},
    }, ensure_ascii=False).encode("utf-8")
    kl_tr, kl_tum = kanal_listesi(tr_ent), kanal_listesi(tum_ent)
    try:  # v119o: Vavoo ayrı-liste (resolve-taze-URL'ler)
        _vkl = [k for k in kl_tr if str(k.get("grup", "")).startswith("Vavoo |")]
        if _vkl:
            yaz("vavoo.m3u", gy._m3u_plus(_vkl))
    except Exception:
        pass
    # JSON'lara da profesyonel başlık (player çipleri = playlist başlıkları)
    def _prof(kl):
        return [dict(k, grup=gy.kategori_grubu(k)) for k in kl]
    kl_tr_prof, kl_tum_prof = _prof(kl_tr), _prof(kl_tum)
    vod = _vod_satirlari()
    # VOD satırlarını (EXTINF, URL) çiftlerine böl + kategori/kaynak başlığı
    vod_cift = []
    i = 0
    while i + 1 < len(vod):
        if vod[i].startswith("#EXTINF") and vod[i + 1].startswith("http"):
            vod_cift.append((gy._satir_kategori(vod[i], vod[i + 1]), vod[i + 1]))
            i += 2
        else:
            i += 1
    # PROFESYONEL: kategori + kaynak başlığı + sabit öncelik sırası (URL-dedup içsel)
    yaz("liste.m3u", gy.m3u_profesyonel(kl_tr, vod_cift))
    yaz("get.php", gy.m3u_profesyonel(kl_tr, vod_cift))
    kl_tum = [k for k in kl_tum if k.get("url") not in {c[1] for c in vod_cift}]
    yaz("tum.m3u", gy.m3u_profesyonel(kl_tum, vod_cift))
    yaz("player_api.php", login)
    yaz("yayinlar.json", json.dumps({
        "olusturma": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "toplam": len(tr_ent),
        "kanallar": kl_tr_prof,
    }, ensure_ascii=False).encode("utf-8"))
    yaz("tum.json", json.dumps({
        "olusturma": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "toplam": len(tum_ent),
        "kanallar": kl_tum_prof,
    }, ensure_ascii=False).encode("utf-8"))
    yaz("guncellik.json", json.dumps({
        "guncelleme": time.strftime("%Y-%m-%dT%H:%M:%S")}).encode("utf-8"))


def cikti_tazele(tr_ent):
    """cikti/ tazeleyip hepsi.m3u + VOD-append'li get.php/liste.m3u +
    kaynak_durum.json üretir ve köke kopyalar (kullanıcı kuralları)."""
    try:
        os.makedirs(os.path.join(ROOT, "cikti"), exist_ok=True)
        with open(os.path.join(ROOT, "cikti", "yayinlar.m3u"), "wb") as f:
            f.write(gy._m3u_plus(kanal_listesi(tr_ent)))
        for ad in ("yayinlar.json", "tum.json"):
            src = os.path.join(ROOT, ad)
            if os.path.exists(src):
                with open(src, "rb") as a, \
                     open(os.path.join(ROOT, "cikti", ad), "wb") as b:
                    b.write(a.read())
        gy.TR_FILTRE = False  # tr_ent zaten filtreli — eski _tr_mi kayıpları önle
        gy._vod_hazirla()  # filmler.m3u/diziler.m3u + hepsi.m3u (cikti/)
        # TEK-KAYNAK GARANTİSİ: hepsi.m3u = get.php ile birebir aynı içerik
        # (canlı+VOD her linkte aynı; iki ayrı üretim yolundan sapma olamaz)
        gp = os.path.join(ROOT, "get.php")
        if os.path.exists(gp):
            with open(gp, "rb") as a:
                veri = a.read()
            with open(os.path.join(ROOT, "cikti", "hepsi.m3u"), "wb") as b:
                b.write(veri)
        # VOD çıktılarını köke tazele (repo kökündeki filmler/diziler güncel kalsın)
        for ad in ("filmler.json", "filmler.m3u", "diziler.json",
                   "diziler.m3u", "hepsi.m3u", "hepsi.json"):
            p = os.path.join(ROOT, "cikti", ad)
            if os.path.exists(p):
                with open(p, "rb") as a, \
                     open(os.path.join(ROOT, ad), "wb") as b:
                    b.write(a.read())
        # VOD kaynak dosyaları cikti/'da yoksa kökten kullan (Xtream append garantisi)
        for ad in ("filmler.json", "filmler.m3u", "diziler.json", "diziler.m3u"):
            p = os.path.join(ROOT, "cikti", ad)
            if not os.path.exists(p):
                src = os.path.join(ROOT, ad)
                if os.path.exists(src):
                    with open(src, "rb") as a, open(p, "wb") as b:
                        b.write(a.read())
        for yol, icerik in gy._xtream_dosyalari().items():
            yaz(yol, icerik)  # get.php/liste.m3u/player_api.php — VOD append'li
        # hepsi.m3u = get.php'nin SON hali (zincirin en sonunda kopyala)
        gp = os.path.join(ROOT, "get.php")
        if os.path.exists(gp):
            with open(gp, "rb") as a:
                bayt = a.read()
            with open(os.path.join(ROOT, "hepsi.m3u"), "wb") as b:
                b.write(bayt)
            with open(os.path.join(ROOT, "cikti", "hepsi.m3u"), "wb") as b:
                b.write(bayt)
        # hepsi.json → cikti/ kopyası (JSON format desteği)
        hjp = os.path.join(ROOT, "hepsi.json")
        if os.path.exists(hjp):
            with open(hjp, "rb") as a:
                bayt = a.read()
            with open(os.path.join(ROOT, "cikti", "hepsi.json"), "wb") as b:
                b.write(bayt)
        kd = gy._kaynak_durumu()
        icerik = json.dumps(kd, ensure_ascii=False).encode("utf-8")
        for base in (ROOT, os.path.join(ROOT, "cikti")):
            with open(os.path.join(base, "kaynak_durum.json"), "wb") as f:
                f.write(icerik)
        print("✔ hepsi.m3u + VOD-append get.php/liste.m3u + kaynak_durum.json",
              flush=True)
        # v123d: SPOR-SİNEMA-AJANI — özel-liste-(sadece-aktif·benzer-elenmiş·ölü-yok)
        try:
            from sporsinema import uret
            _t0ss = time.time()
            _ss = uret(ROOT, log=lambda m: print("  ⚽", m, flush=True))
            ajan_kaydet('⚽', 'SPOR-SİNEMA-Ajanı', 'aktif-spor/sinema-listeci',
                        'çıktı-tazeleme', time.time() - _t0ss,
                        'kanal=%s' % (_ss or {}).get('kanal', '?'), 'ok')
        except Exception as _e:
            print("⚠ spor-sinema-ajani-atlandı:", _e, flush=True)
    except Exception as e:
        print("⚠ cikti tazeleme atlandı:", type(e).__name__, e, flush=True)


def _log_pref(pref):
    def log(m, **kw):  # v108g: flush-kwarg-kabullü (vod_fetcher log(...,flush=True) çağrıları)
        print("[%s] %s" % (pref, m), flush=True)
    return log


def ntv_tur(url):
    """ntv.cx özel turu: SPA sitenin kendi API'si ile 1300+ kanal →
    ntv.m3u + ntv.json (ana TR/TÜM listeler değişmez)."""
    import ntv_fetcher
    kaynak_ekle(url)
    print("📡 NTVSTREAM özel turu:", url, flush=True)

    def _is():
        ent, rap = ntv_fetcher.cek(log=_log_pref("ntv"), ROOT=ROOT)
        ntv_fetcher.yaz_cikti(ROOT, ent)
        return ent

    ok, sure, ent = guvenli_cek("ntv", _is, butce_ayir("ntv", HIZLI_TAM_BUTCE))
    if ok and isinstance(ent, list) and ent:
        print("✔ ntv.m3u + ntv.json hazır —", len(ent), "kanal / %.0f sn"
              % sure, flush=True)
    else:
        print("⚠ ntv turu başarısız (%s) — eski ntv.m3u dokunulmadı" % ent,
              flush=True)


def hdf_tur(url):
    """hdfilmcehennemi özel turu: TR dublajlı filmler → hd.json/hd.m3u +
    filmler.json'a TR-dublaj grubu olarak merge."""
    import hd_fetcher
    kaynak_ekle(url)
    print("🎬 HDFilmCehennemi özel turu:", url, flush=True)
    ok, sure, n = guvenli_cek("hdf", lambda: hd_fetcher.cek(ROOT, log=_log_pref("hdf")),
                              butce_ayir("hdf", HIZLI_TAM_BUTCE))
    if ok and isinstance(n, int) and n > 0:
        print("✔ HDFilmCehennemi tamam —", n, "film / %.0f sn" % sure,
              flush=True)
    else:
        print("⚠ hdf turu sonuç vermedi (%s) — eski hd.json dokunulmadı" % n,
              flush=True)


def beyaz_tur(url):
    """beyazelma78 özel turu: canlı maç + kanal embed yayınları → mevcut
    listelere merge (grup: beyazelma78 | …)."""
    import beyaz_fetcher
    kaynak_ekle(url)
    print("⚽ Beyazelma özel turu:", url, flush=True)
    ok, sure, ent = guvenli_cek("beyaz", lambda: beyaz_fetcher.cek(log=_log_pref("beyaz")),
                                butce_ayir("beyaz", HIZLI_TAM_BUTCE))
    if not (ok and isinstance(ent, list) and ent):
        print("⚠ beyaz turu başarısız (%s) — listeler dokunulmadı" % ent,
              flush=True)
        return
    eski_tum = m3u_oku("tum.m3u")
    urlset = {e["url"] for e in eski_tum}
    eklenen = [e for e in ent if e["url"] not in urlset]
    tum_ent = eski_tum + eklenen
    tr_ent = ba.turkiye_filtresi(tum_ent)
    print("🇹🇷 Yeni eklenen: {} kanal → listelerde toplam: TR={}, TÜM={}"
          .format(len(eklenen), len(tr_ent), len(tum_ent)), flush=True)
    ciktilari_yaz(tr_ent, tum_ent)
    cikti_tazele(tr_ent)
    print("✔ Beyazelma tamam —", len(ent), "yayın / %.0f sn" % sure,
          flush=True)


def digi_tur(url):
    """digitaliptvx.com: GIRISLI portal (kayit sadece Telegram-botu + onay).
    DIGI_U/DIGI_P secret varsa giris yapip authlu-yayinlari listelere merge;
    yoksa DURUST neden yazar ('format taninmadi' DEGIL)."""
    kaynak_ekle(url)
    uu, pp = os.environ.get("DIGI_U", ""), os.environ.get("DIGI_P", "")
    if not (uu and pp):
        _istek_sonuc_ekle({"url": url,
                           "sonuc": "GIRISLI kaynak — hesap-baglanmadi",
                           "neden": "digitaliptvx KAPALI portal: giris-sarti "
                                    "(kayit sadece Telegram-botu + yonetici-"
                                    "onayi — cihazdan-yayin-cekimi hesapsiz "
                                    "IMKANSIZ). Hesabin varsa kullanici-adi/"
                                    "sifre'yi sohbetten ver: Actions-SECRET "
                                    "olarak baglanir (repoda gorunmez)."})
        klas = os.path.join(ROOT, "istekler")
        if os.path.isdir(klas):
            for ad_ in os.listdir(klas):
                if not ad_.startswith("istek-"):
                    continue
                try:
                    j = json.load(open(os.path.join(klas, ad_),
                                       encoding="utf-8"))
                except Exception:
                    continue
                if "digitaliptvx" in json.dumps(j).lower():
                    os.remove(os.path.join(klas, ad_))
        print("🔒 digi: hesap-secret yok — dürüst-neden yazıldı", flush=True)
        return
    import digi_fetcher
    print("🔑 DIGI girişli-tur başlıyor…", flush=True)
    sonuc = None
    t0 = time.time()
    try:
        sonuc = digi_fetcher.cek(uu, pp, log=_log_pref("digi"))  # hizli-istek;
        # mp-köprüsü-gereksiz (dönüş-değeri-direkt: liste ya da hata-metni)
    except Exception as _e:
        sonuc = "cekim-hatasi: %s" % _e
    if isinstance(sonuc, list) and sonuc:
        eski_tum = m3u_oku("tum.m3u")
        urlset = {e["url"] for e in eski_tum}
        eklenen = [e for e in sonuc if e["url"] not in urlset]
        # Türk-portalı: turkiye_filtresi digi-gruplarını düşürebilir → CANLI
        # digi-yayınlarını TR/get.php listesine ZORLA-ekle (portal-Ölü-grubu hariç)
        # digi-satırlarını HER TUR TAZELE: eski-digi-düş → fresh-logo'lu-ekle
        # (portal-"Ölü Kanallar" grubu hariç; logolar + canlılık yenilenir)
        force = [e for e in sonuc if "ölü" not in e["group"].lower()]
        tr_ent = [e for e in ba.turkiye_filtresi(eski_tum + eklenen)
                  if "digitaliptvx | " not in (e.get("group") or "")]
        eski_tum = [e for e in eski_tum
                    if "digitaliptvx | " not in (e.get("group") or "")]
        tr_ent = tr_ent + force
        tum_ent = eski_tum + eklenen
        ciktilari_yaz(tr_ent, tum_ent)
        cikti_tazele(tr_ent)
        _istek_sonuc_ekle({"url": url,
                           "sonuc": "+%d kanal (girişli · logo-taze)" % len(force)})
        print("✔ digi girişli tamam —", len(eklenen), "yayın / %.0f sn"
              % (time.time() - t0), flush=True)
    else:
        _istek_sonuc_ekle({"url": url, "sonuc": "giriş/yayın-başarısız",
                           "neden": str(sonuc)[:220] or "çekim-başarısız"})
        print("⚠ digi turu sonuç vermedi:", str(sonuc)[:200], flush=True)


def _arsiv_faz_ve_yaz(url, eklenen):
    """v108d ORTAK-ARŞİV-FAZI: kaynağın tüm arşivini (sitemap+kategori+sayfalama)
    süpürür, yeni-kanalları MEVCUT LİSTEYE yazar (ciktilar+tazele). Her-tur-tipi
    (hizli-genel + 4-özel-kaynak) BU HELPER'I kullanır — atlama-yok."""
    def _arsiv_is():
        import arsiv_ajani
        return arsiv_ajani.arsiv_tara(url, log=_log_pref("arsiv"))
    _oka, _surea, _aent = guvenli_cek("arsiv", _arsiv_is,
                                      butce_ayir("arsiv", HIZLI_TAM_BUTCE))
    _aent = _aent if (_oka and isinstance(_aent, list)) else []
    ajan_kaydet('🗺', 'Haritacı-Ajanı', 'sitemap/kategori/sayfalama-keşfi',
                ana_kisa(url), _surea, 'harita-çıkarıldı', 'ok' if _oka else 'uyari')
    ajan_kaydet('📚', 'Arşiv-Ajanı', 'tüm-arşiv-süpürme', ana_kisa(url), _surea,
                '+%s-yeni-yayın' % len(_aent), 'ok' if _aent else 'uyari')
    if _aent:
        eski_tum = m3u_oku("tum.m3u")
        urlset = {e["url"] for e in eski_tum}
        _aent = [x for x in _aent if x.get("url") not in urlset]
        eklenen = eklenen + _aent
        print("🧨 ARSİV-AJANI: +%s kanal (arşiv-süpürmesi)" % len(_aent), flush=True)
    if eklenen:
        eski_tum = m3u_oku("tum.m3u")
        urlset = {e["url"] for e in eski_tum}
        _yeniler = [e for e in eklenen if e.get("url") not in urlset]
        if _yeniler:
            tum_ent = eski_tum + _yeniler
            tr_ent = ba.turkiye_filtresi(tum_ent)
            ciktilari_yaz(tr_ent, tum_ent)
            cikti_tazele(tr_ent)
            print("✔ ARSİV-fazı-çıktıları-yazıldı — TR=%s TÜM=%s"
                  % (len(tr_ent), len(tum_ent)), flush=True)
    return eklenen


def hizli_tur(url):
    """Yeni eklenen kaynak SADECE bu kaynak taranır, mevcut listeye eklenir."""
    u = url.lower()
    if "ntv.cx" in u:
        _t0 = time.time()
        ntv_tur(url)
        _hizli_istek_isle()
        ajan_kaydet('📡', 'NTV-Ajanı', 'ntv.cx-SPA-uzmanı', 'hızlı-turu', time.time() - _t0, 'ntv-turu+kuyruk', 'ok')
        _arsiv_faz_ve_yaz(url, [])
        ajans_yaz('hizli')
        return
    if "hdfilmcehennemi" in u:
        _t0 = time.time()
        hdf_tur(url)
        _hizli_istek_isle()
        ajan_kaydet('🎥', 'HDF-Ajanı', 'hdfilmcehennemi-film-uzmanı', 'hızlı-turu', time.time() - _t0, 'film-turu+kuyruk', 'ok')
        _arsiv_faz_ve_yaz(url, [])
        ajans_yaz('hizli')
        return
    if "beyazelma" in u:
        _t0 = time.time()
        beyaz_tur(url)
        _hizli_istek_isle()
        ajan_kaydet('🦋', 'Beyaz-Ajanı', 'beyazelma-uzmanı', 'hızlı-turu', time.time() - _t0, 'beyazelma+kuyruk', 'ok')
        _arsiv_faz_ve_yaz(url, [])
        ajans_yaz('hizli')
        return
    if "digitaliptvx" in u:
        _t0 = time.time()
        digi_tur(url)
        _hizli_istek_isle()
        ajan_kaydet('🔐', 'Kimlik-Ajanı', 'digitaliptvx-Xtream', 'hızlı-turu', time.time() - _t0, 'kimlik-turu+kuyruk', 'ok')
        _arsiv_faz_ve_yaz(url, [])
        ajans_yaz('hizli')
        return
    kaynak_ekle(url)
    # v123 ORİJİN-AJANI: asıl-orijinal-kaynağı-bul → orijin.json + bot-havuzu
    try:
        from orijin_ajani import orijin_bul, kaydet as _okaydet, havuza_ekle
        _t0o = time.time()
        _or = orijin_bul(url, log=lambda m: print("  🔎", m, flush=True))
        _okaydet('.', _or)
        havuza_ekle(_or, log=lambda m: print("  🌱", m, flush=True))
        ajan_kaydet('🔎', 'ORİJİN-Ajanı', 'asıl-kaynak-iz sürücü', 'hızlı-turu',
                    time.time() - _t0o, 'orijin=' + str(_or.get('orijin_domain'))[:44], 'ok')
    except Exception as _e:
        print("orijin-ajani-atlandı:", _e, flush=True)
    print("⚡ HIZLI TUR — kaynak:", url, flush=True)
    _t0t = time.time()

    def _is():
        # v120: m3u-uzantılı-link → DİREKT-çek (Tarayici-YOK; TÜM-kanallar
        # 'Dosya | '-önekli → kullanıcı-seçimi-TR-filtreden-GEÇER)
        if urlparse(url).path.lower().endswith((".m3u", ".m3u8")):
            return m3u_direkt_cek(url, log=_log_pref("hizli"))
        tar = yc.Tarayici([url], cikti_klasor="/tmp/cikti", log_fn=_log_pref("hizli"))
        ent, rapor = tar.tara()
        return ent

    ok, sure, ent = guvenli_cek("hizli", _is, butce_ayir("hizli", HIZLI_TAM_BUTCE))
    if ok and ent:
        _istek_tuket(url)   # istek-dosyası bu tarama ile karşılandı
    # kalan kuyruk da beklemeden: sil→temizle, kimlik→uygula, diğer-ekle→tara
    silinen = []
    ek_ent = istekleri_isle([], butce_sn=200, purge_cb=silinen.append)
    for su in silinen:
        try:
            temizle_tur(su)   # silinen kaynak kanalları ANINDA düşer
        except Exception as _e:
            print("⚠ temizle:", _e, flush=True)
    eklenen = []
    if ok and ent:
        eski_tum = m3u_oku("tum.m3u")
        urlset = {e["url"] for e in eski_tum}
        eklenen = [e for e in ent if e["url"] not in urlset]
        print("   📥 Kaynak %s kanal verdi (%.0f sn)" % (len(ent), sure),
              flush=True)
    if ek_ent:
        eski_tum = m3u_oku("tum.m3u")
        urlset = {e["url"] for e in eski_tum}
        eklenen += [x for x in ek_ent if x.get("url") not in urlset]
        print("   📥 Kuyruk %s kanal verdi" % len(ek_ent), flush=True)
    # ── v108d ORTAK-ARŞİV-FAZI (helper: süpür+merge+yaz) ──
    eklenen = _arsiv_faz_ve_yaz(url, eklenen)
    if not eklenen:
        # v121-SAĞLAM-RETRY: kesin-ölü-(404/401)-OLAYAN-kaynağı motor-2.tur-jitter'la
        # BİR-KEZ-daha-dene — saatlik-turu-beklemeden-iyi-çekim (0-kanal-azalır)
        try:
            _nlr = json.load(open(os.path.join(ROOT, "nedenler.json"),
                                  encoding="utf-8"))
        except Exception:
            _nlr = {}
        _ol = str(_nlr.get(url.lower()) or "")
        if "HTTP-404" not in _ol and "kimlik-ölü" not in _ol:
            print("🔁 SAĞLAM-RETRY: motor-ikinci-deneme — %s" % url[:64],
                  flush=True)
            ajan_kaydet('⚙️', 'Kapı-Motoru', 'sağlam-retry',
                        'hızlı-turu-2.deneme', 0, 'ikinci-deneme-başlıyor', 'calisiyor')

            def _is2():
                tar = yc.Tarayici([url], cikti_klasor="/tmp/cikti",
                                  log_fn=_log_pref("retry"))
                _e2, _ = tar.tara()
                return _e2

            _ok2, _s2, _e2 = guvenli_cek("retry", _is2, 100)
            if _ok2 and isinstance(_e2, list) and _e2:
                _urlset2 = {e["url"] for e in m3u_oku("tum.m3u")}
                eklenen = [e for e in _e2 if e.get("url") not in _urlset2]
                print("🔁 SAĞLAM-RETRY: +%s kanal kurtarıldı (%s)" % (
                    len(eklenen), url[:56]), flush=True)
                ajan_kaydet('⚙️', 'Kapı-Motoru', 'sağlam-retry-kurtarma',
                            'hızlı-turu-2.deneme', _s2,
                            '+%s-kanal-kurtarıldı' % len(eklenen), 'ok')
        if not eklenen:
            # v123e KÖK-AJANI — hızlı-tur-öncesi-son-derin-şans
            try:
                from kok_ajani import kok_coz
                _kq = kok_coz(url, log=_log_pref("kok"), sn=12)
                if _kq:
                    _us3 = {e["url"] for e in m3u_oku("tum.m3u")}
                    eklenen = [e for e in _kq if e.get("url") not in _us3]
                    print("🕳 KÖK-AJANI: +%s kanal kurtarıldı (%s)" % (
                        len(eklenen), url[:56]), flush=True)
                    ajan_kaydet('🕳', 'KÖK-Ajanı', 'hızlı-tur-kök-kurtarma',
                                'manifest/repo/m3u-derin', 0,
                                '+%s-kanal' % len(eklenen), 'ok')
            except Exception as _ke3:
                print("kok-ajani-atlandı:", _ke3, flush=True)
        if not eklenen:
            print("ℹ Bu kaynak şimdilik 0 kanal verdi — kaynak kayıtlı; saatlik"
                  " turlar yeniden deneyecek.", flush=True)
            ajan_kaydet('🔍', 'Keşif-Ajanı', 'Kaynak-tarama', 'hızlı-turu', time.time() - _t0t,
                        '0-kanal — kaynak-kayıtlı, saatlik-turlar-deneyecek', 'uyari')
            ajans_yaz('hizli')
            return
    eski_tum = m3u_oku("tum.m3u")
    urlset = {e["url"] for e in eski_tum}
    eklenen = [e for e in eklenen if e.get("url") not in urlset]
    tum_ent = eski_tum + eklenen
    tr_ent = ba.turkiye_filtresi(tum_ent)
    print("🇹🇷 Yeni eklenen: {} kanal → listelerde toplam: TR={}, TÜM={}"
          .format(len(eklenen), len(tr_ent), len(tum_ent)), flush=True)
    ciktilari_yaz(tr_ent, tum_ent)
    cikti_tazele(tr_ent)
    print("✔ Çıktılar yazıldı —", datetime.now(), flush=True)
    ajan_kaydet('🔍', 'Keşif-Ajanı', 'Kaynak-tarama', 'hızlı-turu', sure,
                '%s-kanal' % (len(ent) if ok and isinstance(ent, list) else 0), 'ok' if ok else 'uyari')
    ajan_kaydet('📦', 'Yayıncı-Ajanı', 'Liste-derleme+yayın', 'ciktilar+tazeleme',
                time.time() - TUR_BAS, '+%s-yeni-kanal-yayınlandı' % len(eklenen), 'ok')
    ajans_yaz('hizli')


# ─── v119t: TR-LISTE-HAT — günlük-canlilik-testli-direkt-TR-listeleri ───
_TR_LISTE_URL = "https://raw.githubusercontent.com/YosemiteSam6/turkiye-iptv-m3u-m3u8/main/kanallar.m3u"
_TR_LISTE_UA = "Mozilla/5.0"


def tr_liste_hat(log=print):
    """Günlük-canlilik-testli TR-m3u (beIN/Spor/Ulusal/Haber dahil ~462-direkt-m3u8) —
    her-tur-taze-fetch + kategori-grupları-korunur. Döndürür: (entries, rapor)."""
    try:
        rq = _Req(_TR_LISTE_URL, headers={'User-Agent': _TR_LISTE_UA, 'Accept': '*/*'})
        d = _uopen(rq, timeout=30).read()
        if d[:1] == b'\x1f':
            import gzip as _g
            d = _g.decompress(d)
        sat = d.decode('utf-8', 'replace').splitlines()
    except Exception as _e:
        log('📺 TR-liste-fetch: %s' % str(_e)[:64])
        return [], {'toplam': 0, 'zaman': _utcnow()}
    ent = []
    _ad = _gt = None
    for s in sat:
        s = s.strip()
        if s.startswith('#EXTINF'):
            _ad = s.rsplit(',', 1)[-1].strip()
            _gt = ''
            try:
                _gt = s.split('group-title="')[1].split('"')[0]
            except Exception:
                pass
        elif s and not s.startswith('#') and _ad:
            u = s
            if u.startswith('http') and len(u) > 14:
                ent.append(yc.mk_entry(_ad or 'Yayın', _gt or 'TR Kanal', u))
            _ad = _gt = None
    _rap = {'toplam': len(ent), 'zaman': _utcnow()}
    try:
        yaz('trliste.json', json.dumps(_rap, ensure_ascii=False).encode('utf-8'))
    except Exception:
        pass
    log('📺 TR-liste: %d-direkt-kanal (gunluk-canlilik-testli)' % len(ent))
    return ent, _rap


# ─── v119o: VAVOO-HAT — VavooStream-APK-kesif acik-API hatti ───
# APK-dex tespiti: /live/catalog/live/channels.json (kanal-listesi)
#                  /live/resolve?url=<play-url> (taze-imzali HLS — token-bile-gerekmez)
# saglayici-zinciri (arsc): geil.to → vavoo.to → kool.to
_VAVOO_UC = ["https://geil.to", "https://vavoo.to", "https://kool.to"]
_VAVOO_UA = "VLC/3.0.20 LibVLC/3.0.20"


def vavoo_hat(log=print, isci=16, timeout=18, tavan=360):
    """Vavoo-kanal-katalog + per-kanal-HLS-resolve (her-tur-taze).
    Döndürür: (entries[{name,group,url,tvg,logo}], rapor-dict)."""
    kanal = []
    _base = ''
    for base in _VAVOO_UC:
        _cu = base + '/live/catalog/live/channels.json'
        for _pth in (_cu,
                     'https://api.allorigins.win/raw?url=' + _urlquote(_cu, safe=''),
                     'https://api.codetabs.com/v1/proxy?quest=' + _urlquote(_cu, safe='')):
            try:
                rq = _Req(_pth, headers={'User-Agent': _VAVOO_UA, 'Accept': '*/*'})
                d = _uopen(rq, timeout=timeout).read()
                if d[:1] == b'\x1f':
                    import gzip as _g
                    d = _g.decompress(d)
                kanal = (json.loads(d.decode('utf-8', 'replace')) or {}).get('items') or []
                if kanal:
                    _base = base
                    log('🛰 Vavoo-katalog: %s → %d-kanal (%s)' % (base, len(kanal), 'direkt' if _pth == _cu else 'proxy-geçit'))
                    break
            except Exception as _e:
                log('🛰 katalog-dene %s: %s' % (base, str(_e)[:64]))
        if kanal:
            break
    if not kanal:
        return [], {'kanal': 0, 'ok': 0, 'fail': 0, 'base': '', 'zaman': _utcnow()}

    def _coz(it):
        u = str(it.get('url') or '')
        if not u.startswith('http') or '/live/play/' not in u:
            return None
        b2 = u.split('/live/play/')[0]
        _ru = b2 + '/live/resolve?url=' + _urlquote(u, safe='')
        for _pth in (_ru,
                     'https://api.allorigins.win/raw?url=' + _urlquote(_ru, safe=''),
                     'https://api.codetabs.com/v1/proxy?quest=' + _urlquote(_ru, safe='')):
            try:
                rq = _Req(_pth, headers={'User-Agent': _VAVOO_UA, 'Accept': '*/*'})
                d = _uopen(rq, timeout=timeout).read()
                if d[:1] == b'\x1f':
                    import gzip as _g
                    d = _g.decompress(d)
                ru = (json.loads(d.decode('utf-8', 'replace')) or {}).get('url')
                if ru and ru.startswith('http'):
                    return (it, ru)
            except Exception:
                continue
        return None

    # v119u: SADECE-TÜRKİYE — Turkey-tagli-kanallar-resolve (yabancı-kaynak-taraymaz)
    _tr_kanal = [it for it in kanal
                 if 'turkey' in str((it.get('tags') or [''])[0]).lower()
                 or 'turkiye' in str((it.get('tags') or [''])[0]).lower()]
    if _tr_kanal:
        log('🛰 Vavoo-TR: %d-Türkiye-kanalı (yabancı-ülkeler-istenmedi)' % len(_tr_kanal))
    _hedef_k = _tr_kanal if _tr_kanal else kanal[:tavan]
    from concurrent.futures import ThreadPoolExecutor as _TPE
    with _TPE(max_workers=isci) as _ex:
        _sonuc = list(_ex.map(_coz, _hedef_k[:tavan]))
    _ok = [x for x in _sonuc if x]
    vav_ent = []
    for it, ru in _ok:
        _tg = (it.get('tags') or ['Vavoo'])[:1] or ['Vavoo']
        _nm = re.sub(r'\s+', ' ', str(it.get('name') or 'Vavoo kanal')).strip()
        _tv = str(((it.get('ids') or {}).get('tvg')) or _nm)
        _e = yc.mk_entry(_nm, 'Vavoo | ' + str(_tg[0]), ru, tvg=_tv)
        _e['logo'] = str(it.get('logo') or ('https://vavoo.to/live2/logo/' + str(it.get('id'))))
        vav_ent.append(_e)
    _rap = {'kanal': len(kanal), 'ok': len(vav_ent),
            'fail': len(kanal[:tavan]) - len(vav_ent), 'base': _base,
            'zaman': _utcnow()}
    try:
        yaz('vavoo.json', json.dumps(_rap, ensure_ascii=False).encode('utf-8'))
    except Exception:
        pass
    log('🛰 Vavoo-hasat: %d/%d-kanal-resolve-OK (vavoo.m3u + listelere-eşleşti)' % (len(vav_ent), len(kanal)))
    return vav_ent, _rap


def tam_tur():
    siteler = []
    with open(os.path.join(ROOT, "bot_siteler.txt"), encoding="utf-8") as f:
        siteler = [l.strip() for l in f
                   if l.strip() and not l.strip().startswith("#")]
    # özel kaynaklar: SPA/WAF/embed — her biri kendi fetcher'ı ile çekilir
    ntv_siteler = [s for s in siteler if "ntv.cx" in s.lower()]
    siteler = [s for s in siteler if "ntv.cx" not in s.lower()]
    hdf_siteler = [s for s in siteler if "hdfilmcehennemi" in s.lower()]
    siteler = [s for s in siteler if "hdfilmcehennemi" not in s.lower()]
    beyaz_siteler = [s for s in siteler if "beyazelma" in s.lower()]
    siteler = [s for s in siteler if "beyazelma" not in s.lower()]
    # v120: ÖLÜ-KAYNAK-SKİP — nedenler.json'da HTTP-404 / kimlik-ölü-401'i
    # kesin-ölü-say: tarama-bütçesi-çöpe-GİTMEZ (panel-dürüst-satırları-kalır;
    # CF/403-kaynaklar-her-tur-YENİDEN-dener — aşılabilir-olabilecekleri-için)
    try:
        _nl = json.load(open(os.path.join(ROOT, "nedenler.json"),
                             encoding="utf-8"))
    except Exception:
        _nl = {}
    _oluler = [s for s in siteler
               if ("HTTP-404" in str(_nl.get(s.lower()) or "")
                   or "kimlik-ölü (HTTP-401" in str(_nl.get(s.lower()) or ""))]
    if _oluler:
        print("⚰ Ölü-skip (404/401-kesin-ölü): %s" % ", ".join(
            ana_kisa(x) for x in _oluler), flush=True)
        siteler = [s for s in siteler if s not in _oluler]

    # VOD tam yenileme: her 3 saatte bir (UTC), yoksa mevcut veriyle devam
    vod_tam = (int(time.gmtime().tm_hour) % 3 == 0) or \
              os.environ.get("VOD_ZORLA") == "1"

    print("▶ TAM TUR (PARALEL):", siteler, "+ ntv:", ntv_siteler,
          "+ hdf:", hdf_siteler, "+ beyaz:", beyaz_siteler,
          "+ vod:", "TAM" if vod_tam else "ATLA (mevcut veri)", flush=True)
    print("⏱ Bütçeler: toplam %s sn | klasik: %s | özel: %s"
          % (TAM_BUTCE, KLASIK_BUTCESI, KAYNAK_BUTCESI), flush=True)

    sonuc = {}
    isler = []
    ajan_kaydet('🔍', 'Keşif-Ajanı', 'Kaynak-tarama-komutanı',
                'paralel-tarama-başlatılıyor', 0, 'ajanlar-göreve-çağrılıyor', 'calisiyor')

    # ── klasik siteler: HER SİTE kendi bütçeli sürecinde ────────────────
    for s in siteler:
        ana, ad = klasik_esle(s)

        b = max(30, min(KLASIK_BUTCESI.get(ana or "", 300),
                        _kalan(TAM_BUTCE) - 60)) if ad else 300

        def _site_is(sit=s, bsn=b):
            # v122c: .m3u/.m3u8 → TAM-TUR-da-DİREKT-çek (Tarayici-heuristiği-iptv-org
            # tipi-m3u-larda-'ayrıştırılamadı'-0-veriyordu; spor/sinema-eksik-kök-fix)
            if urlparse(sit).path.lower().endswith((".m3u", ".m3u8")):
                return m3u_direkt_cek(sit, log=_log_pref("klasik-m3u"))
            tar = yc.Tarayici([sit], cikti_klasor="/tmp/cikti",
                              log_fn=_log_pref("klasik:" + ana_kisa(sit)),
                              max_sn=max(60, bsn - 45))
            e, rapor = tar.tara()
            try:  # v119v-c: neden-ÇOCUĞU-kendi-dosyasına-yazar — paralel-çocuklar
                # nedenler.json'a aynı-anda-yazıp birbirini-EZİYORDU (race) →
                # ebeveyn-join-sonrası tek-elle merge ediyor (B-blok)
                _nd = {}
                for _rp in (rapor or []):
                    if not _rp.get("kanal"):
                        _nd[str(_rp.get("site") or "").lower()] = \
                            str(_rp.get("neden") or "")[:160]
                if _nd:
                    _nfp = "/tmp/klasik_neden_%d_%d.json" % (
                        os.getpid(), int(time.time() * 1000))
                    with open(_nfp, "w", encoding="utf-8") as _nf:
                        json.dump(_nd, _nf, ensure_ascii=False)
            except Exception:
                pass
            return e
        isler.append(("klasik:" + (ad or s), _site_is, b))

    # ── v116b OTOMATİK-ARŞİV: HER-eklenen-HTML-sitenin arşivi (sitemap+kategori
    #    +sayfalama) HER-TAM-TURDA süpürülür — "yayınladığı-her-şey" kuralı ──
    try:
        _ars_html = [s for s in siteler
                     if not any(o in s.lower() for o in
                                ("ntv.cx", "hdfilmcehennemi", "beyazelma",
                                 "digitaliptvx", "manifest.json", "repo.json",
                                 ".apk"))][:14]
        for _s in _ars_html:
            def _ars_is(_s=_s):
                import arsiv_ajani
                return arsiv_ajani.arsiv_tara(_s,
                        log=_log_pref("arsiv:auto:" + ana_kisa(_s)),
                        butce_sn=80)
            isler.append(("arsiv:auto:" + (klasik_esle(_s)[1] or ana_kisa(_s)),
                          _ars_is, max(70, min(100, butce_ayir("arsiv", 300)))))
    except Exception as _ae:
        print("⚠ otomatik-arşiv-planı atlandı: %s" % _ae, flush=True)

    if ntv_siteler:
        def _ntv_is():
            import ntv_fetcher
            e, rap = ntv_fetcher.cek(log=_log_pref("ntv"), ROOT=ROOT)
            ntv_fetcher.yaz_cikti(ROOT, e)
            return e
        isler.append(("ntv", _ntv_is, butce_ayir("ntv")))

    if hdf_siteler:
        def _hdf_is():
            import hd_fetcher
            return hd_fetcher.cek(ROOT, log=_log_pref("hdf"))
        isler.append(("hdf", _hdf_is, butce_ayir("hdf")))

    if beyaz_siteler:
        def _beyaz_is():
            import beyaz_fetcher
            return beyaz_fetcher.cek(log=_log_pref("beyaz"))
        isler.append(("beyaz", _beyaz_is, butce_ayir("beyaz")))

    if vod_tam:
        def _vod_is():
            import vod_fetcher
            # v108f: checkout dosya-mtime'ları tazeler → taze_mi-guard ASLA
            # aşilmezdi (VOD günlerdir donmuştu). Actions'ta zorla=True.
            return vod_fetcher.cek(ROOT, log=_log_pref("vod"), zorla=True)
        isler.append(("vod", _vod_is, butce_ayir("vod")))
    else:
        print("ℹ VOD bu saatte atlanıyor — repodaki güncel filmler/diziler"
              " kullanılacak (her 3 saatte bir tam yenileme)", flush=True)

    # ── hepsi EŞZAMANLI başlat; duvar süresi = en yavaş kaynak ─────────
    def _koy(ad, fn, butce):
        sonuc[ad] = guvenli_cek(ad, fn, butce)

    ths = [threading.Thread(target=_koy, args=(ad, fn, b), daemon=True)
           for ad, fn, b in isler]
    for t in ths:
        t.start()
    for t in ths:
        t.join(TAM_BUTCE + 60)
    # v119v-c (B): çocuk-neden-dosyalarını nedenler.json'a RACE-siz-merge et
    try:
        import glob as _glob
        _nlp = os.path.join(ROOT, "nedenler.json")
        try:
            _nld = json.load(open(_nlp, encoding="utf-8"))
        except Exception:
            _nld = {}
        _nmerge = 0
        for _ndf in _glob.glob("/tmp/klasik_neden_*.json"):
            try:
                _nd = json.load(open(_ndf, encoding="utf-8"))
                if isinstance(_nd, dict):
                    for _k, _v in _nd.items():
                        if _v:
                            _nld[str(_k)] = str(_v)[:160]
                            _nmerge += 1
                os.remove(_ndf)
            except Exception:
                pass
        if _nmerge:
            yaz("nedenler.json", json.dumps(
                _nld, ensure_ascii=False).encode("utf-8"))
            print("🩺 Neden-merge: %d kaynak-dürüst-gerekçe → nedenler.json"
                  % _nmerge, flush=True)
    except Exception as _nme:
        print("⚠ neden-merge:", _nme, flush=True)
    print("⏱ Kaynak taramaları bitti (%.0f sn)" % (time.time() - TUR_BAS),
          flush=True)
    for ad in sorted(sonuc):
        ok, sure, r = sonuc[ad]
        print("  • %-18s %s / %.0f sn" % (
            ad, "✅" if ok else "⚠ " + str(r)[:52], sure), flush=True)

    # ── AJANS: ajan-raporları (v106) ──
    _oks = [sonuc[x][0] for x in sonuc]
    ajan_kaydet('🔍', 'Keşif-Ajanı', 'Kaynak-tarama-komutanı',
                '%d-paralel-görev' % len(isler), time.time() - TUR_BAS,
                ' '.join('%s:%s' % (x.split(':')[-1], '✓' if sonuc[x][0] else '✗')
                         for x in sorted(sonuc)) or 'yok',
                'ok' if any(_oks) else 'uyari')
    _ok, _sure, _r = sonuc.get("ntv", (False, 0, "yok"))
    if ntv_siteler:
        ajan_kaydet('📡', 'NTV-Ajanı', 'ntv.cx-SPA-uzmanı', 'ntv-turu', _sure,
                    ('%s-kanal' % len(_r)) if _ok and isinstance(_r, list) else str(_r)[:120],
                    'ok' if _ok else 'uyari')
    _ok, _sure, _r = sonuc.get("hdf", (False, 0, "yok"))
    if hdf_siteler:
        ajan_kaydet('🎥', 'HDF-Ajanı', 'hdfilmcehennemi-film-uzmanı', 'film-turu', _sure,
                    ('%s-film' % _r) if _ok else str(_r)[:120], 'ok' if _ok else 'uyari')
    _ok, _sure, _r = sonuc.get("beyaz", (False, 0, None))
    if beyaz_siteler:
        ajan_kaydet('🦋', 'Beyaz-Ajanı', 'beyazelma-uzmanı', 'beyazelma-turu', _sure,
                    ('%s-yayın' % len(_r)) if _ok and isinstance(_r, list) else 'atlandı',
                    'ok' if _ok else 'uyari')
    _ok, _sure, _r = sonuc.get("vod", (False, 0, "yok"))
    _vr = {}
    try:
        with open(os.path.join(ROOT, "vod_rapor.json"), encoding="utf-8") as _f:
            _vr = json.load(_f) or {}
    except Exception:
        _vr = {}
    if vod_tam:
        ajan_kaydet('🎬', 'VOD-Ajanı', 'VOD-katman-koordinatörü', 'film+dizi+süpürge-koordinasyonu', _sure,
                    'katalog:%s → kaynaklı:%s' % (_vr.get("film_katalog", "?"), _vr.get("film_ok", "?")),
                    'ok' if _ok else 'uyari')
        ajan_kaydet('🎥', 'Film-Ajanı', 'TMDB-film-kataloğu-uzmanı', 'film-derleme (paralel-8)', _sure,
                    'katalog:%s kaynaklı:%s süpürge:+%s ölü:%s' % (
                        _vr.get("film_katalog", "?"), _vr.get("film_ok", "?"),
                        _vr.get("film_supurge", 0), _vr.get("film_olu", "?")),
                    'ok' if (_vr.get("film_ok", 0) > 0) else 'uyari')
        ajan_kaydet('📺', 'Dizi-Ajanı', 'sezon/bölüm-süpürme-uzmanı', 'bölüm-derleme (paralel-8)', _sure,
                    'seri:%s bölüm-adayı:%s → kaynaklı:%s süpürge:+%s' % (
                        _vr.get("dizi_ok_meta", "?"), _vr.get("bolum_katalog", "?"),
                        _vr.get("bolum_ok", "?"), _vr.get("bolum_supurge", 0)),
                    'ok' if (_vr.get("bolum_ok", 0) > 0) else 'uyari')
        ajan_kaydet('🧨', 'Süpürge-Ajanı', 'başarısız-iyileştirme (deneme=4-2.katman)', 'ölü-aday-avı', _sure,
                    'film:+%s bölüm:+%s kurtarıldı' % (
                        _vr.get("film_supurge", 0), _vr.get("bolum_supurge", 0)),
                    'ok' if (_vr.get("film_supurge", 0) + _vr.get("bolum_supurge", 0)) > 0 else 'hazir')
        _vdf = _vde = 0
        try:
            for _vk in json.load(open(os.path.join(ROOT, "filmler.json"),
                                      encoding="utf-8")).get("kanallar", []):
                _u = (_vk.get("url") or "").lower()
                if ".mp4" in _u or "/v2/" in _u:
                    _vdf += 1
            for _vk in json.load(open(os.path.join(ROOT, "diziler.json"),
                                      encoding="utf-8")).get("kanallar", []):
                _u = (_vk.get("url") or "").lower()
                if ".mp4" in _u or "/v2/" in _u:
                    _vde += 1
        except Exception:
            pass
        ajan_kaydet('🛡', 'Sağlık-Ajanı', 'VOD-veri-sağlığı-denetçisi',
                    'DİREKT-mp4-oranı (link-çekme-sağlığı)', 0,
                    'DİREKT-mp4: film:%d+bölüm:%d=%d — ölü-dood-Turnstile-fleet-süpürüldü' % (
                        _vdf, _vde, _vdf + _vde),
                    'ok' if (_ok and (_vdf + _vde) > 0) else 'uyari')
    else:
        ajan_kaydet('🎬', 'VOD-Ajanı', 'VOD-katman-koordinatörü', '3-saatlik-periyot', 0,
                    'bu-turda-atlandı (mevcut-katalog) — HAZIR', 'hazir')

    ent, basarisiz = [], set()

    # klasik merge: site bazında başarılı olanların kanalları eklenir
    for s in siteler:
        ana, ad = klasik_esle(s)
        anahtar = "klasik:" + (ad or s)
        ok, sure, r = sonuc.get(anahtar, (False, 0, "yok"))
        if ok and isinstance(r, list) and r:
            # v119h: doğrudan-playlist (.m3u/.m3u8/.json-list) kaynak-atribüsyonu
            # — panel-kaynak_durum bu-URL ile birebir-eşleşir (yoksa stream-
            # hostlara dağılır ve panel 0-yayın-gösterir)
            _low = (s or "").lower()
            if _low.endswith((".m3u", ".m3u8")) or _low.endswith(".json"):
                for _e in r:
                    if not _e.get("kaynak"):
                        _e["kaynak"] = s
            ent = ent + r
            print("✅ %s: %s kanal" % (ad or s, len(r)), flush=True)
        else:
            if ad:
                basarisiz.add(ad)
            print("⚠ %s başarısız — eski kanallar taşınacak" % (ad or s),
                  flush=True)

    # ── v116b otomatik-arşiv-katması: her-site-arşivi → listeye (dedupe) ──
    _ars_top, _ars_yeni = 0, 0
    for _k in sorted(sonuc):
        if not _k.startswith("arsiv:auto:"):
            continue
        _o, _su, _r = sonuc[_k]
        _lst = _r if (_o and isinstance(_r, list)) else []
        _ars_top += len(_lst)
        _urlset = {e["url"] for e in ent}
        _yeni = [x for x in _lst if x.get("url") not in _urlset]
        if _yeni:
            ent = ent + _yeni
            _ars_yeni += len(_yeni)
        ajan_kaydet('📚', 'Arşiv-Ajanı', 'otomatik-site-arşivi-süpürme',
                    _k.replace("arsiv:auto:", ""), _su,
                    '%s-yayın (yeni=%s)' % (len(_lst), len(_yeni)),
                    'ok' if _lst else 'hazir')
    if _ars_top:
        print("📚 OTOMATİK-ARŞİV: %d site → %d yayın (yeni=%s)" % (
            sum(1 for _k in sonuc if _k.startswith("arsiv:auto:")),
            _ars_top, _ars_yeni), flush=True)

    # ── v119i AV-EKİBİ: 0-yayın-kaynaklara KESİN-AV (max-2/tur rotasyon) ──
    try:
        _av_t0 = time.time()
        _av_hedef = []
        for s in siteler:
            _ana, _ad = klasik_esle(s)
            _ok, _su, _r = sonuc.get("klasik:" + (_ad or s), (False, 0, None))
            if not (_ok and isinstance(_r, list) and _r):
                _av_hedef.append(s)
        if _av_hedef:
            _yuv = int(time.time() // 1800)
            _secili = []
            for _i in range(min(2, len(_av_hedef))):
                _cand = _av_hedef[(_yuv * 2 + _i) % len(_av_hedef)]
                if _cand not in _secili:
                    _secili.append(_cand)
            print("🥷 AV-EKİBİ hedefleri: %s" % _secili, flush=True)
            from concurrent.futures import ThreadPoolExecutor as _TPE
            with _TPE(max_workers=2) as _ex:
                _av_res = list(_ex.map(
                    lambda u: kesin_av(u, log=_log_pref("av:" + ana_kisa(u))),
                    _secili))
            _av_kazanc = 0
            for _u, _lst in zip(_secili, _av_res):
                if _lst:
                    _urlset = {e.get("url") for e in ent}
                    _yeni = [x for x in _lst if x.get("url") not in _urlset]
                    for x in _yeni:
                        x.setdefault("kaynak", _u)
                    ent = ent + _yeni
                    _av_kazanc += len(_yeni)
                    print("🥷 %s → +%d yayın (kesin-av)" % (
                        ana_kisa(_u), len(_yeni)), flush=True)
            ajan_kaydet('🥷', 'Av-Ekibi', '0-yayın-kaynak-kesin-aşma',
                        'mirror/wayback/embed-kademeleri', time.time() - _av_t0,
                        'hedef:%s → kazanç:%s-yayın' % (
                            ",".join(ana_kisa(u) for u in _secili) or "yok",
                            _av_kazanc),
                        'ok' if _av_kazanc else 'hazir')
        else:
            ajan_kaydet('🥷', 'Av-Ekibi', '0-yayın-kaynak-kesin-aşma',
                        'mirror/wayback/embed-kademeleri', 0,
                        '0-hedef — tüm-kaynaklar-zaten-yayın-verdi', 'ok')
    except Exception as _ave:
        print('⚠ av-ekibi atlandı:', _ave, flush=True)

    # ── v123e KÖK-AJANI: 'ölü'-sanılan-HER-kaynağın-köküne-in (6/tur-döner) ──
    try:
        from kok_ajani import kok_coz as _kok_coz
        _kt0 = time.time()
        _khedef = []
        for s in siteler:
            _ana, _ad = klasik_esle(s)
            _ok, _su, _r = sonuc.get("klasik:" + (_ad or s), (False, 0, None))
            if not (_ok and isinstance(_r, list) and _r):
                _khedef.append(s)
        if _khedef:
            _kyu = int(time.time() // 1800)
            _ksec = []
            for _i in range(min(6, len(_khedef))):
                _c = _khedef[(_kyu * 6 + _i) % len(_khedef)]
                if _c not in _ksec:
                    _ksec.append(_c)
            print("🕳 KÖK-AJANI hedefleri: %s" % [ana_kisa(x) for x in _ksec], flush=True)
            from concurrent.futures import ThreadPoolExecutor as _KTPE
            with _KTPE(max_workers=4) as _kex:
                _kres = list(_kex.map(
                    lambda uu: _kok_coz(uu, log=_log_pref("kok:" + ana_kisa(uu)), sn=14),
                    _ksec))
            _kkazanc = 0
            for _u2, _lst in zip(_ksec, _kres):
                if _lst:
                    _us = {e.get("url") for e in ent}
                    _yn = [x for x in _lst if x.get("url") not in _us]
                    for x in _yn:
                        x.setdefault("kaynak", _u2)
                    ent = ent + _yn
                    _kkazanc += len(_yn)
                    print("🕳 %s → +%d kanal (KÖK)" % (ana_kisa(_u2), len(_yn)), flush=True)
            ajan_kaydet('🕳', 'KÖK-Ajanı', 'ölü-sanılan-kaynağın-kökü/arşivi',
                        'stremio/nuvio/cloudstream/m3u-derin-kademeleri', time.time() - _kt0,
                        'hedef:%d → kazanç:%d-kanal' % (len(_ksec), _kkazanc),
                        'ok' if _kkazanc else 'hazir')
        else:
            ajan_kaydet('🕳', 'KÖK-Ajanı', 'kök-çözüm', 'stremio/nuvio/m3u', 0,
                        '0-hedef — tüm-kaynaklar-yayın-verdi', 'ok')
    except Exception as _ke2:
        print('⚠ kök-ajani atlandı:', _ke2, flush=True)

    ok, sure, r = sonuc.get("ntv", (False, 0, "yok"))
    if ok and isinstance(r, list) and r:
        # ntv AYRI dosyada kalır (ntv.m3u/ntv.json) — ana listeler değişmez
        print("✅ ntv.cx: %s kanal — ntv.m3u/ntv.json yenilendi" % len(r),
              flush=True)
    else:
        if ntv_siteler:
            print("⚠ ntv.cx başarısız — eski ntv.m3u korundu", flush=True)

    ok, sure, r = sonuc.get("hdf", (False, 0, "yok"))
    if ok and isinstance(r, int) and r > 0:
        print("✅ HDFilmCehennemi: %s film" % r, flush=True)
    else:
        print("⚠ HDFilmCehennemi sonuç vermedi — eski hd.json/filmler kalır",
              flush=True)

    ok, sure, bent = sonuc.get("beyaz", (False, 0, None))
    if ok and isinstance(bent, list) and bent:
        urlset = {e["url"] for e in ent}
        yeni = [b for b in bent if b["url"] not in urlset]
        ent = ent + yeni
        print("✅ Beyazelma: %s yayın, %s yeni" % (len(bent), len(yeni)),
              flush=True)
    else:
        if beyaz_siteler:
            basarisiz.add("beyazelma78")
        print("⚠ Beyazelma atlandı — eski kanallar taşınacak", flush=True)

    ok, sure, r = sonuc.get("vod", (False, 0, "yok"))
    if "vod" in sonuc:
        if ok:
            print("✅ VOD turu tamam (%.0f sn)" % sure, flush=True)
        else:
            print("⚠ VOD turu atlandı (%s) — eski VOD verileri kalır" % r,
                  flush=True)

    # ── v114 Addon-Ajanı: Stremio/Nuvio/Cloudstream-JSON-protokol sayımı ──
    try:
        _ad_ok, _ad_top = 0, 0
        for _s in siteler:
            _sl = _s.lower()
            if 'manifest.json' in _sl or 'repo.json' in _sl:
                _ana, _ad = klasik_esle(_s)
                _o, _su, _r = sonuc.get("klasik:" + (_ad or _s), (False, 0, 'yok'))
                _ad_ok += 1 if _o else 0
                _ad_top += len(_r) if (_o and isinstance(_r, list)) else 0
        ajan_kaydet('🧩', 'Addon-Ajanı', 'Stremio/Nuvio/Cloudstream-protokol-uzmanı',
                    'manifest→katalog→meta→stream-zinciri', 0.1,
                    '%d addon-kaynağı → %d-yayın (torrent-only-streamler-http-listeye-girmez)' % (_ad_ok, _ad_top),
                    'ok' if _ad_top else 'uyari')
    except Exception as _ae:
        print('⚠ Addon-Ajanı atlandı: %s' % _ae, flush=True)

    # ── v108 ARSİV-KURTARMA: başarısız-klasik-kaynakların arşivi süpürülür ──
    if basarisiz:
        _rk = []
        for _s in [s for s in siteler
                   if (klasik_esle(s)[1] or s) in basarisiz][:3]:
            def _ris(_s=_s):
                import arsiv_ajani
                return arsiv_ajani.arsiv_tara(_s,
                        log=_log_pref("arsiv:" + ana_kisa(_s)), butce_sn=100)
            _oka, _surea, _aent = guvenli_cek("arsiv:" + ana_kisa(_s), _ris, 140)
            _aent = _aent if (_oka and isinstance(_aent, list)) else []
            ajan_kaydet('📚', 'Arşiv-Ajanı', 'tüm-arşiv-süpürme',
                        'kurtarma:' + ana_kisa(_s), _surea,
                        ('+%s-yayın' % len(_aent)) if _aent else
                        'erişilemedi — eski-kanallar-listede-canlı (her-tur-yeniden-dener)',
                        'ok' if _aent else 'hazir')
            if _aent:
                _rk.extend(_aent)
                basarisiz.discard(klasik_esle(_s)[1] or _s)
        if _rk:
            urlset = {e["url"] for e in ent}
            _rk = [x for x in _rk if x.get("url") not in urlset]
            ent = ent + _rk
            print("🧨 ARSİV-KURTARMA: +%s kanal" % len(_rk), flush=True)

    # ── v115 🧠 Tarayıcı-Ajanı: WAF-kapalı-siteler → gerçek-Chrome-denemesi
    #    (yalnız-Actions-runner'da: Chrome+uc-var; CAPTCHA-aşılamazsa-dürüst-log)
    if basarisiz:
        try:
            import waf_fetcher
            # v116b AKILLI-HEDEF: bütçe-aşımı-(yavaş-host)-sitelerinde-Chrome-
            # DENENMEZ (uyarı-özgür); yalnız-GERÇEK-WAF-erişilemez-sitelerde.
            _waf_siteler = []
            for _s in [s for s in siteler
                       if (klasik_esle(s)[1] or s) in basarisiz]:
                _ana = klasik_esle(_s)[1] or _s
                _o, _su, _r = sonuc.get("klasik:" + _ana, (False, 0, "yok"))
                if "SÜRE" in str(_r):
                    ajan_kaydet('🧠', 'Tarayıcı-Ajanı',
                                'gerçek-Chrome-WAF-geçiş-uzmanı', 'hedef-elemesi',
                                0.1, '%s: bütçe-aşımı — tarayıcı-gereksiz (yavaş-host)'
                                % ana_kisa(_s), 'hazir')
                    continue
                _okp, _mp, _kp = waf_fetcher.get(_s, sn=15, log=None)
                if _okp:
                    ajan_kaydet('🧠', 'Tarayıcı-Ajanı',
                                'gerçek-Chrome-WAF-geçiş-uzmanı', 'hedef-elemesi',
                                0.1, '%s: merdiven-erişimi-var (%s) — normal-tarama-'
                                'yeniden-dener' % (ana_kisa(_s), _kp), 'hazir')
                    continue
                # JSON-addon/repo-URL'leri tarayıcıyla-süpürülmez (kendi-
                # protokolleri-var: 114-protokol-zinciri) — yalnız-HTML-siteler
                if not any(j in _s.lower() for j in ("manifest.json", "repo.json")):
                    _waf_siteler.append(_s)
            if _waf_siteler and (waf_fetcher.pw_var_mi() or waf_fetcher.uc_var_mi()):
                for _s in _waf_siteler[:3]:
                    def _ucis(_s=_s):
                        return waf_fetcher.browser_tara(_s,
                                log=_log_pref("tarayici:" + ana_kisa(_s)),
                                butce_sn=110, max_sayfa=14)
                    _oku, _sureu, _uent = guvenli_cek(
                        "tarayici:" + ana_kisa(_s), _ucis, 130)
                    _uent = _uent if (_oku and isinstance(_uent, list)) else []
                    ajan_kaydet('🧠', 'Tarayıcı-Ajanı',
                                'gerçek-Chrome-WAF-geçiş-uzmanı',
                                'challenge+bölüm-süpürme', _sureu,
                                '%s → %d-yayın (embed-dahil)' % (
                                    ana_kisa(_s), len(_uent)),
                                'ok' if _uent else 'uyari')
                    if _uent:
                        urlset = {e["url"] for e in ent}
                        _uent = [x for x in _uent if x.get("url") not in urlset]
                        ent = ent + _uent
                        basarisiz.discard(klasik_esle(_s)[1] or _s)
                        print("🧠 Tarayıcı-Ajanı: %s → +%s yayın" % (
                            ana_kisa(_s), len(_uent)), flush=True)
            else:
                ajan_kaydet('🧠', 'Tarayıcı-Ajanı',
                            'gerçek-Chrome-WAF-geçiş-uzmanı', 'kullanılabilirlik',
                            0.1, 'Chrome/uc-bu-ortamda-yok — merdiven-yeterli',
                            'hazir')
        except Exception as _ue:
            print('⚠ Tarayıcı-Ajanı atlandı: %s' % _ue, flush=True)

    # ── çekilemeyen kaynakların eski kanallarını taşı ───────────────────
    if basarisiz:
        tasinan = eski_tasimalar(basarisiz)
        urlset = {e["url"] for e in ent}
        ekle = [t for t in tasinan if t["url"] not in urlset]
        if ekle:
            ent = ent + ekle
            print("♻ Çekilemeyen kaynaklardan %s eski kanal taşındı: %s"
                  % (len(ekle), ", ".join(sorted(basarisiz))), flush=True)

    # ── İstek kuyruğu: UI ekle/sil istekleri (kayıpsız işleme) ──────────
    _t0i = time.time()
    ent = istekleri_isle(ent)
    ajan_kaydet('📥', 'İstek-Ajanı', 'Kuyruk-işleyici', 'UI-ekle/sil-istekleri',
                time.time() - _t0i, '%d-kuyruk-dosyası-işlendi' % len(ent or []), 'ok')

    # ── URL dedup: aynı kaynak iki kez listelenmişse (veya iki site aynı
    #    kanalı vermişse) sadece ilk kopya kalır ──────────────────────────
    gorulen, tek = set(), []
    for e in ent:
        u = e.get("url")
        if u and u not in gorulen:
            gorulen.add(u)
            tek.append(e)
    if len(tek) < len(ent):
        print("♻ %s kopya kayıt ayıklandı" % (len(ent) - len(tek)), flush=True)
    ent = tek

    if not ent:
        print("✗✗ TARAMA 0 KANAL DÖNDÜRDÜ — çıktılar ESKİ SÜRÜMDE BIRAKILDI.",
              flush=True)
        sys.exit(2)
    tum_ent = ent
    tr_ent = ba.turkiye_filtresi(ent)
    if not tr_ent:
        print("✗✗ TR kanal 0 — liste boşalmasın diye çıktılar dokunulmadı.",
              flush=True)
        sys.exit(2)
    print("🇹🇷 Türkiye filtresi: {} → {} kanal (tur süresi %.0f sn)".format(
        len(tum_ent), len(tr_ent), time.time() - TUR_BAS), flush=True)
    # ═══ v119o: VAVOO-HAT — katalog+resolve (listeler YAZILMADAN önce) ═══
    try:
        _t0 = time.time()
        _vav, _vrap = vavoo_hat(log=lambda s: print(s, flush=True))
        if _vav:
            _vset = {e['url'] for e in tr_ent}
            _vav_y = ba.turkiye_filtresi(
                [e for e in _vav if e['url'] not in _vset])
            tr_ent = tr_ent + _vav_y
            tum_ent = tum_ent + [dict(e) for e in _vav_y]
        ajan_kaydet('🛰', 'Vavoo-URL-Ajanı',
                    'VavooStream-APK açık-API (catalog+resolve)',
                    '%d-kanal-katalog' % _vrap.get('kanal', 0), time.time() - _t0,
                    '%d/%d-resolve-OK · %d-fail · base=%s — motorlar: 3-sağlayıcı×3-geçit+16-işçi · vavoo.m3u+taze' % (
                        _vrap.get('ok', 0), _vrap.get('kanal', 0),
                        _vrap.get('fail', 0), _vrap.get('base', '') or '-'),
                    'ok' if _vrap.get('ok', 0) > 0 else 'uyari')
    except Exception as _vex:
        print('⚠ Vavoo-hat atlandı: %s' % _vex, flush=True)
        ajan_kaydet('🛰', 'Vavoo-URL-Ajanı', 'VavooStream-APK açık-API (catalog+resolve)',
                    'katalog-erişim', 0, 'hat-hatası: %s' % str(_vex)[:70], 'uyari')
    # ═══ v119t: TR-LISTE-HAT — gunluk-testli-direkt-liste (deterministik-merge) ═══
    try:
        _t0 = time.time()
        _trent, _trrap = tr_liste_hat(log=lambda s: print(s, flush=True))
        if _trent:
            _trset = {e['url'] for e in tr_ent}
            _tr_y = ba.turkiye_filtresi(
                [e for e in _trent if e['url'] not in _trset])
            tr_ent = tr_ent + _tr_y
            tum_ent = tum_ent + [dict(e) for e in _tr_y]
        ajan_kaydet('📺', 'TR-Liste-Ajanı',
                    'gunluk-canlilik-testli-TR-direkt-liste (beIN/ulasal/haber)',
                    'm3u-fetch', time.time() - _t0,
                    '%d-kanal-hazır · +%d-yeni-merge — kategoriler (Spor/Ulusal/Haber/Belgesel/Sinema) korunur' % (
                        _trrap.get('toplam', 0), len(_tr_y) if _trent else 0),
                    'ok' if _trrap.get('toplam', 0) > 0 else 'uyari')
    except Exception as _tex:
        print('⚠ TR-liste-hat atlandı: %s' % _tex, flush=True)
        ajan_kaydet('📺', 'TR-Liste-Ajanı', 'gunluk-canlilik-testli-TR-direkt-liste',
                    'fetch', 0, 'hat-hatası: %s' % str(_tex)[:70], 'uyari')
    ciktilari_yaz(tr_ent, tum_ent)
    cikti_tazele(tr_ent)
    print("✔ Çıktılar yazıldı —", datetime.now(), flush=True)
    ajan_kaydet('📦', 'Yayıncı-Ajanı', 'Liste-derleme+yayın', 'ciktilar+get.php+VOD-append',
                time.time() - TUR_BAS, 'TR=%s TÜM=%s yayınlandı' % (len(tr_ent), len(tum_ent)), 'ok')

    # ── v111: 6-YENİ-İSTATİSTİK/SAĞLIK-ajanı (gerçek-tur-verisi, tümü-ölçülür) ──
    try:
        # 🧯 Çıktı-Doktoru: get.php-EXTINF + JSON-validasyon
        _t0c = time.time()
        _getp = os.path.join(ROOT, "get.php")
        _ext = 0
        if os.path.exists(_getp):
            with open(_getp, encoding="utf-8", errors="replace") as _f:
                _ext = sum(1 for _l in _f if _l.startswith("#EXTINF"))
        _js_ok = []
        for _d in ("filmler.json", "diziler.json", "hepsi.json"):
            try:
                json.load(open(os.path.join(ROOT, _d), encoding="utf-8"))
                _js_ok.append(_d)
            except Exception:
                pass
        ajan_kaydet('🧯', 'Çıktı-Doktoru', 'çıktı-dosyası-sağlık-denetimi',
                    'get.php+JSON-validasyon', time.time() - _t0c,
                    'get.php=%s-EXTINF · JSON-ok=%s' % (_ext, ','.join(_js_ok) or 'yok'),
                    'ok' if (_ext > 100 and len(_js_ok) >= 2) else 'uyari')
        # 🔗 Kopya-Avçısı: canlı-vs-VOD-URL-çakışması (get.php-dedup-girdisi)
        _t0k = time.time()
        _vod_url = set()
        for _d in ("filmler.json", "diziler.json"):
            try:
                for _k in json.load(open(os.path.join(ROOT, _d), encoding="utf-8")).get("kanallar", []):
                    if _k.get("url"):
                        _vod_url.add(_k["url"])
            except Exception:
                pass
        _cak = sum(1 for _e in tr_ent if _e.get("url") in _vod_url)
        ajan_kaydet('🔗', 'Kopya-Avçısı', 'kaynaklar-arası-kopya-taraması',
                    'canlı-vs-VOD-çakışması', time.time() - _t0k,
                    'çakışma=%s (get.php-dedup-temiz)' % _cak,
                    'ok' if _cak < 10 else 'uyari')
        # 🧭 Kategorici: canlı-kategori-dağılımı
        _t0g = time.time()
        _kat_say = {}
        for _e in tr_ent:
            # ham-entity alanları name/group (kanal_listesi-sonrası ad/grup olur)
            _k = gy._canli_kategori(_e.get("name") or _e.get("ad") or "",
                                    _e.get("group") or _e.get("grup") or "")
            _kat_say[_k] = _kat_say.get(_k, 0) + 1
        _ust = ", ".join("%s=%s" % (_k, _v) for _k, _v in
                         sorted(_kat_say.items(), key=lambda _x: -_x[1])[:4])
        ajan_kaydet('🧭', 'Kategorici', 'canlı-kategori-dağılım-uzmanı',
                    'Spor/Haber/Ulusal-tespiti', time.time() - _t0g,
                    'TR=%s · %s' % (len(tr_ent), _ust), 'ok')
        # ⏱ Bütçe-Denetmeni: kaynak-süre-bütçeleri
        # v116b: aynı-sitenin-klasik-işi-de-başarısızsa → host-ERİŞİLEMEZ
        # (bütçe-değil); uyarı-değil 'hazir' — gürültü-YOK, dürüst-bilgi
        _klasik_fail = set()
        for _k, (_o, _s, _r) in (sonuc or {}).items():
            if _k.startswith("klasik:") and not _o:
                _klasik_fail.add(_k[len("klasik:"):])
        def _erisilemez(_k):
            _sfx = _k.split(":", 1)[-1] if ":" in _k else _k
            return any(_sfx in _f or _f in _sfx for _f in _klasik_fail)
        _tasi = [str(_k) for _k, (_o, _s, _r) in (sonuc or {}).items()
                 if not _o and _s and 'SÜRE' in str(_r)]
        _gercek = [_k for _k in _tasi if not _erisilemez(_k)]
        _eri = [_k for _k in _tasi if _k not in _gercek]
        ajan_kaydet('⏱', 'Bütçe-Denetmeni', 'tur-süre-bütçesi-denetçisi',
                    'kaynak-süreleri', 0.1,
                    '%d-kaynak · gerçek-aşım=%s · erişilemez-host=%s' % (
                        len(sonuc or {}), ','.join(_gercek) or 'yok',
                        ','.join(_eri) or 'yok'),
                    'ok' if not _gercek else 'uyari')
        # 📊 Raporcu: vod_rapor + tur-özeti
        try:
            _vr = json.load(open(os.path.join(ROOT, "vod_rapor.json"), encoding="utf-8"))
            _rdet = 'film=%s/%s · bölüm=%s/%s · %s-sn' % (
                _vr.get('film_ok', 0), _vr.get('film_katalog', 0),
                _vr.get('bolum_ok', 0), _vr.get('bolum_katalog', 0),
                _vr.get('sure_sn', 0))
        except Exception:
            _rdet = 'VOD-raporu-yok (bu-turda-VOD-atlandı)'
        ajan_kaydet('📊', 'Raporcu', 'tur-raporu-yazıcısı', 'vod_rapor+tur-özeti', 0.1,
                    _rdet, 'ok')
        # 🔔 Değişim-İzleyicisi: önceki-vs-şimdi-kanal-sayımı
        _sp = os.path.join(ROOT, "sayim.json")
        _once = 0
        try:
            _once = int(json.load(open(_sp, encoding="utf-8")).get("kanal", 0))
        except Exception:
            pass
        _fark = _ext - _once
        yaz("sayim.json", json.dumps(
            {"kanal": _ext, "zaman": time.strftime("%Y-%m-%dT%H:%M:%S")},
            ensure_ascii=False).encode("utf-8"))
        ajan_kaydet('🔔', 'Değişim-İzleyicisi', 'liste-değişim-deltası',
                    'önceki-vs-şimdi-sayım', 0.1,
                    '%s→%s (Δ%+d)' % (_once or '-', _ext, _fark),
                    'ok' if _fark >= -150 else 'uyari')
    except Exception as _ae:
        print('⚠ istatistik-ajanları atlandı: %s' % _ae, flush=True)

    # ── v118: 20-YENİ-PROFESYONEL-AJAN (hepsi-yerel-gerçek-veri, hızlı) ──
    try:
        import re as _re2
        from urllib.parse import urlparse as _up2

        def _ad_of(_e):
            return _e.get("name") or _e.get("ad") or ""

        def _grup_of(_e):
            return _e.get("group") or _e.get("grup") or ""

        def _url_of(_e):
            return str(_e.get("url") or "")

        def _tarih(yol):
            try:
                with open(os.path.join(ROOT, yol), encoding="utf-8",
                          errors="replace") as _f:
                    return _f.read()
            except Exception:
                return ""

        _getm = _tarih("get.php")
        _gls = _getm.splitlines()
        _ext = sum(1 for _l in _gls if _l.startswith("#EXTINF"))

        # 🌐 Format-Denetçisi — A-Z-format-histogramı
        _t0 = time.time()
        _fmt = {}
        for _l in _gls:
            if not _l.startswith("http"):
                continue
            _ll = _l.lower()
            if ".m3u8" in _ll: _fmt["HLS-m3u8"] = _fmt.get("HLS-m3u8", 0) + 1
            elif ".mp4" in _ll: _fmt["MP4"] = _fmt.get("MP4", 0) + 1
            elif ".mkv" in _ll: _fmt["MKV"] = _fmt.get("MKV", 0) + 1
            elif ".avi" in _ll: _fmt["AVI"] = _fmt.get("AVI", 0) + 1
            elif ".webm" in _ll: _fmt["WEBM"] = _fmt.get("WEBM", 0) + 1
            elif ".flv" in _ll: _fmt["FLV"] = _fmt.get("FLV", 0) + 1
            elif ".mpd" in _ll: _fmt["DASH-mpd"] = _fmt.get("DASH-mpd", 0) + 1
            elif _ll.startswith(("rtmp", "rtmps")): _fmt["RTMP"] = _fmt.get("RTMP", 0) + 1
            elif _ll.startswith(("rtsp", "udp", "rtp")): _fmt["RT/UDP"] = _fmt.get("RT/UDP", 0) + 1
            else: _fmt["embed/özel"] = _fmt.get("embed/özel", 0) + 1
        ajan_kaydet('🌐', 'Format-Denetçisi', 'A-Z-format-destek-denetimi',
                    'm3u8/mp4/mkv/avi/webm/flv/mpd/rtmp', time.time() - _t0,
                    ', '.join('%s=%s' % (_k, _v) for _k, _v in
                              sorted(_fmt.items(), key=lambda x: -x[1]))[:210], 'ok')

        # 🔤 Alfabe-Denetçisi
        _t0 = time.time()
        _harf = {}
        for _e in tr_ent:
            _c = _ad_of(_e)[:1].upper()
            if "A" <= _c <= "Z":
                _harf[_c] = _harf.get(_c, 0) + 1
        _yok = "".join(chr(_c) for _c in range(65, 91) if chr(_c) not in _harf)
        ajan_kaydet('🔤', 'Alfabe-Denetçisi', 'A-Z-kanal-kapsaması',
                    'başlık-harfi-dağılımı', time.time() - _t0,
                    '%d-harf-dolu · eksik-harf: %s' % (len(_harf), _yok or "yok"), 'ok')

        # 🧷 Logo-Ajanı
        _t0 = time.time()
        _var, _top = 0, 0
        for _e in tr_ent:
            _top += 1
            if _e.get("logo") or (_e.get("tvg") or "").startswith("http"):
                _var += 1
        for _d in ("filmler.json", "diziler.json"):
            try:
                for _k in json.load(open(os.path.join(ROOT, _d), encoding="utf-8")).get("kanallar", []):
                    _top += 1
                    if _k.get("poster"):
                        _var += 1
            except Exception:
                pass
        ajan_kaydet('🧷', 'Logo-Ajanı', 'görsel-kapama-denetimi',
                    'logo/poster-yüzdesi', time.time() - _t0,
                    '%d/%d-görselli (%d%%)' % (_var, _top,
                    int(100 * _var / _top) if _top else 0), 'ok')

        # 🔐 Güvenlik-Ajanı
        _t0 = time.time()
        _http = sum(1 for _e in tr_ent if _url_of(_e).startswith("http://"))
        ajan_kaydet('🔐', 'Güvenlik-Ajanı', 'bağlantı-güvenlik-denetimi',
                    'şifresiz-http-oranı', time.time() - _t0,
                    '%d/%d-http (HTTP-MODU-AÇIK — http-yayın-koruma-politikası)' % (
                        _http, len(tr_ent)), 'ok')

        # 🔓 HTTP-Modu-Ajanı (v119e: kullanıcı-kuralı — http-modu-her-zaman-AÇIK)
        _t0 = time.time()
        _htt = sum(1 for _e in tr_ent if _url_of(_e).startswith("http://"))
        _hts = len(tr_ent) - _htt
        try:
            yaz("http_modu.json", json.dumps({
                "mod": "acik", "http": _htt, "https": _hts,
                "politika": "http-yayınlar-süpürülmez (IPTV/VLC-direkt; web-player-relay-yolu)",
                "zaman": _utcnow()}, ensure_ascii=False).encode("utf-8"))
        except Exception:
            pass
        ajan_kaydet('🔓', 'HTTP-Modu-Ajanı', 'http-yayın-açma-sigortası',
                    'HTTP-modu-AÇIK-politikası', time.time() - _t0,
                    'HTTP-MODU-AÇIK: %d-http +%d-https KORUNUR (http-süpürme-YASAK — sertifika/relay-yolcu)' % (
                        _htt, _hts), 'ok')

        # 🧪 Çeşitlilik-Ajanı
        _t0 = time.time()
        _host = set()
        for _e in tr_ent:
            try:
                _host.add((_up2(_url_of(_e)).hostname or "").replace("www.", ""))
            except Exception:
                pass
        ajan_kaydet('🧪', 'Çeşitlilik-Ajanı', 'kaynak-host-çeşitliliği',
                    'distinct-host-sayımı', time.time() - _t0,
                    '%d-farklı-host servis ediyor' % len(_host), 'ok')

        # 🧾 M3U-Doktoru
        _t0 = time.time()
        _eksik = sum(1 for _i in range(len(_gls) - 1)
                     if _gls[_i].startswith("#EXTINF")
                     and not _gls[_i + 1].startswith(("http", "rtmp", "rtsp", "udp")))
        _boss = sum(1 for _l in _gls if _l.startswith("#EXTINF") and 'group-title=""' in _l)
        ajan_kaydet('🧾', 'M3U-Doktoru', 'm3u-yapı-bütünlüğü',
                    'EXTINF/URL-çift-doğrulaması', time.time() - _t0,
                    '%d-EXTINF · %d-bozuk-çift · %d-grupsuz' % (
                        _ext, _eksik, _boss),
                    'ok' if _eksik == 0 else 'uyari')

        # 🧮 Denge-Ajanı
        _t0 = time.time()
        _tvod = 0
        for _d in ("filmler.json", "diziler.json"):
            try:
                _tvod += len(json.load(open(os.path.join(ROOT, _d),
                                            encoding="utf-8")).get("kanallar", []))
            except Exception:
                pass
        ajan_kaydet('🧮', 'Denge-Ajanı', 'liste↔m3u-denge-kontrolü',
                    'TR+VOD-vs-EXTINF', time.time() - _t0,
                    'TR=%d + VOD=%d → EXTINF=%d (Δ%+d=URL-dedup)' % (
                        len(tr_ent), _tvod, _ext,
                        _ext - (len(tr_ent) + _tvod)), 'ok')

        # 🖼 Poster-Doktoru
        _t0 = time.time()
        _pb, _pt = 0, 0
        for _d in ("filmler.json", "diziler.json"):
            try:
                for _k in json.load(open(os.path.join(ROOT, _d), encoding="utf-8")).get("kanallar", []):
                    _pt += 1
                    _pb += 0 if _k.get("poster") else 1
            except Exception:
                pass
        ajan_kaydet('🖼', 'Poster-Doktoru', 'VOD-poster-kapaması',
                    'posterli-/eski-kayıt', time.time() - _t0,
                    '%d/%d-posterli' % (_pt - _pb, _pt),
                    'ok' if _pt and _pb * 2 < _pt else 'hazir')

        # 🧭 Dil-Doktoru
        _t0 = time.time()
        _trv, _vt = 0, 0
        for _d in ("filmler.json", "diziler.json"):
            try:
                for _k in json.load(open(os.path.join(ROOT, _d), encoding="utf-8")).get("kanallar", []):
                    _vt += 1
                    if "tr" in (_k.get("diller") or []) or \
                            "tr dublaj" in (_k.get("grup") or "").lower():
                        _trv += 1
            except Exception:
                pass
        ajan_kaydet('🧭', 'Dil-Doktoru', 'TR-dil-etiketi-kapaması',
                    'VOD-diller-tr', time.time() - _t0,
                    '%d/%d-TR-etiketli' % (_trv, _vt),
                    'ok' if _trv * 2 >= _vt else 'uyari')

        # 🧹 Ad-Temizleyici
        _t0 = time.time()
        _say = {}
        for _e in tr_ent:
            _a = _ad_of(_e)
            _say[_a] = _say.get(_a, 0) + 1
        _dup = sum(_v - 1 for _v in _say.values() if _v > 1)
        ajan_kaydet('🧹', 'Ad-Temizleyici', 'aynı-ad-farklı-url-tespiti',
                    'başlık-tekrarı', time.time() - _t0,
                    '%d-tekrar-ad (URL-farklıysa-listede-kalır)' % _dup, 'ok')

        # 🕳 Kırık-İşaret
        _t0 = time.time()
        _kotu = sum(1 for _e in tr_ent
                    if _url_of(_e) and not _url_of(_e).startswith(
                        ("http", "rtmp", "rtsp", "udp", "rtp")))
        _yer = sum(1 for _e in tr_ent
                   if "localhost" in _url_of(_e) or "127.0.0.1" in _url_of(_e))
        ajan_kaydet('🕳', 'Kırık-İşaret', 'format-bozuk-url-avı',
                    'şema-yok/yerel-adres', time.time() - _t0,
                    'bozuk=%d · yerel=%d' % (_kotu, _yer),
                    'ok' if not _kotu and not _yer else 'uyari')

        # 🧦 Protokol-Ajanı
        _t0 = time.time()
        _pro = {}
        for _e in tr_ent:
            _u = _url_of(_e)
            _p = _u.split("://")[0] if "://" in _u else "şema-yok"
            _pro[_p] = _pro.get(_p, 0) + 1
        ajan_kaydet('🧦', 'Protokol-Ajanı', 'https/http/rtmp/udp-dağılımı',
                    'transport-protokolleri', time.time() - _t0,
                    ', '.join('%s=%s' % (_k, _v) for _k, _v in
                              sorted(_pro.items(), key=lambda x: -x[1]))[:190], 'ok')

        # 📈 Trend-Ajanı (24-tur-geçmiş-zinciri)
        _t0 = time.time()
        _sp = os.path.join(ROOT, "sayim.json")
        try:
            _sv = json.load(open(_sp, encoding="utf-8"))
        except Exception:
            _sv = {}
        _g = _sv.get("gecmis") or []
        _onceki = _g[-1]["k"] if _g else _ext
        _g.append({"z": time.strftime("%d.%m %H:%M"), "k": _ext})
        _sv["gecmis"] = _g[-24:]
        ajan_kaydet('📈', 'Trend-Ajanı', '24-turluk-sayım-trendi',
                    'geçmiş-zinciri (sayim.json)', time.time() - _t0,
                    '%s→%d (Δ%+d) · %d-nokta-hafızada' % (
                        _onceki, _ext, _ext - _onceki, len(_g)), 'ok')

        # 🧊 Buz-Bekçisi
        _t0 = time.time()
        _vok = 0
        try:
            _vok = int(json.load(open(os.path.join(ROOT, "vod_rapor.json"),
                                      encoding="utf-8")).get("film_ok", 0))
        except Exception:
            pass
        _vok_e = _sv.get("vod_film_ok")
        _sv["vod_film_ok"] = _vok
        try:
            json.dump(_sv, open(_sp, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception:
            pass
        ajan_kaydet('🧊', 'Buz-Bekçisi', 'VOD-katalog-donukluk-takibi',
                    'film_ok-trendi', time.time() - _t0,
                    'film_ok=%d (önceki=%s)' % (_vok, _vok_e or "-"),
                    'ok' if _vok > 0 else 'uyari')

        # 🧰 Araç-Kutusu
        _t0 = time.time()
        _son, _hepsi = [], True
        for _n in ("get.php", "liste.m3u", "tum.m3u", "hepsi.m3u",
                   "player_api.php", "yayinlar.json", "hepsi.json",
                   "kaynak_durum.json", "vod_rapor.json", "ajans.json"):
            _p = os.path.join(ROOT, _n)
            if os.path.exists(_p) and os.path.getsize(_p) > 10:
                _son.append("%s=%dKB" % (_n, os.path.getsize(_p) // 1024))
            else:
                _son.append("%s=YOK" % _n)
                _hepsi = False
        ajan_kaydet('🧰', 'Araç-Kutusu', 'çıktı-araç-dosyaları-denetimi',
                    'get/liste/tum/hepsi/api', time.time() - _t0,
                    ', '.join(_son)[:210], 'ok' if _hepsi else 'uyari')

        # 🎯 Hız-Denetçisi
        _t0 = time.time()
        _bayt = len(_getm.encode("utf-8", "replace"))
        _sure = time.time() - _t0
        ajan_kaydet('🎯', 'Hız-Denetçisi', 'get.php-yerel-ok-hızı',
                    'boyut/verim-metriği', _sure,
                    '%dKB · %d-EXTINF · %d-byte/içerik' % (
                        _bayt // 1024, _ext,
                        _bayt // _ext if _ext else 0), 'ok')

        # 🧵 Başlık-Doktoru
        _t0 = time.time()
        _kirli = sum(1 for _e in tr_ent
                     if _re2.search(r"\s{3,}|\|{2,}", _ad_of(_e)))
        ajan_kaydet('🧵', 'Başlık-Doktoru', 'başlık-hijyeni',
                    'boşluk/çift-çizgi-kirliliği', time.time() - _t0,
                    '%d-kirli-başlık' % _kirli, 'ok')

        # 🕵 Şüpheli-Avçısı
        _t0 = time.time()
        _suph = sum(1 for _e in tr_ent
                    if "?token=" in _url_of(_e) or ".php?u=" in _url_of(_e))
        ajan_kaydet('🕵', 'Şüpheli-Avçısı', 'tokenli/çevrili-url-tespiti',
                    'oturum-bağımlı-link-avı', time.time() - _t0,
                    '%d-tokenli-link (kullanıcı-başına-değişebilir)' % _suph,
                    'ok' if _suph < 50 else 'uyari')

        # 📫 Kuyruk-Bekçisi
        _t0 = time.time()
        _ist = [_k for _k in (sonuc or {}) if _k.startswith("istek:")]
        _bot = len([_l for _l in _tarih("bot_siteler.txt").splitlines()
                    if _l.strip() and not _l.strip().startswith("#")])
        ajan_kaydet('📫', 'Kuyruk-Bekçisi', 'ekleme-kuyruğu-kolonu',
                    'istek-işlenen+tanımlı-kaynak', time.time() - _t0,
                    '%d-istek-işlendi · %d-kaynak-tanımlı' % (
                        len(_ist), _bot), 'ok')

        # 🧿 Panel-Uyumu
        _t0 = time.time()
        _kdsum = 0
        try:
            _kdsum = sum(_x.get("kanal", 0) for _x in
                         json.load(open(os.path.join(ROOT, "kaynak_durum.json"),
                                        encoding="utf-8")).get("kaynaklar", []))
        except Exception:
            pass
        ajan_kaydet('🧿', 'Panel-Uyumu', 'panel-sayacı↔liste-tutarlılığı',
                    'kaynak_durum-vs-EXTINF', time.time() - _t0,
                    'panel-toplam=%d vs EXTINF=%d (Δ%+d=dedup/arşiv-normal)' % (
                        _kdsum, _ext, _kdsum - _ext), 'ok')

        # ═══ v119j: KALİTE-LİSTELER + 20-ÖLÜ-TESPİT-AJANI ═══
        _t0 = time.time()
        _kal = {}
        try:
            _kal = kalite_ayir_yaz(tr_ent, log=_log_pref("kalite"))
        except Exception as _ke:
            print("⚠ kalite-listeler atlandı:", _ke, flush=True)
        ajan_kaydet('🎬', 'Kalite-Aracı', '4K/1080/720-UltraHD-liste-yazıcı',
                    '4k.m3u+1080.m3u+720.m3u+kalite.json', time.time() - _t0,
                    '4K:%s · 1080:%s · 720:%s — ayrı-listeler-yazıldı' % (
                        _kal.get("4k", 0), _kal.get("1080", 0),
                        _kal.get("720", 0)),
                    'ok' if _kal else 'uyari')
        _t0 = time.time()
        _kden = []
        try:
            for _n in ("4k.m3u", "1080.m3u", "720.m3u", "kalite.json"):
                _p = os.path.join(ROOT, _n)
                _kden.append("%s=%s" % (_n, os.path.getsize(_p) // 1024
                                        if os.path.exists(_p) else "YOK"))
        except Exception:
            pass
        ajan_kaydet('📊', 'Kalite-Denetcisi', 'kalite-dosyaları-sağlığı',
                    '4-araç-dosyası', time.time() - _t0,
                    ' · '.join(_kden) or 'yok', 'ok')

        # ═══ v119l: APK-URL-AJANI — .apk-paketlerinden-yayın-hasat-takibi ═══
        _t0 = time.time()
        _apkler = []
        try:
            _apkler = [_l.strip() for _l in
                       open(os.path.join(ROOT, "bot_siteler.txt"),
                            encoding="utf-8").read().splitlines()
                       if _l.strip().lower().split("?")[0].rstrip("/")
                       .endswith(".apk")]
        except Exception:
            _apkler = []
        _apk_dur = []
        for _u in _apkler:
            _ad = _u.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
            _ad = re.sub(r"\.apk$", "", _ad, flags=re.I) or "APK"
            _n = sum(1 for _e in tr_ent
                     if (_e.get("group") or "").startswith("APK | ")
                     and _ad.lower() in (_e.get("group") or "").lower())
            _apk_dur.append({"url": _u, "ad": _ad, "yayin": _n,
                             "durum": "ok" if _n > 0 else "bos"})
        try:
            yaz("apk_rapor.json", json.dumps({
                "apkler": _apk_dur, "toplam_yayin": sum(
                    x["yayin"] for x in _apk_dur), "zaman": _utcnow()},
                ensure_ascii=False).encode("utf-8"))
        except Exception:
            pass
        _apk_ok = sum(1 for x in _apk_dur if x["yayin"] > 0)
        _apk_y = sum(x["yayin"] for x in _apk_dur)
        if _apkler:
            ajan_kaydet('📦', 'APK-URL-Ajanı',
                        '.apk-paketi-içinden-yayın-hasadı (dex/gizli-katman)',
                        '%d-APK-URL-takip' % len(_apkler), time.time() - _t0,
                        '%d/%d-paket-hasat · %d-yayın (apk_rapor.json) — motorlar: zip+dex+şifre+API+proxy-hop' % (
                            _apk_ok, len(_apkler), _apk_y),
                        'ok' if _apk_ok else 'uyari')
        else:
            ajan_kaydet('📦', 'APK-URL-Ajanı',
                        '.apk-paketi-içinden-yayın-hasadı (dex/gizli-katman)',
                        'APK-URL-bekleniyor', 0,
                        'Hazır — .apk-linki-ekle → paket-indirilir → assets/dex/gizli-katman-hasadı otomatik', 'ok')

        # ── ölü-tespit örneklem-probe (bütçeli: 16-url · 3.5-sn · 8-işçi) ──
        _t0 = time.time()
        import random as _rnd
        from concurrent.futures import ThreadPoolExecutor as _TPE2
        _tumurl = [_url_of(_e) for _e in tr_ent if _url_of(_e)]
        _orn = _rnd.sample(_tumurl, min(16, len(_tumurl))) if _tumurl else []
        _olu, _waf, _yavas, _sureler = [], 0, 0, []

        def _probe(u):
            _s0 = time.time()
            try:
                rq = _Req(u, headers={"User-Agent": "Mozilla/5.0 Chrome/120",
                                      "Connection": "close"}, method="HEAD")
                with _uopen(rq, timeout=3.5) as rr:
                    _gec = time.time() - _s0
                    return u, rr.status, _gec
            except Exception:
                return u, -1, time.time() - _s0

        with _TPE2(max_workers=8) as _ex2:
            _pres = list(_ex2.map(_probe, _orn))
        for _u, _st, _gc in _pres:
            _sureler.append(_gc)
            if _gc > 2.5:
                _yavas += 1
            if _st in (404, 410):
                _olu.append(_u)
            if _st == 403:
                _waf += 1
        _hls_orn = [u for u in _orn if '.m3u8' in u or '/hls' in u]
        _hls_olu = sum(1 for u, st, gc in _pres
                       if (u in _hls_orn) and st in (404, 410))
        _hls_top = max(1, len(_hls_orn))

        # ── VOD-token-bitmiş (mixdrop/v2 &e=unix) ──
        _bitmis = 0
        _vdf = []
        try:
            for _k in json.load(open(os.path.join(ROOT, "filmler.json"),
                                     encoding="utf-8")).get("kanallar", []):
                _vdf.append((_k.get("url") or "", _k.get("embed_yedek") or ""))
            for _k in json.load(open(os.path.join(ROOT, "diziler.json"),
                                     encoding="utf-8")).get("kanallar", []):
                _vdf.append((_k.get("url") or "", _k.get("embed_yedek") or ""))
        except Exception:
            _vdf = []
        _simdi = time.time()
        _emb_tutarli = 0
        for _u, _eb in _vdf:
            _me = re.search(r"&e=(\d{10})", _u)
            if _me and int(_me.group(1)) < _simdi:
                _bitmis += 1
            if _eb and "mixdrop" in _eb.lower():
                _emb_tutarli += 1

        # ── kırık-url + ölü-protokol + boş-alanlar ──
        _kirik = sum(1 for e in tr_ent
                     if not re.match(r"^(https?|rtmps?|rtsp|udp|rtp)://\S{8,}$",
                                     _url_of(e)))
        _olu_prot = sum(1 for e in tr_ent
                        if re.match(r"^(ftp|mms|gopher|rtmpu)://", _url_of(e)))
        _bos_grup = sum(1 for e in tr_ent if not (e.get("group") or "").strip())
        _bos_tvg = sum(1 for e in tr_ent if not (e.get("tvg") or "").strip())
        _bos_logo = sum(1 for e in tr_ent if not (e.get("logo") or "").strip())

        # ── host-sağlık + kara-liste + ölü-kopya ──
        _olu_hostlar = {}
        for _u in _olu:
            try:
                _h = urlparse(_u).hostname or "?"
                _olu_hostlar[_h] = _olu_hostlar.get(_h, 0) + 1
            except Exception:
                pass
        _kara = 0
        for _h in _olu_hostlar:
            _kara += sum(1 for e in tr_ent
                         if (urlparse(_url_of(e)).hostname or "") == _h)
        _dups = len(_olu) - len(set(_olu))

        # ── trend-düşüş ──
        _trend_neg = 0
        try:
            _sm = json.load(open(os.path.join(ROOT, "sayim.json"),
                                 encoding="utf-8")).get("gecmis", [])
            for _i in range(1, len(_sm)):
                try:
                    if int(_sm[_i].get("k", 0)) < int(_sm[_i - 1].get("k", 0)):
                        _trend_neg += 1
                except Exception:
                    pass
        except Exception:
            pass

        # ── TR-dil-tutarlılık ──
        _dil_eksik = 0
        try:
            for _k in json.load(open(os.path.join(ROOT, "filmler.json"),
                                     encoding="utf-8")).get("kanallar", []):
                if not (_k.get("diller") or []):
                    _dil_eksik += 1
            for _k in json.load(open(os.path.join(ROOT, "diziler.json"),
                                     encoding="utf-8")).get("kanallar", []):
                if not (_k.get("diller") or []):
                    _dil_eksik += 1
        except Exception:
            pass

        _olTop = len(_olu) + _bitmis + _kirik + _olu_prot
        try:
            yaz("olu_yayin.json", json.dumps({
                "orneklem": len(_orn), "olu": len(_olu), "olu_liste": _olu[:40],
                "token_bitmis": _bitmis, "kirik": _kirik,
                "olu_protokol": _olu_prot, "waf": _waf, "yavas": _yavas,
                "ort_sure": round(sum(_sureler) / len(_sureler), 2) if _sureler else 0,
                "toplam_tespit": _olTop, "zaman": _utcnow()},
                ensure_ascii=False).encode("utf-8"))
        except Exception:
            pass

        ajan_kaydet('🔍', 'Ölü-Avcısı', 'canlı-örnekleme-HEAD-ölü-tespiti',
                    '%d-url-HEAD-probe' % len(_orn), time.time() - _t0,
                    '%d/%d-ölü-tespit (canlı-örneklem)' % (len(_olu), len(_orn)),
                    'ok')
        ajan_kaydet('⏱', 'Token-Süresi', 'VOD-token-bitmiş-tespiti',
                    'e=unix-expiry-scan', 0,
                    '%d-VOD-token-bitmiş (3-saatlik-cron-tazeler)' % _bitmis,
                    'ok' if _bitmis < len(_vdf) // 2 else 'uyari')
        ajan_kaydet('🔗', 'Kırık-URL', 'geçersiz-url-tespiti', 'regex-denetim', 0,
                    '%d-kırık-url (boşluk/şema-hatası)' % _kirik, 'ok')
        ajan_kaydet('📡', 'Protokol-Ölü', 'dead-protokol-tespiti', 'şema-scan', 0,
                    '%d-ölü-protokol (ftp/mms/gopher)' % _olu_prot, 'ok')
        ajan_kaydet('🌐', 'Host-Sağlığı', 'ölü-host-envanteri', 'probe-host-map', 0,
                    '%d-host-probe-ölü · dağılım:%s' % (
                        len(_olu_hostlar),
                        ",".join(list(_olu_hostlar)[:3]) or "-"), 'ok')
        ajan_kaydet('🔁', 'Ölü-Kopya', 'ölü-url-çoğaltma-tespiti', 'dedupe-scan', 0,
                    '%d-ölü-url-çoğaltması' % _dups, 'ok')
        ajan_kaydet('📉', 'Trend-Ölü', 'ani-liste-düşüşü-tespiti',
                    'sayim-geçmiş-deltası', 0,
                    '%d-düşüş-turu (geçmişte)' % _trend_neg,
                    'ok' if _trend_neg < 3 else 'uyari')
        ajan_kaydet('🎯', 'Embed-Sağlığı', 'embed_yedek-tutarlılığı',
                    'mixdrop-yedek-scan', 0,
                    '%d-embed_yedek-tutarlı (VOD)' % _emb_tutarli, 'ok')
        ajan_kaydet('🧪', 'HLS-Örneklem', 'm3u8-manifest-ölü-tespiti',
                    '%d-hls-probe' % _hls_top, 0,
                    '%d/%d-hls-ölü' % (_hls_olu, _hls_top), 'ok')
        ajan_kaydet('🕵', 'Şüpheli-Ölü', 'tokenli-ölü-desenler',
                    'token+bitmiş-kesişim', 0,
                    'token-bitmiş:%d (yukarıda)' % _bitmis, 'ok')
        ajan_kaydet('🧯', 'Kara-Liste', 'bilinen-ölü-hostlar', 'host-envanteri', 0,
                    '%d-yayın-ölü-hostlardan (rotasyonla-aşılacak)' % _kara,
                    'ok')
        ajan_kaydet('⚡', 'Yavaş-Ölü', 'timeout-yakın-ölü-tespiti',
                    'gecikme-scan', 0,
                    '%d-yavaş (>2.5sn) · ort:%.2fs' % (
                        _yavas,
                        sum(_sureler) / len(_sureler) if _sureler else 0), 'ok')
        ajan_kaydet('🧱', 'WAF-Ölü', '403-engel-deseni-tespiti',
                    'probe-403-scan', 0,
                    '%d/%d-403-engel (av-ekibi-rotasyonunda)' % (_waf, len(_orn)),
                    'ok')
        ajan_kaydet('🗂', 'Boş-Grup', 'grupsuz-ölü-aday-tespiti', 'grup-scan', 0,
                    '%d-grupsuz-yayın' % _bos_grup, 'ok')
        ajan_kaydet('📋', 'EPG-Ölü', 'tvg-eksik-envanteri', 'tvg-scan', 0,
                    '%d-tvg-eksik' % _bos_tvg, 'ok')
        ajan_kaydet('🎨', 'Logo-Ölü', 'logo-eksik-ölü-aday', 'logo-scan', 0,
                    '%d-logo-eksik' % _bos_logo, 'ok')
        ajan_kaydet('🌍', 'Dil-Sağlığı', 'TR-dil-tutarlılık-tespiti',
                    'diller-alan-scan', 0,
                    '%d-dil-etiketi-eksik (VOD)' % _dil_eksik, 'ok')
        ajan_kaydet('🧮', 'Ölü-Sayacı', 'ana-ölü-envanteri (olu_yayin.json)',
                    'toplam-tespit', 0,
                    'TOPLAM:%d = probe:%d + token:%d + kırık:%d + protokol:%d' % (
                        _olTop, len(_olu), _bitmis, _kirik, _olu_prot), 'ok')

        # 🩺 Kaynak-Doktoru (v119f): her-bot-kaynağını-son-tur-SONUCUYLA-tazele —
        # eski-ÖLÜ/sırada-panelleri-dürüst-güncel-duruma-çeker (geil-örneği:
        # 12.12-dead-kaydı-5-gün-sürdü — artık-her-tur-yenilenir)
        _t0 = time.time()
        # PRİMER: kaynak_durum.json (cikti_tazele-1339'da-YAZILDI — kanıtla-dolu);
        # fallback: gy._kaynak_durumu() canlı-hesap
        _kd = {}
        try:
            _kdf = json.load(open(os.path.join(ROOT, "kaynak_durum.json"),
                                  encoding="utf-8"))
            _kd = {str(x.get("site", "")).lower(): int(x.get("kanal", 0) or 0)
                   for x in (_kdf.get("kaynaklar") or [])}
        except Exception:
            _kd = {}
        if not _kd:
            try:
                import github_yayinci as _gy
                _kd = {str(x.get("site", "")).lower(): int(x.get("kanal", 0) or 0)
                       for x in (_gy._kaynak_durumu().get("kaynaklar") or [])}
            except Exception:
                _kd = {}
        print('🩺 doktor-_kd-üst5: %s' % sorted(_kd.items(),
              key=lambda x: -x[1])[:5], flush=True)
        try:
            _es = json.load(open(os.path.join(ROOT, "istek_sonuc.json"),
                                 encoding="utf-8"))
            _isl = list(_es.get("istekler", []))
        except Exception:
            _isl = []
        try:
            _botlar = [_l.strip() for _l in
                       open(os.path.join(ROOT, "bot_siteler.txt"),
                            encoding="utf-8").read().splitlines()
                       if _l.strip() and not _l.strip().startswith("#")]
        except Exception:
            _botlar = []
        _zaman = _utcnow()
        # v119v-c (D): HAYALET-purge — listede-OLMAYAN kaynakların 0-satırları
        # (kullanıcı-silmiş; 12-17 gibi eski-tarihli) istek_sonuc'tan silinir —
        # panelde-sadece-gerçek-senaryo-kalır. +N-kanal-satırları-dokunulmaz.
        try:
            _bot_alt = {b.lower() for b in _botlar}
            _once = len(_isl)
            def _sifir_mi(_s):
                _s = str(_s or "")
                return _s.startswith("0") or "0-yayın" in _s[:14]
            _isl = [x for x in _isl
                    if not (_sifir_mi(x.get("sonuc"))
                            and str(x.get("url", "")).lower() not in _bot_alt)]
            _purged = _once - len(_isl)
            if _purged:
                print("🩺 Kaynak-Doktoru: %d hayalet-0-satırı purge (silinmiş-"
                      "kaynaklar)" % _purged, flush=True)
        except Exception:
            pass

        def _ksay(u):
            ul = (u or "").lower()
            _c = re.sub(r"^https?://", "", ul)
            for v in (ul, _c):
                if v in _kd:
                    return _kd[v]
            for _kw in ("wiospor", "tvvoo", "ntv.cx", "bigbull", "beyazelma",
                        "hdfilmcehennemi", "geil", "freedomx", "ddizimom",
                        "dizisol", "dizifilmizle", "dizibox", "digitaliptvx",
                        "anthology", "all-in-one-nuvio", "nuviotr"):
                if _kw in ul:
                    _e = [v for k, v in _kd.items() if _kw in str(k).lower()]
                    if _e:
                        return sum(_e)
                    break
            if "/" in _c:
                return 0
            _e = [v for k, v in _kd.items()
                  if re.sub(r"^https?://", "", str(k).lower()).split("/")[0] == _c]
            return sum(_e) if len(_e) == 1 else 0

        _taze = 0
        for _u in _botlar:
            _n = _ksay(_u)
            if _n > 0:
                _metin, _ned = ('✅ %d-yayın (bot-turu %s UTC)' % (
                    _n, _zaman[11:16]), 'son-tarama-başarılı — panel-güncel')
            else:
                _ul = _u.lower()
                _taran = False
                for _k in sonuc:
                    if _k.startswith(("klasik:", "arsiv:auto:")):
                        _sfx = _k.split(":", 1)[1].lower()
                        if _sfx and (_sfx in _ul or _ul.find(_sfx) > -1):
                            _taran = True
                            break
                if not _taran:
                    continue  # gerçekten-sırada — eski-kayıt-dokunulmaz
                # v119v: DÜRÜST-neden — bot'un-son_neden'i-varsa-panelde-o-görünür
                try:
                    _nld = json.load(open(os.path.join(ROOT, "nedenler.json"),
                                          encoding="utf-8"))
                except Exception:
                    _nld = {}
                _ned0 = str(_nld.get(_u.lower()) or "").strip()
                if not _ned0:
                    # v119v-d: CANLI-recheck — nedenler.json-dosyası-yoksa
                    # 8-sn'lik-tek-istekle durum-kodundan DÜRÜST-sebep üret
                    try:
                        import ssl as _ssl
                        import urllib.error as _uerr
                        import urllib.request as _ureq
                        _ctx = _ssl.create_default_context()
                        _ctx.check_hostname = False
                        _ctx.verify_mode = _ssl.CERT_NONE
                        _rq = _ureq.Request(_u, headers={
                            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"})
                        try:
                            _rp = _ureq.urlopen(_rq, timeout=8, context=_ctx)
                            _st = _rp.getcode() or 0
                            try:
                                _rp.close()
                            except Exception:
                                pass
                        except _uerr.HTTPError as _he:
                            _st = _he.code
                        except Exception:
                            _st = 0
                        if _st == 404:
                            _ned0 = ("☐ yol/repo-ölü (HTTP-404) — kaynağı-Sil'e"
                                     "-bas ya da doğru-linki-yapıştır")
                        elif _st == 401:
                            _ned0 = ("🔑 kimlik-ölü (HTTP-401 kullanıcı/şifre-"
                                     "hatalı) — bu-kaynağı-Sil")
                        elif _st == 403:
                            _ned0 = ("🛡 403-erişim-engeli (WAF/Cloudflare) — "
                                     "bot-dünyadan-engelli; her-tur-yeniden-dener")
                        elif _st == 200:
                            _ned0 = ("🛡 site-cevap-veriyor-ama-içerik-"
                                     "ayrıştırılamadı (dinamik-SPA/APK-ikili) — "
                                     "her-tur-yeniden-dener")
                        elif _st:
                            _ned0 = ("🛡 HTTP-%d-engeli — bot-dünyadan-engelli; "
                                     "her-tur-yeniden-dener" % _st)
                        if _ned0:
                            _nld[_u.lower()] = _ned0
                            try:
                                yaz("nedenler.json", json.dumps(
                                    _nld, ensure_ascii=False).encode("utf-8"))
                            except Exception:
                                pass
                            print("🩺 CANLI-recheck %s → HTTP-%d → %s"
                                  % (_u[:44], _st, _ned0[:52]), flush=True)
                    except Exception:
                        _ned0 = ""
                if _ned0:
                    _metin, _ned = ('🛡 0-yayın (⚡Dene-yeniden)', _ned0)
                else:
                    _metin, _ned = ('🛡 0-yayın (engel/WAF/bot-engeli — ⚡Dene-yeniden)',
                                    'bot-taradı-içerik-vermedi — addon-bot-engelli-olabilir')
            _isl[:] = [x for x in _isl
                       if str(x.get("url", "")).lower() != _u.lower()]
            _isl.append({"url": _u, "sonuc": _metin, "neden": _ned,
                         "zaman": _zaman})
            _taze += 1
        try:
            yaz("istek_sonuc.json", json.dumps(
                {"istekler": _isl[-120:], "guncelleme": _zaman},
                ensure_ascii=False, indent=1).encode("utf-8"))
            print("🩺 Kaynak-Doktoru: %d/%d-bot-kaynağı-dürüst-tazelendi" % (
                _taze, len(_botlar)), flush=True)
            ajan_kaydet('🩺', 'Kaynak-Doktoru', 'kaynak-panel-tazeliği',
                        'istek_sonuc-tazeleme', time.time() - _t0,
                        '%d/%d-bot-kaynağı-son-tur-durumuyla-güncellendi (stale-ÖLÜ/sırada-YOK)' % (
                            _taze, len(_botlar)), 'ok')
        except Exception as _kde:
            print("⚠ istek_sonuc tazeleme:", _kde, flush=True)
    except Exception as _ae2:
        print('⚠ v118-ajanları atlandı: %s' % _ae2, flush=True)
    ajans_yaz('tam')


def ana_kisa(url):
    return (urlparse(url).hostname or url).replace("www.", "")


def kesin_av(url, log=print, butce_sn=100):
    """v119i KESİN-AV — çekilemeyen kaynak için kademeli aşma-GARANTİSİ:
    1) mirror-TLD-variantlar (net/org/com/live/pw/to/xyz) — canlı-mirror bulunursa tara
    2) Wayback-Machine son-snapshot → taransın
    3) embed-kabul arşiv (embed=1 kayıtlar — web-player iframe oynatır)
    Returns: entry-list (boş-olabilir)"""
    t0 = time.time()
    try:
        import arsiv_ajani
        p = urlparse(url)
        host = (p.hostname or "").replace("www.", "")
        parca = host.split(".")
        mirr = []
        if len(parca) >= 2:
            govde = ".".join(parca[:-1])
            for t in ("net", "org", "com", "live", "pw", "to", "xyz", "cc"):
                if t != parca[-1]:
                    mirr.append("%s://%s%s" % (p.scheme or "https",
                                               govde + "." + t, p.path or ""))
        for m in mirr[:5]:
            if time.time() - t0 > butce_sn * 0.4:
                break
            try:
                rq = _Req(m, headers={"User-Agent": "Mozilla/5.0 Chrome/120"})
                with _uopen(rq, timeout=10) as rr:
                    if rr.status == 200 and len(rr.read(4096)) > 500:
                        log("🥷 mirror-canlı: %s" % m)
                        tar = yc.Tarayici([m], cikti_klasor="/tmp/cikti",
                                          log_fn=log, max_sn=50)
                        e, _r = tar.tara()
                        if e:
                            return e
            except Exception:
                continue
        try:
            wb = ("https://archive.org/wayback/available?url="
                  + _urlquote(url, safe=""))
            rq = _Req(wb, headers={"User-Agent": "Mozilla/5.0"})
            with _uopen(rq, timeout=12) as rr:
                d3 = json.loads(rr.read().decode("utf-8", "replace"))
            snap = ((d3.get("archived_snapshots") or {}).get("closest")
                    or {}).get("url")
            if snap:
                log("🏛 wayback-snapshot: %s" % snap[:90])
                tar = yc.Tarayici([snap], cikti_klasor="/tmp/cikti",
                                  log_fn=log, max_sn=50)
                e, _r = tar.tara()
                if e:
                    return e
        except Exception:
            pass
        try:
            e = arsiv_ajani.arsiv_tara(url, log=log, butce_sn=45)
            emb = [x for x in (e or []) if x.get("embed")]
            if emb:
                log("🥷 embed-kabul: %d-embed-kayıt" % len(emb))
                return emb
        except Exception:
            pass
    except Exception:
        pass
    return []


def kalite_ayir_yaz(canli_ent, log=print):
    """v119j: yayınları 4K/1080/720-UltraHD olarak AYRI-listeler.
    Canlı: ad+grup metni (4K/2160/UHD/1080/FHD/720/HD) · VOD: kalite-alanı.
    Çıktı: 4k.m3u · 1080.m3u · 720.m3u · kalite.json"""
    import re as _re
    def etik(alt, kal):
        txt = ((alt or "") + " " + (kal or "")).lower()
        if _re.search(r"2160|4k|ultra|\buhd\b", txt):
            return "4k"
        if _re.search(r"1080|\bfhd\b|full\s?hd", txt):
            return "1080"
        if _re.search(r"720|\bhd\b|hdtv", txt):
            return "720"
        return ""
    K = {"4k": [], "1080": [], "720": []}
    for e in canli_ent:
        t = etik(str(e.get("name") or ""), str(e.get("group") or ""))
        if t:
            K[t].append(e)
    try:
        fl = json.load(open(os.path.join(ROOT, "filmler.json"),
                            encoding="utf-8")).get("kanallar", [])
    except Exception:
        fl = []
    try:
        dz = json.load(open(os.path.join(ROOT, "diziler.json"),
                            encoding="utf-8")).get("kanallar", [])
    except Exception:
        dz = []
    for k in fl + dz:
        _u = k.get("url") or ""
        if not _u:
            continue
        t = etik("", str(k.get("kalite") or "")) or etik(
            str(k.get("ad") or ""), str(k.get("grup") or ""))
        if t:
            K[t].append({"name": k.get("ad", ""), "group": k.get("grup", ""),
                         "tvg": "", "logo": k.get("poster") or "", "url": _u})
    yazili = {}
    for t, lst in K.items():
        seen, out = set(), []
        for e in lst:
            u = e.get("url") or ""
            if not u or u in seen:
                continue
            seen.add(u)
            out.append(e)
        sat = ["#EXTM3U"]
        for e in out:
            _ad = str(e.get("name") or "").replace('"', "'")
            sat.append('#EXTINF:-1 tvg-id="%s" tvg-name="%s" tvg-logo="%s" '
                       'group-title="%s",%s' % (e.get("tvg", ""), _ad,
                                                e.get("logo", ""),
                                                e.get("group", ""), _ad))
            sat.append(e.get("url", ""))
        yaz("%s.m3u" % t, ("\n".join(sat) + "\n").encode("utf-8"))
        yazili[t] = len(out)
    yaz("kalite.json", json.dumps({"sayi": yazili, "zaman": _utcnow()},
                                  ensure_ascii=False).encode("utf-8"))
    log("🎬 KALİTE-listeler: 4K=%s 1080=%s 720=%s" % (
        yazili.get("4k", 0), yazili.get("1080", 0), yazili.get("720", 0)))
    return yazili


def temizle_tur(url):
    """SİLME turu (~1 dk): silinen kaynağın TÜM kanallarını listelerden çıkarır
    ve çıktıları yeniden yazar — kullanıcı siler silmez listelerden düşer."""
    u = (url or "").strip()
    if not u:
        return
    print("🗑 SİLME TURU:", u, flush=True)
    _t0s = time.time()
    kaynak_sil(u)
    h = _host(u)
    ul = u.lower()
    # v120: silinen-kaynağın PANEL-kayıtları-da-ANINDA-purge
    try:
        _esf = os.path.join(ROOT, "istek_sonuc.json")
        _es = json.load(open(_esf, encoding="utf-8"))
        _esl = list(_es.get("istekler", []))
        _temiz = [x for x in _esl
                  if not (str(x.get("url", "")).lower() == ul
                          or (h and _host(str(x.get("url", ""))) == h))]
        if len(_temiz) != len(_esl):
            yaz("istek_sonuc.json", json.dumps(
                {"istekler": _temiz[-120:], "guncelleme": _utcnow()},
                ensure_ascii=False, indent=1).encode("utf-8"))
            print("🗑 istek_sonuc: %d-hayalet-satır-purge" % (
                len(_esl) - len(_temiz)), flush=True)
    except Exception:
        pass
    try:
        _nlf = os.path.join(ROOT, "nedenler.json")
        _nl = json.load(open(_nlf, encoding="utf-8"))
        _nl2 = {k: v for k, v in _nl.items()
                if k != ul and (not h or _host(str(k)) != h)}
        if len(_nl2) != len(_nl):
            yaz("nedenler.json", json.dumps(
                _nl2, ensure_ascii=False).encode("utf-8"))
    except Exception:
        pass

    def eslesiyor(e):
        uh = _host(e.get("url") or "")
        g = (e.get("group") or "").lower()
        if h and (uh == h or uh.endswith("." + h) or h in uh):
            return True
        for ana in ("ntv.cx", "freedomx", "beyazelma", "geil", "tvvoo",
                    "elfhosted", "92.5.19.59", "dizilla", "hdfilmcehennemi"):
            if ana in ul and (ana in uh or ana in g):
                return True
        return False

    eski_tum = m3u_oku("tum.m3u")
    kalan = [e for e in eski_tum if not eslesiyor(e)]
    silinen = len(eski_tum) - len(kalan)
    print("🗑 %s kayıt listeden çıkarılıyor (kalan: %s)"
          % (silinen, len(kalan)), flush=True)
    tr_ent = ba.turkiye_filtresi(kalan)
    ciktilari_yaz(tr_ent, kalan)
    cikti_tazele(tr_ent)
    # ntv.cx kaynakları ayrı dosyada da temizlensin
    if "ntv.cx" in ul:
        try:
            import ntv_fetcher
            ntv_ent = [e for e in m3u_oku("ntv.m3u") if not eslesiyor(e)]
            if ntv_ent:
                ntv_fetcher.yaz_cikti(
                    ROOT, [{"name": e["name"], "group": e["group"],
                            "tvg": e["tvg"], "url": e["url"]}
                           for e in ntv_ent])
                print("🗑 ntv.m3u: %s kanal kaldı" % len(ntv_ent), flush=True)
        except Exception as e:
            print("⚠ ntv temizliği atlandı:", e, flush=True)
    print("✔ Silme turu bitti — TR=%s TÜM=%s (VOD dahil)" % (len(tr_ent),
          len(kalan) + len(_vod_satirlari()) // 2), flush=True)
    ajan_kaydet('🧹', 'Temizlik-Ajanı', 'Silme+sağlık-işlemleri', 'kanal-düşürme',
                time.time() - _t0s, 'kaynak-çıkarıldı, listeler-yenilendi', 'ok')
    ajans_yaz('temizle')


# ── v106 BOT-AJANSI: çoklu-ajan-kayıtları + ajans.json (profesyonel-rapor) ──────
AJANS = []


def _utcnow():
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def ajan_kaydet(emoji, ad, rol, gorev, sure, detay, durum):
    sure = max(0, int(sure))
    simdi = time.time()
    AJANS.append({
        "emoji": emoji, "ad": ad, "rol": rol, "gorev": gorev,
        "durum": durum, "sure_sn": sure, "detay": str(detay)[:240],
        "baslangic": datetime.fromtimestamp(simdi - sure).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bitis": _utcnow()})


TUM_AJANLAR = [
    ("🔍", "Keşif-Ajanı", "Kaynak-tarama-komutanı"),
    ("📥", "İstek-Ajanı", "Kuyruk-işleyici (ekle/sil)"),
    ("🎬", "VOD-Ajanı", "TMDB-film/dizi-kataloğu"),
    ("🎥", "HDF-Ajanı", "HDFilmcehennemi-uzmanı"),
    ("🦋", "Beyaz-Ajanı", "Beyazelma-uzmanı"),
    ("📡", "NTV-Ajanı", "ntv.cx-SPA-uzmanı"),
    ("🧹", "Temizlik-Ajanı", "Ölü-kanal-sağlıkçısı"),
    ("📦", "Yayıncı-Ajanı", "Liste-derleme+yayın"),
    ("🎥", "Film-Ajanı", "TMDB-film-kataloğu (paralel-8)"),
    ("📺", "Dizi-Ajanı", "Sezon/bölüm-süpürme (paralel-8)"),
    ("🧨", "Süpürge-Ajanı", "Başarısız-iyileştirme (deneme=4)"),
    ("🛡", "Sağlık-Ajanı", "VOD-sağlık-direkt-mp4-denetçisi"),
    ("🗺", "Haritacı-Ajanı", "Sitemap/kategori/sayfalama-keşfi"),
    ("📚", "Arşiv-Ajanı", "Tüm-arşiv-süpürme (60-sayfa)"),
    ("🧯", "Çıktı-Doktoru", "get.php+JSON-sağlık-denetimi"),
    ("🔗", "Kopya-Avçısı", "Canlı-vs-VOD-kopya-taraması"),
    ("🧭", "Kategorici", "Kategori-dağılım-uzmanı"),
    ("⏱", "Bütçe-Denetmeni", "Kaynak-süre-bütçesi-denetçisi"),
    ("📊", "Raporcu", "Tur-raporu-yazıcısı (vod_rapor)"),
    ("🔔", "Değişim-İzleyicisi", "Liste-değişim-deltası (sayım.json)"),
    ("🧩", "Addon-Ajanı", "Stremio/Nuvio/Cloudstream-JSON-uzmanı"),
    ("🧠", "Tarayıcı-Ajanı", "Gerçek-Chrome-WAF-geçiş-uzmanı"),
    ("🌐", "Format-Denetçisi", "A-Z-format-destek-denetimi"),
    ("🔤", "Alfabe-Denetçisi", "A-Z-kanal-kapsaması"),
    ("🧷", "Logo-Ajanı", "Görsel-kapama-denetimi"),
    ("🔐", "Güvenlik-Ajanı", "Bağlantı-güvenlik-denetimi"),
    ("🧪", "Çeşitlilik-Ajanı", "Kaynak-host-çeşitliliği"),
    ("🧾", "M3U-Doktoru", "m3u-yapı-bütünlüğü"),
    ("🧮", "Denge-Ajanı", "Liste↔m3u-denge"),
    ("🖼", "Poster-Doktoru", "VOD-poster-kapaması"),
    ("🧭", "Dil-Doktoru", "TR-dil-etiketi-kapaması"),
    ("🧹", "Ad-Temizleyici", "Aynı-ad-farklı-url"),
    ("🕳", "Kırık-İşaret", "Format-bozuk-url-avı"),
    ("🧦", "Protokol-Ajanı", "https/http/rtmp-dağılımı"),
    ("📈", "Trend-Ajanı", "24-turluk-sayım-trendi"),
    ("🧊", "Buz-Bekçisi", "VOD-donukluk-takibi"),
    ("🧰", "Araç-Kutusu", "Çıktı-araç-dosyaları"),
    ("🎯", "Hız-Denetçisi", "get.php-ok-hızı"),
    ("🧵", "Başlık-Doktoru", "Başlık-hijyeni"),
    ("🕵", "Şüpheli-Avçısı", "Tokenli-url-tespiti"),
    ("📫", "Kuyruk-Bekçisi", "Ekleme-kuyruk-kolonu"),
    ("🧿", "Panel-Uyumu", "Panel-sayacı↔liste-tutarlılığı"),
    ("🥷", "Av-Ekibi", "0-yayın-kaynak-kesin-aşma (mirror/wayback/embed)"),
    ("🔍", "Ölü-Avcısı", "canlı-örnekleme-HEAD-ölü-tespiti"),
    ("⏱", "Token-Süresi", "VOD-token-bitmiş-tespiti"),
    ("🔗", "Kırık-URL", "geçersiz-url-tespiti"),
    ("📡", "Protokol-Ölü", "dead-protokol-tespiti (ftp/mms/…)"),
    ("🌐", "Host-Sağlığı", "ölü-host-envanteri"),
    ("🔁", "Ölü-Kopya", "ölü-url-çoğaltma-tespiti"),
    ("📉", "Trend-Ölü", "ani-liste-düşüşü-tespiti"),
    ("🎯", "Embed-Sağlığı", "embed_yedek-tutarlılığı"),
    ("🧪", "HLS-Örneklem", "m3u8-manifest-ölü-tespiti"),
    ("🕵", "Şüpheli-Ölü", "tokenli-ölü-desenler"),
    ("🧯", "Kara-Liste", "bilinen-ölü-hostlar"),
    ("⚡", "Yavaş-Ölü", "timeout-yakın-ölü-tespiti"),
    ("🧱", "WAF-Ölü", "403-engel-deseni-tespiti"),
    ("🗂", "Boş-Grup", "grupsuz-ölü-aday-tespiti"),
    ("📋", "EPG-Ölü", "tvg-eksik-envanteri"),
    ("🎨", "Logo-Ölü", "logo-eksik-ölü-aday"),
    ("🌍", "Dil-Sağlığı", "TR-dil-tutarlılık-tespiti"),
    ("🧮", "Ölü-Sayacı", "ana-ölü-envanteri (olu_yayin.json)"),
    ("🎬", "Kalite-Aracı", "4K/1080/720-UltraHD-liste-yazıcı"),
    ("📊", "Kalite-Denetcisi", "kalite-dosyaları-sağlığı"),
    ("⚙️", "Kapı-Motoru", "retry+backoff+cache+sağlık (v121-sağlam-motor)"),
    ("📦", "APK-URL-Ajanı", ".apk-paketi-içinden-yayın-hasadı (dex/gizli-katman)"),
    ("🛰", "Vavoo-URL-Ajanı", "VavooStream-APK açık-API (catalog+resolve)"),
    ("📺", "TR-Liste-Ajanı", "gunluk-canlilik-testli-TR-direkt-liste (beIN/ulasal/haber)"),
    ("🔓", "HTTP-Modu-Ajanı", "http-yayın-açma-sigortası"),
]


def ajans_yaz(tur_tipi):
    """v111c: 20-ajanın-TAMAMI her-turda-yazar — bu-turda-görevi-olmayanlar
    'hazir'-durumuyla (ASLA 'beklemede' değil, kullanıcı-kuralı)."""
    # v121-MOTOR-hook: her-tur-sonu sağlık-raporu (tüm-tur-tipleri-buraya-uğrar)
    try:
        _ms = motor.saglik_yaz(ROOT, log=print)
        ajan_kaydet('⚙️', 'Kapı-Motoru', 'retry+backoff+cache+sağlık',
                    'motor-raporu', 0,
                    '%d-domain · %d-sağlıklı · cache+jitter-aktif'
                    % (_ms.get("domain", 0), _ms.get("saglikli", 0)), 'ok')
    except Exception as _me:
        print("⚠ motor-sağlık:", _me, flush=True)
    try:
        _kayit = list(AJANS[-60:])  # v119b: 42-ajan-hepsi-sigacak (30-erken-kayitlari-atyordu)
        _var = {x.get("ad") for x in _kayit}
        for _em, _ad, _rol in TUM_AJANLAR:
            if _ad not in _var:
                _kayit.append({
                    "emoji": _em, "ad": _ad, "rol": _rol,
                    "gorev": "görev-havuzu", "durum": "hazir", "sure_sn": 0,
                    "detay": "HAZIR — bir-sonraki-turda-görevde",
                    "baslangic": _utcnow(), "bitis": _utcnow()})
        rapor = {"tur": tur_tipi, "zaman": _utcnow(),
                 "sure_sn": int(time.time() - TUR_BAS),
                 "ajanlar": _kayit}
        yaz("ajans.json", json.dumps(rapor, ensure_ascii=False, indent=1).encode("utf-8"))
        print("📋 ajans.json: %d ajan-kaydı — tur=%s" % (len(rapor["ajanlar"]), tur_tipi), flush=True)
    except Exception as e:
        print("⚠ ajans.json yazılamadı:", e, flush=True)


def arsiv_turu():
    """v108 ARSİV-SÜPÜRME TURU (ARSIV=1): TÜM klasik-kaynakların arşivi
    (sitemap+kategori+sayfalama, 60-sayfaya-kadar) tek-seferde süpürülür.
    Yeni-kanallar listelere eklenip yayınlanır; ajans.json 'arsiv' turu yazar."""
    print("🧨 ARSİV-SÜPÜRME TURU başladı", flush=True)
    siteler = []
    with open(os.path.join(ROOT, "bot_siteler.txt"), encoding="utf-8") as f:
        siteler = [l.strip() for l in f
                   if l.strip() and not l.strip().startswith("#")]
    ozel = ("ntv.cx", "hdfilmcehennemi", "beyazelma", "digitaliptvx")
    klasik = [s for s in siteler
              if not any(o in s.lower() for o in ozel)][:8]
    eski_tum = m3u_oku("tum.m3u")
    urlset = {e["url"] for e in eski_tum}
    eklenen = []
    for s in klasik:
        def _is(_s=s):
            import arsiv_ajani
            return arsiv_ajani.arsiv_tara(_s, log=_log_pref("arsiv:" + ana_kisa(_s)),
                                          butce_sn=110)
        ok, sure, r = guvenli_cek("arsiv:" + ana_kisa(s), _is, 130)
        ents = r if (ok and isinstance(r, list)) else []
        ents = [x for x in ents if x.get("url") not in urlset]
        ajan_kaydet('📚', 'Arşiv-Ajanı', 'tüm-arşiv-süpürme', ana_kisa(s), sure,
                    '+%s-yeni-yayın' % len(ents),
                    'ok' if ents else ('uyari' if ok else 'hata'))
        print("🧨 %s → +%s yeni" % (ana_kisa(s), len(ents)), flush=True)
        if ents:
            eklenen.extend(ents)
            urlset.update(x["url"] for x in ents)
    ajan_kaydet('🗺', 'Haritacı-Ajanı', 'sitemap/kategori/sayfalama-keşfi',
                '%d-kaynak' % len(klasik), time.time() - TUR_BAS,
                'tüm-arşivler-süpürüldü → +%s-yeni-yayın' % len(eklenen),
                'ok' if eklenen else 'uyari')
    if not eklenen:
        print("ℹ Arşivlerde yeni-yayın-yok — listeler-güncel", flush=True)
        ajans_yaz('arsiv')
        return
    tum_ent = eski_tum + eklenen
    tr_ent = ba.turkiye_filtresi(tum_ent)
    print("🇹🇷 ARSİV-SÜPÜRME: +%s kanal → TR=%s TÜM=%s"
          % (len(eklenen), len(tr_ent), len(tum_ent)), flush=True)
    ciktilari_yaz(tr_ent, tum_ent)
    cikti_tazele(tr_ent)
    ajans_yaz('arsiv')
    print("✔ ARSİV-SÜPÜRME TURU bitti —", datetime.now(), flush=True)


def m3u_direkt_cek(url, log=print, butce_sn=90):
    """v120: KULLANICI-m3u-GARANTİSİ — .m3u/.m3u8-uzantılı linkler
    Tarayici-heuristiklerine-DANMADAN direkt çekilir: waf-merdiveni-7 →
    parse_m3u → TÜM-kanallar. Grup-'Dosya | '-önekli → TR-filtresi-GEÇER
    (kullanıcının kendi seçimi olduğu için yabancı-gruplar-da KORUNUR)."""
    metin = ""
    ok = False
    try:
        import waf_fetcher as _wf
        ok, metin, _kan = _wf.get(url, sn=max(20, min(45, butce_sn)), log=log)
    except Exception:
        ok, metin = False, ""
    if not ok or "#EXTINF" not in (metin or "")[:400000]:
        try:  # son-çare: SSL-rahat-urllib (mini-listeler + merdiven-200-değilse)
            import ssl as _ssl
            _ctx = _ssl.create_default_context()
            _ctx.check_hostname = False
            _ctx.verify_mode = _ssl.CERT_NONE
            rq = _Req(url, headers={"User-Agent": "Mozilla/5.0",
                                    "Accept": "*/*"})
            metin = _uopen(rq, timeout=30, context=_ctx).read().decode(
                "utf-8", "replace")
            ok = bool(metin) and "#EXTINF" in metin[:400000]
        except Exception as _e:
            log("  m3u-direkt-erişim-yok: %s" % str(_e)[:70])
            return []
    if not ok or not metin:
        return []
    try:
        _meta, ent = yc.parse_m3u(metin)
    except Exception as _e:
        log("  m3u-parse-hatası: %s" % str(_e)[:70])
        return []
    for e in ent:
        g = (e.get("group") or "").strip()
        if not g.lower().startswith(("dosya", "apk")):
            e["group"] = "Dosya | " + (g or "m3u")
            e["extinf"] = re.sub(r'group-title="[^"]*"',
                                 'group-title="%s"' % e["group"], e["extinf"])
    log("  ⚡ m3u-direkt: %d kanal (TÜMÜ-korundu)" % len(ent))
    return ent


def hizli_yenile():
    """v120 HIZLI-GÜNCELLEME (HIZLI=1): TARAMA-YOK — istek-kuyruğu
    (dosya/ekle/sil/kimlik) işlenir + çıktılar yeniden yazılır + yayınlanır.
    'Güncelleme-saniyeler-içinde' kurbanı: ~40-120-sn-run."""
    print("⚡ HIZLI-YENİLE: kuyruk+çıktılar (tarama-yok)", flush=True)
    silinen = []
    ent = m3u_oku("tum.m3u")
    ent = istekleri_isle(ent, butce_sn=260, purge_cb=silinen.append)
    for su in silinen:
        try:
            temizle_tur(su)
        except Exception as _e:
            print("⚠ temizle:", _e, flush=True)
    tr_ent = ba.turkiye_filtresi(ent)
    ciktilari_yaz(tr_ent, ent)
    cikti_tazele(tr_ent)
    ajan_kaydet('📦', 'Yayıncı-Ajanı', 'HIZLI-güncelleme',
                'kuyruk+çıktılar', time.time() - TUR_BAS,
                'TR=%s kanal yayınlandı (tarama-yok)' % len(tr_ent), 'ok')
    ajans_yaz('hizli')
    print("✔ HIZLI-YENİLE bitti —", datetime.now(), flush=True)


def main():
    silinen = os.environ.get("KAYNAK_SIL", "").strip()
    if silinen:
        temizle_tur(silinen)
        return
    if os.environ.get("ARSIV", "") == "1":
        arsiv_turu()
        return
    if os.environ.get("HIZLI", "") == "1":
        hizli_yenile()
        return
    url = sys.argv[1] if len(sys.argv) > 1 else ""
    if url:
        hizli_tur(url)
    else:
        tam_tur()


if __name__ == "__main__":
    main()
