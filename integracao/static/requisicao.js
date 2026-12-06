import {visualizar} from './visualizador.js';
const $=id=>document.getElementById(id), form=$('form'), el=form.elements;
let ctx, current, busy=false;
const node=(tag,txt)=>{const e=document.createElement(tag);if(txt!=null)e.textContent=txt;return e};
function msg(s='',error=false){$('aviso').textContent=s;$('aviso').classList.toggle('erro',error)}
function dateLocal(x){return new Date(x+'Z').toLocaleString('pt-BR',{timeZone:'America/Sao_Paulo'})}
async function api(path,method='GET',body,headers={}){
 const file=body instanceof File;
 const r=await fetch('api/'+path,{method,headers:body&&!file?{'Content-Type':'application/json'}:headers,body:file?body:body?JSON.stringify(body):undefined,cache:'no-store'});
 let d=await r.json().catch(()=>({}));
 if(!r.ok){if(r.status===401){$('painel').hidden=true;$('login').hidden=false;current=null}
 throw Error(typeof d.detail==='string'?d.detail:Array.isArray(d.detail)?'Confira os campos da requisição.':'Operação indisponível.')}
 return d;
}
async function act(fn){if(busy)return;busy=true;msg();try{await fn()}catch(e){msg(e.message,true)}finally{busy=false}}
const option=(label,value)=>new Option(label,value);
function choices(input,values){input.replaceChildren(option('Selecione',''),...values.map(([v,t])=>option(t,v)))}
const specifics={
 ANATO:{'AP anterior':['Não informado','Não','Sim'],'Diagnóstico anterior':null,'Radioterapia / quimioterapia / cirurgia prévia':null},
 CITO:{'Método':['Não informado','Convencional','Em meio líquido'],'Pesquisa':{checks:['HPV de alto risco','HPV de baixo risco','Outro']},'DUM':'date','Gestação / puerpério / menopausa':{checks:['Gestante','Puérpera','Pós-menopausa']},'Citologia anterior':null,'Medicação / DIU':{checks:['Anticoncepcional','DIU','Hormonioterapia','Outra']},'Rádio / quimioterapia prévia':['Não informado','Não','Sim'],'Exame atual':{checks:['Corrimento','Sangramento','Outro']},'Macroscopia do colo':null}};
function jar(m={}){
 const line=node('div');line.className='frasco';if(m.seq)line.dataset.seq=m.seq;
 const label=node('label'),title=node('span'),input=node('input');title.className='jar-title';
 input.required=true;input.maxLength=500;input.placeholder='Descrição do órgão ou tecido';input.value=m.descricao||'';
 label.append(title,input);line.append(label);if(m.frasco)line.append(node('small','F'+m.frasco+(m.exame?' · '+m.exame:'')));
 const del=node('button','Remover');del.type='button';del.onclick=()=>{if($('frascos').children.length>1){line.remove();numberJars()}};
 line.append(del);$('frascos').append(line);numberJars();
}
function numberJars(){let n=Math.max(0,...(current?.frascos||[]).map(x=>x.seq));for(const line of $('frascos').children){
 line.querySelector('.jar-title').textContent='Frasco '+String(line.dataset.seq||++n).padStart(2,'0');
 line.querySelector('button').disabled=$('frascos').children.length<2}}
$('adicionar').onclick=()=>{jar();$('frascos').lastElementChild.querySelector('input').focus()};
function fields(vals={}){
 const t=el.tipo.value;$('pedido-titulo').textContent=t==='CITO'?'Citologia oncótica':'Solicitação de anatomopatológico';
 $('material-label').firstElementChild.textContent=t==='CITO'?'Descrição do material coletado':'Procedimento · órgão ou tecido';
 $('materiais-cito').hidden=t!=='CITO';
 for(const cb of $('materiais-cito').querySelectorAll('input'))cb.checked=(vals['Natureza do material']||'').split(' · ').includes(cb.value);
 const anato=t==='ANATO';$('materiais').hidden=!anato;$('material-label').hidden=anato;el.material.required=!anato;
 for(const input of $('frascos').querySelectorAll('input'))input.disabled=!anato;
 const box=$('especificos');box.replaceChildren();
 for(const [k,opts] of Object.entries(specifics[t]||{})){
 if(opts?.checks){
   const g=node('fieldset'),title=node('legend',k);g.className='opcoes';g.dataset.grupo=k;g.append(title);
   for(const x of opts.checks){const l=node('label',x),cb=node('input');cb.type='checkbox';cb.value=x;cb.checked=(vals[k]||'').split(' · ').includes(x);l.prepend(cb);g.append(l)}
   box.append(g);continue;
 }
 const label=node('label',k),v=node(Array.isArray(opts)?'select':'input');v.dataset.campo=k;
 if(Array.isArray(opts)){v.replaceChildren(...opts.map(x=>option(x,x)))}else{v.type=opts==='date'?'date':'text';v.maxLength=1000}
 if(vals[k])v.value=vals[k];label.append(v);box.append(label)}
}
el.tipo.onchange=()=>fields();
$('materiais-cito').onchange=()=>{const selected=[...$('materiais-cito').querySelectorAll(':checked')].map(cb=>cb.value);
 if(!el.material.value||el.material.value===el.material.dataset.sugerido){el.material.value=selected.join(' · ');el.material.dataset.sugerido=el.material.value}};
function openForm(row=null){
 fecharPerfil();
 current=row;form.reset();$('ficha').disabled=!!row?.travada;$('gravar').hidden=!!row?.travada;
 $('historico').hidden=true;$('folha').hidden=false;
 choices(el.tipo,ctx.tipos.map(x=>[x,x==='ANATO'?'Anatomopatológico':'Citologia oncótica']));
 choices(el.origem,ctx.origens.map(x=>[x.id,x.nome]));choices(el.procedencia,ctx.procedencias.map(x=>[x,x]));
 if(ctx.tipos.length===1)el.tipo.value=ctx.tipos[0];
 const today=new Date();el.data.value=new Intl.DateTimeFormat('sv-SE',{timeZone:'America/Sao_Paulo'}).format(today);
 if(row)for(const [k,v] of Object.entries(row.form)){if(el.namedItem(k))el.namedItem(k).value=v}
 $('frascos').replaceChildren();for(const m of (row?.frascos?.length?row.frascos:[{descricao:row?.form?.material}]))jar(m);
 fields(row?.form?.dados);
 $('numero').textContent=row?'Requisição nº '+(row.numero||row.id):'Nova requisição';
 $('estado').textContent=row?.travada?'Ficha bloqueada após a reserva. Você ainda pode anexar documentos.':row?.importado?'Recebida pelo laboratório. Alterações exigirão nova conferência.':'Preencha os campos da solicitação.';
 $('upload').hidden=!row;$('documentos').replaceChildren();
 for(const d of row?.documentos||[]){
 const line=node('div');line.className='linha';const info=node('div',d.titulo);info.append(node('small',[d.categoria,d.nome,d.autor].filter(Boolean).join(' · ')+' · '+dateLocal(d.criado)+' · '+d.situacao));
 const a=node('a','Visualizar');a.href='api/pedidos/'+row.id+'/anexos/'+d.id;a.target='_blank';a.rel='noopener';visualizar(a,d);line.append(info,a);$('documentos').append(line)}
}
let filtros=new URLSearchParams();
$('filtros').onsubmit=e=>{e.preventDefault();filtros=new URLSearchParams([...new FormData(e.target)].filter(([,v])=>v));act(()=>list())};
$('limpar').onclick=()=>{$('filtros').reset();filtros=new URLSearchParams();act(()=>list())};
async function list(before){
 fecharPerfil();
 $('folha').hidden=true;$('historico').hidden=false;const box=$('pedidos');if(!before)box.replaceChildren();
 const params=new URLSearchParams(filtros);if(before)params.set('antes',before);const rows=await api('pedidos'+(params.size?'?'+params:''));box.querySelector('.mais')?.remove();
 for(const r of rows){const line=node('div');line.className='linha';const info=node('div','R'+(r.numero||r.id)+' · '+r.nome);info.append(node('small',r.tipo+' · '+dateLocal(r.criado)+' · '+(r.materiais?.length?r.materiais.length+' material(is)':r.exame||(r.importado?'Recebida':'Aguardando recebimento'))));for(const m of r.materiais||[]){const small=node('small','Frasco '+m.seq+' · '+(m.exame||'Sem exame associado')+' · '+m.situacao+(m.saida?' · Saída '+m.saida.slice(0,10).split('-').reverse().join('/'):''));
 info.append(small)}const b=node('button','Abrir');b.onclick=()=>act(async()=>openForm(await api('pedidos/'+r.id)));line.append(info,b);box.append(line)}
 if(!before&&!rows.length)box.append(node('p','Nenhuma requisição disponível.'));
 if(rows.length===40){const b=node('button','Carregar mais');b.className='mais';b.onclick=()=>act(()=>list(rows.at(-1).id));box.append(b)}
}
async function start(){ctx=await api('contexto');$('conta').textContent=ctx.usuario;$('login').hidden=true;$('painel').hidden=false;$('nova').disabled=!(ctx.tipos.length&&ctx.origens.length&&ctx.procedencias.length);await list();if($('nova').disabled)msg('Solicite a liberação do tipo, da origem e da procedência para criar requisições.')}
$('entrar').onsubmit=e=>{e.preventDefault();act(async()=>{const f=e.target;try{await api('login','POST',{login:f.login.value,senha:f.senha.value})}finally{f.senha.value=''}await start()})};
$('sair').onclick=()=>act(async()=>{await api('sair','POST',{});location.reload()});$('nova').onclick=()=>openForm();$('lista').onclick=()=>act(()=>list());
form.onsubmit=e=>{e.preventDefault();act(async()=>{const data=Object.fromEntries(new FormData(form));data.origem=Number(data.origem);data.dados=Object.fromEntries([...$('especificos').querySelectorAll('[data-campo]')].map(x=>[x.dataset.campo,x.value]));for(const g of $('especificos').querySelectorAll('[data-grupo]'))data.dados[g.dataset.grupo]=[...g.querySelectorAll(':checked')].map(cb=>cb.value).join(' · ');
 if(data.tipo==='CITO')data.dados['Natureza do material']=[...$('materiais-cito').querySelectorAll(':checked')].map(cb=>cb.value).join(' · ');
 if(data.tipo==='ANATO'){data.frascos=[...$('frascos').children].map(line=>({seq:line.dataset.seq?Number(line.dataset.seq):null,descricao:line.querySelector('input').value.trim()}));data.material=data.frascos[0].descricao}
 data.versao=current?.versao||0;
 const row=await api(current?'pedidos/'+current.id:'pedidos',current?'PUT':'POST',data);openForm(row);msg('Requisição nº '+(row.numero||row.id)+' salva. Os documentos podem ser anexados abaixo.')})};
$('upload').onsubmit=e=>{e.preventDefault();act(async()=>{const f=e.target,key=current.id,file=f.arquivo.files[0];if(file.size>104857600)throw Error('Limite de 100 MiB por arquivo.');
 await api('pedidos/'+key+'/anexos','POST',file,{'X-Requisicao-Nome':encodeURIComponent(file.name),'X-Requisicao-Descricao':encodeURIComponent(f.descricao.value),'X-Requisicao-Tipo':encodeURIComponent(f.categoria.value)});f.reset();openForm(await api('pedidos/'+key));msg('Documento anexado.')})};
start().catch(e=>{if(e.message!=='Entre com sua conta do Laudo Online.')msg(e.message,true)});

function fecharPerfil(){$('perfil').hidden=true;$('perfil-senha').reset();$('perfil-seguranca').open=false}
$('meus-dados').onclick=()=>act(async()=>{
 const dados=await api('meus-dados');fecharPerfil();$('folha').hidden=true;$('historico').hidden=true;
 for(const k of ['nome','email','crm','telefone'])$('perfil-form').elements.namedItem(k).value=dados[k]||'';
 $('perfil').hidden=false;
});
$('perfil-form').onsubmit=e=>{e.preventDefault();act(async()=>{
 const saved=await api('meus-dados','PUT',Object.fromEntries(new FormData(e.target)));
 ctx.usuario=saved.nome;$('conta').textContent=saved.nome;msg('Dados atualizados.');
})};
$('perfil-senha').onsubmit=e=>{e.preventDefault();act(async()=>{
 const f=e.target,body=Object.fromEntries(new FormData(f));if(body.nova!==body.confirmacao)throw Error('A confirmação deve ser igual à nova senha.');
 await api('meus-dados/senha','POST',body);fecharPerfil();$('painel').hidden=true;$('login').hidden=false;current=null;ctx=null;
 msg('Senha alterada. Entre novamente com a nova senha.');$('entrar').elements.login.focus();
})};
