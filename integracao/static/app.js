const $ = id => document.getElementById(id);
const service = '/api/integracoes/salutem/';
const state = {context: null, remote: false, page: 1, next: false, rows: [], selected: new Set(), generation: 0, saving: false};
const dom = (tag, value, cls) => {
  const el = document.createElement(tag);
  if (value != null) el.textContent = value;
  if (cls) el.className = cls;
  return el;
};
function say(message = '', error = false) {
  const box = $('dialogo').open ? $('erro-dialogo') : $('mensagem');
  box.textContent = message;
  box.classList.toggle('erro', error);
}
const day = value => value ? String(value).slice(0, 10).split('-').reverse().join('/') : '—';
const source = () => Number($('origem').value);
const unit = () => Number($('unidade').value);
const originState = () => state.context?.origens.find(o => o.id === source())?.situacao;
const permission = name => Boolean(state.context?.permissoes[name]) && originState() === 'salutem';
const statusNames = {inativa:'inativa', outro:'outro sistema', historica:'histórico', indefinida:'sistema a identificar'};
const readOnlyNotes = {
  inativa: 'Origem inativa. Os pedidos já importados estão disponíveis para consulta.',
  historica: 'Esta origem tem pedidos importados, mas não tem cadastro de conexão no EXAMES2026.',
  indefinida: 'Confira o sistema desta origem em t_config_integracoes para habilitar a importação do Salutem.'
};
const preferenceMedia = window.matchMedia('(prefers-color-scheme: dark)');
function applyAppearance() {
  const stored = localStorage.getItem('iap-theme');
  const theme = ['light','dark','system'].includes(stored) ? stored : 'system';
  const density = localStorage.getItem('iap-density') === 'compact' ? 'compact' : 'comfortable';
  document.documentElement.dataset.tema = theme === 'system' ? (preferenceMedia.matches ? 'dark' : 'light') : theme;
  document.documentElement.dataset.densidade = density;
  $('tema').value = theme; $('densidade').value = density;
}
for (const [id, key] of [['tema','iap-theme'],['densidade','iap-density']]) {
  $(id).onchange = () => { localStorage.setItem(key, $(id).value); applyAppearance(); };
}
preferenceMedia.addEventListener('change',applyAppearance);
window.addEventListener('storage',applyAppearance);
applyAppearance();

function loginScreen() {
  if ($('dialogo').open) $('dialogo').close();
  state.generation++;
  state.context = null;
  state.rows = [];
  state.selected.clear();
  $('linhas').replaceChildren();
  $('conteudo').replaceChildren();
  $('usuario').textContent = '';
  document.body.classList.remove('signed-in');
  $('app').hidden = true;
  $('sair').hidden = true;
  $('login').hidden = false;
}
async function api(url, method = 'GET', payload, official = false) {
  const headers = {};
  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json';
    if (official) headers['X-CSRF-TOKEN'] = (await api('/api/auth/csrf')).token;
  }
  const r = await fetch(url, {method, headers, credentials: 'same-origin', cache: 'no-store',
    body: payload == null ? undefined : JSON.stringify(payload)});
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) loginScreen();
  if (!r.ok) {
    const detail = data.message || data.detail || data.title;
    throw new Error(typeof detail === 'string' ? detail : r.status === 401 ? 'Confira seu login e sua senha.' : 'Não foi possível concluir a operação (' + r.status + ').');
  }
  return data;
}
function options(el, list, placeholder, chosen) {
  el.replaceChildren(new Option(placeholder, ''), ...list.map(o => new Option(o.nome || String(o.id), o.id)));
  if (chosen != null && list.some(o => String(o.id) === String(chosen))) el.value = String(chosen);
}
async function start() {
  const me = await api('/api/auth/me');
  if (!me.authenticated || me.mustChangePassword) {
    loginScreen();
    $('troca').hidden = !me.mustChangePassword;
    if (me.mustChangePassword) say('Seu usuário precisa trocar a senha no IAP Web.');
    return;
  }
  state.context = await api('api/contexto');
  $('login').hidden = true;
  document.body.classList.add('signed-in');
  $('app').hidden = false;
  $('sair').hidden = false;
  $('usuario').textContent = me.name || state.context.usuario;
  options($('unidade'), state.context.unidades, 'Selecione a unidade', sessionStorage.getItem('integracao-unidade'));
  const catalog = state.context.origens;
  const origins = catalog.map(o => ({...o, nome: statusNames[o.situacao] ? o.nome+' ('+statusNames[o.situacao]+')' : o.nome}));
  options($('origem'), origins, catalog.length ? 'Selecione a origem' : 'Nenhuma origem encontrada', sessionStorage.getItem('integracao-origem'));
  for (const opt of $('origem').options) {
    opt.disabled = catalog.some(o => o.id === Number(opt.value) && o.situacao === 'outro');
  }
  if ($('origem').selectedOptions[0]?.disabled) $('origem').value = '';
  const available = catalog.filter(o => o.situacao !== 'outro');
  if (!$('origem').value && available.length === 1) $('origem').value = String(available[0].id);
  options($('tipo'), state.context.tipos, 'Selecione o tipo', 3);
  $('origem').disabled = $('unidade').value === '';
  await load();
}
function button(label, fn, cls) {
  const b = dom('button', label, cls); b.type = 'button';
  b.onclick = () => action(fn);
  return b;
}
async function action(fn) {
  if (state.saving) return;
  state.saving = true;
  const current = document.activeElement;
  const blocking = ['unidade','origem','local','externo','buscar','status','inicio','fim','lote','anterior','proxima','fechar'];
  for (const id of blocking) $(id).disabled = true;
  try { say(); await fn(); }
  catch (e) { say(e.message, true); }
  finally {
    state.saving = false;
    for (const id of blocking) $(id).disabled = false;
    $('origem').disabled = !$('unidade').value;
    controls();
    if (current?.isConnected && !current.hidden) current.focus();
  }
}
function controls() {
  $('origem').disabled = !$('unidade').value || !state.context?.origens.length;
  $('externo').disabled = !source() || !$('unidade').value || originState() !== 'salutem';
  const count = state.selected.size;
  $('selecao').textContent = count ? count + (count === 1 ? ' pedido selecionado' : ' pedidos selecionados') : 'Nenhum pedido selecionado';
  const chosen=state.rows.filter(r=>state.selected.has(r.item));
  $('etiquetas').hidden=state.remote;
  $('etiquetas').disabled=!permission('operar') || !count || chosen.some(r=>!r.exame);
  $('lote').disabled = !permission('operar') || !count || (!state.remote && (!$('tipo').value || chosen.some(r=>r.exame)));
  $('anterior').disabled = state.page <= 1;
  $('proxima').disabled = !state.next;
  const eligible = [...$('linhas').querySelectorAll('input:enabled')];
  $('todos').disabled = !eligible.length;
  $('todos').checked = eligible.length > 0 && eligible.every(x => x.checked);
  $('todos').indeterminate = count > 0 && !$('todos').checked;
}
async function load(page = 1) {
  if (originState() !== 'salutem') state.remote = false;
  const catalog = state.context?.origens || [];
  const note = !catalog.length ? 'EXAMES2026 não retornou cadastros em t_config_integracoes nem origens com pedidos AME importados.'
    : catalog.every(o => o.situacao === 'outro') ? 'As origens cadastradas pertencem a outros sistemas. Confira o cadastro do Salutem em EXAMES2026.'
    : readOnlyNotes[originState()] || '';
  $('aviso-origem').textContent = note;
  $('aviso-origem').hidden = !note;
  const generation = ++state.generation;
  state.page = page; state.rows = []; state.next = false; state.selected.clear();
  $('linhas').replaceChildren(); $('pagina').textContent = '';
  $('tipo-label').hidden = state.remote;
  $('filtros').hidden = state.remote;
  $('lote').textContent = state.remote ? 'Importar selecionados' : 'Reservar selecionados';
  $('local').setAttribute('aria-pressed', String(!state.remote));
  $('externo').setAttribute('aria-pressed', String(state.remote));
  controls();
  $('vazio').hidden=false;
  if (!source() || !$('unidade').value) {
    $('vazio').textContent = 'Selecione a unidade de trabalho e a origem dos pedidos.'; return;
  }
  $('vazio').textContent = 'Carregando pedidos…';
  const p = new URLSearchParams({busca:$('busca').value.trim(), pagina:page});
  let url;
  if (state.remote) {
    p.set('integracaoId',source()); p.set('somenteNovos','true'); url = service+'pedidos';
  } else {
    p.set('origem',source()); p.set('status',$('status').value);
    for (const id of ['inicio','fim']) if ($(id).value) p.set(id,$(id).value);
    url = 'api/pedidos';
  }
  let data;
  try { data = await api(url+'?'+p); }
  catch (e) {
    if (generation === state.generation) { $('vazio').textContent='Consulta indisponível.'; throw e; }
    return;
  }
  if (generation !== state.generation) return;
  state.rows = state.remote ? data.items.map(row => {
    const a = Object.fromEntries(Object.entries(row).map(([k,v])=>[k.toLowerCase(),v]));
    return {item:String(a.id_item_pedido || ''),paciente:a.nm_paciente, nascimento:a.dt_nascimento,
      medico:a.nm_medico, procedimento:a.exame, data:a.dt_pedido, clinica:a.observacao_pedido};
  }) : data.items;
  state.next = Boolean(data.hasNext || data.proxima);
  $('pagina').textContent = 'Página '+page;
  $('vazio').textContent = state.rows.length ? '' : 'Nenhum pedido encontrado para os filtros selecionados.';
  $('vazio').hidden = Boolean(state.rows.length);
  renderRows(); controls();
}
function renderRows() {
  $('linhas').replaceChildren();
  for (const r of state.rows) {
    const tr = dom('tr'), check = dom('input'); check.type='checkbox';
    check.setAttribute('aria-label','Selecionar pedido '+r.item);
    check.disabled = !permission('operar') || !r.item || (!state.remote && !r.exame && (!r.conferido || r.enviado || r.statusEnvio != null || Number(r.correspondencias)!==1));
    check.onchange = () => {if (check.checked) state.selected.add(r.item); else state.selected.delete(r.item); controls();};
    const td = dom('td'); td.append(check);
    const who = dom('td'); who.append(dom('strong',r.paciente || 'Sem identificação'),dom('small','Pedido '+r.item+' · '+day(r.data)));
    const status = dom('td');
    const badge = state.remote ? 'Na origem' : r.enviado ? 'Enviado' : r.statusEnvio || (r.exame ? 'Reservado' : r.conferido ? 'Conferido' : 'A conferir');
    status.append(dom('span',badge,'tag '+(r.conferido || r.exame ? 'ok' : 'warn')));
    if (!state.remote) status.append(dom('small',Number(r.correspondencias)===1 ? 'Paciente IAP #'+r.noPaciente : Number(r.correspondencias)>1 ? 'Possíveis cadastros' : 'Paciente a identificar'));
    const last=dom('td'); last.append(button('Abrir',()=>details(r)));
    tr.append(td,who,dom('td',r.procedimento || '—'),status,dom('td',r.exame || '—'),last);
    $('linhas').append(tr);
  }
}
function show(title, subtitle) {
  $('dialog-titulo').textContent=title; $('dialog-sub').textContent=subtitle;
  $('erro-dialogo').textContent=''; $('conteudo').replaceChildren();
  if (!$('dialogo').open) $('dialogo').showModal();
  return $('conteudo');
}
function fields(pairs) {
  const div = dom('div',null,'facts');
  for (const [k,v] of pairs) {const part=dom('div');part.append(dom('small',k),dom('strong',v ?? '—'));div.append(part);}
  return div;
}
const unitName = id => state.context.unidades.find(x=>x.id===id)?.nome || (id==null ? 'Pendente' : String(id));
const binding = r => ({origem:source(),item:r.item,exame:r.exame});
async function finish(msg) { if ($('dialogo').open) $('dialogo').close(); await load(state.page); say(msg); }

async function details(r) {
  const out=show(r.paciente || 'Pedido', 'Pedido '+r.item+' · '+$('origem').selectedOptions[0].text);
  out.append(fields([['Procedimento',r.procedimento],['Nascimento',day(r.nascimento)],['Médico',r.medico],['Nº do exame',r.exame]]));
  if (r.clinica) out.append(dom('h3','Dados clínicos'),dom('p',r.clinica,'notes'));
  if (state.remote) return;
  if (!r.exame && !r.enviado && r.statusEnvio == null && permission('operar')) {
    const a=dom('div',null,'actions');
    a.append(button('Identificar paciente',()=>patient(r)));
    if (Number(r.correspondencias)===1) a.append(button(r.conferido?'Retirar conferência':'Confirmar conferência',async()=>{
      await api(service+'conferir','PUT',{integracaoId:source(),idItemPedido:r.item,conferido:!r.conferido},true);
      await finish('Conferência atualizada.');
    },'primary')); out.append(a);
  }
  if (r.exame) {
    out.append(dom('h3','Unidades do exame'),fields([['Reserva',unitName(r.reserva)],['Entrada',unitName(r.entrada)],['Execução',unitName(r.execucao)]]));
    const a=dom('div',null,'actions');
    if (!r.enviado && permission('operar')) {
      for (const [stage,name] of [['entrada','entrada'],['execucao','execução']]) {
        if (stage==='execucao' && r.entrada==null) continue;
        if (r[stage]===unit()) continue;
        a.append(button('Registrar '+name+' em '+unitName(unit()),async()=>{
          await api('api/unidade','POST',{...binding(r),etapa:stage,unidade:unit(),anterior:r[stage]??null});
          await finish('Unidade de '+name+' registrada.');
        }));
      }
    }
    if (permission('operar')) a.append(button('Emitir etiqueta',()=>labelDialog([r])));
    if (!r.enviado && permission('cancelar')) a.append(button('Desassociar exame',()=>cancelDialog(r)));
    out.append(a);
  }
  out.append(button('Ver histórico',async()=>{
    const rows=await api('api/historico?'+new URLSearchParams({origem:source(),item:r.item}));
    const list=show('Histórico do pedido','Pedido '+r.item);
    for(const ev of rows) {
      const block=dom('div',null,'section');
      const when=new Date(ev.data.replace(/Z$/,'')+'Z').toLocaleString('pt-BR');
      block.append(dom('strong',ev.operacao+' · '+ev.exame),dom('small',when+' · '+ev.usuario,'muted'));
      if(ev.unidade!=null) block.append(dom('div',unitName(ev.unidade)));
      if(ev.motivo) block.append(dom('p',ev.motivo));list.append(block);
    }
    if (!rows.length) list.append(dom('p','Nenhuma operação registrada pelo integrador.'));
  }));
}
function cancelDialog(r) {
  const out=show('Desassociar exame '+r.exame,'Pedido '+r.item);
  out.append(dom('p','O pedido voltará para conferência. O exame mantém o número e passa ao paciente e ao médico 0 (Reservado). Os dados clínicos do pedido serão limpos da ficha do exame.'));
  const label=dom('label','Motivo da desassociação'), reason=dom('textarea'); reason.maxLength=300; reason.rows=3;label.append(reason);
  const actions=dom('div',null,'actions');
  actions.append(button('Voltar',()=>details(r)),button('Confirmar desassociação',async()=>{
    if (!reason.value.trim()) throw new Error('Informe o motivo.');
    await api('api/desassociar','POST',{...binding(r),motivo:reason.value.trim()});
    await finish('Exame '+r.exame+' desassociado. Pedido disponível para nova conferência.');
  },'danger'));out.append(label,actions);
}
function field(parent,label,value,type='text') {
  const l=dom('label',label), i=dom('input');i.type=type;i.value=value||'';l.append(i);parent.append(l);return i;
}
async function patient(r) {
  const out=show('Identificação do paciente','Pedido '+r.item), form=dom('div',null,'dialog-fields');
  const search=field(form,'Nome para pesquisa',r.paciente);
  const results=dom('div'), ctl=dom('div',null,'actions');
  const lookup=async()=>{
    const data=await api(service+'pacientes?'+new URLSearchParams({integracaoId:source(),idItemPedido:r.item,busca:search.value.trim()}));
    results.replaceChildren();
    for(const x of data.candidatos) {
      if (!x.noPaciente) continue;
      const row=dom('div',null,'section');
      row.append(dom('strong',x.nome),dom('small','#'+x.noPaciente+' · '+day(x.nascimento)+' · '+x.classificacao,'muted'));
      row.append(button('Selecionar cadastro',()=>{
        const panel=show('Confirmar vínculo','Pedido '+r.item);
        panel.append(fields([['Paciente do pedido',r.paciente],['Nascimento no pedido',day(r.nascimento)],['Cadastro IAP #'+x.noPaciente,x.nome],['Nascimento no IAP',day(x.nascimento)]]));
        const reason=field(panel,'Justificativa em caso de divergência','');
        panel.append(button('Confirmar paciente',async()=>{
          if (x.classificacao!=='OK'&&!reason.value.trim()) throw new Error('Informe a justificativa da divergência.');
          await api(service+'pacientes/associar','POST',{integracaoId:source(),idItemPedido:r.item,noPaciente:x.noPaciente,justificativa:reason.value.trim()||null},true);
          await finish('Paciente vinculado. Confira o pedido antes de reservar.');
        },'primary'));
      }));results.append(row);
    }
    if(!results.children.length) results.append(dom('p','Nenhum cadastro encontrado.'));
  };
  ctl.append(button('Pesquisar',lookup),button('Novo cadastro',()=>newPatient(r)));
  out.append(form,ctl,results); await lookup();
}
function newPatient(r) {
  const out=show('Cadastrar paciente','Pedido '+r.item), grid=dom('div',null,'dialog-fields');
  const name=field(grid,'Nome completo',r.paciente), birth=field(grid,'Nascimento',(r.nascimento||'').slice(0,10),'date');
  const sexLabel=dom('label','Sexo'), sex=dom('select');
  sex.append(new Option('Selecione',''),new Option('Feminino','1'),new Option('Masculino','2'));
  sexLabel.append(sex);grid.append(sexLabel);
  const cpf=field(grid,'CPF',r.cpf), celular=field(grid,'Celular',r.celular), reason=field(grid,'Justificativa em caso de divergência','');
  out.append(grid,button('Confirmar novo cadastro',async()=>{
    if (!name.value.trim()||!birth.value||!sex.value) throw new Error('Informe nome, nascimento e sexo.');
    const nome=name.value.trim().toLocaleLowerCase('pt-BR').replace(/(^|[\s’-]|')\p{L}/gu,x=>x.toLocaleUpperCase('pt-BR'));
    await api(service+'pacientes/cadastrar','POST',{integracaoId:source(),idItemPedido:r.item,nome,nascimento:birth.value,
      sexo:Number(sex.value),cpf:cpf.value||null,celular:celular.value||null,justificativa:reason.value||null},true);
    await finish('Paciente cadastrado e vinculado ao pedido.');
  },'primary'));
}
function batch() {
  const ids=[...state.selected];
  if (!ids.length) return;
  const remote=state.remote;
  const out=show(remote?'Importar pedidos':'Reservar exames',$('origem').selectedOptions[0].text);
  out.append(dom('p',remote?'Importar '+ids.length+' pedido(s) do Salutem?':'Gerar um número IAP para cada um dos '+ids.length+' pedidos selecionados?'));
  if(!remote) out.append(fields([['Unidade de reserva',unitName(unit())],['Tipo de exame',$('tipo').selectedOptions[0].text]]));
  out.append(button(remote?'Confirmar importação':'Confirmar reserva',async()=>{
    if(remote){
      await api(service+'importar','POST',{integracaoId:source(),itens:ids},true);
      state.remote=false; $('status').value='pendentes'; state.page=1; await finish('Pedidos importados para conferência.');
    }else{
      const items=await api('api/reservas','POST',{origem:source(),itens:ids,unidade:unit(),tipo:Number($('tipo').value)});
      $('status').value='reservados';state.page=1;await finish('Exames reservados: '+items.map(x=>x.exame).join(', '));
    }
  },'primary'));
}

$('login').onsubmit=e=>{ e.preventDefault();action(async()=>{
  try { await api('/api/auth/login','POST',{user:$('login-id').value.trim(),password:$('senha').value},true); }
  finally { $('senha').value=''; } await start();
}); };
$('sair').onclick=()=>action(async()=>{await api('/api/auth/logout','POST',{},true);loginScreen();});
$('unidade').onchange=()=>action(async()=>{sessionStorage.setItem('integracao-unidade',$('unidade').value);await load();});
$('origem').onchange=()=>action(async()=>{sessionStorage.setItem('integracao-origem',$('origem').value);await load();});
$('buscar').onclick=()=>action(()=>load());
$('busca').onkeydown=e=>{if(e.key==='Enter')$('buscar').click();};
for (const id of ['status','inicio','fim']) $(id).onchange=()=>action(()=>load());
for (const [id,remote] of [['local',false],['externo',true]]) $(id).onclick=()=>action(async()=>{state.remote=remote;await load();});
$('tipo').onchange=controls;
$('todos').onchange=()=>{const checked=$('todos').checked;for(const c of $('linhas').querySelectorAll('input:enabled')) {c.checked=checked;c.onchange();}};
$('lote').onclick=()=>action(batch);
$('anterior').onclick=()=>action(()=>load(state.page-1));
$('proxima').onclick=()=>action(()=>load(state.page+1));
$('fechar').onclick=()=>$('dialogo').close();
$('dialogo').oncancel=e=>{if(state.saving)e.preventDefault();};
start().catch(e=>say(e.message,true));

function labelDialog(rows) {
  const out=show('Imprimir etiquetas',rows.length+' exame(s) · Data Matrix');
  const grid=dom('div',null,'dialog-fields'), ml=dom('label','Impressora / modelo'), model=dom('select');
  for (const [v,k] of [['0718','Folha A4 · 0718 · 7 × 18'],['0925','Folha A4 · 0925 · 9 × 25'],['zebra','Zebra TLP2844 · rolo de 3 colunas']]) model.append(new Option(k,v));
  ml.append(model);grid.append(ml);out.append(grid);
  const inputs={};
  for (const [key,text] of Object.entries({esquerda:'Margem esquerda (mm)',topo:'Margem superior (mm)',intervalo_x:'Espaço entre colunas (mm)',intervalo_y:'Espaço entre linhas (mm)',posicao:'Posição inicial (1 = primeira etiqueta)'})) {
    inputs[key]=field(grid,text,'0','number'); inputs[key].step=key==='posicao'?'1':'0.1';inputs[key].min=key==='posicao'?'1':'0';
  }
  const defaults={'0718':[7,5,2,1],'0925':[7,5,1.5,1],zebra:[0,0,2,0]};
  function restore(){
    const saved=JSON.parse(localStorage.getItem('iap-etiquetas-'+model.value)||'null') || defaults[model.value];
    ['esquerda','topo','intervalo_x','intervalo_y'].forEach((k,i)=>inputs[k].value=saved[i]);
    inputs.posicao.value=1;
  }
  model.onchange=restore; model.value=localStorage.getItem('iap-modelo-etiqueta')||'0718'; restore();
  out.append(dom('p','Imprima em tamanho real (100%). Na Zebra, selecione no driver o papel de três colunas.','muted'));
  out.append(button('Gerar PDF',async()=>{
    const layout={modelo:model.value};
    for (const [k,input] of Object.entries(inputs)) {
      if(input.value===''||!input.checkValidity()) throw new Error('Confira as medidas e a posição inicial.');
      layout[k]=Number(input.value);
    }
    const response=await fetch('api/etiquetas',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({origem:source(),pedidos:rows.map(binding),layout})});
    if(!response.ok) {
      if(response.status===401)loginScreen();
      const data=await response.json(); throw new Error(typeof data.detail==='string'?data.detail:'Confira o modelo e as medidas.');
    }
    const id=response.headers.get('X-Lote'), blob=await response.blob(), url=URL.createObjectURL(blob);
    const a=dom('a','Baixar PDF novamente'); a.href=url;a.download='etiquetas.pdf';
    const confirmation=show('Conferir impressão','Etiquetas · '+rows.length+' exame(s)');
    confirmation.append(dom('p','Após verificar as etiquetas na impressora, confirme o lote.'),a);
    a.click(); $('dialogo').addEventListener('close',()=>URL.revokeObjectURL(url),{once:true});
    localStorage.setItem('iap-modelo-etiqueta',model.value);
    localStorage.setItem('iap-etiquetas-'+model.value,JSON.stringify([layout.esquerda,layout.topo,layout.intervalo_x,layout.intervalo_y]));
    confirmation.append(button('Confirmar impressão',async()=>{
      await api('api/etiquetas/confirmar','POST',{origem:source(),lote:id});await finish('Impressão confirmada.');
    },'primary'));
  },'primary'));
}
$('etiquetas').onclick=()=>action(()=>labelDialog(state.rows.filter(r=>state.selected.has(r.item))));
