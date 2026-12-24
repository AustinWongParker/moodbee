// A little bee that flies loops around some words, leaving a short trail of black dashes behind it.
//
//   import { flyAround } from "/js/bee-flight.js";
//   flyAround(document.getElementById("hello-heading"));
//
// The element gets `position: relative` and an SVG drawn over it (decorative: aria-hidden, no pointer events).
// The loop is redrawn when the element changes size. People who ask their device for less motion get the bee
// resting at the end of the words instead, with no flight and no trail.

const SVG = "http://www.w3.org/2000/svg";
const MARGIN_X = 18;   // how far outside the words the loop goes, in px
const MARGIN_Y = 12;
const SECONDS_PER_100PX = 1.6;  // flight speed: a longer loop takes longer, so the bee always looks the same speed
let counter = 0;

function el(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}

// The bee, drawn facing right around (0, 0), about 18 px long.
function bee() {
  const wingFlap = () => el("animateTransform", {
    attributeName: "transform", type: "scale", values: "1 1;1 0.35;1 1", dur: "0.16s", repeatCount: "indefinite",
  });
  return el("g", { class: "bee-flight__bee" },
    el("g", { transform: "translate(-1 -4)" },
      el("ellipse", { cx: -2, cy: -3, rx: 4.5, ry: 3, fill: "#ffffff", "fill-opacity": 0.85, stroke: "#1d1c1a", "stroke-width": 0.8 },
        wingFlap()),
      el("ellipse", { cx: 3, cy: -3, rx: 3.5, ry: 2.4, fill: "#ffffff", "fill-opacity": 0.85, stroke: "#1d1c1a", "stroke-width": 0.8 },
        wingFlap())),
    el("path", { d: "M-8 0 L-10.5 0", stroke: "#1d1c1a", "stroke-width": 1.4, "stroke-linecap": "round" }),  // stinger
    el("ellipse", { cx: 0, cy: 0, rx: 7.5, ry: 5, fill: "#f4c430", stroke: "#1d1c1a", "stroke-width": 1.2 }),
    el("path", { d: "M-3 -4.6 V4.6 M1 -5 V5", stroke: "#1d1c1a", "stroke-width": 1.8 }),  // stripes
    el("circle", { cx: 7.5, cy: 0, r: 3.4, fill: "#1d1c1a" }),
    el("circle", { cx: 8.6, cy: -1, r: 0.9, fill: "#ffffff" }),
  );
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
    svg.replaceChildren(el("g", { transform: `translate(${W - 12} ${MARGIN_Y + 4}) rotate(-20)` }, bee()));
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
    el("g", {},
      el("animateMotion", { dur, repeatCount: "indefinite", rotate: "auto", path: d }),
      bee()),
  );
}

export function flyAround(target) {
  if (!target || target.querySelector(":scope > .bee-flight")) return;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  target.style.position = "relative";
  const svg = el("svg", { class: "bee-flight", "aria-hidden": "true", focusable: "false" });
  Object.assign(svg.style, { position: "absolute", pointerEvents: "none", overflow: "visible" });
  target.append(svg);
  let last = "";
  const redraw = () => {
    const size = `${target.offsetWidth}x${target.offsetHeight}`;
    if (size === last) return;  // the SVG itself never changes the size, so this can't loop
    last = size;
    draw(target, svg, reduce);
  };
  new ResizeObserver(redraw).observe(target);
  redraw();
}
