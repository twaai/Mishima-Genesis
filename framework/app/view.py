PAGE = r"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mishima Genesis</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#111216;color:#f4f1ed;font:15px/1.55 system-ui}header,nav,.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}header{padding:22px 5%;border-bottom:1px solid #34353b;letter-spacing:3px;font-weight:800}header b{color:#ff5966}header small{margin-left:auto;color:#a5d5c2}main{display:grid;grid-template-columns:300px 1fr;gap:5%;max-width:1240px;margin:40px auto;padding:0 5%}aside{background:#1a1b20;border-radius:14px;padding:22px;height:fit-content}input,textarea,select,button{font:inherit;border-radius:8px;background:#101115;color:inherit;padding:11px;border:1px solid #393a40;max-width:100%}input,textarea,aside select{width:100%;margin:6px 0}button{cursor:pointer;background:#292a31;font-weight:600}button:hover{border-color:#ff5966}button.primary{background:#d82e46;color:white;border:none;padding:12px 20px}button:disabled{opacity:.45}h1{font-size:clamp(28px,4vw,44px);letter-spacing:-1.5px;line-height:1.15;margin:10px 0}h3{margin:20px 0 8px}small,label{color:#acafb9;font-size:13px}article{border-top:1px solid #383940;margin-top:20px;padding-top:16px;overflow-wrap:anywhere}article p{white-space:pre-wrap;color:#d6d7de}section{min-width:0}.row{justify-content:space-between;overflow-wrap:anywhere}#status{color:#ff9a9f;min-height:24px;margin-top:12px}#docs button{padding:2px 6px;font-size:12px}#docs span{max-width:70%}#q{font-size:17px;margin-top:22px}#file{font-size:12px} @media(max-width:760px){main{display:block;margin:16px auto}aside{margin-bottom:24px}}
</style>
<header><b>◢</b> MISHIMA GENESIS <small>● LOCAL</small></header>
<main><aside><label for="space">WORKSPACE</label><select id="space"></select>
<h3>Documents</h3><div id="docs"></div>
<input id="title" placeholder="Document title" aria-label="Title"><textarea rows="5" id="body" placeholder="Paste notes, one fact per line" aria-label="Notes"></textarea>
<input type="file" accept=".txt,.md" id="file"><nav><button id="save">Save</button><button id="sample">Use example</button></nav>
<small>Saving an existing title replaces it.</small></aside>
<section><small id="count"></small><h1>Ask your documents</h1>
<small>Evidence shows matching lines, not generated answers. Model mode sends the question and matching lines to your configured provider.</small>
<textarea id="q" rows="2" aria-label="Question" placeholder="What would you like to find?"></textarea>
<nav><select id="mode" aria-label="Mode"></select><button id="ask" class="primary">Ask →</button><button id="clear">Clear history</button></nav>
<div id="status" role="status"></div><div id="history"></div></section></main>
<script>
const el=id=>document.getElementById(id), text=(tag,value)=>{let n=document.createElement(tag);n.textContent=value;return n};
let provider='',active='';
function options(id,items,selected){el(id).replaceChildren(...items.map(x=>new Option(x,x)));if(items.includes(selected))el(id).value=selected}
async function send(action,extra={}){
const fields=document.querySelectorAll('button,textarea,input,select');fields.forEach(n=>n.disabled=true);
el('status').textContent='Working…';
try{
let space=el('space').value||undefined;
const res=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({space,action,...extra})});
const data=await res.json();if(!res.ok)throw Error(data.error||'Request failed');
provider=data.provider;options('space',data.spaces,space);active=el('space').value;options('mode',data.modes,el('mode').value);
el('count').textContent=active+'  /  '+data.docs.length+' documents';
el('docs').replaceChildren();
for(const title of data.docs){let line=document.createElement('p');line.className='row';let b=text('button','Remove');b.onclick=()=>confirm('Remove document? Saved answers remain.')&&send('remove',{title});line.append(text('span',title),b);el('docs').append(line)}
el('history').replaceChildren();
for(const [q,a,m] of data.history){let card=document.createElement('article');card.append(text('small',m),text('h3',q),text('p',a));el('history').append(card)}
if(action==='save'||action==='switch'){for(const id of ['title','body','file'])el(id).value=''}
if(action==='ask'||action==='switch')el('q').value='';
el('status').textContent=action==='save'?'Document saved.':'';
}catch(e){el('status').textContent=e.message;if(active)el('space').value=active}
finally{fields.forEach(n=>n.disabled=false)}
}
el('space').onchange=()=>send('switch');
el('file').onchange=async()=>{const f=el('file').files[0];if(f){el('title').value=f.name;el('body').value=await f.text()}};
el('sample').onclick=()=>{el('title').value='Example policy';el('body').value='Returns are accepted within 30 days.\nShipping takes 3 business days.';el('q').value='What is the policy for returns?'};
el('save').onclick=()=>send('save',{title:el('title').value,body:el('body').value});
el('ask').onclick=()=>{let mode=el('mode').value;if(mode!=='Model'||confirm('Send question and matching lines to '+provider+'?'))send('ask',{mode,q:el('q').value})};
el('clear').onclick=()=>confirm('Clear history in this workspace?')&&send('clear');
send('state');
</script></html>"""
