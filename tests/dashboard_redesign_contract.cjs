"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {execFileSync} = require("node:child_process");

// Fields are rendered data cells, not typography, punctuation or chart labels.
// The same selectors and published generation are used on both revisions.
function measure() {
  const shown = el => {
    if (el.closest('[hidden], [inert], .book-detail[data-open="0"]')) return false;
    for (let p = el; p; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (s.display === "none" || s.visibility === "hidden") return false;
      if (p.matches('details:not([open])') && !p.querySelector('summary')?.contains(el)) return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const fields = [...document.querySelectorAll('.panel td, .panel .bd-kv, .panel .kpi-cell, .panel .risk-cell, .panel .lg-row, .panel .dh-job-row, .panel .hero-rail-cell')].filter(shown);
  const box = selector => {
    const r = document.querySelector(selector).getBoundingClientRect();
    return {x:r.x, y:r.y + scrollY, width:r.width, height:r.height};
  };
  const shapes = {
    numbers: '.hero-deck-pnl, .ht-total, .kpi-grid, .risk-grid, .calib-badge, #portfolio-legs',
    table: 'table, .lg-rows, #portfolio-history',
    series: '.chart-box, .wc-chart-box, .hero-spark, .spark-cell, .shadow-chart-box',
    comparison: '.bucket-row, .trig-row, .ext-row, .value-comparison, .expo-row',
    matrix: '.book-heat, #quant-table, .dm-board',
    timeline: '.plan-timeline, .trace-line, .catalysts-list, .dm-timeline',
    status: '.risk-alerts, .dh-board, .macro-row, .campaign-state, .matrix-status',
    segmented: '.mkt-seg, .dm-seg, .rc-meter, .trig-bar',
  };
  const formBoxes = Object.entries(shapes).flatMap(([shape, selector]) =>
    [...document.querySelectorAll(selector)].filter(shown).map(el => {
      const r = el.getBoundingClientRect();
      return {shape, top:r.top + scrollY, bottom:r.bottom + scrollY};
    }));
  const pages=[];
  for(let top=0;top<document.querySelector('.pager').getBoundingClientRect().bottom+scrollY;top+=900) {
    pages.push({top,forms:[...new Set(formBoxes.filter(r=>r.top<top+900&&r.bottom>top).map(r=>r.shape))]});
  }
  const leafText = [...document.querySelectorAll('.panel *')].filter(el=>!el.children.length&&el.textContent.trim()&&shown(el));
  return {height:document.documentElement.scrollHeight,overflow:document.documentElement.scrollWidth-innerWidth,
    fields:fields.length,firstFields:leafText.filter(el=>el.getBoundingClientRect().top<900).length,pages,
    first:Object.fromEntries(['#chart-equity','#portfolio-legs','#movers-scroll','#book-table thead'].map(s=>[s,box(s)])),
    rails:[...document.querySelectorAll('.section-layout')].map(el=>[...el.children].map(n=>{
      const r=n.getBoundingClientRect();return {x:r.x,width:r.width,height:r.height};
    }))};
}

module.exports = async function redesignContract(browser, base, helpers) {
  const {ROOT,stubLiveOrigin,waitForData,waitForTab}=helpers;
  const dir=process.env.GUIDE_ARTIFACTS;
  if(dir) fs.mkdirSync(dir,{recursive:true});
  const baseline=process.env.DASHBOARD_BASELINE || 'HEAD^1';
  const readBase=file=>execFileSync('git',['show',baseline+':'+file],{cwd:ROOT});
  const currentHtml=fs.readFileSync(path.join(ROOT,'site/index.html'),'utf8');
  const oldHtml=readBase('site/index.html').toString();
  const ids=html=>[...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);
  const currentIds=ids(currentHtml);
  assert.equal(new Set(currentIds).size,currentIds.length,'IDs stay unique');
  for(const id of ids(oldHtml)) assert(currentIds.includes(id),`removed field target ${id}`);
  const prose=html=>html.replace(/<!--[\s\S]*?-->|<script[\s\S]*?<\/script>/g,'')
    .split(/<[^>]*>/).map(t=>t.replace(/\s+/g,' ').trim()).filter(t=>/[\u4e00-\u9fff]/.test(t));
  const oldProse=new Set(prose(oldHtml));
  assert.deepEqual([...new Set(prose(currentHtml).filter(t=>!oldProse.has(t)))],['名称 · 股数 · 成本'],
    'only the column control may combine existing labels; no new explanatory prose');
  const results={};
  for(const width of [1280,1440,1600,390,768,1180]) {
    results[width]={};
    for(const phase of ['before','after']) {
      const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce'});
      await stubLiveOrigin(page);
      const html=phase==='before'?readBase('site/index.html').toString():fs.readFileSync(path.join(ROOT,'site/index.html'),'utf8');
      await page.route(base,r=>r.fulfill({contentType:'text/html',body:html.replace(/^---\nlayout: null\n---\n/,'')}));
      if(phase==='before') {
        for(const suffix of ['css/dashboard.css',...['core','hero','render','charts','ui'].map(s=>'js/dashboard.'+s+'.js')]) {
          const body=readBase('site/assets/'+suffix);
          await page.route('**/assets/'+suffix,r=>r.fulfill({body,contentType:suffix.endsWith('.css')?'text/css':'text/javascript'}));
        }
      }
      await page.goto(base,{waitUntil:'networkidle'});
      await waitForData(page); await waitForTab(page,'drill');
      await page.evaluate(async()=>{await document.fonts.ready;for(const p of document.querySelectorAll('.panel')){p.scrollIntoView();await new Promise(r=>setTimeout(r,60));}scrollTo(0,0);});
      await page.waitForTimeout(150);
      const m=await page.evaluate(measure);results[width][phase]=m;
      if(dir) {
        const stem=path.join(dir,`redesign-${phase}-${width}`);
        fs.writeFileSync(stem+'.json',JSON.stringify(m,null,2));
        await page.screenshot({path:stem+'.png',animations:'disabled'});
        await page.screenshot({path:stem+'-full.png',fullPage:true,animations:'disabled'});
      }
      if(phase==='after') {
        assert(m.overflow<=1,`${width}: document overflow ${m.overflow}`);
        assert(m.fields>=results[width].before.fields,`${width}: visible fields ${m.fields} < ${results[width].before.fields}`);
        if(width>760) for(const [main,side] of m.rails) {
          assert(side.x>=main.x+main.width,`${width}: missing two-column spine`);
          assert(main.height>0&&side.height>0,`${width}: empty rail`);
          if(width>=1280) assert(main.width/(main.width+side.width)>.62&&main.width/(main.width+side.width)<.66);
        }
        if(width===1440) {
          assert(m.height<=13000,`height ${m.height} > 13000`);
          assert(m.firstFields>results[width].before.firstFields*1.3,'first screen density');
          for(const [selector,r] of Object.entries(m.first)) assert(r.y+r.height<=900,`${selector} below first screen: ${r.y+r.height}`);
        }
        for(const tab of ['hero','drill','risk','market','plan','reflect']) {
          await page.evaluate(t=>{location.hash=t;},tab);
          await page.waitForTimeout(100);
          assert.equal(await page.locator('.tab-btn[aria-current="true"]').getAttribute('data-tab'),tab);
          await page.evaluate(t=>document.getElementById('panel-'+t).scrollIntoView(),tab);
          await page.waitForTimeout(100);
          assert.equal(await page.locator('.tab-btn[aria-current="true"]').getAttribute('data-tab'),tab);
        }
        await page.locator('#book-columns').uncheck();
        assert.equal(await page.locator('#book-table').getAttribute('data-columns'),'compact');
        await page.locator('#book-columns').check();
        const row=page.locator('.book-row').first();
        await row.press('Enter');assert.equal(await row.getAttribute('aria-expanded'),'true');
        const details=await row.locator('xpath=following-sibling::tr[1]').innerText();
        for(const label of ['成本价','仓位当日','单票硬闸']) assert(details.includes(label));
        await row.press('Space');assert.equal(await row.getAttribute('aria-expanded'),'false');
        await page.locator('[data-sort="ticker"] .sort-btn').click();
        assert.notEqual(await page.locator('[data-sort="ticker"]').getAttribute('aria-sort'),'none');
        let requests=0;page.on('request',r=>{if(r.url().includes('/assets/data/'))requests++;});
        await page.locator('.mkt-seg-btn[data-mkt="us"]').click();
        assert(await page.locator('.mkt-seg-btn[data-mkt="us"]').evaluate(el=>el.classList.contains('active')));
        assert.equal(requests,0,'market switch must use loaded data');
        await page.locator('#review-ledger summary').press('Enter');
        assert(await page.locator('#review-ledger').getAttribute('open')!==null);
        if(await page.locator('#movers-scroll .event-link').count()) assert(await page.locator('#movers-scroll .event-link').first().getAttribute('title'));
        await page.locator('#book-columns').focus();
        assert.notEqual(await page.locator('#book-columns').evaluate(el=>getComputedStyle(el).outlineStyle),'none');
      }
      await page.close();
    }
  }
  if(dir) fs.writeFileSync(path.join(dir,'redesign-summary.json'),JSON.stringify(results,null,2));
};
