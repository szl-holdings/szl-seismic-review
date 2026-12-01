'use strict';

// Python supplies the spherical coordinates, display scales and fallback map.
// The browser projects those coordinates onto the camera chosen by the visitor.
function mountGlobe(camera) {
  const canvas = document.getElementById('globe');
  const fallback = document.getElementById('static-globe');
  const tools = document.getElementById('globe-tools');
  const info = document.getElementById('point-info');
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  const scene = JSON.parse(document.getElementById('globe-scene').textContent);
  const rad = Math.PI / 180;
  const view = camera || { lat: scene.camera[0], lon: scene.camera[1], zoom: 1 };
  let pointer = null, frame = 0, hits = [], selected = null;
  function render() {
    frame = 0;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = rect.width, h = rect.height;
    const width = Math.round(w * dpr), height = Math.round(h * dpr);
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const x0 = w/2, y0 = h/2, r = Math.min(w*.44, h*.46)*view.zoom;
    const sinLat = Math.sin(view.lat*rad), cosLat = Math.cos(view.lat*rad);
    const sinLon = Math.sin(view.lon*rad), cosLon = Math.cos(view.lon*rad);
    function project(p) {
      const horizontal = cosLon*p[0] + sinLon*p[1];
      return [x0+r*(-sinLon*p[0] + cosLon*p[1]), y0-r*(cosLat*p[2]-sinLat*horizontal),
              sinLat*p[2] + cosLat*horizontal];
    }

    const sea = ctx.createRadialGradient(x0-r*.28,y0-r*.35,r*.05,x0,y0,r);
    sea.addColorStop(0,'#345d70');
    sea.addColorStop(.8,'#214354');
    sea.addColorStop(1,'#142f41');
    ctx.fillStyle = sea;
    ctx.strokeStyle = '#80a7b3'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(x0,y0,r,0,2*Math.PI); ctx.fill(); ctx.stroke();
    function lines(parts, color, thickness) {
      ctx.strokeStyle = color; ctx.lineWidth = thickness; ctx.beginPath();
      for (const line of parts) {
        let prev;
        for (const xyz of line) {
          const cur = project(xyz);
          if (prev && (cur[2] >= 0) !== (prev[2] >= 0)) {
            const t = prev[2] / (prev[2] - cur[2]);
            const x = prev[0]+(cur[0]-prev[0])*t, y = prev[1]+(cur[1]-prev[1])*t;
            if (prev[2] >= 0) ctx.lineTo(x,y);
            else ctx.moveTo(x,y);
          }
          if (cur[2] >= 0) {
            if (prev) ctx.lineTo(cur[0],cur[1]);
            else ctx.moveTo(cur[0],cur[1]);
          }
          prev = cur;
        }
      }
      ctx.stroke();
    }
    lines(scene.grid,'#4f7080',.7);
    lines(scene.coast,'#9fc6c9',Math.max(.85, r/228));
    hits = [];
    for (const point of scene.points) {
      const [x,y,z] = project(point.xyz);
      if (z < 0) continue;
      const rr = Math.max(1.8, point.r*Math.min(1.5, Math.max(.85, r/162)));
      hits.push({x,y,rr,point});
      ctx.beginPath(); ctx.arc(x,y,rr,0,Math.PI*2); ctx.fillStyle = point.color; ctx.fill();
      ctx.lineWidth = .7; ctx.strokeStyle = '#413c3e'; ctx.stroke();
    }
    if (selected) {
      const hit = hits.find(p => p.point === selected);
      if (hit) { ctx.strokeStyle = '#fff'; ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.arc(hit.x,hit.y,hit.rr+3,0,Math.PI*2); ctx.stroke(); }
    }
  }
  function drawSoon() { if (!frame) frame = requestAnimationFrame(render); }
  function resetInfo() { selected = null; info.hidden = true; }
  function move(lat, lon) {
    view.lat = Math.max(-89, Math.min(89, view.lat+lat)); view.lon = (view.lon+lon+540)%360-180;
    resetInfo(); drawSoon();
  }
  function zoom(multiplier) { view.zoom = Math.min(2.5, Math.max(.7, view.zoom*multiplier)); drawSoon(); }
  function reset() { Object.assign(view,{lat:scene.camera[0],lon:scene.camera[1],zoom:1}); resetInfo(); drawSoon(); }
  function identify(e) {
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX-rect.left, y = e.clientY-rect.top;
    let best = null, shortest = Infinity;
    for (const p of hits) {
      const distance = Math.hypot(p.x-x,p.y-y);
      if (distance <= Math.max(8,p.rr+3) && distance < shortest) { best = p; shortest = distance; }
    }
    if (!best) { resetInfo(); }
    else {
      selected = best.point; info.textContent = selected.place + '\n' + selected.detail;
      info.hidden = false;
    }
    drawSoon();
  }
  canvas.addEventListener('pointerdown', e => {
    if (pointer || e.button !== 0) return;
    pointer = {id:e.pointerId,x:e.clientX,y:e.clientY,travel:0};
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener('pointermove', e => {
    if (!pointer || e.pointerId !== pointer.id) {
      if (e.pointerType === 'mouse') identify(e);
      return;
    }
    const dx = e.clientX-pointer.x, dy = e.clientY-pointer.y;
    pointer.travel += Math.hypot(dx,dy);
    move(dy*.32/view.zoom,-dx*.32/view.zoom);
    pointer.x = e.clientX; pointer.y = e.clientY;
  });
  canvas.addEventListener('pointerup', e => {
    if (!pointer || pointer.id !== e.pointerId) return;
    if (pointer.travel < 5) identify(e);
    pointer = null;
  });
  canvas.addEventListener('lostpointercapture', () => { pointer = null; });
  canvas.addEventListener('pointerleave', () => { if (!pointer) { resetInfo(); drawSoon(); } });
  canvas.addEventListener('keydown', e => {
    const actions = {ArrowLeft:()=>move(0,-12),ArrowRight:()=>move(0,12),ArrowUp:()=>move(8,0),
      ArrowDown:()=>move(-8,0),'+':()=>zoom(1.2),'=':()=>zoom(1.2),'-':()=>zoom(1/1.2),Home:reset};
    if (Object.hasOwn(actions,e.key)) { e.preventDefault(); actions[e.key](); }
  });
  tools.addEventListener('click', e => {
    const action = e.target.closest('button')?.dataset.view;
    if (action === 'reset') reset();
    else if (action === 'in') zoom(1.2);
    else if (action === 'out') zoom(1/1.2);
  });
  canvas.hidden = false;
  try { render(); } catch (error) { canvas.hidden = true; throw error; }
  fallback.hidden = true; tools.hidden = false;
  const observer = new ResizeObserver(drawSoon);
  observer.observe(canvas);
  return {view, dispose() { observer.disconnect(); cancelAnimationFrame(frame); }};
}

function startObservatory() {
  function start(camera) {
    try { return mountGlobe(camera); }
    catch { return null; } // The server-rendered map, depth section and table remain available.
  }
  let globe = start(null);
  if (document.body.dataset.autorefresh !== '1') return;
  let busy = false;
  async function refresh() {
    if (busy || document.hidden) return;
    const current = document.getElementById('readout');
    // A person examining a source row or using the keyboard keeps their place.
    if (current.contains(document.activeElement)) return;
    busy = true;
    const controller = new AbortController();
    const deadline = setTimeout(() => controller.abort(), 25000);
    try {
      const response = await fetch(location.href, {credentials:'omit',cache:'no-store',signal:controller.signal});
      if (!response.ok) throw new Error('Source view unavailable');
      const html = new DOMParser().parseFromString(await response.text(),'text/html');
      const next = html.getElementById('readout');
      if (!next?.querySelector('#globe-scene')) throw new Error('Invalid source view');
      if (current.contains(document.activeElement)) return;
      const camera = globe?.view;
      const scroll = current.querySelector('.table-scroll')?.scrollTop || 0;
      globe?.dispose();
      current.replaceWith(document.importNode(next,true));
      globe = start(camera);
      const table = document.querySelector('.table-scroll');
      if (table) table.scrollTop = scroll;
    } catch {
      const status = document.getElementById('poll-status');
      status.textContent = 'Refresh failed. Displaying the last response; data retrieval time is shown above.';
      const badge = current.querySelector('.state');
      if (badge?.classList.contains('fresh')) {
        badge.classList.replace('fresh','stale'); badge.textContent = 'Earlier response';
      }
    } finally { clearTimeout(deadline); busy = false; }
  }
  setInterval(refresh, 300000);
}
startObservatory();
