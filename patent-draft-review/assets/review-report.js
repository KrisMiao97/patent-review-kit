"use strict";

const byId = (id) => document.getElementById(id);
function hashTarget(hash) {
  try { return byId(decodeURIComponent(hash.slice(1))); } catch { return null; }
}
const evidenceRows = Array.from(document.querySelectorAll("tr[data-claim]"));
const evidenceFields = ["claim-filter", "visual-filter"].map(byId);
const sectionLinks = Array.from(document.querySelectorAll(".navigation a"));
const sectionTargets = sectionLinks.map((link) => byId(link.hash.slice(1)));
const navigation = document.querySelector(".navigation");
function railNavigation() {
  return getComputedStyle(navigation).getPropertyValue('--report-rail').trim() === '1';
}
function measureNavigation() {
  const previousHeight = parseFloat(document.documentElement.style.getPropertyValue("--nav-height"));
  const height = railNavigation() ? 0 : navigation.getBoundingClientRect().height;
  const target = hashTarget(location.hash);
  const aligned = target && Number.isFinite(previousHeight) &&
    Math.abs(target.getBoundingClientRect().top - previousHeight - 18) < 2;
  document.documentElement.style.setProperty("--nav-height", height + "px");
  if (aligned && height !== previousHeight) target.scrollIntoView({ block: "start" });
}
measureNavigation();
new ResizeObserver(measureNavigation).observe(navigation);
const preview = document.querySelector(".mx-preview");
if (preview) {
  const instruction = preview.textContent;
  let hovered = null;
  function showPreview(link) {
    preview.textContent = link?.dataset.preview || instruction;
  }
  for (const link of document.querySelectorAll(".mx-hit")) {
    link.addEventListener("mouseenter", () => { hovered = link; showPreview(link); });
    link.addEventListener("mouseleave", () => { hovered = null; showPreview(document.activeElement); });
    link.addEventListener("focus", () => showPreview(link));
    link.addEventListener("blur", () => showPreview(hovered));
  }
  preview.hidden = false;
}

const issueControls = document.querySelector(".issue-controls");
const priorityPills = [...document.querySelectorAll("[data-priority-filter]")];
const issueGroups = [...document.querySelectorAll(".priority-group")];
let activePriority = "";

const reviewTabs = [...document.querySelectorAll(".issue-view-switch [role=tab]")];
function selectReviewView(tab, focus = false) {
  for (const button of reviewTabs) {
    const selected = button === tab;
    button.setAttribute("aria-selected", String(selected));
    button.tabIndex = selected ? 0 : -1;
    byId(button.getAttribute("aria-controls")).hidden = !selected;
  }
  if (focus) tab.focus();
}
if (reviewTabs.length) {
  selectReviewView(reviewTabs[0]);
  reviewTabs[0].parentElement.hidden = false;
  reviewTabs.forEach((tab, index) => {
    tab.addEventListener("click", () => selectReviewView(tab));
    tab.addEventListener("keydown", event => {
      const target = {ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: reviewTabs.length - 1}[event.key];
      if (target === undefined) return;
      event.preventDefault();
      selectReviewView(reviewTabs[(target + reviewTabs.length) % reviewTabs.length], true);
    });
  });
}

function selectPriority(priority, announce = true) {
  activePriority = priority;
  let visible = 0;
  for (const group of issueGroups) {
    group.hidden = Boolean(priority && group.dataset.group !== priority);
    if (!group.hidden) visible += group.querySelectorAll("article.issue").length;
  }
  for (const button of priorityPills) {
    button.setAttribute("aria-pressed", String(button.dataset.priorityFilter === priority));
  }
  if (announce && issueControls) byId("issue-count").textContent = "显示 " + visible + " 条意见";
}

function filter(items, predicate, prefix, noun) {
  if (!items.length) return;
  let count = 0;
  for (const item of items) {
    item.hidden = !predicate(item);
    if (!item.hidden) count += 1;
  }
  byId(prefix + "-count").textContent = "显示 " + count + " / " + items.length + " " + noun;
  byId(prefix + "-empty").hidden = count > 0;
}

function updateEvidence() {
  const [claim, visual] = evidenceFields.map((field) => field.value);
  filter(evidenceRows, (row) => (!claim || row.dataset.claim === claim) &&
    (!visual || row.dataset.visual === visual), "evidence", "条记录");
}

function reset(fields, update) {
  for (const field of fields) field.value = "";
  update();
}

function revealIssue(hash) {
  measureNavigation();
  const target = hashTarget(hash);
  if (!target) return;
  const tab = reviewTabs.find(button => target.closest("#" + button.getAttribute("aria-controls")));
  if (tab) selectReviewView(tab);
  const issue = target.closest("article.issue");
  if (issue) {
    if (activePriority && issue.dataset.priority !== activePriority) selectPriority(issue.dataset.priority);
    const fold = issue.querySelector(':scope > .issue-fold');
    if (target === issue && fold) fold.open = true;
  }
  if (target.matches('tr[data-claim][hidden]')) reset(evidenceFields, updateEvidence);
  for (let panel = target.closest("details"); panel; panel = panel.parentElement.closest("details")) {
    panel.open = true;
  }
  const focus = target.tagName === "DETAILS" ? target.querySelector("summary") : target;
  if (!focus.hasAttribute("tabindex") && focus.tagName !== "SUMMARY") focus.tabIndex = -1;
  focus.focus({preventScroll:true});
  focus.scrollIntoView({block:"start",behavior:target.classList.contains("record") && !matchMedia("(prefers-reduced-motion: reduce)").matches ? "smooth" : "instant"});
  focus.classList.remove("arrived");
  requestAnimationFrame(() => focus.classList.add("arrived"));
}

function updateSection() {
  const navBox = navigation.getBoundingClientRect();
  const readingLine = (railNavigation() || navBox.top > 2 ? 0 : navBox.bottom) + 32;
  let current = 0;
  for (const [index, section] of sectionTargets.entries()) {
    if (section.getBoundingClientRect().top <= readingLine) current = index;
  }
  const last = sectionTargets.length - 1;
  if (window.scrollY > 0 && window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2 &&
      sectionTargets[last].getBoundingClientRect().top < window.innerHeight) {
    // A short document can hit the scroll limit before its requested heading reaches the top.
    const target = hashTarget(location.hash);
    const targetTop = target?.getBoundingClientRect().top;
    const requested = target ? sectionTargets.findIndex(section => section.contains(target)) : -1;
    current = requested >= 0 && targetTop >= navBox.bottom - 3 && targetTop < innerHeight ? requested : last;
  }
  for (const [index, link] of sectionLinks.entries()) {
    if (index === current) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
}

if (issueControls) {
  issueControls.hidden = false;
  for (const pill of priorityPills) {
    pill.addEventListener("click", () => selectPriority(pill.dataset.priorityFilter));
  }
  selectPriority("", false);
}
if (evidenceRows.length) {
  byId("evidence").querySelector(".toolbar").hidden = false;
  for (const field of evidenceFields) field.addEventListener("change", updateEvidence);
  byId("reset-evidence").addEventListener("click", () => reset(evidenceFields, updateEvidence));
}

document.addEventListener("click", (event) => {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  const link = event.target.closest("a");
  if (!link) return;
  if (link.getAttribute("href")?.startsWith("#") && link.hash === location.hash) revealIssue(link.hash);
});
const issueToggle = document.querySelector(".issue-toggle");
const issueFolds = Array.from(document.querySelectorAll(".issue-fold"));
if (issueToggle && issueFolds.length) {
  const allOpen = () => issueFolds.every(fold => fold.open);
  const refresh = () => {
    const open = allOpen();
    issueToggle.textContent = open ? "收起全部意见" : "展开全部意见";
    issueToggle.setAttribute("aria-pressed", String(open));
  };
  issueToggle.addEventListener("click", () => {
    const open = !allOpen();
    if (open && activePriority) selectPriority("");
    for (const fold of issueFolds) fold.open = open;
    refresh();
  });
  for (const fold of issueFolds) fold.addEventListener("toggle", refresh);
  refresh();
  issueToggle.hidden = false;
}
document.addEventListener("click", event => {
  const link = event.target.closest("a.source-issue-link");
  if (link && link.hash === location.hash && !event.ctrlKey && !event.metaKey &&
      !event.shiftKey && !event.altKey) {
    event.preventDefault();
    revealIssue(link.hash);
  }
});
window.addEventListener("hashchange", () => {
  revealIssue(location.hash);
  updateSection();
});
window.addEventListener("scroll", updateSection, { passive: true });
window.addEventListener("resize", () => { measureNavigation(); updateSection(); });
window.addEventListener("load", () => requestAnimationFrame(() => {
  revealIssue(location.hash);
  updateSection();
}));
updateEvidence();
revealIssue(location.hash);
updateSection();

let closedForPrint = null;
window.addEventListener("beforeprint", () => {
  if (closedForPrint !== null) return;
  closedForPrint = Array.from(document.querySelectorAll("details.print-expand:not([open])"));
  for (const panel of closedForPrint) panel.open = true;
});
window.addEventListener("afterprint", () => {
  for (const panel of closedForPrint || []) panel.open = false;
  closedForPrint = null;
});

const switches = document.querySelector(".mx-switch");
if (switches) {
  switches.hidden = false;
  const board = switches.closest(".mx-board");
  board.classList.add("only-linked");
  switches.addEventListener("click", event => {
    const selected = event.target.closest("button[data-rows]");
    if (!selected) return;
    board.classList.toggle("only-linked", selected.dataset.rows === "linked");
    for (const button of switches.querySelectorAll("button")) button.setAttribute("aria-pressed", String(button === selected));
  });
}

const photo = byId("lightbox");
let photoSource;
document.addEventListener("click", event => {
  const link = event.target.closest("a[data-photo]");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || typeof photo.showModal !== "function") return;
  const original = byId(link.dataset.photo)?.querySelector("img");
  if (!original) return;
  event.preventDefault();
  photoSource = link;
  photo.querySelector(".photo-origin").setAttribute("href",link.hash);
  byId("photo-title").textContent = original.alt;
  photo.querySelector(".photo-body").replaceChildren(original.cloneNode());
  photo.showModal();
  photo.querySelector(".photo-body").scrollTop = 0;
});
photo.querySelector(".photo-origin").addEventListener("click", event => {
  event.preventDefault();
  const hash = event.currentTarget.hash;
  photoSource = null;
  photo.close();
  if (location.hash === hash) revealIssue(hash);
  else location.hash = hash;
});
photo.querySelector("button").addEventListener("click", () => photo.close());
photo.addEventListener("click", event => { if (event.target === photo) photo.close(); });
photo.addEventListener("close", () => {
  photo.querySelector(".photo-body").replaceChildren();
  photoSource?.focus({preventScroll:true});
});

// The lightbox uses the registered full sheet. Trim margins only in the guide thumbnail.
function preparePreview(image) {
  const sample = document.createElement("canvas");
  const scale = Math.min(1, 1400 / Math.max(image.naturalWidth, image.naturalHeight));
  if (!scale || !Number.isFinite(scale)) return;
  sample.width = Math.max(1, Math.round(image.naturalWidth * scale));
  sample.height = Math.max(1, Math.round(image.naturalHeight * scale));
  const ctx = sample.getContext("2d", {willReadFrequently: true});
  if (!ctx) return;
  ctx.fillStyle = "white";
  ctx.fillRect(0, 0, sample.width, sample.height);
  ctx.drawImage(image, 0, 0, sample.width, sample.height);
  const {data} = ctx.getImageData(0, 0, sample.width, sample.height);
  // Locate separated ink bands. The source image and its accessibility label stay intact.
  const bands = [];
  for (let y = 0; y < sample.height; y++) {
    let left = sample.width, right = -1;
    for (let x = 0; x < sample.width; x++) {
      const i = 4 * (y * sample.width + x);
      if (Math.min(data[i], data[i + 1], data[i + 2]) > 218) continue;
      left = Math.min(left, x);
      right = x;
    }
    if (right < left) continue;
    const last = bands[bands.length - 1];
    if (last && y - last.bottom <= 3) {
      last.left = Math.min(left, last.left);
      last.right = Math.max(right, last.right);
      last.bottom = y;
    } else bands.push({left, right, top: y, bottom: y});
  }
  if (!bands.length) return;
  if (image.dataset.sheet === "true" && bands.length > 2) {
    const header = bands[0], footer = bands[bands.length - 1];
    if (header.bottom < sample.height * .10 && header.right - header.left > sample.width * .65) {
      bands.shift();
      // Some patent sheets separate the page heading from its thin horizontal rule.
      const rule = bands[0];
      if (bands.length > 2 && rule.bottom < sample.height * .10 &&
          rule.bottom - rule.top <= 2 && rule.top - header.bottom <= sample.height * .012 &&
          Math.abs(rule.left - header.left) < sample.width * .02 &&
          Math.abs(rule.right - header.right) < sample.width * .02) bands.shift();
    }
    if (footer.top > sample.height * .87 && footer.right - footer.left < sample.width * .08 &&
        footer.top - bands[bands.length - 2].bottom > sample.height * .08) bands.pop();
  }
  function bounds(items) {
    return {x: Math.min(...items.map(b => b.left)), y: items[0].top,
            right: Math.max(...items.map(b => b.right)), bottom: items[items.length - 1].bottom};
  }
  const whole = bounds(bands);
  let boxes = [whole];
  // A sheet with two registered figures may be arranged vertically. Reflow only across whitespace.
  if (image.dataset.figureCount === "2" && whole.bottom - whole.y > (whole.right - whole.x) * 1.4) {
    let split = 0, largest = 0, afterCaption = false;
    for (let i = 1; i < bands.length; i++) {
      const gap = bands[i].top - bands[i - 1].bottom;
      const fraction = (bands[i].top - whole.y) / (whole.bottom - whole.y);
      if (fraction <= .39 || fraction >= .62 || gap <= sample.height * .012) continue;
      const previous = bands[i - 1], next = bands[i], width = whole.right - whole.x;
      const caption = previous.right - previous.left < width * .18 && next.right - next.left > width * .45;
      if ((!afterCaption && caption) || (afterCaption === caption && gap > largest)) {
        split = i;
        largest = gap;
        afterCaption = caption;
      }
    }
    if (split && largest > sample.height * .012) boxes = [bounds(bands.slice(0,split)), bounds(bands.slice(split))];
  }
  const pad = 8;
  const crop = document.createElement("canvas");
  crop.width = boxes.reduce((w,box) => w + box.right - box.x + 1 + pad * 2, 0);
  crop.height = Math.max(...boxes.map(box => box.bottom - box.y + 1)) + pad * 2;
  const preview = crop.getContext("2d");
  if (!preview) return;
  let offset = pad;
  for (const box of boxes) {
    const width = box.right - box.x + 1, height = box.bottom - box.y + 1;
    preview.drawImage(sample, box.x, box.y, width, height, offset, (crop.height - height) / 2, width, height);
    offset += width + pad * 2;
  }
  crop.setAttribute("aria-hidden", "true");
  image.parentElement.append(crop);
}
for (const image of document.querySelectorAll(".guide-figure img")) {
  image.decode().then(() => preparePreview(image)).catch(() => {});
}

const checkDialog = byId("check-dialog");
if (checkDialog && typeof checkDialog.showModal === "function") {
  const body = checkDialog.querySelector("[data-check-body]");
  const title = byId("check-title");
  const opt = checkDialog.querySelector("[data-check-opt]");
  const links = checkDialog.querySelector("[data-check-links]");
  const status = checkDialog.querySelector('[role="status"]');
  let opener;

  function resources() {
    links.replaceChildren();
    if (opt.checked) links.append(byId("check-resources").content.cloneNode(true));
  }
  for (const button of document.querySelectorAll("[data-worksheet]")) {
    button.hidden = false;
    button.addEventListener("click", () => {
      const sheet = byId(button.dataset.worksheet);
      opener = button;
      title.textContent = sheet.dataset.claim + " 补检清单";
      body.replaceChildren(sheet.content.cloneNode(true));
      opt.checked = false;
      resources();
      status.textContent = "";
      checkDialog.showModal();
      checkDialog.querySelector(".check-scroll").scrollTop = 0;
      title.focus();
    });
  }
  opt.addEventListener("change", resources);
  checkDialog.querySelector("[data-close-check]").addEventListener("click", () => checkDialog.close());
  checkDialog.addEventListener("click", event => {
    if (event.target === checkDialog) {
      const box = checkDialog.getBoundingClientRect();
      if (event.clientX < box.left || event.clientX > box.right ||
          event.clientY < box.top || event.clientY > box.bottom) checkDialog.close();
    }
  });
  checkDialog.addEventListener("close", () => {
    body.replaceChildren();
    links.replaceChildren();
    opener?.focus({preventScroll: true});
  });
  body.addEventListener("click", async event => {
    if (!event.target.closest("[data-copy-terms]")) return;
    const fields = Array.from(body.querySelectorAll("[data-check-words]"));
    const text = fields.map(field => field.previousElementSibling.textContent + "　" + field.textContent).join("\n");
    try {
      await navigator.clipboard.writeText(text);
      status.textContent = "检索词已复制。";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(body.querySelector(".check-words"));
      const selection = getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent = "已选中检索词，可使用系统复制命令。";
    }
  });
  checkDialog.querySelector("[data-save-check]").addEventListener("click", () => {
    const name = title.textContent + " · " + checkDialog.querySelector("header small").textContent;
    const saved = document.implementation.createHTMLDocument(name);
    saved.documentElement.lang = "zh-CN";
    const charset = saved.createElement("meta");
    charset.setAttribute("charset", "utf-8");
    const viewport = saved.createElement("meta");
    viewport.name = "viewport";
    viewport.content = "width=device-width, initial-scale=1";
    const style = saved.createElement("style");
    style.textContent = "body{max-width:52rem;margin:2rem auto;padding:0 1.2rem;font:16px/1.65 system-ui,sans-serif;color:#24372e}h1{font-size:1.6rem}h4{font-size:1.05rem;margin-bottom:.4rem}a{color:#235e50}small{display:block;color:#53655c}ul{padding-left:1.4rem}li,dd{margin-bottom:.65rem}p,li,dd{overflow-wrap:anywhere}.check-code{font-family:monospace;font-weight:bold}.check-features li div{display:inline}dt{font-weight:bold}dd{margin-left:0}";
    saved.head.prepend(charset, viewport, style);
    const header = saved.createElement("h1");
    header.textContent = name;
    saved.body.append(header, body.cloneNode(true));
    saved.body.querySelectorAll("button").forEach(button => button.remove());
    if (opt.checked) saved.body.append(links.cloneNode(true));
    const blob = new Blob(["<!doctype html>\n", saved.documentElement.outerHTML], {type: "text/html;charset=utf-8"});
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_").slice(0, 120) + ".html";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    status.textContent = "已生成清单 HTML。";
  });
}
