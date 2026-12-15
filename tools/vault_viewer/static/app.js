"use strict";
const $ = s => document.querySelector(s);
const esc = s => s.replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const enc = encodeURIComponent;
let TREE = [], current = null;

async function j(url) { const r = await fetch(url); return r.json(); }

// ---------- tree ----------
function buildTree(items) {
  const root = {d: {}, f: []};
  for (const it of items) {
    const parts = it.p.split("/"); let n = root;
    for (const d of parts.slice(0, -1)) n = n.d[d] ??= {d: {}, f: []};
    n.f.push({name: parts.at(-1), p: it.p});
  }
  return root;
}
function renderNode(n, open) {
  let h = "";
  for (const d of Object.keys(n.d).sort()) {
    const sub = n.d[d];
    h += `<details${open ? " open" : ""}><summary>${esc(d)}</summary>${renderNode(sub, false)}</details>`;
  }
  for (const f of n.f.sort((a, b) => a.name.localeCompare(b.name)))
    h += `<a class="f" data-p="${esc(f.p)}" title="${esc(f.p)}">${esc(f.name.replace(/\.md$/, ""))}</a>`;
  return h;
}
function showTree() { $("#nav").innerHTML = renderNode(buildTree(TREE), false); mark(); }
function mark() {
  document.querySelectorAll("#nav a.on").forEach(a => a.classList.remove("on"));
  const a = [...document.querySelectorAll("#nav a.f")].find(a => a.dataset.p === current);
  if (a) { a.classList.add("on"); for (let e = a.parentElement; e && e.id !== "nav"; e = e.parentElement) if (e.tagName === "DETAILS") e.open = true; }
}

// ---------- markdown ----------
function inline(s, ctx) {
  const stash = [];
  const keep = h => `\u0000${stash.push(h) - 1}\u0000`;
  s = s.replace(/`([^`]+)`/g, (_, c) => keep(`<code>${esc(c)}</code>`));
  s = s.replace(/!\[\[([^\]|]+)(?:\|[^\]]*)?\]\]/g, (_, n) => keep(`<img data-embed="${esc(n.trim())}" alt="${esc(n)}">`));
  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)[^)]*\)/g, (_, alt, src) => keep(`<img alt="${esc(alt)}" data-src="${esc(decodeURIComponent(src))}">`));
  s = s.replace(/\[\[([^\]|#]+)(#[^\]|]*)?(?:\|([^\]]*))?\]\]/g, (_, t, h, label) =>
    keep(`<a class="wl" data-t="${esc(t.trim())}">${esc((label || t).trim())}</a>`));
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)[^)]*\)/g, (_, txt, href) => {
    if (/^(https?:|mailto:)/i.test(href)) return keep(`<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(txt)}</a>`);
    if (href.startsWith("#")) return esc(txt);
    return keep(`<a class="wl" data-rel="${esc(decodeURIComponent(href))}">${esc(txt)}</a>`);
  });
  s = esc(s);
  s = s.replace(/\*\*([^*]+)\*\*|__([^_]+)__/g, (_, a, b) => `<strong>${a || b}</strong>`)
       .replace(/(^|[\s(])\*([^*\s][^*]*)\*(?=[\s).,;:!?]|$)/g, "$1<em>$2</em>")
       .replace(/(^|[\s(])_([^_\s][^_]*)_(?=[\s).,;:!?]|$)/g, "$1<em>$2</em>")
       .replace(/~~([^~]+)~~/g, "<del>$1</del>")
       .replace(/==([^=]+)==/g, "<mark>$1</mark>")
       .replace(/(^|\s)#([\w\/-]*[A-Za-z][\w\/-]*)/g, '$1<span class="tag">#$2</span>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => stash[+i]);
}
function md(src) {
  let fm = "";
  const m = src.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?/);
  if (m) { fm = `<div class="fm">${esc(m[1])}</div>`; src = src.slice(m[0].length); }
  const lines = src.replace(/\r/g, "").split("\n"), out = [], heads = [];
  let i = 0;
  const isTable = k => /\|/.test(lines[k] || "") && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[k + 1] || "");
  while (i < lines.length) {
    const l = lines[i];
    let r;
    if ((r = l.match(/^(```+|~~~+)\s*(\S*)/))) {
      const buf = []; i++;
      while (i < lines.length && !lines[i].startsWith(r[1])) buf.push(lines[i++]);
      i++; out.push(`<pre><code>${esc(buf.join("\n"))}</code></pre>`); continue;
    }
    if ((r = l.match(/^(#{1,6})\s+(.*?)\s*#*$/))) {
      const id = "h" + heads.length; heads.push({lv: r[1].length, t: r[2], id});
      out.push(`<h${r[1].length} id="${id}">${inline(r[2])}</h${r[1].length}>`); i++; continue;
    }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { out.push("<hr>"); i++; continue; }
    if (isTable(i)) {
      const row = s => s.trim().replace(/^\||\|$/g, "")
        .replace(/\[\[[^\]]*\]\]|\\\|/g, m => m.replace(/\\?\|/g, "\u0001"))
        .split("|").map(c => c.trim().replace(/\u0001/g, "|"));
      const head = row(l); i += 2; const body = [];
      while (i < lines.length && /\|/.test(lines[i]) && lines[i].trim()) body.push(row(lines[i++]));
      out.push(`<table><thead><tr>${head.map(c => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>${
        body.map(r => `<tr>${r.map(c => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`); continue;
    }
    if (/^\s*>/.test(l)) {
      const buf = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      out.push(`<blockquote>${md(buf.join("\n")).html}</blockquote>`); continue;
    }
    if (/^\s*([-*+]|\d+[.)])\s+/.test(l)) {
      const ord = /^\s*\d+/.test(l), items = [];
      while (i < lines.length && (/^\s*([-*+]|\d+[.)])\s+/.test(lines[i]) || (/^\s+\S/.test(lines[i]) && items.length))) {
        const mm = lines[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)/);
        if (mm) items.push({ind: mm[1].replace(/\t/g, "    ").length, t: mm[3]});
        else items.at(-1).t += " " + lines[i].trim();
        i++;
      }
      out.push(renderList(items, ord)); continue;
    }
    if (!l.trim()) { i++; continue; }
    const buf = [];
    while (i < lines.length && lines[i].trim() && !/^(```|~~~|#{1,6}\s|\s*>|\s*([-*+]|\d+[.)])\s)/.test(lines[i]) && !isTable(i)) buf.push(lines[i++]);
    if (!buf.length) { buf.push(lines[i++]); }
    out.push(`<p>${buf.map(x => inline(x)).join("<br>")}</p>`);
  }
  return {html: fm + out.join("\n"), heads};
}
function renderList(items, ord) {
  let h = "", stack = [];
  const tag = ord ? "ol" : "ul";
  for (const it of items) {
    while (stack.length && it.ind < stack.at(-1)) { h += `</li></${tag}>`; stack.pop(); }
    if (!stack.length || it.ind > stack.at(-1)) { h += `<${tag}>`; stack.push(it.ind); } else h += "</li>";
    const t = it.t.match(/^\[([ xX])\]\s+(.*)/);
    h += t ? `<li class="task">${t[1] === " " ? "☐" : "☑"} ${inline(t[2])}` : `<li>${inline(it.t)}`;
  }
  while (stack.length) { h += `</li></${tag}>`; stack.pop(); }
  return h;
}

// ---------- note view ----------
async function open(path, push = true) {
  const d = await j("/api/note?path=" + enc(path));
  if (d.error) { $("#doc").innerHTML = `<p class="muted">Not found: ${esc(path)}</p>`; return; }
  current = path;
  if (push) history.pushState(null, "", "#" + enc(path));
  const {html, heads} = md(d.text);
  $("#doc").innerHTML = html;
  $("#crumb").textContent = path + "  ·  " + new Date(d.mtime * 1000).toLocaleString();
  $("#outline").innerHTML = heads.map(h => `<a data-h="${h.id}" style="padding-left:${(h.lv - 1) * 10}px">${esc(h.t)}</a>`).join("") || '<span class="muted">—</span>';
  $("#links").innerHTML = d.links.map(l => l.p ? `<a data-p="${esc(l.p)}">${esc(l.t)}</a>` : `<a class="dead">${esc(l.t)}</a>`).join("") || '<span class="muted">—</span>';
  $("#back").innerHTML = d.backlinks.map(p => `<a data-p="${esc(p)}" title="${esc(p)}">${esc(p.split("/").at(-1).replace(/\.md$/, ""))}</a>`).join("") || '<span class="muted">—</span>';
  $("main").scrollTop = 0;
  resolveDoc(path); mark();
}
async function resolveDoc(from) {
  for (const a of document.querySelectorAll("#doc a.wl")) {
    let p = null;
    if (a.dataset.t) p = (await j("/api/resolve?t=" + enc(a.dataset.t))).p;
    else if (a.dataset.rel) {
      const base = from.split("/").slice(0, -1);
      for (const seg of a.dataset.rel.split("/")) seg === ".." ? base.pop() : seg !== "." && base.push(seg);
      const guess = base.join("/"); p = (await j("/api/resolve?t=" + enc(guess))).p;
    }
    if (p) a.dataset.p = p; else a.classList.add("dead");
  }
  for (const img of document.querySelectorAll("#doc img")) {
    let p = null;
    if (img.dataset.embed) {
      const n = img.dataset.embed;
      if (/\.md$/i.test(n) || !/\.\w{2,4}$/.test(n)) { img.replaceWith(Object.assign(document.createElement("em"), {textContent: "⧉ embed: " + n})); continue; }
      p = (await j("/api/attachment?name=" + enc(n))).p;
    } else if (img.dataset.src && !/^(https?:|data:)/i.test(img.dataset.src)) {
      const base = from.split("/").slice(0, -1);
      for (const seg of img.dataset.src.split("/")) seg === ".." ? base.pop() : seg !== "." && base.push(seg);
      p = base.join("/");
    }
    if (p) img.src = "/raw?path=" + enc(p); else img.alt = "[image unavailable] " + img.alt;
  }
}

// ---------- search ----------
let timer;
$("#q").addEventListener("input", () => {
  clearTimeout(timer);
  const q = $("#q").value.trim();
  if (!q) return showTree();
  timer = setTimeout(async () => {
    const r = await j("/api/search?q=" + enc(q));
    $("#nav").innerHTML = r.map(x => `<div class="hit"><a data-p="${esc(x.p)}" title="${esc(x.p)}">${esc(x.p.replace(/\.md$/, ""))}</a><small>${esc(x.snip)}</small></div>`).join("") || '<p class="muted">No matches</p>';
  }, 150);
});
document.addEventListener("keydown", e => {
  if (e.key === "/" && document.activeElement !== $("#q")) { e.preventDefault(); $("#q").focus(); }
  if (e.key === "Escape") { $("#q").value = ""; $("#q").blur(); showTree(); }
});
$("#rl").onclick = async () => { await j("/api/reload"); TREE = await j("/api/tree"); showTree(); };
document.addEventListener("click", e => {
  const a = e.target.closest("a"); if (!a) return;
  if (a.dataset.p) { e.preventDefault(); open(a.dataset.p); }
  else if (a.dataset.h) { document.getElementById(a.dataset.h)?.scrollIntoView(); }
});
addEventListener("popstate", () => { const h = decodeURIComponent(location.hash.slice(1)); if (h) open(h, false); });

(async () => {
  TREE = await j("/api/tree"); showTree();
  const h = decodeURIComponent(location.hash.slice(1)); if (h) open(h, false);
})();
