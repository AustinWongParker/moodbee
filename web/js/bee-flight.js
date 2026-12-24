// A little bee that flies loops around some words, leaving a short trail of black dashes behind it.
//
//   import { flyAround } from "/js/bee-flight.js";
//   flyAround(document.getElementById("hello-heading"));
//
// The element gets `position: relative` and an SVG drawn over it (decorative: aria-hidden; only the bee itself
// takes clicks). The loop is redrawn when the element changes size. With animations off (Settings, or the device
// asks for less motion: js/motion.js) the bee rests at the end of the words instead, with no flight or trail.
//
// Click the bee and it dies: it freezes, its eyes turn to crosses, a little burst pops, then it tumbles and
// falls out of sight. It's back the next time the page loads.

import { motionOff } from "./motion.js";

const SVG = "http://www.w3.org/2000/svg";
const MARGIN_X = 18;   // how far outside the words the loop goes, in px
const MARGIN_Y = 12;
const SECONDS_PER_100PX = 1.6;  // flight speed: a longer loop takes longer, so the bee always looks the same speed
let counter = 0;
// Set on the bee itself, so it takes clicks on any page without that page's CSS. Through the style property:
// the site's CSP blocks style attributes.
function clickable(g) {
  g.style.pointerEvents = "auto";
  g.style.cursor = "pointer";
  return g;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}

// The bee, drawn facing right around (0, 0), about 18 px long. A dead bee has crossed-out eyes and still wings;
// a still bee (animations off) keeps its wings still too.
function bee(dead = false, still = false) {
  const wingFlap = () => (dead || still ? "" : el("animateTransform", {
    attributeName: "transform", type: "scale", values: "1 1;1 0.35;1 1", dur: "0.16s", repeatCount: "indefinite",
  }));
  const eye = dead
    ? el("path", { d: "M7.6 -2.2 l2 2 m0 -2 l-2 2", stroke: "#ffffff", "stroke-width": 0.9, "stroke-linecap": "round" })
    : el("circle", { cx: 8.6, cy: -1, r: 0.9, fill: "#ffffff" });
  return el("g", { class: "bee-flight__bee" },
    el("g", { transform: dead ? "translate(-1 -3) rotate(25)" : "translate(-1 -4)" },
      el("ellipse", { cx: -2, cy: -3, rx: 4.5, ry: 3, fill: "#ffffff", "fill-opacity": 0.85, stroke: "#1d1c1a", "stroke-width": 0.8 },
        wingFlap()),
      el("ellipse", { cx: 3, cy: -3, rx: 3.5, ry: 2.4, fill: "#ffffff", "fill-opacity": 0.85, stroke: "#1d1c1a", "stroke-width": 0.8 },
        wingFlap())),
    el("path", { d: "M-8 0 L-10.5 0", stroke: "#1d1c1a", "stroke-width": 1.4, "stroke-linecap": "round" }),  // stinger
    el("ellipse", { cx: 0, cy: 0, rx: 7.5, ry: 5, fill: "#f4c430", stroke: "#1d1c1a", "stroke-width": 1.2 }),
    el("path", { d: "M-3 -4.6 V4.6 M1 -5 V5", stroke: "#1d1c1a", "stroke-width": 1.8 }),  // stripes
    el("circle", { cx: 7.5, cy: 0, r: 3.4, fill: "#1d1c1a" }),
    eye,
    // A bigger, invisible target: the bee is small and moving, so it's easier to hit.
    dead ? "" : el("circle", { class: "bee-flight__hit", cx: 0, cy: 0, r: 15, fill: "transparent" }),
  );
}

// A quick burst of short black lines where the bee was hit.
function burst() {
  const g = el("g", { class: "bee-flight__burst" });
  for (let i = 0; i < 8; i += 1) {
    const a = (i / 8) * Math.PI * 2;
    g.append(el("line", {
      x1: Math.cos(a) * 9, y1: Math.sin(a) * 9, x2: Math.cos(a) * 15, y2: Math.sin(a) * 15,
      stroke: "#1d1c1a", "stroke-width": 1.6, "stroke-linecap": "round",
    }));
  }
  return g;
}

// The death: freeze where it is, crossed eyes and a burst, then tumble down, spinning, and fade out.
function die(target, svg, flying) {
  target.dataset.beeGone = "1";
  // Where the bee is right now (position and heading), in the drawing's own units.
  const m = svg.getScreenCTM().inverse().multiply(flying.getScreenCTM());
  const x = m.e, y = m.f, heading = (Math.atan2(m.b, m.a) * 180) / Math.PI;
  svg.pauseAnimations();
  flying.remove();
  const trail = svg.querySelector(".bee-flight__trail");
  const body = el("g", {}, bee(true));
  const pop = burst();
  const corpse = el("g", {}, body, pop);
  svg.append(corpse);

  if (motionOff()) {  // no animation: it just goes
    svg.remove();
    return;
  }
  const start = performance.now();
  const HIT = 260, FALL = 1100;
  const frame = (now) => {
    const t = now - start;
    if (t < HIT) {
      // Hit: a jolt and a shake, burst lines flying outward.
      const k = t / HIT;
      const shake = Math.sin(t / 18) * 3 * (1 - k);
      corpse.setAttribute("transform", `translate(${x + shake} ${y}) rotate(${heading}) scale(${1 + 0.35 * Math.sin(k * Math.PI)})`);
      pop.setAttribute("transform", `scale(${1 + k * 0.8})`);
      pop.setAttribute("opacity", String(1 - k));
      if (trail) trail.setAttribute("opacity", String(1 - k));
    } else {
      // Fall: gravity pulls it down, it flips belly-up and spins, and fades in the last part.
      const k = Math.min(1, (t - HIT) / FALL);
      const drop = 160 * k * k;
      const drift = 18 * k;
      pop.setAttribute("opacity", "0");
      corpse.setAttribute("transform",
        `translate(${x + drift} ${y + drop}) rotate(${heading + 180 * Math.min(1, k * 2) + 360 * k}) scale(1 -1)`);
      corpse.setAttribute("opacity", String(k < 0.6 ? 1 : 1 - (k - 0.6) / 0.4));
      if (k >= 1) { svg.remove(); return; }
    }
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

// A wobbly closed loop around a w x h box, inside a (w + 2mx) x (h + 2my) drawing.
function loopPath(W, H) {
  const l = 4, r = W - 4, t = 3, b = H - 3, midY = H * 0.55;
  return [
    `M ${l} ${midY}`,
    `C ${l} ${t + 2}, ${W * 0.28} ${t}, ${W * 0.5} ${t + 3}`,
    `C ${W * 0.74} ${t + 6}, ${r} ${t}, ${r} ${H * 0.42}`,
    `C ${r} ${b}, ${W * 0.72} ${b + 1}, ${W * 0.5} ${b - 3}`,
    `C ${W * 0.3} ${b - 7}, ${l} ${b}, ${l} ${midY}`,
    "Z",
  ].join(" ");
}

function draw(target, svg, reduce) {
  const w = target.offsetWidth, h = target.offsetHeight;
  if (!w || !h) return;
  const W = w + 2 * MARGIN_X, H = h + 2 * MARGIN_Y;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("width", W);
  svg.setAttribute("height", H);
  svg.style.left = `${-MARGIN_X}px`;
  svg.style.top = `${-MARGIN_Y}px`;

  if (reduce) {
    // Resting at the end of the words, a little above the line.
    const resting = clickable(el("g", { class: "bee-flight__alive", transform: `translate(${W - 12} ${MARGIN_Y + 4}) rotate(-20)` }, bee(false, true)));
    svg.replaceChildren(resting);
    return;
  }

  const d = loopPath(W, H);
  const length = 2 * (W + H);  // close enough to the loop's length to set the speed
  const dur = `${((length / 100) * SECONDS_PER_100PX).toFixed(2)}s`;
  const maskId = `bee-trail-${++counter}`;
  // The trail: the loop drawn in small black dashes, shown only on a short stretch just behind the bee
  // (a mask whose one visible dash moves around the loop at the bee's speed).
  svg.replaceChildren(
    el("defs", {},
      el("mask", { id: maskId, maskUnits: "userSpaceOnUse", x: 0, y: 0, width: W, height: H },
        el("path", { d, fill: "none", stroke: "#fff", "stroke-width": 8, pathLength: 100, "stroke-dasharray": "16 84" },
          el("animate", { attributeName: "stroke-dashoffset", from: 16, to: -84, dur, repeatCount: "indefinite" })))),
    el("path", {
      class: "bee-flight__trail", d, fill: "none", stroke: "#1d1c1a", "stroke-width": 1.6,
      "stroke-dasharray": "3 4", "stroke-linecap": "round", mask: `url(#${maskId})`,
    }),
    clickable(el("g", { class: "bee-flight__alive" },
      el("animateMotion", { dur, repeatCount: "indefinite", rotate: "auto", path: d }),
      bee())),
  );
}

export function flyAround(target) {
  if (!target || target.dataset.beeGone || target.querySelector(":scope > .bee-flight")) return;
  target.style.position = "relative";
  const svg = el("svg", { class: "bee-flight", "aria-hidden": "true", focusable: "false" });
  Object.assign(svg.style, { position: "absolute", pointerEvents: "none", overflow: "visible" });
  target.append(svg);
  // Only the bee takes clicks; the rest of the drawing lets them through to the page.
  svg.addEventListener("click", (event) => {
    const alive = event.target.closest(".bee-flight__alive");
    if (alive) die(target, svg, alive);
  });
  let last = "";
  const redraw = (force = false) => {
    if (!svg.isConnected) return;
    const size = `${target.offsetWidth}x${target.offsetHeight}`;
    if (size === last && !force) return;  // the SVG itself never changes the size, so this can't loop
    last = size;
    draw(target, svg, motionOff());
  };
  new ResizeObserver(() => redraw()).observe(target);
  window.addEventListener("moodbee:motion", () => redraw(true));  // animations switched on or off
  redraw();
}
