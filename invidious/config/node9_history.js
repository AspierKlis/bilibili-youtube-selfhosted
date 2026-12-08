import{n as e}from"../chunks/BeaCQsCu.js";import{At as t,B as n,C as r,H as i,Kt as a,Ot as o,St as s,bt as c,k as l,mt as u,qt as d,ut as f}from"../chunks/DW0PCozY.js";import{t as p}from"../chunks/DzFnGCJH.js";import{T as m,o as h}from"../chunks/-KXN_oea.js";import{$ as g,F as _,G as v,Q as y,Y as b,g as x,n as S,q as C,r as w,t as T}from"../chunks/D6gf_7ZP.js";import{t as E}from"../chunks/Mt0Lo-dp.js";import{t as D}from"../chunks/CmEtI0AS.js";

function _mapNasItem(it){
  var vid = it.video_id || it.videoId || "";
  var thumb = it.thumbnail || ("/vi/" + encodeURIComponent(vid) + "/mqdefault.jpg");
  var ts = Number(it.watched_at || 0);
  var pub = Number(it.published || 0);
  var item = {
    type: "historyVideo",
    id: vid,
    videoId: vid,
    title: it.title || vid,
    author: it.author || "",
    authorId: it.author_id || undefined,
    lengthSeconds: Number(it.duration || 0),
    viewCount: Number(it.views || 0),
    watched: ts > 0 ? new Date(ts * 1000) : new Date(),
    progress: Number(it.progress_sec || 0),
    thumbnail: thumb,
    videoThumbnails: [{ url: thumb, width: 320, height: 180 }]
  };
  if (pub > 0) item.published = pub;
  return item;
}

function _authHeaders(){
  try{
    var raw = localStorage.getItem("authToken");
    if(!raw || raw === "null") return {};
    var tok = "";
    try{
      var parsed = JSON.parse(raw);
      if(typeof parsed === "string") tok = parsed.trim();
      else if(parsed && typeof parsed === "object" && typeof parsed.token === "string") tok = parsed.token.trim();
    }catch(_e){
      if(!raw.startsWith("{")) tok = raw.trim();
    }
    if(!tok) return {};
    return tok.startsWith("SID=") ? { "X-Invidious-SID": tok } : { Authorization: "Bearer " + tok };
  }catch(_e){
    return {};
  }
}

var O=e({load:()=>k});
async function k(){
  if(window.__YT_CLOUD__ && typeof window.__YT_CLOUD__.listHistory === "function"){
    var list = await window.__YT_CLOUD__.listHistory({ limit: 120 });
    return { videos: Array.isArray(list) ? list : [], _nasBacked: true };
  }
  try{
    var resp = await fetch("/api/recsys/history?limit=120", {
      credentials: "same-origin",
      cache: "no-store",
      headers: _authHeaders()
    });
    if(resp.ok){
      var d = await resp.json();
      if(d && d.authenticated && Array.isArray(d.items)){
        return { videos: d.items.map(_mapNasItem), _nasBacked: true };
      }
    }
  }catch(_e){}
  return { videos: [], _nasBacked: true };
}

var A=b(`<nav class="right-align history-actions svelte-pozi06"><button class="surface-container-highest" aria-label="Bulk actions"><i>checklist</i><span class="m l">Bulk actions</span></button> <button class="button surface-container-highest"><i>clear_all</i> <span> </span></button></nav> <div class="space"></div>`,1),j=b(`<!> <!> <!>`,1);

function M(e,y){
  d(y,!0);
  let b=()=>w(p,`$_`,O),[O,k]=S(),M=T(y,`data`,7),N=i(!1),P=1;
  async function F(e){
    e.detail.complete();
  }
  async function I(){
    if(window.__YT_CLOUD__ && typeof window.__YT_CLOUD__.clearHistory === "function"){
      await window.__YT_CLOUD__.clearHistory();
    }else{
      try{
        await fetch("/api/recsys/history/clear", {
          method: "POST",
          credentials: "same-origin",
          headers: _authHeaders()
        });
      }catch(_e){}
    }
    M().videos=[];
  }
  var L=j(),R=u(L),z=e=>{
    var i=A(),a=u(i),d=f(a),p=s(d,2),m=s(f(p),2),h=c(m,!0);
    t(p),t(a),o(2),r(e=>{x(d,`aria-pressed`,l(N)),v(h,e)},[()=>b()(`deleteAllHistory`)]),g(`click`,d,()=>n(N,!l(N))),g(`click`,p,I),C(e,i);
  };
  _(R,e=>{M().videos.length>0&&e(z)});
  var B=s(R,2);
  E(B,{get items(){return M().videos},showActionButton:!1,get multipleActions(){return l(N)},set multipleActions(e){n(N,e,!0)}});
  var V=s(B,2);
  D(V,{$$events:{infinite:F}}),C(e,L),a(),k();
}
y([`click`]);
export{M as component,O as universal};
