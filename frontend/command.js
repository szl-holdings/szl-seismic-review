"use strict";

function mountCommandGlobe() {
  const canvas = document.getElementById("command-globe");
  const output = document.getElementById("command-point");
  const scene = JSON.parse(document.getElementById("command-scene").textContent);
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const rad = Math.PI / 180;
  const view = {lat: 18, lon: 169, zoom: 1};
  const layers = {hazard: true, earthquake: true, forecast: true};
  let pointer = null, frame = 0, hits = [], selected = null, pulse = 0;

  function project(xyz) {
    const sinLat = Math.sin(view.lat * rad), cosLat = Math.cos(view.lat * rad);
    const sinLon = Math.sin(view.lon * rad), cosLon = Math.cos(view.lon * rad);
    const horizontal = cosLon * xyz[0] + sinLon * xyz[1];
    const front = sinLat * xyz[2] + cosLat * horizontal;
    const rect = canvas.getBoundingClientRect();
    const r = Math.min(rect.width * .44, rect.height * .46) * view.zoom;
    return [rect.width / 2 + r * (-sinLon * xyz[0] + cosLon * xyz[1]),
      rect.height / 2 - r * (cosLat * xyz[2] - sinLat * horizontal), front, r];
  }

  function lines(parts, color, width) {
    ctx.strokeStyle = color; ctx.lineWidth = width; ctx.beginPath();
    for (const line of parts) {
      let previous = null;
      for (const xyz of line) {
        const point = project(xyz);
        if (point[2] >= 0) {
          if (!previous || previous[2] < 0) ctx.moveTo(point[0], point[1]);
          else ctx.lineTo(point[0], point[1]);
        }
        previous = point;
      }
    }
    ctx.stroke();
  }

  function render() {
    frame = 0; pulse = (pulse + .018) % 1;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const width = Math.round(rect.width * dpr), height = Math.round(rect.height * dpr);
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, rect.width, rect.height);
    const [cx, cy] = [rect.width / 2, rect.height / 2];
    const r = Math.min(rect.width * .44, rect.height * .46) * view.zoom;
    const glow = ctx.createRadialGradient(cx - r * .25, cy - r * .3, r * .05, cx, cy, r * 1.1);
    glow.addColorStop(0, "#3d7991"); glow.addColorStop(.62, "#1d4558"); glow.addColorStop(1, "#102632");
    ctx.fillStyle = glow; ctx.strokeStyle = "#8cc8d2"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    lines(scene.geography.grid, "#4e7889", .55);
    lines(scene.geography.coast, "#a4d2d0", Math.max(.75, r / 240));
    hits = [];
    if (layers.forecast) {
      for (const zone of scene.forecast.zones) {
        const [x, y, z] = project(zone.xyz);
        if (z < 0) continue;
        const radius = 10 + zone.score * .18 + pulse * 7;
        ctx.beginPath(); ctx.arc(x, y, radius, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(255, 188, 94, ${.18 + zone.score / 650})`; ctx.lineWidth = 1; ctx.stroke();
      }
    }
    for (const point of scene.points) {
      if (!layers[point.kind]) continue;
      const [x, y, z, scale] = project(point.xyz);
      if (z < 0) continue;
      const radius = Math.max(1.7, point.radius * Math.min(1.5, Math.max(.8, scale / 160)));
      ctx.beginPath(); ctx.arc(x, y, radius, 0, Math.PI * 2); ctx.fillStyle = point.color; ctx.fill();
      ctx.strokeStyle = "#172f3b"; ctx.lineWidth = .7; ctx.stroke(); hits.push({x, y, radius, point});
    }
    if (selected) {
      const hit = hits.find(item => item.point === selected);
      if (hit) { ctx.beginPath(); ctx.arc(hit.x, hit.y, hit.radius + 4, 0, Math.PI * 2); ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5; ctx.stroke(); }
    }
    if (document.body.dataset.autorefresh === "1") frame = requestAnimationFrame(render);
  }
  function drawSoon() { if (!frame) frame = requestAnimationFrame(render); }
  function move(lat, lon) { view.lat = Math.max(-89, Math.min(89, view.lat + lat)); view.lon = (view.lon + lon + 540) % 360 - 180; selected = null; drawSoon(); }
  function zoom(factor) { view.zoom = Math.max(.72, Math.min(2.25, view.zoom * factor)); drawSoon(); }
  function identify(event) {
    const rect = canvas.getBoundingClientRect(); const x = event.clientX - rect.left, y = event.clientY - rect.top;
    const hit = hits.reduce((best, item) => { const distance = Math.hypot(item.x - x, item.y - y); return distance < (best?.distance ?? Infinity) ? {...item, distance} : best; }, null);
    if (!hit || hit.distance > Math.max(10, hit.radius + 4)) { selected = null; output.hidden = true; }
    else { selected = hit.point; output.textContent = `${hit.point.title}\n${hit.point.detail}`; output.hidden = false; }
    drawSoon();
  }
  canvas.addEventListener("pointerdown", event => { if (event.button === 0) { pointer = {id: event.pointerId, x: event.clientX, y: event.clientY, travel: 0}; canvas.setPointerCapture(event.pointerId); } });
  canvas.addEventListener("pointermove", event => { if (!pointer || pointer.id !== event.pointerId) return; const dx = event.clientX - pointer.x, dy = event.clientY - pointer.y; pointer.travel += Math.hypot(dx, dy); move(dy * .3 / view.zoom, -dx * .3 / view.zoom); pointer.x = event.clientX; pointer.y = event.clientY; });
  canvas.addEventListener("pointerup", event => { if (pointer?.id === event.pointerId) { if (pointer.travel < 5) identify(event); pointer = null; } });
  canvas.addEventListener("keydown", event => { const actions = {ArrowLeft: () => move(0, -12), ArrowRight: () => move(0, 12), ArrowUp: () => move(8, 0), ArrowDown: () => move(-8, 0), "+": () => zoom(1.2), "=": () => zoom(1.2), "-": () => zoom(1 / 1.2), Home: () => { view.lat = 18; view.lon = 169; view.zoom = 1; drawSoon(); }}; if (actions[event.key]) { event.preventDefault(); actions[event.key](); } });
  document.querySelectorAll("[data-action]").forEach(button => button.addEventListener("click", () => { const action = button.dataset.action; if (action === "in") zoom(1.2); else if (action === "out") zoom(1 / 1.2); else { view.lat = 18; view.lon = 169; view.zoom = 1; drawSoon(); } }));
  document.querySelectorAll("[data-layer]").forEach(input => input.addEventListener("change", () => { layers[input.dataset.layer] = input.checked; drawSoon(); }));
  new ResizeObserver(drawSoon).observe(canvas); render();
}

function startCommandSurface() {
  try { mountCommandGlobe(); } catch (error) { const output = document.getElementById("command-point"); output.textContent = "Interactive layer unavailable. The source status and register remain available."; output.hidden = false; }
}

startCommandSurface();
