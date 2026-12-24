#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
relay.py — Yayın Çekici için mini kişisel CORS relay (kurulumsuz, sadece Python 3).

Ne işe yarar?
  'yayin_cekici.html' bir dosya olarak (file://) veya HTTPS'ten açıldığında,
  CORS başlığı göndermeyen sitelere tarayıcıdan erişilemez. Genel proxy'ler
  bu işi yapar ama yavaş/limitlidir. Kendi relay'in = hızlı, sınırsız, kalıcı.

Kullanım:
  1) Bilgisayarda (veya Termux'ta):  python relay.py
  2) 'Özel relay' alanına yaz:       http://<bilgisayarın-ip>:8899/?url={url}
     (ayni makinede: http://127.0.0.1:8899/?url={url})
  3) Kalıcı açık internet relay'i istersen: KULLANIM.md'deki Cloudflare
     Worker kodunu kullan (tek dosya, ücretsiz).

Güvenlik: Relay yalnızca GET yapar, istemcinin cookie/şifrelerini iletmez;
ona yalnızca yerel ağdan erişilebilir.
"""

import argparse
import ssl
import subprocess
import gzip
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8899
KEY = ""  # --key ile verilir; boşsa koruma yok
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36")

URI_RX = re.compile(r'URI="([^"]+)"')

BASLIK_DOSYA = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "relay_basliklar.json")


# v3 SERTIFIKA-KATMANI: yukari-taraf (yayin-sunucusu) sertifikasi
# bozuk/suresi-gecmis/self-signed olsa bile relay getirir — player
# gecerli bir baglama baglanmis olur, yasin her playerde acilir.
UNVER_CTX = ssl._create_unverified_context()
SERTIFIKA_MOD = False


def _sertifika_uret(cert_yol, ana_yol):
    """Relay'in KENDI https sertifikasi (self-signed, 825 gun)."""
    try:
        r = subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048",
             "-keyout", ana_yol, "-out", cert_yol,
             "-days", "825", "-nodes",
             "-subj", "/CN=YayinCekici-Relay/O=YayinCekici"],
            capture_output=True, timeout=60)
        return r.returncode == 0
    except Exception:
        return False


def basliklar_oku():
    """host → ek-başlıklar (Referer/Origin/UA) — WioSpor vb. kilitli-akışlar."""
    try:
        d = json.load(open(BASLIK_DOSYA, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


BASLIKLAR = basliklar_oku()

# ── DNS-yedek: sistem-çözemezse Cloudflare DoH üzerinden IP-bul ──────────
import socket

_DNS_CACHE = {}
_GERCEK_GETADDR = socket.getaddrinfo
_IP_RX = re.compile(r"^[0-9.]+$")


def _doh_cek(host):
    try:
        u = ("https://cloudflare-dns.com/dns-query?name=%s&type=A" % host)
        req = urllib.request.Request(u, headers={"Accept": "application/dns-json",
                                                 "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=8) as r:
            d = json.loads(r.read())
        for a in d.get("Answer") or []:
            if a.get("type") == 1:
                return a.get("data")
    except Exception:
        pass
    return None


def getaddrinfo_ozel(host, port, *args, **kwargs):
    h = (host or "").lower()
    if h and not _IP_RX.match(h) and h not in _DNS_CACHE:
        try:
            _GERCEK_GETADDR(h, port, *args, **kwargs)
        except Exception:
            _DNS_CACHE[h] = _doh_cek(h)  # None da saklanır (negatif-cache)
    if h in _DNS_CACHE and _DNS_CACHE[h]:
        ip = _DNS_CACHE[h]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]
    return _GERCEK_GETADDR(host, port, *args, **kwargs)


socket.getaddrinfo = getaddrinfo_ozel


def _sarmala(mutlak):
    """Mutlak URL'i kendi relay yoluyla sarmalar (göreli /relay/ yolu)."""
    return ("/relay/?key=" + urllib.parse.quote(KEY or "")
            + "&url=" + urllib.parse.quote(mutlak, safe=""))


def m3u8_mu(tur, govde):
    if "mpegurl" in (tur or "").lower():
        return True
    return govde[:7] == b"#EXTM3U"


def m3u8_yeniden_yaz(metin, taban):
    """HLS çalma listesindeki segment/alt-liste URL'lerini relay üzerinden
    geçirir. Böylece HTTPS sayfadan http:// HLS yayını izlenebilir."""
    satirlar = []
    for satir in metin.splitlines():
        s = satir.strip()
        if not s:
            satirlar.append(satir)
            continue
        if s.startswith("#"):
            if 'URI="' in s:
                def degistir(m, taban=taban):
                    u = m.group(1)
                    if u.lower().startswith(("data:", "blob:")):
                        mutlak = u
                    elif u.lower().startswith(("http://", "https://")):
                        mutlak = u
                    else:
                        mutlak = urllib.parse.urljoin(taban, u)
                    return 'URI="' + _sarmala(mutlak) + '"'
                s = URI_RX.sub(degistir, s)
            satirlar.append(s)
            continue
        if s.lower().startswith(("http://", "https://")):
            mutlak = s
        else:
            mutlak = urllib.parse.urljoin(taban, s)
        satirlar.append(_sarmala(mutlak))
    return "\n".join(satirlar) + "\n"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[relay] " + (fmt % args) + "\n")
        sys.stderr.flush()

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        yol = urllib.parse.urlparse(self.path).path
        if yol == "/ping":
            govde = json.dumps({"ok": True, "ad": "YayinCekici Relay",
                                "surum": 3,
                                "https": bool(SERTIFIKA_MOD),
                                "yukari-dogrulama": "kapali (bozuk-sertifikali sunucular da gecer)"
                                }).encode("utf-8")
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(govde)))
            self.end_headers()
            self.wfile.write(govde)
            return
        sorgu = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if KEY and (sorgu.get("key") or [""])[0] != KEY:
            govde = b"gecersiz key"
            self.send_response(403)
            self._cors()
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(govde)))
            self.end_headers()
            self.wfile.write(govde)
            return
        hedef = (sorgu.get("url") or [""])[0].strip()
        if not hedef.lower().startswith(("http://", "https://")):
            govde = b"url parametresi gerekli (http/https)"
            self.send_response(400)
            self._cors()
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(govde)))
            self.end_headers()
            self.wfile.write(govde)
            return
        host = urllib.parse.urlparse(hedef).netloc.lower()
        host = host.split(":")[0]
        if host.startswith("www."):
            host = host[4:]
        baslik = {
            "User-Agent": UA,
            "Accept": "*/*",
            "Accept-Language": "tr,en;q=0.8",
        }
        ek = BASLIKLAR.get(host) or {}
        for k, v in ek.items():
            baslik[str(k)] = str(v)
        req = urllib.request.Request(hedef, headers=baslik)
        try:
            with urllib.request.urlopen(req, timeout=25,
                                        context=UNVER_CTX) as r:
                govde = r.read()
                tur = r.headers.get("Content-Type", "application/octet-stream")
                kod = r.status
                if "gzip" in (r.headers.get("Content-Encoding") or "").lower():
                    try:
                        govde = gzip.decompress(govde)
                    except Exception:
                        pass
                if m3u8_mu(tur, govde):
                    try:
                        govde = m3u8_yeniden_yaz(
                            govde.decode("utf-8", "replace"), hedef).encode("utf-8")
                        tur = "application/vnd.apple.mpegurl"
                    except Exception:
                        pass
        except urllib.error.HTTPError as e:
            try:
                govde = e.read()
                tur = e.headers.get("Content-Type", "text/plain") if e.headers else "text/plain"
                kod = e.code  # orijinal durum kodu geçirilir (404 vb.)
            except Exception:
                govde = ("relay hatasi: %s" % e).encode("utf-8")
                tur = "text/plain; charset=utf-8"
                kod = 502
        except Exception as e:
            govde = ("relay hatasi: %s" % e).encode("utf-8")
            self.send_response(502)
            self._cors()
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(govde)))
            self.end_headers()
            self.wfile.write(govde)
            return
        self.send_response(kod)
        self._cors()
        self.send_header("Content-Type", tur)
        self.send_header("Content-Length", str(len(govde)))
        self.end_headers()
        try:
            self.wfile.write(govde)
        except Exception:
            pass


def main():
    global KEY, PORT, SERTIFIKA_MOD
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--key", default="")
    ap.add_argument("--sertifika", action="store_true",
                    help="relay'i HTTPS ile servis et (self-signed sertifika otomatik uretilir: relay_sertifika.pem)")
    args = ap.parse_args()
    KEY, PORT = args.key, args.port
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    sunucu = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    protokol = "http"
    if args.sertifika:
        cert_yol, ana_yol = "relay_sertifika.pem", "relay_anahtar.pem"
        import os as _os
        if not (_os.path.exists(cert_yol) and _os.path.exists(ana_yol)):
            print("🔒 Sertifika üretiliyor (openssl)…")
            if _sertifika_uret(cert_yol, ana_yol):
                print("✔ Sertifika hazir: %s" % cert_yol)
            else:
                print("⚠ openssl yok — http modunda devam ediliyor")
        if _os.path.exists(cert_yol) and _os.path.exists(ana_yol):
            baglam = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            baglam.load_cert_chain(cert_yol, ana_yol)
            sunucu.socket = baglam.wrap_socket(sunucu.socket, server_side=True)
            protokol = "https"
            SERTIFIKA_MOD = True
            print("🔒 HTTPS modu AKTIF — ilk acilista tarayici 'guvenli degil' uyarir: GELISMIS > devami ile ilerle (self-signed). VLC/IPTV uygulamalari genelde sorunsuz kabul eder.")
    print("Mini relay hazir  ->  %s://127.0.0.1:%d/?key=%s&url={url}" % (protokol, PORT, KEY or "-"))
    print("Yerel ag IP'n icin: ipconfig (Windows) / ip a (Linux-Mac) -> %s://<ip>:%d/?url={url}" % (protokol, PORT))
    print("Yukari-taraf sertifika-dogrulama: KAPALI — bozuk/suresi-gecmis sertifikali yayin sunuculari da relayden gecer.")
    print("Durdurmak icin Ctrl+C")
    try:
        sunucu.serve_forever()
    except KeyboardInterrupt:
        print("\nKapatildi.")


if __name__ == "__main__":
    main()
