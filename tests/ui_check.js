// Drives web/app.js with a stub DOM and a fake API. Run: node tests/ui_check.js
const fs=require('fs'),vm=require('vm'),assert=require('assert');
process.chdir(__dirname+'/..');
const html=fs.readFileSync('web/index.html','utf8'), els={}, store={}, sent=[];
const mk=(id,type='')=>({id,type,value:'',dataset:{},h:{},setAttribute(){},addEventListener(t,f){this.h[t]=f}});
const get=id=>els[id]??=mk(id,(html.match(new RegExp(`id="${id}" type="(\\w+)"`))||[])[1]);
const preset=mk('p');preset.dataset.preset='launch';
const cto=mk('c');cto.dataset.mode='cto';
const answer=()=>({features:{realtime:false,search:true,region:'US'},requirements:{dau:777,req_per_user:9,peak_multiplier:2,read_write_ratio:3,p95_ms:250,uptime:99.8,mrr:1,budget_pct:10,mb_per_user_month:1,team_size:9,cloud:'gcp'},current:[],assumptions:['guess']});
const ctx={console,setTimeout:f=>f(),clearTimeout(){},navigator:{},localStorage:{getItem:()=>null,setItem:(k,v)=>store[k]=v},
 document:{getElementById:get,body:{dataset:{}},querySelectorAll:s=>s==='[data-preset]'?[preset]:s==='[data-mode]'?[cto]:[]},
 fetch:async(p,o)=>{sent.push([p,JSON.parse(o.body)]);if(p.includes('details'))return new Promise(r=>finish=()=>r({ok:true,json:async()=>plan}));if(p.includes('analyze')&&failing)return{ok:false,json:async()=>({detail:'no credentials'})};return{ok:true,json:async()=>p.includes('analyze')?answer():{design:{metrics:{peak_rps:1,peak_reads:1,peak_writes:1,storage_gb_year:1,budget:0},warnings:[],components:[],add:[],keep:[],remove:[],total_usd:1},prompt:'x',llm}}}};
let finish,failing=false,llm=true;const plan={summary:'the plan',data_model:[],api:[],phases:[],risks:[],suggestions:[]};
vm.runInNewContext(fs.readFileSync('web/app.js','utf8'),ctx);
const type=(id,v)=>{get(id).value=v;get('f').h.input({target:get(id)})}, tick=()=>new Promise(r=>setImmediate(r));
(async()=>{
 await tick(); type('mrr','5000'); get('realtime').checked=true; get('realtime').value='on'; get('f').h.input({target:get('realtime')});
 await get('analyze').h.click(); await tick();
 let q=sent.at(-1)[1]; assert.equal(q.requirements.mrr,5000); assert.equal(q.features.realtime,true); assert.equal(q.requirements.dau,777); assert.equal(q.requirements.uptime,99.8);
 type('description','a new description'); q=sent.at(-1)[1]; assert.equal(q.requirements.uptime,99.8);
 type('mrr',''); await get('analyze').h.click(); await tick(); assert.equal(sent.at(-1)[1].requirements.mrr,1);
 preset.h.click(); await get('analyze').h.click(); await tick(); q=sent.at(-1)[1]; assert.equal(q.requirements.dau,5000); assert.equal(q.requirements.p95_ms,250);
 // growth slider: previews other sizes without touching the user's numbers or prompt
 type('dau','2000'); type('mrr','1000'); await tick(); const saved=store.archie;
 get('growth').value='6'; get('growth').h.input(); await tick();
 q=sent.at(-1)[1]; assert.equal(q.requirements.dau,1e6); assert.equal(q.requirements.mrr,500000);
 assert.match(get('growthLabel').textContent,/^1,000,000/); assert.equal(store.archie,saved);
 get('growthReset').focus=get('growth').focus=()=>{}; get('growthReset').h.click();
 assert.match(get('growthLabel').textContent,/^2,000/); assert.equal(get('growthReset').hidden,true);
 // a plan is stale if the inputs changed while it was being written, and only then
 const state=()=>JSON.parse(store.archie);
 let w=get('plan').h.click(); await tick(); finish(); await w; assert.equal(state().details.summary,'the plan'); assert.equal(state().stale,false);
 w=get('plan').h.click(); await tick(); type('dau','900000'); finish(); await w; assert.equal(state().stale,true);
 // an empty box is missing, not zero, except MRR
 type('read_write_ratio',''); type('mrr',''); await tick(); q=sent.at(-1)[1]; assert.equal(q.requirements.read_write_ratio,null); assert.equal(q.requirements.mrr,0);
 type('read_write_ratio','10');
 assert.equal(get('status').textContent,''); assert.equal(get('analyzeStatus').textContent,'');
 // an error shows next to the button that caused it
 failing=true; await get('analyze').h.click(); assert.equal(get('analyzeStatus').textContent,'no credentials'); assert.equal(get('status').textContent,''); // with Claude off, the page hides its features and leaves CTO mode
 assert.equal(ctx.document.body.dataset.llm,true); cto.h.click(); await tick(); assert.equal(state().mode,'cto');
 llm=false; type('dau','500'); await tick(); assert.equal(ctx.document.body.dataset.llm,false); assert.equal(state().mode,'founder');
 console.log('UI checks passed');
})().catch(e=>{console.error(e);process.exit(1)});
