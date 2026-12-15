async (page) => {
const ids = ['3257','3265','3230','3231','3232','3233','3235','3239','3240','3242','3243','3245'];
const HOME='https://uat.sentinel.unifo.in/sentinel-nexus/email?tab=prealerts';
const ensureList=async()=>{ if(!page.url().includes('/email')) { await page.goto(HOME); await page.waitForTimeout(3000);} await page.locator('input[placeholder="Search"]').waitFor({timeout:15000});
  const m=await page.locator('input[placeholder="Search"]').getAttribute('aria-label'); if(m!=='Search by ID'){ await page.locator('input[placeholder="Search"]').locator('xpath=preceding::button[1]').click(); await page.waitForTimeout(400); await page.locator('button').filter({hasText:/^ID$/}).last().click(); await page.waitForTimeout(400);} };
const search=async id=>{ await ensureList(); const inp=page.locator('input[placeholder="Search"]'); await inp.fill(id); await inp.press('Enter');
  let ok=false;
  for(let i=0;i<60;i++){ await page.waitForTimeout(700); ok=await page.evaluate(id=>{const ids=[...document.querySelectorAll('*')].filter(e=>e.children.length===0&&/^IPA\/3\d{3}\/2026-27$/.test(e.innerText||'')).map(e=>e.innerText); return ids.length>0&&ids.every(x=>x===id);}, id); if(ok) break; }
  if(!ok) return false;
  if(await page.locator('button[aria-label="View documents"]').count()) return true;
  await page.getByText(id,{exact:true}).first().click({timeout:10000});
  for(let i=0;i<25;i++){ await page.waitForTimeout(400); if(await page.locator('button[aria-label="View documents"]').count()){ await page.waitForTimeout(1500); return true; } } return false; };
const read=()=>page.evaluate(()=>{const out=[];document.querySelectorAll('input,textarea,select').forEach(el=>{if(el.type==='checkbox'||el.type==='hidden'||el.placeholder==='Search')return;let lab='';let p=el;for(let i=0;i<6&&p;i++){p=p.parentElement;const t=(p?.innerText||'').split('\n').map(s=>s.trim()).filter(Boolean);if(t.length){lab=t[0];break;}}const v=el.tagName==='SELECT'?el.options[el.selectedIndex]?.text:el.value;if(v&&v!=='Select option')out.push(lab+' = '+v);});
   const title=[...document.querySelectorAll('button')].map(b=>b.innerText.trim()).filter(x=>/\(.*\)$/.test(x)&&/^(Master|House|Consol)/.test(x)).join(' ; ');
   const t=document.body.innerText; const i=t.indexOf('Linked Documents'); const side=i<0?'':t.slice(i,i+800).split(/Unmatched Documents/)[0].replace(/\n+/g,' | ');
   return {title, side, fields: out}; });
const st=[];
for (const n of ids) {
  const id=`IPA/${n}/2026-27`;
  try{
    if(!(await search(id))){ st.push(n+':notfound'); continue; }
    const summary=await page.evaluate(()=>{const t=document.body.innerText; const i=t.indexOf('Shipment Details'); return t.slice(i, i+6000).replace(/\n+/g,' | ');});
    const nv=await page.locator('button[aria-label="View documents"]').count();
    const docs=[];
    for(let k=0;k<nv;k++){
      if(k>0) await search(id);
      await page.locator('button[aria-label="View documents"]').nth(k).click();
      await page.waitForTimeout(3500);
      docs.push(await read());
      await page.goBack(); await page.waitForTimeout(2500);
    }
    await page.evaluate(([n,v])=>{const d=JSON.parse(localStorage.getItem('__nxdump')||'{}'); d[n]=v; localStorage.setItem('__nxdump',JSON.stringify(d));}, [n,{summary,docs}]);
    st.push(n+':'+nv);
  }catch(e){ st.push(n+':ERR '+String(e).slice(0,100)); try{ await page.goto(HOME); await page.waitForTimeout(3000);}catch{} }
}
return st.join(', ');
}
