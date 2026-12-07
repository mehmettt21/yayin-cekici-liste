var CK='mpvip-v1';
self.addEventListener('install',function(e){self.skipWaiting()});
self.addEventListener('activate',function(e){e.waitUntil(self.clients.claim())});
self.addEventListener('fetch',function(e){
 if(e.request.method!=='GET')return;
 var u=e.request.url;
 if(u.indexOf('hepsi.json')>-1||u.indexOf('uyeler')>-1||u.indexOf('vip_config')>-1)return; /* canlı-veri-cache-ALINMAZ */
 e.respondWith(caches.open(CK).then(function(c){
  return c.match(e.request).then(function(r){return r||fetch(e.request).then(function(x){if(x.ok&&u.indexOf('github')>-1)c.put(e.request,x.clone());return x})})
 }).catch(function(){return fetch(e.request)}))
});
