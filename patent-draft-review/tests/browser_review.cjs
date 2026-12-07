const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert=require('node:assert/strict');
const {spawnSync}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');

const [report, directory, baseline]=process.argv.slice(2);
if (!report || !directory) throw new Error('用法：node tests/browser_review.cjs 报告.html 验收目录 [旧版.html]');
fs.mkdirSync(directory,{recursive:true});
const url=pathToFileURL(path.resolve(report)).href;
const results={widths:[],before:{},after:{}};

// Exercise a registered two-figure sheet with a detached header rule, captions and a footer.
async function checkSheetThumbnail(page){
  const [previewWidth,previewHeight,sourceWidth]=await page.evaluate(async()=>{
    const sheet=document.createElement('canvas');
    sheet.width=400;
    sheet.height=600;
    const ctx=sheet.getContext('2d');
    ctx.fillStyle='white';
    ctx.fillRect(0,0,400,600);
    ctx.fillStyle='black';
    for(const [x,y,w,h] of [[40,20,320,8],[40,33,320,1],[150,62,100,134],[190,207,20,8],
      [150,237,100,134],[190,383,20,8],[195,570,10,6]]) ctx.fillRect(x,y,w,h);
    const host=document.createElement('span'), img=document.createElement('img');
    host.append(img);
    img.src=sheet.toDataURL();
    img.dataset.sheet='true';
    img.dataset.figureCount='2';
    await img.decode();
    preparePreview(img);
    const crop=host.querySelector('canvas');
    return [crop.width,crop.height,img.naturalWidth];
  });
  assert.deepEqual([previewWidth,previewHeight,sourceWidth],[232,170,400],
    'remove the header rule, keep each caption with its drawing and preserve the original image');
}

async function measure(page){
  return page.evaluate(()=>{
    function visibleText(root){
      const walk=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
      let chars=0;
      for(let text=walk.nextNode();text;text=walk.nextNode()){
        const el=text.parentElement;
        if(!el.getClientRects().length || el.closest('[hidden],script,style,noscript,.skip') ||
          getComputedStyle(el).visibility!=='visible') continue;
        let visible=true;
        for(let fold=el.closest('details:not([open])');fold;fold=fold.parentElement.closest('details:not([open])')){
          if(!fold.querySelector(':scope > summary')?.contains(el)){visible=false;break;}
        }
        if(visible) chars += [...text.nodeValue.replace(/\s/gu,'')].length;
      }
      return chars;
    }
    const top=sel=>{
      const el=document.querySelector(sel);
      return el ? Math.round(el.getBoundingClientRect().top+scrollY) : null;
    };
    return {chars:visibleText(document.body),hero:Math.round(document.querySelector('.hero').getBoundingClientRect().height),
      mechanism:top('#mechanism'),priority:top('#priority-title'),firstTask:top('.task-card, .decision-queue tbody tr, .decision-queue li, .priority li'),
      issues:[...document.querySelectorAll('.issue[data-priority=high]')].map(el=>[el.id,visibleText(el)]),
      widths:[innerWidth,document.documentElement.scrollWidth]};
  });
}

async function ready(page, address) {
  await page.goto(address);
  await page.evaluate(async()=>{
    await document.fonts.ready;
    await Promise.all([...document.images].map(image=>image.decode()));
  });
}
const shot=(page,name)=>page.screenshot({path:path.join(directory,name+'.png')});

async function assertPrintIssueOrder(page, expanded){
  await page.locator('.issue-fold').evaluateAll((nodes,open)=>nodes.forEach(n=>n.open=open),expanded);
  await page.emulateMedia({media:'print'});
  const incorrectlyPlaced=await page.locator('.issue-fold').evaluateAll((folds,open)=>folds.flatMap(fold=>{
    const summary=fold.querySelector(':scope > summary');
    const line=summary.querySelector('.issue-line');
    const body=fold.querySelector('.issue-summary');
    const evidence=fold.querySelector('.issue-evidence');
    const bottom=summary.getBoundingClientRect().bottom;
    return fold.open===open && line.getBoundingClientRect().height>0 &&
      bottom<=body.getBoundingClientRect().top && bottom<=evidence.getBoundingClientRect().top &&
      getComputedStyle(line).position==='static'
      ? [] : [fold.closest('.issue').id];
  }),expanded);
  assert.deepEqual(incorrectlyPlaced,[],`printed summaries must precede evidence without markers (open=${expanded})`);
  const visibleMarkers=await page.locator('.print-expand > summary').evaluateAll(summaries=>
    summaries.filter(summary=>getComputedStyle(summary).listStyleType!=='none').length);
  assert.equal(visibleMarkers,0,'printed disclosures must not retain native markers');
  await page.emulateMedia({media:'screen'});
}
async function assertPrintPresentation(page) {
  const screenOnly = [
    '.mx-warning > a', '.drawing-lead-link', '.report-footer a', '.reference-list > li > a'
  ];
  for (const selector of screenOnly) {
    const candidates = page.locator(selector);
    assert.equal(await page.locator(selector + ':visible').count(), 0, 'screen link printed: ' + selector);
    assert.ok(await candidates.evaluateAll(links =>
      links.every(link => link.getClientRects().length === 0)), 'screen link occupies print space: ' + selector);
  }

  const coverage = await page.locator('#delivery .coverage-row').evaluateAll(rows => rows.map(row => {
    const style = getComputedStyle(row);
    const label = row.querySelector('.section-link');
    const chip = row.querySelector('.chip');
    const box = row.getBoundingClientRect();
    return {
      label: label.textContent.trim(),
      display: style.display,
      justify: style.justifyContent,
      align: style.alignItems,
      breakInside: style.breakInside,
      left: Math.round(box.left),
      top: box.top,
      bottom: box.bottom,
      separate: label.getBoundingClientRect().right <= chip.getBoundingClientRect().left
    };
  }));
  assert.ok(coverage.length > 0, 'print retains coverage rows');
  for (const [index, row] of coverage.entries()) {
    assert.ok(row.display === 'flex' && row.justify === 'space-between' && row.align === 'baseline' &&
      row.breakInside === 'avoid' && row.separate && row.bottom > row.top, JSON.stringify(row));
    assert.equal(row.left, coverage[0].left, 'coverage prints in one column');
    if (index) assert.ok(row.top >= coverage[index - 1].bottom, 'coverage rows do not overlap');
  }

  const names = {
    evidence: /^(?:\d+ 项权项特征逐条对照表|权项原文与支持对照)$/,
    'search-full': /^完整检索依据与逐特征对比$/,
    'search-log': /^检索记录及待补项目$/,
    'mechanism-details': /结构与工作原理|结构与原理|结构与工作步骤/,
    'claim-paths': /^权利要求路径与技术要点$/
  };
  for (const [id, name] of Object.entries(names)) {
    const summary = page.locator('#' + id + ' > summary');
    if (await summary.count()) assert.match((await summary.textContent()).trim(), name);
  }
}


async function testScalableMatrix(browser) {
  const repo = path.resolve(__dirname, '..');
  const input = JSON.parse(fs.readFileSync(path.join(repo, 'examples/template-input.json'), 'utf8'));
  const [high, low] = input.issues;
  low.claims = ["权 2"];
  const linked = Array.from({length: 25}, (_, index) => {
    const number = index + 1;
    const claim = "权 " + ((index % 22) + 1);
    const source = index === 0 ? high : low;
    return {...source, id: 'SIM-' + String(number).padStart(2, '0'),
      claims: [claim], title: '逐项复核矩阵测试意见 ' + number + '：完整标题须在预览中保留'};
  });
  const procedure = {...high, id: 'SIM-26', section: 'filing', status: 'pending', claims: []};
  if (procedure.decision) procedure.decision = {...procedure.decision, area: 'procedure', role: 'procedure'};
  input.issues.push(...linked, procedure);
  input.claim_index[1].subject = '托盘传感';
  for (let number = 3; number <= 22; number++) {
    input.claim_index.push({claim: '权 ' + number, kind: '从属权利要求，引用权 1',
      path: '1 → ' + number, claim_type: 'dependent', summary: '扩展测试使用很长的中文主题说明。'});
  }

  const scratch = fs.mkdtempSync(path.join(directory, 'matrix-'));
  const dataFile = path.join(scratch, 'input.json');
  const matrixFile = path.join(scratch, 'report.html');
  fs.writeFileSync(dataFile, JSON.stringify(input), 'utf8');
  const rendered = spawnSync(process.env.PYTHON || 'python',
    ['-X', 'utf8', path.join(repo, 'scripts/render_review.py'), dataFile, '--output', matrixFile], {encoding: 'utf8'});
  assert.equal(rendered.status, 0, rendered.error?.message || rendered.stderr);
  const matrixURL = pathToFileURL(path.resolve(matrixFile)).href;
  const page = await browser.newPage({viewport: {width: 1440, height: 900}, offline: true});
  try {
    await ready(page, matrixURL);
    const wrapper = page.locator('.mx-plotwrap');
    assert.equal(await wrapper.locator('tbody tr').count(), 22);
    assert.equal(await wrapper.locator('thead th').count(), 29);
    assert.equal(await wrapper.locator('thead th').filter({hasText: 'SIM-26'}).count(), 0);
    assert.ok(await page.locator('.mx-global a[href="#issue-SIM-26"]').isVisible());
    assert.ok(await page.locator('.mx-warning a[href="#issue-SIM-26"]').isVisible());
    assert.equal(await wrapper.locator('tbody tr:nth-child(2) .mx-subject').innerText(), '托盘传感');
    const scrolling = await wrapper.evaluate(el => {
      const label = el.querySelector('tbody th'), headers = [...el.querySelectorAll('thead th')].slice(1);
      const start = [label.getBoundingClientRect().left, headers[0].getBoundingClientRect().left];
      el.scrollLeft = el.scrollWidth;
      const end = [label.getBoundingClientRect().left, headers[0].getBoundingClientRect().left];
      return {scroll: el.scrollLeft, labelShift: Math.abs(start[0] - end[0]), headerShift: start[1] - end[1],
        sticky: getComputedStyle(label).position === 'sticky',
        nonoverlapping: headers.every((cell, index) => {
          const box = cell.getBoundingClientRect();
          return box.width >= 44 && (!index || headers[index - 1].getBoundingClientRect().right <= box.left + .5);
        })};
    });
    assert.ok(scrolling.scroll > 0 && scrolling.labelShift < 1 && scrolling.headerShift > 0
      && scrolling.sticky && scrolling.nonoverlapping, JSON.stringify(scrolling));
    const vertical = await wrapper.evaluate(el => {
      const header = el.querySelector('thead th');
      const top = header.getBoundingClientRect().top;
      el.scrollTop = el.scrollHeight;
      return {scroll: el.scrollTop, headerShift: Math.abs(top - header.getBoundingClientRect().top)};
    });
    assert.ok(vertical.scroll > 0 && vertical.headerShift < 1, JSON.stringify(vertical));
    await wrapper.evaluate(el => el.scrollTo(0, 0));
    const first = wrapper.locator('.mx-hit[href="#issue-SIM-01"]').first();
    const next = wrapper.locator('.mx-hit[href="#issue-SIM-02"]').first();
    const preview = page.locator('.mx-preview');
    await first.hover();
    assert.equal(await preview.innerText(), 'SIM-01 · 高优先级 · ' + linked[0].title);
    await next.focus();
    assert.equal(await preview.innerText(), 'SIM-02 · 低优先级 · ' + linked[1].title);
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => location.hash === '#issue-SIM-02' && document.querySelector('#issue-SIM-02 details').open);
    const heading = page.locator('#issue-SIM-02 .issue-fold > summary');
    const layout = await heading.evaluate(el => {
      const [number, title, priority] = [...el.children].map(child => child.getBoundingClientRect());
      return number.right <= title.left + 1 && title.right <= priority.left + 1 &&
        Math.abs(number.top - title.top) <= 2;
    });
    assert.ok(layout, 'issue number, title and priority align at the top');
    await ready(page, matrixURL);
    await shot(page, 'matrix-22x27-1440');
    for (const width of [768, 760, 390]) {
      await page.setViewportSize({width, height: 844});
      const documentWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      assert.ok(documentWidth <= width + 1, 'matrix document overflows at ' + width + ': ' + documentWidth);
      assert.ok(await wrapper.isVisible());
    }
    const mobile = await browser.newPage({viewport: {width: 390, height: 844}, offline: true, javaScriptEnabled: false});
    try {
      await ready(mobile, matrixURL);
      await mobile.locator('.mx-plot a[href="#issue-SIM-02"]').first().click();
      assert.equal(new URL(mobile.url()).hash, '#issue-SIM-02');
      await mobile.locator('#issue-SIM-02 .issue-fold > summary').click();
      assert.ok(await mobile.locator('#issue-SIM-02 .issue-summary').isVisible());
    } finally { await mobile.close(); }
  } finally { await page.close(); }
  results.matrix = {claims: 22, linkedOpinions: 27, globalOpinions: 1};
}


async function checkSourceReview(page) {
  const risk=page.locator('#priority-view-tab');
  const source=page.locator('#source-view-tab');
  const panel=page.locator('#source-view');
  assert.ok(await risk.isVisible());
  assert.equal(await risk.getAttribute('aria-selected'),'true');
  assert.ok(!(await panel.isVisible()));
  await risk.focus();
  await page.keyboard.press('ArrowRight');
  assert.equal(await source.getAttribute('aria-selected'),'true');
  assert.ok(await panel.isVisible());
  assert.ok(!(await page.locator('#priority-view').isVisible()));

  const sections=['abstract','claims','description','drawings','other'];
  const editorial=panel.locator('#source-editorial');
  if(await editorial.count()){
    assert.equal(await editorial.getAttribute('open'),null);
    assert.ok(!(await editorial.locator('.source-review-row').first().isVisible()));
    await editorial.locator('summary').click();
    assert.equal(await editorial.getAttribute('open'),'');
    assert.ok(await editorial.locator('.source-review-row').first().isVisible());
    await editorial.locator('summary').click();
  }
  const rows=await panel.locator('.source-review-row').evaluateAll(elements=>elements.map(row=>({
    id:row.dataset.sourceIssue, kind:row.dataset.sourceKind, order:Number(row.dataset.sourceOrder),
    suffix:row.dataset.sourceSuffix, editorial:Boolean(row.closest('#source-editorial'))
  })));
  const expected=[...rows].sort((a,b)=>Number(a.editorial)-Number(b.editorial)
    || sections.indexOf(a.kind)-sections.indexOf(b.kind) || a.order-b.order
    || a.suffix.localeCompare(b.suffix) || a.id.localeCompare(b.id));
  assert.deepEqual(rows,expected);
  const issueIds=await page.locator('#priority-view article.issue').evaluateAll(elements=>elements.map(row=>row.id.slice(6)));
  assert.deepEqual(rows.map(row=>row.id).sort(),issueIds.sort(),'same issue set, one row per issue');
  const width=await page.evaluate(()=>[window.innerWidth,document.documentElement.scrollWidth]);
  assert.ok(width[1]<=width[0]+1,'source view horizontal overflow');
  const link=panel.locator('.source-issue-link:visible').first();
  if(await link.count()){
    const target=await link.getAttribute('href');
    await link.click();
    await page.waitForFunction(hash=>location.hash===hash && !document.getElementById('priority-view').hidden,target);
    assert.ok(await page.locator(target).isVisible());
    await source.click();
    await panel.locator('a[href="'+target+'"]').click();
    assert.ok(await page.locator(target).isVisible(),'repeated navigation to the same fragment');
  }
  await risk.click();
  return {rows:rows.length, editorial:await editorial.count()};
}

async function checkWorksheet(page) {
  const launches = page.locator('#prior [data-worksheet]');
  const count = await launches.count();
  if (!count) {
    assert.equal(await page.locator('#check-dialog').count(), 0);
    return;
  }
  const dialog = page.locator('#check-dialog');
  const links = dialog.locator('[data-check-links] a');
  assert.equal(await dialog.isVisible(), false);
  for (const launch of (await launches.all()).slice(0, 2)) {
    await launch.click();
    assert.ok(await dialog.isVisible());
    assert.equal(await dialog.locator('[data-check-opt]').isChecked(), false);
    assert.equal(await links.count(), 0);
    assert.ok(await dialog.locator('[data-check-body]').innerText().then(text =>
      ['待查特征', '建议检索词', '已有对比文献'].every(part => text.includes(part))));
    assert.ok(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1 &&
      el.querySelector('.check-scroll').scrollWidth <= el.querySelector('.check-scroll').clientWidth + 1));
    const claim = (await dialog.locator('#check-title').innerText()).replace(/ 补检清单$/, '');
    const note = '接入智慧芽 MCP 可扩展本案的专利检索范围。补检' + claim +
      ' 时，审稿助手可在授权范围内自动检索智慧芽专利库，按待查特征列出相关文献及可核实的原文出处。';
    const explanation = dialog.locator('[data-check-body]').getByText(note, {exact: true});
    for (const include of [false, true]) {
      await dialog.locator('[data-check-opt]').setChecked(include);
      assert.ok(await explanation.isVisible());
      assert.equal(await links.count(), include ? 2 : 0);
      const downloadEvent = page.waitForEvent('download');
      await dialog.locator('[data-save-check]').click();
      const file = await downloadEvent;
      const saved = fs.readFileSync(await file.path(), 'utf8');
      assert.equal(saved.includes('https://app-u.jingsocial.com/surl/dcbC6k7e'), include);
      assert.equal(saved.includes('https://open.zhihuiya.com/devportal/guides/mcp-installation'), include);
      assert.ok(saved.includes(note));
      assert.ok(!saved.includes('积分申请为推广活动'));
      assert.ok(saved.includes(await dialog.locator('#check-title').innerText()));
      assert.doesNotMatch(saved, /<script|<button|<input/i);
    }
    await page.emulateMedia({media:'print'});
    assert.equal(await dialog.isVisible(), false);
    assert.equal(await launch.isVisible(), false);
    await page.emulateMedia({media:'screen'});
    await page.keyboard.press('Escape');
    assert.ok(await launch.evaluate(el => document.activeElement === el));
  }
}

(async()=>{
  const browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
  try {
    if(process.env.SOURCE_VIEW_ONLY==='1'){
      results.sourceReview={};
      for(const width of [1440,1100]){
        const page=await browser.newPage({viewport:{width,height:900},offline:true});
        const errors=[];
        page.on('pageerror',err=>errors.push(err.message));
        await ready(page,url);
        results.sourceReview[width]=await checkSourceReview(page);
        if(process.env.EXPECT_EDITORIAL) assert.equal(results.sourceReview[width].editorial,Number(process.env.EXPECT_EDITORIAL));
        assert.deepEqual(errors,[]);
        await page.locator('#source-view-tab').click();
        await shot(page,'source-review-'+width);
        await page.close();
      }
      results.browser=browser.version();
      fs.writeFileSync(path.join(directory,'browser-results.json'),JSON.stringify(results,null,2));
      console.log(JSON.stringify(results));
      return;
    }
    for (const width of [1440,1280,1100,960,780,768,760,640,560,521,520,390,320]){
      const page=await browser.newPage({viewport:{width,height:width===1440?900:844},offline:true});
      const errors=[];
      page.on('pageerror',err=>errors.push(err.message));
      page.on('console',msg=>{if(msg.type()==='error') errors.push(msg.text());});
      if(baseline && (width===1440 || width===390)){
        await ready(page,pathToFileURL(path.resolve(baseline)).href);
        results.before[width]=await measure(page);
        await shot(page,'before-'+width);
        for(const number of ["01","03"]){
          const card=page.locator("#issue-R-"+number);
          if(await card.count()){
            await card.evaluate(el=>el.scrollIntoView({block:'start'}));
            await shot(page,'before-r'+number+'-'+width);
            if(width===1440) await card.screenshot({path:path.join(directory,'before-card-r'+number+'.png')});
          }
        }
      }
      await ready(page,url);
      await page.mouse.move(0, 0);
      if ([1440, 390, 320].includes(width)) {
        await checkWorksheet(page);
        await ready(page,url);
      }
      if(width===1440 || width===1100){
        results.sourceReview ||= {};
        results.sourceReview[width]=await checkSourceReview(page);
        await ready(page,url);
      }
      const data=await measure(page);
      assert.ok(data.widths[1]<=width+1,'horizontal overflow at '+width);
      assert.ok(data.issues.every(([,n])=>n<=420),'high-card character cap');
      assert.equal(await page.locator('nav.navigation a').count(),5);
      assert.equal(await page.locator('#case-files[open], #sources[open]').count(),0);
      assert.equal(await page.locator('.issue-fold[open]').count(),data.issues.length ? 1 : 0);
      assert.deepEqual(await page.locator('nav.navigation a').evaluateAll(nodes=>nodes.map(a=>a.hash)),['#guide','#todo','#issues','#prior','#sources']);
      const gallery=page.locator('#drawing-pages');
      if(await gallery.count()){
        assert.equal(await gallery.evaluate(el=>el.tagName),'DETAILS');
        assert.equal(await gallery.getAttribute('open'),null);
        await page.locator('#sources > summary').click();
        await gallery.locator(':scope > summary').click();
        const sources=await gallery.locator('img').evaluateAll(nodes=>nodes.map(img=>img.getAttribute('src')));
        assert.equal(new Set(sources).size,sources.length);
        if(sources.length) assert.match(await gallery.locator(':scope > summary').innerText(),new RegExp(`（${sources.length} 页）`));
        await gallery.locator(':scope > summary').click();
        await page.locator('#sources > summary').click();
        await page.evaluate(()=>scrollTo(0,0));
      }
      assert.ok(await page.locator('article.issue').evaluateAll(cards=>cards.every(card=>
        card.querySelector('.issue-number') && card.querySelector('.issue-meta') && card.querySelector('summary .chip'))));
      if(data.mechanism!==null){
        assert.ok(data.mechanism<data.priority && await page.locator('#mechanism').isVisible());
      }
      const ids=await page.locator('[id]').evaluateAll(nodes=>nodes.map(x=>x.id));
      assert.equal(new Set(ids).size,ids.length,'duplicate IDs');
      assert.deepEqual(await page.locator('a[href^="#"]').evaluateAll(nodes=>nodes.map(x=>decodeURIComponent(x.hash.slice(1))).filter(id=>!document.getElementById(id))),[]);
      if(width===390){
        assert.ok(await page.locator(".navigation").evaluate(nav=>{
          const links=[...nav.querySelectorAll("a")];
          return links.every(a=>getComputedStyle(a).whiteSpace==="nowrap" &&
            Math.abs(a.getBoundingClientRect().top-links[0].getBoundingClientRect().top)<1);
        }),"mobile navigation remains one scrollable row");
      }
      if(width===1280) await checkSheetThumbnail(page);
      if (width===1280 || width===390) {
        const visual=await page.evaluate(()=>{
          const css=sel=>getComputedStyle(document.querySelector(sel));
          const frame=document.querySelector('.diagram-frame');
          const style=css('body'), guide=css('#guide'), h1=css('h1'), h2=css('#guide h2');
          return {font:style.fontFamily,weight:style.fontWeight,body:style.color,leading:parseFloat(style.lineHeight),
            title:parseFloat(h1.fontSize),spacing:parseFloat(h1.letterSpacing),section:parseFloat(h2.fontSize),
            stats:css('.report-totals dd').fontFamily, guide:[guide.paddingTop,guide.paddingLeft],
            top:css('main').paddingTop, rhythm:css('#todo').marginTop, outer:css('.mx-board').borderTopWidth,
            figure:frame && [frame.getBoundingClientRect().height,frame.closest('.mode-panel')!==null,getComputedStyle(frame).backgroundSize],
            gap:document.querySelector('#todo').getBoundingClientRect().top-document.querySelector('#guide').getBoundingClientRect().bottom};
        });
        assert.match(visual.font,/Noto Sans SC.*Microsoft YaHei/i);
        assert.equal(visual.weight,'420');
        assert.equal(visual.body,'rgb(32, 46, 43)');
        assert.ok(Math.abs(visual.leading-26.4)<.1);
        assert.equal(visual.title,width===390?36:51);
        assert.ok(Math.abs(visual.spacing-visual.title*.035)<.01);
        assert.equal(visual.section,width===390?23:29);
        assert.match(visual.stats,/Georgia/);
        assert.deepEqual(visual.guide,['24px','25px']);
        assert.equal(visual.top,'26px');
        assert.equal(visual.rhythm,'32px');
        assert.ok(Math.abs(visual.gap-32)<=1,'guide and tasks have one section gap');
        assert.equal(visual.outer,'0px');
        const icons=page.locator('.icon');
        assert.ok(await icons.count()>0);
        assert.ok(await icons.evaluateAll(nodes=>nodes.every(el=>
          el.tagName.toLowerCase()==='svg' && el.getAttribute('stroke-width')==='1.6' &&
          el.getAttribute('aria-hidden')==='true' && el.getAttribute('focusable')==='false')));
        const tableFrame=page.locator('.matbox');
        if(await tableFrame.count()) assert.deepEqual(await tableFrame.evaluate(el=>{
          const css=getComputedStyle(el);
          return [css.borderTopWidth,css.borderTopColor,css.borderRadius,css.backgroundColor];
        }),['1px','rgb(226, 232, 229)','9px','rgb(255, 255, 255)']);
        if(visual.figure){
          const [height,paired,grid]=visual.figure;
          assert.ok(paired ? height>=150 && height<=165 : height>=185);
          assert.deepEqual(grid.split(/,\s*/),['19px 19px','19px 19px']);
        }
        if(data.firstTask!==null){
          const tasks=page.locator('.task-card');
          assert.equal(await page.locator('#todo .sectitle > span').innerText(),(await tasks.count())+' 项高优先级');
          assert.ok(data.mechanism<data.priority && data.priority<data.firstTask);
          assert.ok(data.firstTask-data.priority<=84,'card follows its heading without a blank screen');
          const first=tasks.first();
          assert.deepEqual(await first.evaluate(el=>{
            const css=getComputedStyle(el), dot=getComputedStyle(el.querySelector('.code'),'::before');
            return [css.padding,css.borderRadius,dot.width,dot.height,dot.backgroundColor,
              getComputedStyle(el.querySelector('strong')).fontSize,getComputedStyle(el.querySelector('.task-note')).fontSize];
          }),['12px 16px 13px','8px','7px','7px','rgb(186, 105, 94)','16px','12px']);
          if(width===1280){
            await first.hover();
            assert.equal(await first.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(242, 246, 239)');
            await page.mouse.move(0,0);
          }
          await page.locator('nav a[href="#todo"]').click();
          const top=await tasks.first().evaluate(el=>el.getBoundingClientRect().top);
          const navBottom=await page.locator('nav.navigation').evaluate(el=>el.getBoundingClientRect().bottom);
          assert.ok(top>=navBottom-1 && top<240,'one click brings first task below sticky navigation');
          await ready(page,url);
        }
        const board=page.locator('#atlas-map');
        const all=board.locator('[data-rows="all"]'), linked=board.locator('[data-rows="linked"]');
        if(await all.count()){
          assert.equal(await board.locator('tr[data-linked=false]:visible').count(),0);
          const cell=board.locator('tbody tr:visible > :first-child').first();
          if(await cell.count()) assert.equal(await cell.evaluate(el=>getComputedStyle(el).padding),'10px 12px');
          await all.click();
          if(await cell.count()) assert.equal(await cell.evaluate(el=>getComputedStyle(el).padding),'5px 12px');
          assert.equal(await board.locator('tbody tr:visible').count(),await board.locator('tbody tr').count());
          await linked.click();
          assert.equal(await board.locator('tr[data-linked=false]:visible').count(),0);
        }
        const peer=page.locator('.issue-fold[open] .peer-layout').first();
        if(await peer.count()){
          const entries=peer.locator(':scope > details');
          assert.equal(await entries.count(),2);
          for(const entry of await entries.all()) await entry.locator(':scope > summary').click();
          assert.equal(await peer.locator(':scope > details[open]').count(),2);
          for(const entry of await entries.all()) await entry.locator(':scope > summary').click();
        }
        const image=page.locator('.guide-figure').first();
        if(await image.count()){
          await image.click();
          assert.ok(await page.locator('#lightbox[open] img').isVisible());
          await page.keyboard.press('Escape');
          assert.equal(await page.locator('#lightbox[open]').count(),0);
          assert.ok(await image.evaluate(el=>document.activeElement===el));
          await image.click();
          await page.locator('.photo-origin').click();
          await page.waitForFunction(()=>document.querySelector('#sources').open && !document.querySelector('#lightbox').open);
          await ready(page,url);
        }
        const summaries=page.locator('details > summary');
        assert.ok(await summaries.evaluateAll(nodes=>nodes.every(node=>
          getComputedStyle(node).listStyleType==='none' && node.querySelector(':scope > .icon-chevron'))));
        const compact=page.locator('#prior .search-unrun');
        if(await compact.count()){
          assert.equal(await page.locator('#prior .search-summary, #search-full > .record:not(#search-sources)').count(),0);
          assert.equal(await compact.locator('.search-status .chip').count(),2);
          assert.equal(await page.locator('#prior a[href^="http"]').count(),0);
          await page.emulateMedia({media:'print'});
          assert.ok(await compact.isVisible());
          await page.emulateMedia({media:'screen'});
        }
        if(await page.locator('.issue').count()<=1) assert.equal(await page.locator('.issue-controls').count(),0);
        const single=page.locator('.task-grid:has(> .task-card:only-child)');
        if(await single.count()){
          assert.ok(await single.evaluate(el=>Math.abs(el.clientWidth-el.firstElementChild.getBoundingClientRect().width)<1));
        }
        const record=page.locator('#prior a[href^="#search-"]').first();
        if(await record.count()){
          const id=(await record.getAttribute('href')).slice(1);
          await record.click();
          await page.waitForFunction(id=>document.getElementById(id).open,id);
          assert.ok(await page.locator('#'+id+' > summary').isVisible());
          await page.waitForFunction(()=>document.querySelector('nav [aria-current]')?.hash==='#prior');
          const matrices=page.locator('#'+id+' .feature-matrix');
          if(await matrices.count()){
            assert.ok(await matrices.evaluateAll(tables=>tables.every(table=>{
              const rows=[...table.tBodies[0].rows];
              return rows.length>0 && rows.every(row=>row.cells.length===table.tHead.rows[0].cells.length &&
                [...row.cells].every(cell=>cell.textContent.trim()));
            })));
            assert.ok(await matrices.evaluateAll(tables=>tables.every(table=>getComputedStyle(table.parentElement).overflowX==='auto')));
          }
          const note=await page.locator('#prior .answer').innerText();
          assert.doesNotMatch(note,/^本轮判断\s*(?:详见|参见)/);
        }
        const claim=page.locator('.mx-plot tbody tr:visible th a').first();
        if(await claim.count()){
          const id=(await claim.getAttribute('href')).slice(1);
          await claim.click();
          await page.waitForFunction(id=>{
            const target=document.getElementById(id);
            const arrived=target.matches('details') ? target.open && target.querySelector('summary') : target;
            return document.getElementById('sources').open && arrived?.classList?.contains('arrived');
          },id);
        }
        await ready(page,url);
      }
      results.widths.push(width);
      if(width===1440 || width===1280 || width===390){
        results.after[width]=data;
        await shot(page,'after-'+width);
        for(const number of ["01","03"]){
          const card=page.locator("#issue-R-"+number);
          if(await card.count()){
            await card.evaluate(el=>el.scrollIntoView({block:'start'}));
            await shot(page,'after-r'+number+'-'+width);
            if(width===1440) await card.screenshot({path:path.join(directory,'after-card-r'+number+'.png')});
          }
        }
        const target=await page.locator('.issue-evidence').first().getAttribute('id').catch(()=>null);
        if(target){
          await page.evaluate(id=>{location.hash=id},target);
          await page.waitForFunction(id=>document.getElementById(id).open,target);
        }
        if(await page.locator('button.issue-toggle:visible').count()){
          if (await page.locator('.issue-fold:not([open])').count()) await page.locator('.issue-toggle').click();
          assert.equal(await page.locator('.issue-fold:not([open])').count(),0);
          await page.locator('.issue-toggle').click();
          assert.equal(await page.locator('.issue-fold[open]').count(),0);
        }
        const available=page.locator('.priority-pills button:not(:disabled):not([data-priority-filter=""])');
        if(await available.count()){
          const btn=available.first();
          await btn.focus();
          await page.keyboard.press("Enter");
          assert.equal(await btn.getAttribute("aria-pressed"),"true");
          const hidden=page.locator('.priority-group[hidden] article.issue').first();
          if(await hidden.count()){
            await page.emulateMedia({media:"print"});
            assert.ok(await hidden.isVisible(),"filtered issues appear in print");
            await page.emulateMedia({media:"screen"});
            const id=await hidden.getAttribute("id");
            await page.evaluate(id=>{location.hash=id},id);
            await page.waitForFunction(id=>!document.getElementById(id).closest("[hidden]"),id);
          }
          await page.locator('.priority-pills button[data-priority-filter=""]').click();
          assert.equal(await page.locator(".priority-group[hidden]").count(),0);
        }
        const openBefore=await page.locator('details.print-expand').evaluateAll(nodes=>nodes.map(n=>n.open));
        await page.evaluate(()=>dispatchEvent(new Event('beforeprint')));
        assert.equal(await page.locator('details.print-expand:not([open])').count(),0);
        await page.evaluate(()=>dispatchEvent(new Event('afterprint')));
        assert.deepEqual(await page.locator('details.print-expand').evaluateAll(nodes=>nodes.map(n=>n.open)),openBefore);
      }
      assert.deepEqual(errors,[]);
      await page.close();
    }
    const ctx=await browser.newContext({javaScriptEnabled:false,viewport:{width:390,height:844},offline:true});
    const page=await ctx.newPage();
    if(results.after[390]){
      await ready(page,url+'#evidence-record-1');
      const row=page.locator('#evidence-record-1');
      if(await row.count()) assert.ok(await row.isVisible(),"native fragment reveals closed evidence without JS");
    }
    await ready(page,url);
    await assertPrintIssueOrder(page,false);
    for(const selector of ['#case-files','.issue-fold','.issue-evidence','.issue-edits','#evidence','details.record','#drawing-pages']){
      const panel=page.locator(selector).first();
      if(!await panel.count()) continue;
      // Reveal any ancestor fold through its own native summary.
      const ancestors=await panel.evaluate(el=>{
        const ids=[];
        for(let d=el.parentElement.closest('details:not([open])');d;d=d.parentElement.closest('details:not([open])')) ids.unshift(d.id);
        return ids;
      });
      for(const id of ancestors) await page.locator('#'+id+' > summary').click();
      if(!await panel.evaluate(el=>el.open)) await panel.locator(':scope > summary').click();
      assert.equal(await panel.getAttribute('open'),'');
    }
    if(await page.locator('#mechanism-figure').count()){
      const figure=page.locator('#mechanism-figure .guide-figure').first();
      const target=await figure.getAttribute('href');
      await figure.click();
      assert.equal(new URL(page.url()).hash,target);
      assert.ok(await page.locator(target+' img').isVisible());

    }
    assert.equal(await page.locator('.issue-controls:visible').count(),0);
    await ready(page,url);
    for(const summary of await page.locator('.issue-fold > summary').all()) await summary.click();
    await assertPrintIssueOrder(page,true);
    await ready(page,url);
    await page.emulateMedia({media:'print'});
    await assertPrintPresentation(page);
    await page.pdf({path:path.join(directory,'无JS打印.pdf'),format:'A4',printBackground:true});
    await testScalableMatrix(browser);
    results.browser=browser.version();
    fs.writeFileSync(path.join(directory,'browser-results.json'),JSON.stringify(results,null,2));
    console.log(JSON.stringify(results));
    await ctx.close();
  }finally{ await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
