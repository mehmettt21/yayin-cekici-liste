# -*- coding: utf-8 -*-
"""
arayuz.py — Yayın Çekici yeni nesil arayüzleri.

  APP_HTML     : Telefon uygulaması (PWA: yüklenebilir; temalar, yazı tipleri,
                 favoriler, HLS oynatıcı, kumanda komut desteği)
  KUMANDA_HTML : Uzaktan kumanda sayfası — TV/telefonda çalışan uygulamaya
                 komut gönderir + sunucuyu uzaktan yönetir (/api/kumanda).

Sunucu (yayin_cekici.py) bu sayfaları servis eder. Tüm yollar göreli olduğu
için tünel (mux :9000) üzerinden çağrıldığında relay de aynı origin'dedir.
"""

KEY = "6703ebd9c619"

# ---------------------------------------------------------------- telefon uygulaması
APP_HTML = r"""<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0a0b12">
<title>Yayın Çekici</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icons/icon-512.png">
<style>
:root{--bg:#0a0b12;--bg2:#12131d;--kart:rgba(30,30,41,.97);--kart2:#11121a;
--cizgi:rgba(255,255,255,.12);--yazi:#f4f1ec;--ikinci:#a9a6b0;
--vurgu:#e8b96f;--vurgu2:#c69d69;--vyazi:#21170e}
body[data-tema=oled]{--bg:#000;--bg2:#060606;--kart:#0b0b0b;--kart2:#0e0e0e;--cizgi:#1d1d1d;--yazi:#ececec;--ikinci:#8a8a8a;--vurgu:#ffd66e;--vurgu2:#e0b04f;--vyazi:#111}
body[data-tema=orman]{--bg:#07120c;--bg2:#0c1a12;--kart:#102218;--kart2:#0c1a12;--cizgi:#ffffff14;--yazi:#eaf6ee;--ikinci:#9ab5a2;--vurgu:#7ee0a3;--vurgu2:#4cc47f;--vyazi:#06120a}
body[data-tema=mor]{--bg:#0b0714;--bg2:#150d24;--kart:#1a1230;--kart2:#130c22;--cizgi:#ffffff16;--yazi:#f1ecff;--ikinci:#a99cc4;--vurgu:#c9a0ff;--vurgu2:#9d6bff;--vyazi:#150a26}
body[data-tema=gunduz]{--bg:#f4f2ee;--bg2:#fff;--kart:#ffffff;--kart2:#f1efe9;--cizgi:#00000022;--yazi:#1c1a17;--ikinci:#6c6862;--vurgu:#b8843d;--vurgu2:#8f5f21;--vyazi:#fff}
body[data-tip=yuvarlak]{--font:ui-rounded,'Nunito','Segoe UI',Roboto,'Helvetica Neue',sans-serif}
body[data-tip=serif]{--font:Georgia,'Times New Roman',serif}
body[data-tip=mono]{--font:ui-monospace,Consolas,Menlo,monospace}
*{box-sizing:border-box}
html{font-size:15px}
body{margin:0;min-height:100dvh;background:radial-gradient(ellipse at 15% 0%,var(--bg2) 0,transparent 55%),var(--bg);color:var(--yazi);font-family:var(--font,system-ui,'Segoe UI',Roboto,sans-serif);padding:16px 12px 40px}
header{display:flex;gap:12px;align-items:center;max-width:980px;margin:0 auto 14px}
.logo{width:46px;height:46px;flex:0 0 auto;display:grid;place-items:center;background:linear-gradient(145deg,var(--vurgu),var(--vurgu2));border-radius:13px;color:var(--vyazi);font-size:20px;box-shadow:0 8px 26px rgba(0,0,0,.35)}
.bas{flex:1;min-width:0}h1{font-size:1.45rem;margin:0;letter-spacing:-.02em}
.bas p{margin:3px 0 0;color:var(--ikinci);font-size:.72rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
button{cursor:pointer;font-family:inherit}
.kur{border:0;border-radius:11px;background:var(--vurgu);color:var(--vyazi);font-weight:800;font-size:.8rem;padding:10px 14px}
nav{position:sticky;top:0;z-index:30;display:flex;gap:6px;max-width:980px;margin:0 auto 14px;background:color-mix(in srgb,var(--bg) 80%,transparent);backdrop-filter:blur(8px);padding:8px 0}
nav button{flex:1;border:1px solid var(--cizgi);background:var(--kart2);color:var(--ikinci);border-radius:12px;font-weight:700;font-size:.86rem;padding:11px 4px}
nav button.aktif{background:linear-gradient(110deg,var(--vurgu),var(--vurgu2));color:var(--vyazi);border-color:transparent}
main{max-width:980px;margin:0 auto}
.gorunum{display:none}.gorunum.acik{display:block}
.araSatir{display:flex;gap:8px;margin-bottom:10px}
input,textarea{font:inherit;width:100%;padding:12px 14px;background:var(--kart2);border:1px solid var(--cizgi);border-radius:12px;color:var(--yazi);outline:0;font-size:.92rem}
input:focus,textarea:focus{border-color:var(--vurgu)}
textarea{resize:vertical;line-height:1.6}
.cips{display:flex;gap:7px;overflow-x:auto;padding-bottom:10px;scrollbar-width:none}
.cips::-webkit-scrollbar{display:none}
.cip{flex:0 0 auto;border:1px solid var(--cizgi);background:var(--kart2);color:var(--ikinci);border-radius:20px;padding:8px 14px;font-size:.78rem;font-weight:700}
.cip.aktif{background:var(--vurgu);color:var(--vyazi);border-color:transparent}
.izge{display:grid;grid-template-columns:repeat(auto-fill,minmax(165px,1fr));gap:10px}
body[data-yogunluk=rahat] .izge{grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:14px}
body[data-yogunluk=yogun] .izge{grid-template-columns:repeat(auto-fill,minmax(148px,1fr));gap:6px}
body[data-tv="1"] .izge{grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:14px}
.kartk{position:relative;background:var(--kart);border:1px solid var(--cizgi);border-radius:14px;padding:14px 12px 12px;cursor:pointer;transition:transform .12s}
.kartk:active{transform:scale(.97)}
.kartk b{display:block;font-size:.92rem;line-height:1.35;word-break:break-word}
.kartk small{display:block;margin-top:6px;color:var(--ikinci);font-size:.66rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fav{position:absolute;top:8px;right:8px;border:0;background:none;font-size:1.05rem;color:var(--ikinci);padding:2px 4px}
.fav.dolu{color:var(--vurgu)}
.kart{background:var(--kart);border:1px solid var(--cizgi);border-radius:16px;padding:18px;margin-bottom:14px}
.kart h2{margin:0 0 10px;font-size:1.02rem}
.kart p{margin:4px 0;color:var(--ikinci);font-size:.85rem}
.dl{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}
.btn{border:0;border-radius:12px;background:linear-gradient(110deg,var(--vurgu),var(--vurgu2));color:var(--vyazi);font-weight:800;font-size:.9rem;padding:13px 20px}
.btn.off{background:var(--kart2);color:var(--ikinci);pointer-events:none}
.btn.sade{background:var(--kart2);color:var(--yazi);border:1px solid var(--cizgi)}
.link{color:var(--vurgu);font-weight:700;font-size:.85rem;text-decoration:none;margin-right:14px}
pre{background:var(--kart2);border:1px solid var(--cizgi);border-radius:12px;padding:12px;font-size:.72rem;line-height:1.6;max-height:200px;overflow:auto;color:var(--ikinci);white-space:pre-wrap;margin:10px 0 0}
.ayrSatir{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:13px 2px;border-bottom:1px solid var(--cizgi)}
.ayrSatir:last-child{border-bottom:0}
.ayrSatir .ad{font-weight:700;font-size:.9rem}
.ayrSatir .aciklama{color:var(--ikinci);font-size:.72rem;margin-top:3px}
.secGrup{display:flex;gap:6px;flex-wrap:wrap}
.secGrup button{border:1px solid var(--cizgi);background:var(--kart2);color:var(--yazi);border-radius:10px;padding:9px 13px;font-size:.8rem;font-weight:700}
.secGrup button.aktif{background:var(--vurgu);color:var(--vyazi);border-color:transparent}
.kirmizi{background:#c0392b!important;color:#fff!important}
input[type=range]{padding:0;accent-color:var(--vurgu);height:34px}
#oynatici{position:fixed;inset:0;z-index:60;background:#000;display:none}
#oynatici.acik{display:flex;flex-direction:column}
.obas{display:flex;gap:10px;align-items:center;padding:10px 12px;background:linear-gradient(#000c,transparent);position:absolute;top:0;left:0;right:0;z-index:5}
.obas button{border:0;background:#ffffff22;color:#fff;border-radius:10px;font-size:1.05rem;padding:8px 14px}
.obas div{flex:1;min-width:0;color:#fff;font-weight:700;font-size:.95rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#vid{flex:1;width:100%;background:#000;object-fit:contain}
.okum{display:flex;gap:10px;justify-content:center;padding:10px;background:linear-gradient(transparent,#000d);position:absolute;bottom:0;left:0;right:0}
.okum button{border:0;background:#ffffff22;color:#fff;border-radius:12px;font-weight:700;padding:12px 22px;font-size:.9rem}
#ohata{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);color:#fff;background:#000a;padding:14px 20px;border-radius:12px;font-size:.9rem;display:none;max-width:80%;text-align:center}
</style></head><body data-tema="gece" data-tip="sistem" data-yogunluk="normal" data-tv="0">
<header>
 <div class="logo">▶</div>
 <div class="bas"><h1>Yayın Çekici</h1><p id="ustNot">Bağlanıyor…</p></div>
 <button id="kur" class="kur" style="display:none">📲 Yükle</button>
</header>
<nav>
 <button class="aktif" data-g="kanallar">📺 Kanallar</button>
 <button data-g="indir">⬇ İndir</button>
 <button data-g="kumanda">🎛 Kumanda</button>
 <button data-g="ayarlar">⚙️ Ayarlar</button>
</nav>
<main>
 <section id="v-kanallar" class="gorunum acik">
  <div class="araSatir"><input id="ara" placeholder="🔍 Kanal ara…" autocomplete="off"></div>
  <div class="araSatir">
   <input id="mlink" placeholder="🔗 M3U linki yapıştır → direkt indir" autocomplete="off" style="flex:1">
   <button id="mgetir" class="btn sade" style="width:auto;padding:0 18px;margin:0">İndir</button>
  </div>
  <div id="cips" class="cips"></div>
  <div id="izge" class="izge"></div>
  <p id="bosNot" style="display:none;color:var(--ikinci);text-align:center;padding:30px 10px">
   Kanal yok. Bot ilk turunu atarken bekliyor — birkaç dakika sonra yenile.</p>
 </section>
 <section id="v-indir" class="gorunum">
  <div class="kart">
   <h2>🤖 Otomatik güncelleme</h2>
   <p id="botBilgi">—</p>
   <p id="botUst" style="font-size:.72rem"></p>
   <div class="dl">
    <a id="dm3u" class="btn off" href="/indir/m3u" download="yayinlar.m3u">⬇ M3U</a>
    <a id="dtxt" class="btn off" href="/indir/txt" download="yayinlar.txt">⬇ TXT</a>
    <a id="djson" class="btn off" href="/indir/json" download="yayinlar.json">⬇ JSON</a>
   </div>
  </div>
  <div class="kart">
   <h2>⚡ Şimdi tara</h2>
   <textarea id="siteler" rows="3">https://geil.to</textarea>
   <div class="dl"><button id="tara" class="btn">Taramayı Başlat</button>
    <a class="link" style="align-self:center" href="/tara">Gelişmiş panel →</a></div>
   <pre id="tlog"></pre>
  </div>
 </section>
 <section id="v-kumanda" class="gorunum">
  <div class="kart">
   <h2>🎛 Kumanda tarzı uzaktan erişim</h2>
   <p>Bu cihaz kumanda edilebilir (hedef: <b>telefon</b>) ve TV'deki uygulamayı
   yönetebilirsin. Kumanda sayfası ayrı bir sekmede açılır.</p>
   <div class="dl"><a class="btn" href="/kumanda">Kumandayı Aç</a></div>
  </div>
  <div class="kart">
   <h2>🤖 Bot yönetimi</h2>
   <p>Botun sürekli tarayıp yayınları otomatik tazeleyeceği siteler (her satıra bir adres):</p>
   <textarea id="botSiteler" rows="4" placeholder="https://geil.to"></textarea>
   <p id="botSon" style="font-size:.72rem"></p>
   <div class="dl"><button id="botKaydet" class="btn">💾 Kaydet + Hemen Tara</button>
    <button id="botTetikle" class="btn sade">⚡ Şimdi Tazele</button></div>
   <p style="font-size:.72rem;color:var(--ikinci);margin:10px 0 4px">➕ Hızlı ekle — tek link yapıştır: bot HEMEN tarar, TR listeye otomatik ekler, sabit CDN adresi güncellenir:</p>
   <div class="araSatir">
    <input id="hizliSite" placeholder="https://yeni-kaynak-sitesi.com" autocomplete="off" style="flex:1">
    <button id="hizliEkle" class="btn" style="width:auto;padding:0 18px;margin:0">➕ Ekle</button>
   </div>
  </div>
 </section>
 <section id="v-ayarlar" class="gorunum">
  <div class="kart">
   <div class="ayrSatir"><div><div class="ad">🎨 Tema</div></div>
    <div class="secGrup" id="temalar">
     <button data-t="gece">Gece</button><button data-t="oled">OLED</button>
     <button data-t="orman">Orman</button><button data-t="mor">Mor</button>
     <button data-t="gunduz">Gündüz</button></div></div>
   <div class="ayrSatir"><div><div class="ad">🔤 Yazı tipi</div></div>
    <div class="secGrup" id="tipler">
     <button data-f="sistem">Sistem</button><button data-f="yuvarlak">Yuvarlak</button>
     <button data-f="serif">Serif</button><button data-f="mono">Mono</button></div></div>
   <div class="ayrSatir"><div><div class="ad">📏 Yazı boyutu</div>
    <div class="aciklama" id="boyutNot">—</div></div>
    <input type="range" id="boyut" min="0" max="4" step="1" style="width:150px"></div>
   <div class="ayrSatir"><div><div class="ad">▨ Kanal kartı yoğunluğu</div></div>
    <div class="secGrup" id="yogunluk">
     <button data-y="rahat">Rahat</button><button data-y="normal">Normal</button>
     <button data-y="yogun">Yoğun</button></div></div>
   <div class="ayrSatir"><div><div class="ad">📺 TV modu</div>
    <div class="aciklama">Büyük kartlar + kumanda ok tuşlarıyla gezinme</div></div>
    <div class="secGrup" id="tvmod"><button data-v="0">Kapalı</button><button data-v="1">Açık</button></div></div>
   <div class="ayrSatir"><div><div class="ad">🔄 Sıfırla</div>
    <div class="aciklama">Temalar ve favoriler ilk haline döner</div></div>
    <button class="btn sade kirmizi" id="sifirla">Sıfırla</button></div>
  </div>
 </section>
</main>
<div id="oynatici">
 <video id="vid" playsinline controls autoplay></video>
 <div class="obas"><button id="okapat">←</button><div id="oad"></div><button id="ofav">☆</button></div>
 <div class="okum"><button id="oprev">⏮ Önceki</button><button id="onext">Sonraki ⏭</button></div>
 <div id="ohata"></div>
</div>
<script>
var KEY='6703ebd9c619';
var KANALLAR=[],GORUNEN=[],GRUP='',ARAMA='',CIKAN=-1,KUR=null;
var FAV={};
var OZEL=[];
try{OZEL=JSON.parse(localStorage.getItem('yc_ozel'))||[]}catch(e){}
var A={tema:'gece',tip:'sistem',boyut:1,yogunluk:'normal',tv:false};
try{var _a=JSON.parse(localStorage.getItem('yc_ayarlar'));if(_a)for(var _k in _a)A[_k]=_a[_k]}catch(e){}
try{FAV=JSON.parse(localStorage.getItem('yc_fav'))||{}}catch(e){}
function kaydet(){try{localStorage.setItem('yc_ayarlar',JSON.stringify(A))}catch(e){}}
function favKaydet(){try{localStorage.setItem('yc_fav',JSON.stringify(FAV))}catch(e){}}
function uygula(){
 document.body.dataset.tema=A.tema;document.body.dataset.tip=A.tip;
 document.body.dataset.yogunluk=A.yogunluk;document.body.dataset.tv=A.tv?'1':'0';
 var ol=[13.5,15,16.5,18,21][A.boyut]||15;document.documentElement.style.fontSize=ol+'px';
 var bn=document.getElementById('boyutNot');if(bn)bn.textContent=['Çok küçük','Küçük','Normal','Büyük','Çok büyük'][A.boyut];
 ['temalar','tipler','yogunluk','tvmod'].forEach(function(id){
  var b=document.getElementById(id);if(!b)return;
  Array.prototype.forEach.call(b.children,function(c){c.classList.remove('aktif')});
  var sec=(id==='temalar')?A.tema:(id==='tipler')?A.tip:(id==='yogunluk')?A.yogunluk:(A.tv?'1':'0');
  Array.prototype.forEach.call(b.children,function(c){
   if((c.dataset.t||c.dataset.f||c.dataset.y||c.dataset.v)===sec)c.classList.add('aktif')});
 });
}
var $=function(i){return document.getElementById(i)};
function kisalt(g){
 if(!g)return'';
 var p=g.split(' | ');return p.length>1?p[p.length-1]:g;
}
function cek(url,cb){
 fetch(url).then(function(r){return r.json()}).then(function(d){cb(d)}).catch(function(){cb(null)});
}
function yukle(){
 cek('/api/kanallar',function(d){
  if(!d){$('ustNot').textContent='Sunucuya bağlanılamadı';return}
  KANALLAR=(d.kanallar||[]).concat(OZEL);
  $('ustNot').textContent=(d.toplam||0)+' kanal'+(OZEL.length?(' · 🔗 '+OZEL.length+' link-kanal'):'')+' · '+d.zaman+' güncel';
  cipsCiz();izgeCiz();
  if(!KANALLAR.length)$('bosNot').style.display='block';else $('bosNot').style.display='none';
 });
}
function m3uParse(t){
 var satir=t.split(/\r?\n/),cik=[],bek=null;
 for(var i=0;i<satir.length;i++){
  var s=satir[i].trim();
  if(s.indexOf('#EXTINF')===0){
   var ad=s.slice(s.lastIndexOf(',')+1)||'Kanal';
   bek={ad:ad,grup:(s.match(/group-title="([^"]*)"/)||[])[1]||'🔗 Link',
        tvg:(s.match(/tvg-id="([^"]*)"/)||[])[1]||'',url:''};
  }else if(s&&s.indexOf('#')!==0&&bek){bek.url=s;cik.push(bek);bek=null;}
 }
 return cik;
}
function cipsCiz(){
 var say={},liste=[['','Tümü'],['FAV','⭐ Favoriler']];
 KANALLAR.forEach(function(k){say[k.grup]=(say[k.grup]||0)+1});
 Object.keys(say).sort(function(a,b){return say[b]-say[a]}).forEach(function(g){
  liste.push([g,kisalt(g)+' ('+say[g]+')'])});
 $('cips').innerHTML=liste.map(function(o,i){
  var akt=(o[0]===''&&GRUP==='')||(o[0]==='FAV'&&GRUP==='FAV')||(o[0]!==''&&o[0]!=='FAV'&&GRUP===o[0]);
  return '<button class="cip'+(akt?' aktif':'')+'" data-g="'+i+'">'+o[1].replace(/</g,'&lt;')+'</button>'}).join('');
 Array.prototype.forEach.call($('cips').children,function(c){
  c.onclick=function(){var o=liste[+c.dataset.g];GRUP=o[0];cipsCiz();izgeCiz();window.scrollTo(0,0)}});
}
function izgeCiz(){
 var a=ARAMA.toLocaleLowerCase('tr');
 GORUNEN=[];
 KANALLAR.forEach(function(k,i){
  if(GRUP==='FAV'&&!FAV[k.url])return;
  if(GRUP&&GRUP!=='FAV'&&k.grup!==GRUP)return;
  if(a&&(k.ad||'').toLocaleLowerCase('tr').indexOf(a)<0)return;
  GORUNEN.push(i);
 });
 $('izge').innerHTML=GORUNEN.map(function(i){
  var k=KANALLAR[i];
  return '<article class="kartk" data-i="'+i+'">'
   +'<button class="fav'+(FAV[k.url]?' dolu':'')+'" data-f="'+i+'">'+(FAV[k.url]?'★':'☆')+'</button>'
   +'<b>'+k.ad.replace(/</g,'&lt;')+'</b><small>'+kisalt(k.grup).replace(/</g,'&lt;')+'</small></article>';
 }).join('')||'';
 if(!GORUNEN.length)$('bosNot').style.display='block';else $('bosNot').style.display='none';
 Array.prototype.forEach.call($('izge').children,function(el){
  el.onclick=function(t){
   var f=t.target&&t.target.dataset&&t.target.dataset.f;
   if(f!==undefined&&t.target.classList.contains('fav')){favDegistir(+f);return}
   ac(+el.dataset.i);
  };
 });
}
function favDegistir(i){
 var k=KANALLAR[i];if(!k)return;
 if(FAV[k.url])delete FAV[k.url];else FAV[k.url]=1;
 favKaydet();izgeCiz();
 if(CIKAN===i)$('ofav').textContent=FAV[k.url]?'★':'☆';
}
function kaynak(k){return '/relay/?key='+KEY+'&url='+encodeURIComponent(k.url)}
function hlsAc(v,src){
 if(v.canPlayType('application/vnd.apple.mpegurl')){v.src=src;return}
 var s=document.createElement('script');
 s.src='https://cdn.jsdelivr.net/npm/hls.js@1/dist/hls.min.js';
 s.onload=function(){
  if(window.Hls&&Hls.isSupported()){var h=new Hls();h.loadSource(src);h.attachMedia(v)}
  else v.src=src;
 };
 s.onerror=function(){v.src=src};
 document.head.appendChild(s);
}
function ac(i){
 var k=KANALLAR[i];if(!k)return;
 CIKAN=i;
 if(window.AndroidKopru&&window.AndroidKopru.play){
  try{window.AndroidKopru.play(kaynak(k))}catch(e){}
  return;
 }
 $('oad').textContent=k.ad+'  ·  '+kisalt(k.grup);
 $('ofav').textContent=FAV[k.url]?'★':'☆';
 $('ohata').style.display='none';
 var v=$('vid');
 v.onerror=function(){$('ohata').textContent='⚠ Yayın açılamadı — kaynak kapanmış olabilir. Sonraki kanalı dene.';$('ohata').style.display='block'};
 hlsAc(v,kaynak(k));
 $('oynatici').classList.add('acik');
 try{history.pushState({o:1},'')}catch(e){}
}
function kapat(){
 if(window.AndroidKopru&&window.AndroidKopru.stop){
  try{window.AndroidKopru.stop()}catch(e){}
  CIKAN=-1;return;
 }
 var v=$('vid');try{v.pause()}catch(e){}
 try{v.removeAttribute('src');v.load()}catch(e){}
 $('oynatici').classList.remove('acik');CIKAN=-1;
}
function oynatSiradaki(y){
 if(CIKAN<0)return;
 for(var s=1;s<KANALLAR.length;s++){
  var i=(y?CIKAN+s:CIKAN-s+KANALLAR.length*2)%KANALLAR.length;
  ac(i);return;
 }
}
/* ---------- kumanda komutları (hedef: telefon) ---------- */
function komutIsle(k){
 var c=k.komut,v=$('vid');
 if(c==='ok'){if(GORUNEN.length)ac(GORUNEN[0])}
 else if(c==='geri'||c==='kapat'||c==='durdur')kapat();
 else if(c==='ch+')oynatSiradaki(true);
 else if(c==='ch-')oynatSiradaki(false);
 else if(c==='caliyor'){try{if(v.paused)v.play();else v.pause()}catch(e){}}
 else if(c==='ses+')try{v.volume=Math.min(1,(v.volume||1)+.2)}catch(e){}
 else if(c==='ses-')try{v.volume=Math.max(0,(v.volume||1)-.2)}catch(e){}
 else if(c==='ses0')try{v.volume=0}catch(e){}
 else if(c==='sayi'&&k.deger!=null){var n=+k.deger;if(n>=1&&n<=KANALLAR.length)ac(n-1)}
 else if(c==='sol')oynatSiradaki(false);
 else if(c==='sag')oynatSiradaki(true);
}
function kumandaDinle(){
 cek('/api/kumanda/oku?hedef=telefon&key='+KEY,function(d){
  if(d&&d.komutlar)d.komutlar.forEach(komutIsle);
 });
}
/* ---------- durum / tarama ---------- */
function durumPoll(){
 cek('/api/durum',function(d){
  if(!d)return;
  var h=d.dosya&&d.dosya.kanal?(d.dosya.kanal+' kanal hazır · '+d.dosya.zaman+' bot güncellemesi'):'Bot ilk taramasını yapıyor…';
  $('botBilgi').textContent=h;
  $('botUst').textContent=d.calisiyor?'⚡ Şu an tarama sürüyor…':'';
  var hazir=!d.calisiyor&&(d.toplam>0||(d.dosya&&d.dosya.kanal>0));
  ['dm3u','dtxt','djson'].forEach(function(x){$(x).className='btn'+(hazir?'':' off')});
  $('tlog').textContent=d.log.slice(-8).join('\n');
  $('tara').disabled=d.calisiyor;
  $('tara').textContent=d.calisiyor?'Taranıyor…':'Taramayı Başlat';
 });
}
/* ---------- ayarlar olayları ---------- */
Array.prototype.forEach.call(document.querySelectorAll('#temalar button'),function(b){
 b.onclick=function(){A.tema=b.dataset.t;kaydet();uygula()}});
Array.prototype.forEach.call(document.querySelectorAll('#tipler button'),function(b){
 b.onclick=function(){A.tip=b.dataset.f;kaydet();uygula()}});
Array.prototype.forEach.call(document.querySelectorAll('#yogunluk button'),function(b){
 b.onclick=function(){A.yogunluk=b.dataset.y;kaydet();uygula()}});
Array.prototype.forEach.call(document.querySelectorAll('#tvmod button'),function(b){
 b.onclick=function(){A.tv=b.dataset.v==='1';kaydet();uygula()}});
$('boyut').oninput=function(){A.boyut=+this.value;kaydet();uygula()};
$('sifirla').onclick=function(){A={tema:'gece',tip:'sistem',boyut:1,yogunluk:'normal',tv:false};FAV={};OZEL=[];favKaydet();ozelKaydet();kaydet();uygula();yukle();alert('Ayarlar sıfırlandı')};
/* ---------- gezinme ---------- */
Array.prototype.forEach.call(document.querySelectorAll('nav button'),function(b){
 b.onclick=function(){
  Array.prototype.forEach.call(document.querySelectorAll('nav button'),function(x){x.classList.remove('aktif')});
  b.classList.add('aktif');
  Array.prototype.forEach.call(document.querySelectorAll('.gorunum'),function(g){g.classList.remove('acik')});
  $('v-'+b.dataset.g).classList.add('acik');
  window.scrollTo(0,0);
 };
});
$('ara').oninput=function(){ARAMA=this.value;izgeCiz()};
$('okapat').onclick=kapat;$('ofav').onclick=function(){if(CIKAN>=0)favDegistir(CIKAN)};
$('oprev').onclick=function(){oynatSiradaki(false)};$('onext').onclick=function(){oynatSiradaki(true)};
$('tara').onclick=function(){
 $('tara').disabled=true;
 fetch('/api/tara',{method:'POST',headers:{'content-type':'application/json'},
  body:JSON.stringify({siteler:$('siteler').value.split('\n')})});
};
window.addEventListener('popstate',function(){if($('oynatici').classList.contains('acik'))kapat()});
document.addEventListener('keydown',function(e){
 if(!$('oynatici').classList.contains('acik'))return;
 if(e.key==='ArrowRight')oynatSiradaki(true);
 else if(e.key==='ArrowLeft')oynatSiradaki(false);
 else if(e.key==='Escape')kapat();
});
/* ---------- PWA ---------- */
try{if('serviceWorker' in navigator&&location.protocol.indexOf('http')===0)
 navigator.serviceWorker.register('/sw.js').catch(function(){})}catch(e){}
window.addEventListener('beforeinstallprompt',function(e){
 e.preventDefault();KUR=e;$('kur').style.display='inline-block'});
$('kur').onclick=function(){if(KUR){KUR.prompt();KUR=null;$('kur').style.display='none'}};
/* ---------- bot yönetimi ---------- */
function botYukle(){
 cek('/api/bot',function(d){
  if(!d)return;
  $('botSiteler').value=(d.siteler||[]).join('\n');
  var s=d.son_tur&&d.son_tur.zaman
   ?('Son bot turu: '+d.son_tur.zaman+' — '+d.son_tur.kanal+' kanal tazelendi')
   :'Bot henüz tur atmamış.';
  $('botSon').textContent=s;
 });
}
$('botKaydet').onclick=function(){
 fetch('/api/bot',{method:'POST',headers:{'content-type':'application/json'},
  body:JSON.stringify({siteler:$('botSiteler').value})})
 .then(function(r){return r.json()})
 .then(function(d){
  if(d.ok){
   fetch('/api/bot/tetikle',{method:'POST'});
   alert('✔ Kaydedildi ('+d.adet+' site) — bot HEMEN taramaya başladı. Bitince sabit CDN listesine otomatik eklenir.');
  }else alert('✗ Hata: '+(d.hata||'?'));
  botYukle();
 });
};
$('hizliEkle').onclick=function(){
 var u=$('hizliSite').value.trim();
 if(u.indexOf('http')!==0){alert('http(s) ile başlayan bir site linki yapıştır');return}
 $('hizliEkle').disabled=true;$('hizliEkle').textContent='…';
 fetch('/api/bot/ekle',{method:'POST',headers:{'content-type':'application/json'},
  body:JSON.stringify({url:u})})
 .then(function(r){return r.json()})
 .then(function(d){
  $('hizliSite').value='';
  if(d.ok)alert(d.zaten
   ?'ℹ Bu link zaten bot listesinde — bot yine de yeniden tarıyor.'
   :'✔ Yeni kaynak eklendi — bot HEMEN tarıyor (~10 dk). Bitince yayınları TR filtresiyle sabit listeye (CDN) otomatik eklenir.');
  else alert('✗ Hata: '+(d.hata||'?'));
  botYukle();
 })
 .then(function(){$('hizliEkle').disabled=false;$('hizliEkle').textContent='➕ Ekle'});
};
$('botTetikle').onclick=function(){
 fetch('/api/bot/tetikle',{method:'POST'})
 .then(function(){alert('⚡ Tetik gönderildi — bot hemen taramaya başlayacak')});
};
function tumListeM3u(){
 var satir=['#EXTM3U'];
 KANALLAR.forEach(function(k){
  satir.push('#EXTINF:-1 tvg-id="'+(k.tvg||'')+'" tvg-name="'+(k.ad||'').replace(/"/g,"'")+'" group-title="'+(k.grup||'').replace(/"/g,"'")+'",'+(k.ad||''));
  satir.push(k.url);
 });
 return satir.join('\n')+'\n';
}
function dosyaIndir(){
 try{
  var b=new Blob([tumListeM3u()],{type:'audio/x-mpegurl'});
  var a=document.createElement('a');
  a.href=URL.createObjectURL(b);
  a.download='yayinlar-liste.m3u';
  document.body.appendChild(a);a.click();
  setTimeout(function(){try{URL.revokeObjectURL(a.href);a.remove()}catch(e){}},3000);
 }catch(e){}
}
/* ---------- M3U linki direkt indir ---------- */
$('mgetir').onclick=function(){
 var u=$('mlink').value.trim();
 if(u.indexOf('http')!==0){alert('http(s) ile başlayan bir M3U linki yapıştır');return}
 $('mgetir').disabled=true;$('mgetir').textContent='…';
 fetch('/relay/?key='+KEY+'&url='+encodeURIComponent(u))
 .then(function(r){return r.text()})
 .then(function(t){
  var c=m3uParse(t);
  if(!c.length){alert('Liste boş veya M3U formatı değil');return}
  var eski={};OZEL.forEach(function(k){eski[k.url]=1});
  var yeni=0;
  c.forEach(function(k){if(!eski[k.url]){OZEL.push(k);eski[k.url]=1;yeni++}});
  ozelKaydet();yukle();
  dosyaIndir();
  alert('✔ '+yeni+' kanal eklendi — güncel liste dosyası (yayinlar-liste.m3u) otomatik indirildi.');
 })
 .catch(function(){alert('İndirilemedi — linki kontrol et')})
 .then(function(){$('mgetir').disabled=false;$('mgetir').textContent='İndir'});
};
/* ---------- başlat ---------- */
uygula();$('boyut').value=A.boyut;yukle();durumPoll();botYukle();
setInterval(yukle,60000);setInterval(durumPoll,5000);setInterval(kumandaDinle,1500);
kumandaDinle();
</script></body></html>"""

# ---------------------------------------------------------------- kumanda sayfası
KUMANDA_HTML = r"""<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Yayın Kumanda</title><style>
*{box-sizing:border-box}
body{margin:0;min-height:100dvh;background:radial-gradient(ellipse at 50% 0%,#1c2035 0,transparent 60%),#0a0b12;color:#f4f1ec;font-family:system-ui,'Segoe UI',Roboto,sans-serif;padding:18px 14px 50px;max-width:520px;margin:0 auto}
header{text-align:center;margin-bottom:16px}h1{font-size:22px;margin:0}
header p{margin:5px 0 0;color:#a9a6b0;font-size:12px}
.hedef{display:flex;gap:8px;margin-bottom:14px}
.hedef button{flex:1;border:1px solid #ffffff18;background:#141526;color:#a9a6b0;border-radius:12px;padding:12px;font-weight:800;font-size:14px}
.hedef button.aktif{background:linear-gradient(110deg,#f0d6aa,#c69d69);color:#21170e;border-color:transparent}
.kart{background:rgba(28,28,40,.97);border:1px solid rgba(232,203,163,.14);border-radius:18px;padding:18px;margin-bottom:14px;box-shadow:0 20px 50px #0007}
.kart h2{margin:0 0 12px;font-size:15px}
.satir{display:flex;gap:10px;justify-content:center;margin-bottom:12px}
.satir button{flex:1;max-width:150px}
button{cursor:pointer;border:1px solid #ffffff1c;background:#1c1d32;color:#f4f1ec;border-radius:12px;font-weight:800;font-size:15px;padding:14px 10px;font-family:inherit}
button:active{filter:brightness(1.5)}
button.ok{background:linear-gradient(110deg,#f0d6aa,#c69d69);color:#21170e;border-color:transparent}
button.krm{background:#a52d22;color:#fff;border-color:transparent}
.dpad{display:grid;grid-template-areas:'. u .' 'l o r' '. d .';gap:8px;max-width:280px;margin:0 auto 14px}
.dpad button{padding:18px 0;font-size:17px}
.sayilar{display:grid;grid-template-columns:repeat(5,1fr);gap:7px;margin-bottom:12px}
.sayilar button{padding:11px 0;font-size:14px;background:#15162a}
p.bilgi{color:#a9a6b0;font-size:12.5px;margin:0 0 12px;line-height:1.6}
a.link{color:#e8b96f;font-weight:700;font-size:13px;text-decoration:none;margin-right:12px}
ul{margin:0;padding-left:18px;color:#a9a6b0;font-size:12px;line-height:1.8}
.genis{width:100%}
</style></head><body>
<header><h1>🎛 Uzaktan Kumanda</h1><p>TV / telefon uygulamasını yönet · sunucuyu uzaktan kontrol et</p></header>
<div class="hedef"><button id="hTv" class="aktif">📺 TV</button><button id="hTel">📱 Telefon</button></div>
<div class="kart">
 <div class="satir"><button id="bkapat" class="krm">⏻ Kapat</button><button id="bcal">⏯ Çal/Dur</button><button id="bdur">⏹ Durdur</button></div>
 <div class="dpad">
  <button id="bU" style="grid-area:u">▲</button>
  <button id="bL" style="grid-area:l">◀</button>
  <button id="bO" class="ok" style="grid-area:o">OK</button>
  <button id="bR" style="grid-area:r">▶</button>
  <button id="bD" style="grid-area:d">▼</button>
 </div>
 <div class="satir"><button id="bchm">CH −</button><button id="bchp">CH +</button></div>
 <div class="satir"><button id="bsesm">🔊 −</button><button id="bsesp">🔊 +</button><button id="bsesk">🔇</button></div>
 <div class="sayilar" id="sayilar"></div>
 <button id="bgeri" class="genis">↩ Geri</button>
</div>
<div class="kart">
 <h2>🖥 Sunucu kumandası</h2>
 <p class="bilgi" id="durum">—</p>
 <div class="satir"><button id="btara">⚡ Şimdi Tara</button><button id="ktetik">🤖 Botu Tetikle</button></div>
 <p class="bilgi" style="margin-top:14px">🤖 Bot adresleri (her satıra bir site — bot bunları düzenli tarayıp yayınları tazeler):</p>
 <textarea id="kSiteler" style="width:100%;background:#15162a;border:1px solid #ffffff18;color:#fff;border-radius:10px;padding:10px;font-size:13px;min-height:80px;font-family:inherit"></textarea>
 <div class="satir"><button id="kkaydet" style="max-width:100%">💾 Bot Adreslerini Kaydet</button></div>
 <p id="kBotSon" class="bilgi" style="margin-top:8px"></p>
 <p style="margin:10px 0 0"><a class="link" href="/tara">Gelişmiş panel</a><a class="link" href="/">Uygulama</a><a class="link" href="/tv">TV sayfası</a></p>
</div>
<div class="kart"><h2>📜 Gönderilen komutlar</h2><ul id="log"></ul></div>
<script>
var KEY='6703ebd9c619',HEDEF='tv';
var ADLAR={yukari:'▲ Yukarı',asagi:'▼ Aşağı',sol:'◀ Sol',sag:'▶ Sağ',ok:'OK',geri:'↩ Geri',
 'ch+':'CH +','ch-':'CH −','ses+':'Ses +','ses-':'Ses −',ses0:'Ses kapalı',
 caliyor:'⏯ Çal/Dur',durdur:'⏹ Durdur',kapat:'⏻ Kapat'};
function gonder(k,d){
 var payload={hedef:HEDEF,komut:k,deger:(d===undefined?null:d)};
 fetch('/api/kumanda?key='+KEY,{method:'POST',headers:{'content-type':'application/json'},
  body:JSON.stringify(payload)}).then(function(){logYaz((ADLAR[k]||k)+(d!==undefined?' ['+d+']':'')+' → '+HEDEF)})
 .catch(function(){logYaz('✗ gönderilemedi: '+k)});
}
function logYaz(m){
 var ul=document.getElementById('log');
 var li=document.createElement('li');li.textContent=new Date().toLocaleTimeString('tr')+' — '+m;
 ul.insertBefore(li,ul.firstChild);
 while(ul.children.length>8)ul.removeChild(ul.lastChild);
}
document.getElementById('hTv').onclick=function(){HEDEF='tv';sec('hTv')};
document.getElementById('hTel').onclick=function(){HEDEF='telefon';sec('hTel')};
function sec(id){
 ['hTv','hTel'].forEach(function(x){document.getElementById(x).classList.toggle('aktif',x===id)});
 logYaz('🎯 hedef: '+HEDEF);
}
document.getElementById('bU').onclick=function(){gonder('yukari')};
document.getElementById('bD').onclick=function(){gonder('asagi')};
document.getElementById('bL').onclick=function(){gonder('sol')};
document.getElementById('bR').onclick=function(){gonder('sag')};
document.getElementById('bO').onclick=function(){gonder('ok')};
document.getElementById('bgeri').onclick=function(){gonder('geri')};
document.getElementById('bchp').onclick=function(){gonder('ch+')};
document.getElementById('bchm').onclick=function(){gonder('ch-')};
document.getElementById('bsesp').onclick=function(){gonder('ses+')};
document.getElementById('bsesm').onclick=function(){gonder('ses-')};
document.getElementById('bsesk').onclick=function(){gonder('ses0')};
document.getElementById('bcal').onclick=function(){gonder('caliyor')};
document.getElementById('bdur').onclick=function(){gonder('durdur')};
document.getElementById('bkapat').onclick=function(){gonder('kapat')};
var SY=document.getElementById('sayilar');
[1,2,3,4,5,6,7,8,9,0].forEach(function(n){
 var b=document.createElement('button');b.textContent=n;
 b.onclick=function(){gonder('sayi',n)};SY.appendChild(b);
});
function kSiteYukle(){
 fetch('/api/bot').then(function(r){return r.json()}).then(function(d){
  if(!d)return;
  document.getElementById('kSiteler').value=(d.siteler||[]).join('\n');
  var s=d.son_tur&&d.son_tur.zaman
   ?('Son bot turu: '+d.son_tur.zaman+' — '+d.son_tur.kanal+' kanal')
   :'Bot henüz tur atmamış.';
  document.getElementById('kBotSon').textContent=s;
 }).catch(function(){});
}
document.getElementById('kkaydet').onclick=function(){
 fetch('/api/bot',{method:'POST',headers:{'content-type':'application/json'},
  body:JSON.stringify({siteler:document.getElementById('kSiteler').value})})
 .then(function(r){return r.json()})
 .then(function(d){
  if(d.ok){
   logYaz('💾 bot adresleri kaydedildi ('+d.adet+' site) — bot tetiklendi');
   fetch('/api/bot/tetikle',{method:'POST'});
  }else logYaz('✗ kaydetme hatası');
  kSiteYukle();
 });
};
document.getElementById('ktetik').onclick=function(){
 fetch('/api/bot/tetikle',{method:'POST'}).then(function(){logYaz('⚡ bot tetiklendi — hemen tarama başlar')});
};
document.getElementById('btara').onclick=function(){
 fetch('/api/tara',{method:'POST',headers:{'content-type':'application/json'},
  body:JSON.stringify({siteler:['https://geil.to']})})
 .then(function(){logYaz('⚡ tarama başlatıldı')});
};
function durumPoll(){
 fetch('/api/durum').then(function(r){return r.json()}).then(function(d){
  var t='🤖 '+(d.dosya&&d.dosya.kanal?(d.dosya.kanal+' kanal · '+d.dosya.zaman+' güncel'):'bot bekleniyor…');
  if(d.calisiyor)t+=' · ⚡ tarama sürüyor';
  document.getElementById('durum').textContent=t;
 }).catch(function(){});
}
durumPoll();setInterval(durumPoll,5000);kSiteYukle();
logYaz('Kumanda hazır — hedef: TV');
</script></body></html>"""
