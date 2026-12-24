// Optional regression harness: node --test tests/preview_timeline.test.cjs
// Run the embedded page script with a small DOM stub; no browser or npm packages.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const html = fs.readFileSync(
  path.join(__dirname, "../src/framekit/web/previewer.html"), "utf8"
);
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.style = {};
    this.attributes = {};
    this.textContent = "";
    this.value = "";
    this.parentElement = { addEventListener() {} };
    this.listeners = new Map();
    this.disabled = false;
    this.width = 960;
    this.height = 540;
    this.lastCanvasText = "";
    this.drewStill = false;
  }
  get value() { return this._value; }
  set value(value) {
    if (this.min === undefined) { this._value = String(value); return; }
    const min = Number(this.min), max = Number(this.max), step = Number(this.step);
    const snapped = min + Math.round((Number(value) - min) / step) * step;
    this._value = String(Number(Math.min(max, Math.max(min, snapped)).toFixed(10)));
  }
  addEventListener(type, handler) { this.listeners.set(type, handler); }
  fire(type) { return this.listeners.get(type)?.({ target: this }); }
  getContext() {
    return {
      fillRect: () => { this.lastCanvasText = ""; this.drewStill = false; },
      fillText: text => { this.lastCanvasText = text; },
      drawImage: () => { this.drewStill = true; },
      getImageData: () => ({ data: new Uint8ClampedArray() }),
      putImageData() {},
      createRadialGradient: () => ({ addColorStop() {} })
    };
  }
  setAttribute(key, value) { this.attributes[key] = value; }
  appendChild(element) { this.children.push(element); return element; }
  replaceChildren(...elements) { this.children = elements; }
  set innerHTML(_) { throw new Error("Timeline must not insert raw HTML"); }
}

function page() {
  const elements = new Map();
  const document = {
    createElement: tag => new Element(tag),
    getElementById(id) {
      if (!elements.has(id)) {
        const element = new Element("div");
        const range = html.match(new RegExp('id="' + id + '" type="range" min="([^"]+)" max="([^"]+)" step="([^"]+)"'));
        if (range) [, element.min, element.max, element.step] = range;
        elements.set(id, element);
      }
      return elements.get(id);
    }
  };
  const frames = new Map();
  let nextFrame = 0;
  const images = [];
  const revoked = [];
  let nextImage = 0;
  const context = vm.createContext({
    document,
    URL: {
      createObjectURL: () => "blob:test-" + (++nextImage),
      revokeObjectURL: url => revoked.push(url)
    },
    Image: class {
      constructor() { this.width = 960; this.height = 540; images.push(this); }
    },
    performance: { now: () => 100 },
    requestAnimationFrame(callback) {
      const id = ++nextFrame;
      frames.set(id, callback);
      return id;
    },
    cancelAnimationFrame: id => frames.delete(id)
  });
  // The blank textarea initially has no valid project. Canvas calls are stubs,
  // and scheduled animation callbacks are recorded rather than executed.
  vm.runInContext(script, context);
  return {
    resolve(recipe) {
      context.fixture = recipe;
      return JSON.parse(vm.runInContext("JSON.stringify(resolveRecipeTiming(fixture))", context));
    },
    draw(recipe) {
      context.fixture = recipe;
      vm.runInContext("project = fixture; drawTimeline()", context);
      return document.getElementById("timeline");
    },
    type(source) {
      const editor = document.getElementById("jsonText");
      editor.value = source;
      editor.fire("input");
    },
    edit(source) {
      this.type(source);
      document.getElementById("jsonText").fire("change");
    },
    blur() { document.getElementById("jsonText").fire("blur"); },
    load(file) {
      const input = document.getElementById("projectFile");
      input.files = [file];
      return input.fire("change");
    },
    selectStill() {
      vm.runInContext("image = { width: 960, height: 540 }; drawFrame(0)", context);
    },
    play() { document.getElementById("playBtn").fire("click"); },
    slider(key, value) {
      const input = document.getElementById(key);
      input.value = value;
      input.fire("input");
    },
    applySliders() { document.getElementById("applyGradeBtn").fire("click"); },
    loadStill(name) {
      const input = document.getElementById("imageFile");
      input.files = [{ name }];
      input.fire("change");
      return images[images.length - 1];
    },
    finishStill(img, success) { (success ? img.onload : img.onerror)(); },
    gradePixels(values, grade) {
      context.fixturePixels = Uint8ClampedArray.from(values);
      context.fixtureGrade = grade;
      const powCalls = vm.runInContext(`(() => {
        const original = Math.pow;
        let calls = 0;
        Math.pow = (...args) => { calls++; return original(...args); };
        try { applyGrade({ data: fixturePixels }, fixtureGrade); }
        finally { Math.pow = original; }
        return calls;
      })()`, context);
      return { pixels: Array.from(context.fixturePixels), powCalls };
    },
    state() {
      const stage = document.getElementById("stage");
      return {
        currentProject: vm.runInContext("project && project.name", context),
        root: document.getElementById("timeline"),
        status: document.getElementById("status").textContent,
        editorText: document.getElementById("jsonText").value,
        playDisabled: document.getElementById("playBtn").disabled,
        applyGradeDisabled: document.getElementById("applyGradeBtn").disabled,
        grade: JSON.parse(vm.runInContext("JSON.stringify(gradeFromUI())", context)),
        gradeLabels: Object.fromEntries(["exposure", "contrast", "saturation", "gamma", "vignette"]
          .map(key => [key, document.getElementById(key + "V").textContent])),
        imageStatus: document.getElementById("imageStatus").textContent,
        revoked: revoked.slice(),
        gradeDisabled: ["exposure", "contrast", "saturation", "gamma", "vignette"]
          .map(key => document.getElementById(key).disabled),
        lastCanvasText: stage.lastCanvasText,
        drewStill: stage.drewStill,
        hasStill: vm.runInContext("image !== null", context),
        pendingFrames: frames.size
      };
    }
  };
}

function track(clips, id = "picture", type = "video") {
  return { id, type, clips };
}
function color(duration, extra = {}) { return { type: "color", duration, ...extra }; }
function elements(root, className) {
  return root.children.filter(child => child.className === className);
}
function xywh(row) {
  return row.children.map(bar => [bar.style.left, bar.style.top, bar.style.width]);
}
function axis(root) {
  return elements(root, "timeline-axis")[0]?.children.map(tick => tick.textContent);
}
function labels(root) {
  return elements(root, "clip-times").flatMap(details => details.children[1].children)
    .map(line => line.textContent);
}
function assertClose(actual, expected) {
  assert.ok(Math.abs(actual - expected) < 1e-10, `${actual} != ${expected}`);
}

test("shared axis uses absolute placement and true short-clip width", () => {
  const root = page().draw({
    tracks: [
      track([color(3, { start: 0 }), color(3)]),
      track([{ type: "title", text: "short", start: 1.5, duration: 0.06 }], "titles", "text")
    ]
  });
  assert.deepEqual(axis(root), ["0s", "3s", "6s"]);
  const rows = elements(root, "track");
  assert.deepEqual(xywh(rows[0]), [["0%", "2px", "50%"], ["50%", "2px", "50%"]]);
  assert.equal(rows[1].children[0].style.left, "25%");
  assertClose(parseFloat(rows[1].children[0].style.width), 1);
  assert.match(html, /\.track\s*\{[^}]*position:\s*relative/);
  assert.match(html, /\.clip\s*\{[^}]*position:\s*absolute/);
  assert.doesNotMatch(html.match(/\.clip\s*\{[^}]*\}/)[0], /min-width|padding|border-left/);
  assert.match(labels(root)[2], /duration 0\.06s/);
});

test("explicit gaps, overlapping lanes, hard-duration crop, and off-axis clips", () => {
  const root = page().draw({
    duration: 10,
    tracks: [track([
      color(2, { start: 0 }),
      color(3, { start: 4, transition_out: { type: "xfade", duration: 0.4 } }),
      color(0.5, { start: 6.75 }), color(3, { start: 9 }),
      color(1, { start: 12 })
    ])]
  });
  assert.deepEqual(axis(root), ["0s", "5s", "10s"]);
  const row = elements(root, "track")[0];
  assert.deepEqual(xywh(row), [
    ["0%", "2px", "20%"], ["40%", "2px", "30%"],
    ["67.5%", "30px", "5%"], ["90%", "2px", "10%"]
  ]);
  assert.equal(row.style.height, "56px");
  assert.match(labels(root)[3], /9s to 12s.*clipped at project end/);
  assert.match(labels(root)[4], /12s to 13s.*outside project duration/);
});

test("clip defaults, xfade clamping, cut, zero transition and explicit start reset", () => {
  const timing = page().resolve({ tracks: [track([
    { type: "image", src: "still.png", transition_out: { type: "cut", duration: 1 } },
    color(0.05, { transition_out: {} }),
    color(1, { transition_out: { duration: 0 } }),
    color(2, { start: 0 }),
    color(1)
  ], "nominal", "overlay")] });
  const items = timing.tracks[0].items;
  assert.equal(items[0].duration, 3);
  assert.equal(items[1].start, 3);
  assertClose(items[2].start, 3.04);
  assertClose(items[2].end, 4.04);
  assert.equal(items[3].start, 0);
  // Implicit placement follows the previous item, not the greatest track end.
  assert.equal(items[4].start, 2);
  assertClose(timing.duration, 4.04);

  const defaultXfade = page().resolve({ tracks: [track([
    color(2, { transition_out: { type: "xfade" } }), color(1)
  ])] });
  assert.equal(defaultXfade.tracks[0].items[1].start, 1.5);

  const zeroOverlap = page().resolve({ tracks: [track([
    color(2, { transition_out: { duration: 0 } }), color(1)
  ])] });
  assert.equal(zeroOverlap.tracks[0].items[1].start, 2);
});

test("unknown media duration never masquerades as three seconds", () => {
  const recipe = { tracks: [track([
    { type: "video", src: "unprobed.mp4", start: 2 },
    { type: "image", src: "still.png" },
    color(2, { start: 7 })
  ])] };
  const browser = page();
  const root = browser.draw(recipe);
  assert.equal(axis(root), undefined);
  assert.equal(elements(root, "track").length, 0);
  assert.match(labels(root)[0], /2s to unknown.*needs media probe/);
  assert.match(labels(root)[1], /unknown to unknown.*duration 3s/);
  assert.match(labels(root)[2], /7s to 9s/);
  assert.equal(elements(root, "clip-times")[0].open, true);
  const hardDuration = browser.draw({ ...recipe, duration: 10 });
  assert.deepEqual(axis(hardDuration), ["0s", "5s", "10s"]);
  assert.deepEqual(xywh(elements(hardDuration, "track")[0]), [["70%", "2px", "20%"]]);
});

test("zero duration is invalid; a positive subframe recipe retains nominal scale", () => {
  const browser = page();
  const invalid = browser.draw({ tracks: [track([color(0)])] });
  assert.equal(axis(invalid), undefined);
  assert.match(labels(invalid)[0], /duration unresolved/);
  const short = browser.draw({ tracks: [track([color(0.0001)])] });
  assert.deepEqual(axis(short), ["0s", "0.00005s", "0.0001s"]);
  assert.deepEqual(xywh(elements(short, "track")[0]), [["0%", "2px", "100%"]]);
});

test("project text is displayed verbatim without creating markup", () => {
  const browser = page();
  const literal = '<img src=x onerror="alert(1)">';
  const root = browser.draw({
    tracks: [track([{ type: "title", text: literal, duration: 1 }], literal, "text")]
  });
  assert.equal(elements(root, "track-name")[0].textContent, literal + " · text");
  assert.ok(elements(root, "track")[0].children[0].children[0].textContent.startsWith(literal));
  assert.ok(labels(root)[0].startsWith(literal));
  assert.equal(axis(root)[2], "1s");
});

test("editing invalid JSON or shapes clears old timing and sketch, then recovers", () => {
  const browser = page();
  const valid = JSON.stringify({
    name: "valid", tracks: [track([color(2)])]
  });
  browser.edit(valid);
  browser.selectStill();
  browser.play();
  assert.equal(browser.state().pendingFrames, 1);
  assert.equal(browser.state().drewStill, true);

  for (const source of [
    "{", "null", "[]", "{}", '{"tracks":null}', '{"tracks":{}}',
    '{"tracks":[]}', '{"tracks":[null]}', '{"tracks":[{"clips":null}]}',
    '{"tracks":[{"clips":{}}]}', '{"tracks":[{"clips":[null]}]}'
  ]) {
    browser.edit(source);
    let state = browser.state();
    assert.equal(state.currentProject, null);
    assert.equal(state.root.children.length, 0);
    assert.match(state.status, /Project JSON not previewed:/);
    assert.equal(state.editorText, source);
    assert.equal(state.lastCanvasText, "Project not previewed");
    assert.equal(state.drewStill, false);
    assert.equal(state.hasStill, true);
    assert.equal(state.playDisabled, true);
    assert.ok(state.gradeDisabled.every(Boolean));
    assert.equal(state.pendingFrames, 0);
    browser.edit(valid);
    state = browser.state();
    assert.equal(state.currentProject, "valid");
    assert.deepEqual(axis(state.root), ["0s", "1s", "2s"]);
    assert.equal(state.status, "valid · 1 tracks");
    assert.equal(state.playDisabled, false);
    assert.ok(state.gradeDisabled.every(value => value === false));
    assert.equal(state.drewStill, true);
  }

  // Reverting the edited text without a change event still restores on blur.
  browser.type("{");
  assert.equal(browser.state().root.children.length, 0);
  browser.type(valid);
  browser.blur();
  assert.equal(browser.state().currentProject, "valid");
  browser.play();
  assert.equal(browser.state().pendingFrames, 1);
  browser.play();
  assert.equal(browser.state().pendingFrames, 0);
});

test("project file events clear pending/invalid previews and latest edit wins", async () => {
  const browser = page();
  const valid = JSON.stringify({ name: "first", tracks: [track([color(2)])] });
  await browser.load({ text: async () => valid });
  assert.equal(browser.state().currentProject, "first");

  let finishRead;
  const reading = browser.load({ text: () => new Promise(resolve => { finishRead = resolve; }) });
  assert.equal(browser.state().root.children.length, 0);
  assert.match(browser.state().status, /Reading project JSON/);
  const newest = JSON.stringify({ name: "newest", tracks: [track([color(6)])] });
  browser.edit(newest);
  finishRead(valid);
  await reading;
  assert.equal(browser.state().currentProject, "newest");
  assert.deepEqual(axis(browser.state().root), ["0s", "3s", "6s"]);

  await browser.load({ text: async () => '{"tracks":null}' });
  assert.equal(browser.state().currentProject, null);
  assert.equal(browser.state().root.children.length, 0);
  assert.match(browser.state().status, /Project JSON not previewed:/);
  await browser.load({ text: async () => { throw new Error("read failed"); } });
  assert.equal(browser.state().currentProject, null);
  assert.equal(browser.state().root.children.length, 0);
  assert.match(browser.state().status, /Could not read project JSON:.*read failed/);
  await browser.load({ text: async () => valid });
  assert.equal(browser.state().currentProject, "first");
  assert.equal(browser.state().playDisabled, false);
});

test("short incoming visual xfade and unprobed duration", () => {
  const browser = page();
  const first = color(3, { transition_out: { type: "xfade", duration: 1 } });
  const timing = browser.resolve({ tracks: [track([first, color(0.3)])] });
  assertClose(timing.tracks[0].items[1].start, 2.74);
  assertClose(timing.duration, 3.04);
  const unknown = browser.resolve({ tracks: [track([
    first, { type: "video", src: "unprobed.mp4" }, color(1, { start: 5 })
  ])] });
  assert.equal(unknown.tracks[0].items[1].start, null);
  assert.equal(unknown.tracks[0].items[2].start, 5);
  assert.equal(unknown.duration, null);
});

test("signed audio sync shifts placement without shifting nominal cursor", () => {
  const browser = page();
  const sound = (duration, offset) => ({ type: "audio", src: "probe.wav", duration, offset });
  const tracks = [track([sound(2, -1), sound(2, 2), sound(1, -10)], "mix", "audio")];
  const timing = browser.resolve({ tracks });
  assert.equal(timing.duration, 6);
  assert.deepEqual(timing.tracks[0].items.map(i => [i.nominalStart, i.start, i.end]),
    [[0, -1, 1], [2, 4, 6], [4, -6, -5]]);
  const root = browser.draw({ tracks, duration: 5 });
  assert.deepEqual(axis(root), ["0s", "2.5s", "5s"]);
  assert.deepEqual(xywh(elements(root, "track")[0]), [
    ["0%", "2px", "20%"], ["80%", "2px", "20%"]
  ]);
  assert.match(labels(root)[0], /-1s to 1s.*nominal start 0s.*audio sync offset -1s.*clipped at project start/);
  assert.match(labels(root)[1], /4s to 6s.*nominal start 2s.*audio sync offset 2s.*clipped at project end/);
  assert.match(labels(root)[2], /outside project start/);
  const nonAudio = browser.resolve({ tracks: [track([color(2, { offset: 10 })])] });
  assert.equal(nonAudio.tracks[0].items[0].start, 0);
  assert.equal(nonAudio.duration, 2);
});

test("native file controls and JSON editor have labels and visible focus styles", () => {
  assert.match(html, /<label class="file">Project JSON file <input id="projectFile" type="file"[^>]*><\/label>/);
  assert.match(html, /<label class="file">Still image <input id="imageFile" type="file"[^>]*><\/label>/);
  for (const id of ["projectFile", "imageFile"]) {
    const field = html.match(new RegExp('<input id="' + id + '"[^>]*>'))[0];
    assert.doesNotMatch(field, /\bhidden\b|tabindex="-1"/);
  }
  assert.match(html, /<label[^>]*for="jsonText"[^>]*>/);
  assert.match(html, /<textarea[^>]*aria-describedby="editorHelp"/);
  assert.match(html, /:focus-visible\s*\{[^}]*outline:/);
  assert.doesNotMatch(script, /parentElement\.addEventListener\("click"/);
});

test("valid grade ranges and shown values transfer explicitly without changing other recipe fields", () => {
  const browser = page();
  const recipe = {
    name: "grade-check",
    grade: { preset: "warm_film", exposure: 2.503, contrast: 0.2, saturation: 2.4,
      gamma: 0.2, vignette: 0.5, lut: "show.cube", grain: 0.08 },
    tracks: [track([{ type: "color", duration: 2, grade: { contrast: 0.9 } }])]
  };
  const input = JSON.stringify(recipe);
  browser.edit(input);
  let state = browser.state();
  assert.equal(state.currentProject, "grade-check");
  assert.deepEqual(state.grade, { exposure: 2.5, contrast: 0.2, saturation: 2.4, gamma: 0.2, vignette: 0.5 });
  assert.equal(state.gradeLabels.exposure, "2.50");
  assert.equal(state.gradeLabels.gamma, "0.20");
  assert.equal(state.applyGradeDisabled, false);
  browser.slider("gamma", 2.8);
  assert.equal(browser.state().editorText, input);
  browser.applySliders();
  state = browser.state();
  const next = JSON.parse(state.editorText);
  assert.deepEqual(next.tracks, recipe.tracks);
  assert.equal(next.grade.preset, "warm_film");
  assert.equal(next.grade.lut, "show.cube");
  assert.equal(next.grade.grain, 0.08);
  assert.deepEqual([next.grade.exposure, next.grade.gamma], [2.5, 2.8]);
  assert.match(state.status, /not saved/);
  browser.edit(JSON.stringify({ ...recipe, grade: { gamma: 0 } }));
  state = browser.state();
  assert.equal(state.currentProject, null);
  assert.equal(state.applyGradeDisabled, true);
  assert.match(state.status, /grade.gamma.*0.1.*3/);
  browser.edit(JSON.stringify({ ...recipe, grade: { preset: "clean_photo", exposure: null } }));
  assert.equal(browser.state().grade.exposure, 0.02);
});

test("still input failure removes old pixels, latest load wins and object URLs are released", () => {
  const browser = page();
  browser.edit(JSON.stringify({ name: "still-check", tracks: [track([color(1)])] }));
  const first = browser.loadStill("first.png");
  browser.finishStill(first, true);
  assert.equal(browser.state().drewStill, true);
  assert.match(browser.state().imageStatus, /first.png/);
  const pending = browser.loadStill("older.png");
  assert.equal(browser.state().drewStill, false);
  const newest = browser.loadStill("newest.png");
  browser.finishStill(newest, true);
  browser.finishStill(pending, false);
  assert.equal(browser.state().drewStill, true);
  assert.match(browser.state().imageStatus, /newest.png/);
  const corrupt = browser.loadStill("corrupt.png");
  browser.finishStill(corrupt, false);
  assert.equal(browser.state().hasStill, false);
  assert.equal(browser.state().drewStill, false);
  assert.match(browser.state().imageStatus, /Could not decode still: corrupt.png/);
  assert.equal(browser.state().revoked.length, 4);
});

function scalarGrade(values, g) {
  const data = Uint8ClampedArray.from(values);
  for (let i = 0; i < data.length; i += 4) {
    let r = data[i] / 255, gv = data[i + 1] / 255, b = data[i + 2] / 255;
    r = Math.pow(Math.min(1, Math.max(0, r + g.exposure * 0.15)), 1 / g.gamma);
    gv = Math.pow(Math.min(1, Math.max(0, gv + g.exposure * 0.15)), 1 / g.gamma);
    b = Math.pow(Math.min(1, Math.max(0, b + g.exposure * 0.15)), 1 / g.gamma);
    r = (r - 0.5) * g.contrast + 0.5;
    gv = (gv - 0.5) * g.contrast + 0.5;
    b = (b - 0.5) * g.contrast + 0.5;
    const y = 0.2126 * r + 0.7152 * gv + 0.0722 * b;
    data[i] = Math.min(255, Math.max(0, (y + (r - y) * g.saturation) * 255));
    data[i + 1] = Math.min(255, Math.max(0, (y + (gv - y) * g.saturation) * 255));
    data[i + 2] = Math.min(255, Math.max(0, (y + (b - y) * g.saturation) * 255));
  }
  return Array.from(data);
}

test("8-bit tone lookup preserves scalar RGBA results and bounds pow evaluations", () => {
  const browser = page();
  const fixture = [];
  for (let i = 0; i < 1024; i++) {
    fixture.push(i % 256, (i * 67) % 256, (i * 151 + 17) % 256, (i * 47) % 256);
  }
  for (const g of [
    { exposure: 0, contrast: 1, saturation: 1, gamma: 1, vignette: 0 },
    { exposure: -0.04, contrast: 1.14, saturation: 0.86, gamma: 0.96, vignette: 0.38 },
    { exposure: 3, contrast: 3, saturation: 3, gamma: 0.1, vignette: 0 },
    { exposure: -3, contrast: 0, saturation: 0, gamma: 3, vignette: 0 }
  ]) {
    const result = browser.gradePixels(fixture, g);
    assert.deepEqual(result.pixels, scalarGrade(fixture, g));
    assert.equal(result.powCalls, 256); // prior scalar path: 3072 for this fixture
  }
});
