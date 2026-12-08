#!/usr/bin/env python3
"""Render an ontology graph JSON (meta / relation_types / nodes / edges) as one
self-contained HTML page: layered SVG, click a node for its definition and edges.

Read-only view generated from the graph JSON, which stays the source of truth.

    python scripts/graph_to_html.py ontology/fii-flows-domain.json -o out.html
"""
import argparse
import json
from pathlib import Path

PAGE = r"""<title>__TITLE__</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&display=swap">
<style>
/* layout: header, controls, wide layered graph (scrolls inside its own box), detail panel beside or below */
:root{
  --bg:#f5f6f4; --panel:#ffffff; --fg:#1d2321; --muted:#5d6763; --line:#d9ddd9;
  --pos:#1f6f8b; --neg:#c2432d; --mix:#b07a12; --accent:#1d2321; --sel:#e8efe9;
  --sans:'IBM Plex Sans',system-ui,sans-serif; --mono:'IBM Plex Mono',ui-monospace,monospace;
}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){
  --bg:#121615; --panel:#1a1f1e; --fg:#e4e8e5; --muted:#93a09a; --line:#2e3634;
  --pos:#5bb6d4; --neg:#ef7c66; --mix:#e0b04c; --accent:#e4e8e5; --sel:#232b29; color-scheme:dark}}
:root[data-theme="dark"]{
  --bg:#121615; --panel:#1a1f1e; --fg:#e4e8e5; --muted:#93a09a; --line:#2e3634;
  --pos:#5bb6d4; --neg:#ef7c66; --mix:#e0b04c; --accent:#e4e8e5; --sel:#232b29; color-scheme:dark}
body{background:var(--bg);color:var(--fg);font-family:var(--sans);padding-inline:16px;padding-block:20px 40px;font-size:14px;line-height:1.5}
.wrap{max-width:1500px;margin:0 auto;display:flex;flex-direction:column;gap:14px}
h1{font-size:1.5rem;font-weight:600;margin:0;text-wrap:balance}
.asof{font-family:var(--mono);font-size:12px;color:var(--muted)}
.frame{max-width:80ch;color:var(--muted);margin:0}
.bar{display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center;font-size:13px}
.bar label{display:inline-flex;gap:6px;align-items:center;cursor:pointer}
.sw{display:inline-block;width:22px;height:0;border-top:3px solid}
.sw.pos{border-color:var(--pos)}.sw.neg{border-color:var(--neg)}.sw.mix{border-color:var(--mix);border-top-style:dashed}
input[type=search]{font:inherit;padding:5px 9px;border:1px solid var(--line);background:var(--panel);color:var(--fg);border-radius:4px;min-width:0;width:200px}
button{font:inherit;padding:5px 10px;border:1px solid var(--line);background:var(--panel);color:var(--fg);border-radius:4px;cursor:pointer}
button:focus-visible,input:focus-visible,.node:focus-visible{outline:2px solid var(--pos);outline-offset:2px}
.main{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:14px;align-items:start}
@media (max-width:900px){.main{grid-template-columns:minmax(0,1fr)}}
.canvas{overflow:auto;background:var(--panel);border:1px solid var(--line);border-radius:6px;max-height:80vh}
.lane{font:500 10px var(--mono);letter-spacing:.08em;text-transform:uppercase;fill:var(--muted)}
.node rect{fill:var(--panel);stroke:var(--line);stroke-width:1.2}
.node text{font:12px var(--sans);fill:var(--fg);pointer-events:none}
.node .cat{font:10px var(--mono);fill:var(--muted)}
.node{cursor:pointer}
.node.plug rect{stroke-dasharray:4 3}
.node.outcome rect{fill:var(--accent);stroke:var(--accent)}
.node.outcome text{fill:var(--bg)}.node.outcome .cat{fill:var(--bg);opacity:.75}
.node.sel rect{stroke:var(--pos);stroke-width:2.5}
.node.dim{opacity:.28}
.edge{fill:none;stroke-width:1.6}
.edge.pos{stroke:var(--pos)}.edge.neg{stroke:var(--neg)}.edge.mix{stroke:var(--mix);stroke-dasharray:5 4}
.edge.lo{opacity:.18}.edge.hi{opacity:1;stroke-width:2.4}.edge.off{display:none}
.edge.conf-low{stroke-dasharray:2 4}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:14px 16px;max-height:80vh;overflow:auto;min-width:0}
.panel h2{font-size:1.05rem;margin:0 0 2px}
.panel .id{font:12px var(--mono);color:var(--muted);overflow-wrap:anywhere}
.panel p{margin:8px 0}
.panel h3{font:500 11px var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:14px 0 6px}
.k{font:12px var(--mono);color:var(--muted)}
.er{padding:7px 0;border-top:1px solid var(--line)}
.er button{all:unset;cursor:pointer;color:var(--pos);font-weight:500}
.er button:focus-visible{outline:2px solid var(--pos)}
.er .mech{color:var(--muted);font-size:12.5px;margin-top:2px}
.tag{font:11px var(--mono);padding:1px 6px;border-radius:3px;border:1px solid var(--line);margin-left:6px;white-space:nowrap}
.tag.pos{color:var(--pos)}.tag.neg{color:var(--neg)}.tag.mix{color:var(--mix)}
.read{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px}
.read ul{margin:0;padding-left:18px}.read li{margin:3px 0}
.read h3{font:500 11px var(--mono);letter-spacing:.08em;text-transform:uppercase;margin:0 0 6px}
.read .g h3{color:var(--pos)}.read .r h3{color:var(--neg)}
details summary{cursor:pointer;color:var(--muted)}
</style>
<div class="wrap">
  <header>
    <h1 id="title"></h1>
    <div class="asof" id="asof"></div>
  </header>
  <p class="frame" id="frame"></p>
  <div class="bar">
    <span><span class="sw pos"></span> raises</span>
    <span><span class="sw neg"></span> lowers</span>
    <span><span class="sw mix"></span> either way</span>
    <span class="k">dotted = low confidence · dashed box = imported from another graph</span>
    <label><input type="checkbox" id="fPos" checked> + edges</label>
    <label><input type="checkbox" id="fNeg" checked> − edges</label>
    <label><input type="checkbox" id="fMix" checked> ± edges</label>
    <label><input type="checkbox" id="fLow" checked> low-confidence</label>
    <input type="search" id="q" placeholder="Find a node" aria-label="Find a node">
    <button id="clr">Clear selection</button>
  </div>
  <div class="main">
    <div class="canvas" id="canvas"><svg id="svg" role="img" aria-label="Graph of nodes and signed edges"></svg></div>
    <aside class="panel" id="panel" aria-live="polite"></aside>
  </div>
  <section class="read" id="read"></section>
  <details><summary>Relation types</summary><div id="rels"></div></details>
</div>
<script type="application/json" id="data">__DATA__</script>
<script>
(function(){
var G=JSON.parse(document.getElementById('data').textContent);
var NS='http://www.w3.org/2000/svg',$=function(i){return document.getElementById(i)};
var nodes=G.nodes,edges=G.edges,byId={};nodes.forEach(function(n){byId[n.id]=n});
var out=nodes.find(function(n){return n.category==='outcome'})||nodes[0];
$('title').textContent=G.meta.title;$('asof').textContent='as of '+G.meta.as_of+' · '+nodes.length+' nodes · '+edges.length+' edges';
$('frame').textContent=(G.meta.frame||'').split('. ').slice(0,2).join('. ')+'.';
var hr=G.meta.how_to_read||{};
function list(cls,h,a){return a&&a.length?'<div class="'+cls+'"><h3>'+h+'</h3><ul>'+a.map(function(x){return '<li>'+esc(x)+'</li>'}).join('')+'</ul></div>':''}
$('read').innerHTML=list('g','Green lights',hr.green_lights)+list('r','Red flags',hr.red_flags);
$('rels').innerHTML=Object.keys(G.relation_types||{}).map(function(k){return '<div class="er"><b class="k">'+k+'</b> '+esc(G.relation_types[k])+'</div>'}).join('');
function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}

/* layer = shortest hop distance to the outcome, following edges forward; unreachable nodes sit leftmost */
var dist={};dist[out.id]=0;var q=[out.id];
while(q.length){var c=q.shift();edges.forEach(function(e){if(e.to===c&&!(e.from in dist)){dist[e.from]=dist[c]+1;q.push(e.from)}})}
var maxd=Math.max.apply(null,Object.keys(dist).map(function(k){return dist[k]}));
nodes.forEach(function(n){if(!(n.id in dist))dist[n.id]=maxd+1});
maxd=Math.max.apply(null,nodes.map(function(n){return dist[n.id]}));
var cols=[];for(var i=0;i<=maxd;i++)cols.push([]);
nodes.forEach(function(n){cols[maxd-dist[n.id]].push(n)});
cols.forEach(function(c){c.sort(function(a,b){return a.category<b.category?-1:a.category>b.category?1:a.label<b.label?-1:1})});
var NW=190,NH=38,GX=150,GY=14,PADX=24,PADY=36;
var H=Math.max.apply(null,cols.map(function(c){return c.length}))*(NH+GY)+PADY*2;
var W=cols.length*(NW+GX)-GX+PADX*2;
var pos={};
cols.forEach(function(c,ci){var top=(H-c.length*(NH+GY)+GY)/2;c.forEach(function(n,ri){pos[n.id]={x:PADX+ci*(NW+GX),y:top+ri*(NH+GY),col:ci}})});
var svg=$('svg');svg.setAttribute('viewBox','0 0 '+W+' '+H);svg.setAttribute('width',W);svg.setAttribute('height',H);
function el(t,a,p){var e=document.createElementNS(NS,t);for(var k in a)e.setAttribute(k,a[k]);(p||svg).appendChild(e);return e}
cols.forEach(function(c,ci){var l=ci===cols.length-1?'outcome':ci===0&&dist[c[0]&&c[0].id]===maxd?'drivers':'';if(l)el('text',{x:PADX+ci*(NW+GX),y:20,'class':'lane'}).textContent=l});
var eg=el('g',{}),ng=el('g',{});
var eEls=edges.map(function(e){
  var a=pos[e.from],b=pos[e.to],sg=e.sign==='+'?'pos':e.sign==='-'?'neg':'mix';
  var x1=a.x+NW,y1=a.y+NH/2,x2=b.x,y2=b.y+NH/2,d;
  if(b.col>a.col){var m=(x2-x1)/2;d='M'+x1+' '+y1+' C'+(x1+m)+' '+y1+' '+(x2-m)+' '+y2+' '+x2+' '+y2}
  else{var up=Math.min(a.y,b.y)-18-6*Math.abs(a.col-b.col);var xa=a.x+NW/2,xb=b.x+NW/2;
    d='M'+xa+' '+a.y+' C'+xa+' '+up+' '+xb+' '+up+' '+xb+' '+b.y}
  var p=el('path',{d:d,'class':'edge '+sg+(e.confidence==='low'?' conf-low':'')},eg);
  var t=el('title',{},p);t.textContent=e.from+' '+e.relation+' '+e.to+' ('+e.sign+', '+e.confidence+')';
  return {e:e,p:p,sg:sg}});
var nEls={};
nodes.forEach(function(n){
  var p=pos[n.id],cls='node'+(n.category==='external_plug'?' plug':'')+(n.category==='outcome'?' outcome':'');
  var g=el('g',{'class':cls,tabindex:0,role:'button','aria-label':n.label,transform:'translate('+p.x+','+p.y+')'},ng);
  el('rect',{width:NW,height:NH,rx:4},g);
  var t=el('text',{x:9,y:16},g);t.textContent=n.label.length>30?n.label.slice(0,29)+'…':n.label;
  var c=el('text',{x:9,y:30,'class':'cat'},g);c.textContent=n.category.replace('_',' ');
  var tt=el('title',{},g);tt.textContent=n.label;
  g.addEventListener('click',function(){select(n.id)});
  g.addEventListener('keydown',function(ev){if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();select(n.id)}});
  nEls[n.id]=g});

var sel=null;
function visible(x){var f=$('f'+(x.sg==='pos'?'Pos':x.sg==='neg'?'Neg':'Mix')).checked;return f&&($('fLow').checked||x.e.confidence!=='low')}
function paint(){
  var term=$('q').value.trim().toLowerCase(),hit={};
  if(term)nodes.forEach(function(n){if((n.id+' '+n.label).toLowerCase().indexOf(term)>=0)hit[n.id]=1});
  var near={};if(sel){near[sel]=1}
  eEls.forEach(function(x){
    var on=visible(x),rel=sel&&(x.e.from===sel||x.e.to===sel);
    if(rel&&on){near[x.e.from]=1;near[x.e.to]=1}
    x.p.setAttribute('class','edge '+x.sg+(x.e.confidence==='low'?' conf-low':'')+(!on?' off':sel?(rel?' hi':' lo'):''))});
  nodes.forEach(function(n){var c=nEls[n.id].getAttribute('class').replace(/ (sel|dim)/g,'');
    if(sel&&n.id===sel)c+=' sel';
    if((sel&&!near[n.id])||(term&&!hit[n.id]))c+=' dim';
    nEls[n.id].setAttribute('class',c)})}
function tag(e){var s=e.sign==='+'?'pos':e.sign==='-'?'neg':'mix';return '<span class="tag '+s+'">'+esc(e.sign)+' '+esc(e.relation)+' · '+esc(e.confidence)+'</span>'}
function row(e,other){return '<div class="er"><button data-go="'+other+'">'+esc(byId[other].label)+'</button>'+tag(e)+'<div class="mech">'+esc(e.mechanism||'')+'</div></div>'}
function select(id){
  sel=id;var n=byId[id],ins=edges.filter(function(e){return e.to===id}),outs=edges.filter(function(e){return e.from===id});
  var h='<h2>'+esc(n.label)+'</h2><div class="id">'+esc(n.id)+' · '+esc(n.category)+'</div>';
  if(n.proxy)h+='<p><span class="k">proxy</span><br>'+esc(n.proxy)+'</p>';
  h+='<p>'+esc(n.definition||'')+'</p>';
  if(n.external_plug)h+='<p class="k">imported from '+esc(n.external_plug)+'</p>';
  h+='<h3>Moved by ('+ins.length+')</h3>'+(ins.map(function(e){return row(e,e.from)}).join('')||'<div class="k">none</div>');
  h+='<h3>Moves ('+outs.length+')</h3>'+(outs.map(function(e){return row(e,e.to)}).join('')||'<div class="k">none</div>');
  $('panel').innerHTML=h;paint();
  var p=pos[id],cv=$('canvas');cv.scrollTo({left:Math.max(0,p.x-cv.clientWidth/2+NW/2),behavior:'smooth'})}
$('panel').addEventListener('click',function(ev){var b=ev.target.closest('[data-go]');if(b)select(b.getAttribute('data-go'))});
['fPos','fNeg','fMix','fLow','q'].forEach(function(i){$(i).addEventListener('input',paint)});
$('clr').addEventListener('click',function(){sel=null;$('q').value='';$('panel').innerHTML=empty();paint()});
function empty(){return '<h2>Select a node</h2><p class="k">Click any box to read its definition, what moves it and what it moves. Edges to or from the selection light up; the rest fade.</p>'}
$('panel').innerHTML=empty();select(out.id);
})();
</script>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("graph")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    g = json.loads(Path(a.graph).read_text())
    data = json.dumps(g, ensure_ascii=False).replace("</", "<\\/")
    title = g["meta"]["title"].split("—")[0].strip() + " graph"
    html = PAGE.replace("__TITLE__", title).replace("__DATA__", data)
    Path(a.out).write_text(html)
    print(f"wrote {a.out} ({len(html)//1024} KB, {len(g['nodes'])} nodes, {len(g['edges'])} edges)")


if __name__ == "__main__":
    main()
