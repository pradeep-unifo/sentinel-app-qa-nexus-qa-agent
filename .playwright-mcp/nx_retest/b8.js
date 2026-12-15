async (page) => {
const ids = [['3308',0],['3308',1],['3308',2],['3314',0],['3314',1],['3231',0],['3231',1],['3315',0]];
const HOME='https://uat.sentinel.unifo.in/sentinel-nexus/email?tab=prealerts';
const ensureList=async()=>{ if(!page.url().includes('/email')) { await page.goto(HOME); await page.waitForTimeout(3000);} await page.locator('input[placeholder="Search"]').waitFor({timeout:15000});
  const m=await page.locator('input[placeholder="Search"]').getAttribute('aria-label'); if(m!=='Search by ID'){ await page.locator('input[placeholder="Search"]').locator('xpath=preceding::button[1]').click(); await page.waitForTimeout(400); await page.locator('button').filter({hasText:/^ID$/}).last().click(); await page.waitForTimeout(400);} };
const search=async id=>{ await ensureList(); const inp=page.locator('input[placeholder="Search"]'); await inp.fill(id); await inp.press('Enter');
  let ok=false;
  for(let i=0;i<30;i++){ await page.waitForTimeout(500); ok=await page.evaluate(id=>{const ids=[...document.querySelectorAll('*')].filter(e=>e.children.length===0&&/^IPA\/3\d{3}\/2026-27$/.test(e.innerText||'')).map(e=>e.innerText); return ids.length>0&&ids.every(x=>x===id);}, id); if(ok) break; }
  if(!ok) return false;
  if(await page.locator('button[aria-label="View documents"]').count()) return true;
  await page.getByText(id,{exact:true}).first().click({timeout:10000});
  for(let i=0;i<25;i++){ await page.waitForTimeout(400); if(await page.locator('button[aria-label="View documents"]').count()){ await page.waitForTimeout(1500); return true; } } return false; };
const read=()=>page.evaluate(()=>{const out=[];document.querySelectorAll('input,textarea,select').forEach(el=>{if(el.type==='checkbox'||el.type==='hidden'||el.placeholder==='Search')return;let lab='';let p=el;for(let i=0;i<6&&p;i++){p=p.parentElement;const t=(p?.innerText||'').split('\n').map(s=>s.trim()).filter(Boolean);if(t.length){lab=t[0];break;}}const v=el.tagName==='SELECT'?el.options[el.selectedIndex]?.text:el.value;if(v&&v!=='Select option')out.push(lab+' = '+v);});
   const title=[...document.querySelectorAll('button')].map(b=>b.innerText.trim()).filter(x=>/\(.*\)$/.test(x)&&/^(Master|House|Consol)/.test(x)).join(' ; ');
   const t=document.body.innerText; const i=t.indexOf('Linked Documents'); const side=i<0?'':t.slice(i,i+800).split(/Unmatched Documents/)[0].replace(/\n+/g,' | ');
   return {title, side, fields: out}; });
const st=[];
for (const [n,k] of ids) {
  const id=`IPA/${n}/2026-27`;
  try{
    if(!(await search(id))){ st.push(n+':notfound'); continue; }
    await page.locator('button[aria-label="View documents"]').nth(k).click();
    for(let i=0;i<30;i++){ await page.waitForTimeout(700); const c=await page.evaluate(()=>[...document.querySelectorAll('input,textarea')].filter(e=>e.value&&e.placeholder!=='Search').length); if(c>5) break; }
    await page.waitForTimeout(1500);
    const doc=await page.evaluate(()=>{ const t=document.body.textContent; const i=t.search(/Linked Documents/i); const j=t.search(/Unmatched Documents/i); const title=[...document.querySelectorAll('button')].map(b=>b.innerText.trim()).filter(x=>/\(.*\)$/.test(x)&&/^(Master|House)/i.test(x)).join(';'); const btns=[...document.querySelectorAll('button')].map(b=>b.getAttribute('aria-label')||'').filter(a=>/page \d+$/i.test(a)); return {title, side: i<0?'':t.slice(i, j>i? j : i+600), pages: btns}; });
    st.push(n+'#'+k+':'+doc.title+' :: '+doc.pages.join(','));
    await page.goBack(); await page.waitForTimeout(2500);
  }catch(e){ st.push(n+':ERR '+String(e).slice(0,100)); try{ await page.goto(HOME); await page.waitForTimeout(3000);}catch{} }
}
return st.join(', ');
}
