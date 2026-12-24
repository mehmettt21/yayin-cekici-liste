#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""motor.py — v121 SAĞLAM-MOTOR: botun-çekim-çekirdeği.

Ne-katar (ajan-botlarının-sağlamlaştırması):
  ①ÇOK-TUR-RETRY : merdiveni-2-tur-arası-jitter'la-yeniden-dener — geçici-
                   kesintiler/dns-görgüsü/yavaş-sunucular KURTULUR (0-kanal-azalır)
  ②BACKOFF       : 429/5xx-görünce-artan-bekleme — rate-limit'e-kibar, ban-yağmaz
  ③CACHE         : 200-yanıtları-10dk-cache — aynı-run'da-aynı-URL-bütçe-YAKMAZ
  ④SAĞLIK        : domain-ok/fail-sayacı → /tmp/motor_saglik.jsonl-(çocuklar-atomik-
                   append) → ebeveyn-saglik_yaz() → repo-motor.json-raporu
  ⑤DOĞRULAMA     : 200 + ≥500-byte + CAPTCHA-elenmesi-(tek-standart-nokta)
Yeni-bağımlılık-YOK — mevcut-gate'leri-(curl_cffi…urllib)- smarter-kullanır."""
import json
import os
import random
import threading
import time
from urllib.parse import urlparse as _up

_TAZE = 600.0                      # cache-ömrü (10-dk)
_SAGLIK_DOSYA = "/tmp/motor_saglik.jsonl"
_CACHE = {}                        # url → (ts, metin)
_LOCK = threading.Lock()


def _dom(u):
    try:
        return (_up(u).netloc or "").lower()
    except Exception:
        return (u or "")[:40]


# ── ③ CACHE ─────────────────────────────────────────────────────────────
def cache_oku(url):
    with _LOCK:
        v = _CACHE.get(url)
    if not v:
        return None
    ts, metin = v
    if time.time() - ts > _TAZE:
        with _LOCK:
            _CACHE.pop(url, None)
        return None
    return metin


def cache_yaz(url, metin):
    with _LOCK:
        if len(_CACHE) > 200:
            _CACHE.clear()
        _CACHE[url] = (time.time(), metin)


# ── ④ SAĞLIK (çocuk-süreç-güvenli: append-atomic) ──────────────────────
def durum_kaydet(url, ok):
    try:
        with open(_SAGLIK_DOSYA, "a", encoding="utf-8") as f:
            f.write(json.dumps({"d": _dom(url), "ok": 1 if ok else 0,
                                "z": round(time.time(), 1)},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass


def istatistik():
    """jsonl-oku-aggregate — {domain: {ok,fail}}."""
    dom = {}
    try:
        with open(_SAGLIK_DOSYA, encoding="utf-8") as f:
            for s in f:
                try:
                    r = json.loads(s)
                except Exception:
                    continue
                v = dom.setdefault(r.get("d") or "?", {"ok": 0, "fail": 0})
                if r.get("ok"):
                    v["ok"] += 1
                else:
                    v["fail"] += 1
    except Exception:
        pass
    return dom


def saglik_yaz(root, log=print):
    """Aggregate → repo-motor.json + dosya-temizle. Dönüş {domain,saglikli}."""
    dom = istatistik()
    toplam = len(dom)
    saglikli = sum(1 for v in dom.values() if v["ok"] > 0)
    try:
        with open(os.path.join(root, "motor.json"), "w", encoding="utf-8") as f:
            json.dump({"zaman": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "Z",
                       "domain": toplam, "saglikli": saglikli,
                       "motorlar": sorted(
                           [{"domain": k, **v,
                             "oran": round(v["ok"] * 100 /
                                           max(1, v["ok"] + v["fail"]))}
                            for k, v in dom.items()],
                           key=lambda x: -(x["ok"] + x["fail"]))[:40]},
                      f, ensure_ascii=False, indent=1)
        try:
            os.remove(_SAGLIK_DOSYA)
        except Exception:
            pass
        if log:
            log("⚙️ Motor-sağlık: %d-domain · %d-sağlıklı → motor.json"
                % (toplam, saglikli))
    except Exception as e:
        if log:
            log("⚠ motor.json: %s" % e)
    return {"domain": toplam, "saglikli": saglikli}


# ── ①+②+⑤ ÇEKİRDEK: çok-tur-merdiven ───────────────────────────────────
def cok_dene(url, gate_fns, sn, log=None, turlar=2, dogrula=None):
    """gate_fns: [(ad, fn)] — fn(url, sn) → (st, metin).
    Dönüş: (ok, metin, ad). Her-denemede-sağlık-kaydı; 429/5xx'te-backoff;
    tur-arası-jitter; başarılı-yanıtı-cache'e-yazar."""
    if dogrula is None:
        def dogrula(st, metin):
            _b = (metin or "")[:2500].lower()
            return (st == 200 and metin and len(metin) > 500
                    and "just a moment" not in _b
                    and "captcha" not in _b
                    and "challenge-platform" not in _b)
    for tur in range(max(1, turlar)):
        for ad, fn in gate_fns:
            try:
                st, metin = fn(url, sn)
                _ok = bool(dogrula(st, metin))
                durum_kaydet(url, _ok)
                if _ok:
                    cache_yaz(url, metin)
                    if log:
                        log("  ⚙️ [%s·T%d] %s" % (ad, tur + 1, url[:70]))
                    return True, metin, ad
                if st in (429, 500, 502, 503, 504):
                    _bek = min(1.2 + tur * 2.0 + random.random(), 6.0)
                    if log:
                        log("  ⚙️ %s→HTTP-%d · %.1fs-backoff" % (ad, st, _bek))
                    time.sleep(_bek)
                elif st == 200 and log:
                    log("  ⚙️ %s: CAPTCHA-sayfası-elendi (T%d)" % (ad, tur + 1))
            except Exception as e:
                durum_kaydet(url, False)
                if log:
                    log("  ⚙️ %s-hatası(T%d): %s" % (ad, tur + 1, str(e)[:60]))
        if tur + 1 < turlar:
            _ara = 1.0 + tur * 2.5 + random.random()
            if log:
                log("  ⚙️ Tur-%d-boş — %.1fs-jitter-sonrası-T%d"
                    % (tur + 1, _ara, tur + 2))
            time.sleep(_ara)
    return False, "", ""
