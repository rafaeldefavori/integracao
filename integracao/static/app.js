import {visualizar} from './visualizador.js';
const $ = id => document.getElementById(id);
const service = 'api/integracoes/salutem/';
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
function day(value) {
  const iso = /^(\d{4})-(\d{2})-(\d{2})/.exec(value || '');
  if (iso) return iso[3]+'/'+iso[2]+'/'+iso[1];
  // A consulta direta do IAP Web serializa datas PostgreSQL com a cultura invariável.
  const sourceDate = /^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:\s|$)/.exec(value || '');
  return sourceDate ? sourceDate[2].padStart(2,'0')+'/'+sourceDate[1].padStart(2,'0')+'/'+sourceDate[3] : '—';
}
function received(r, remote=false) {
  if (remote) return 'Ainda não importado';
  if (!r.importadoEm) return 'Não registrada';
  return day(r.importadoEm)+' às '+r.importadoEm.slice(11,16)+(r.fusoIncerto?' (fuso não registrado)':'');
}
const source = () => Number($('origem').value);
const unit = () => Number($('unidade').value);
const originState = () => state.context?.origens.find(o => o.id === source())?.situacao;
const permission = name => Boolean(state.context?.permissoes[name]) && ['salutem','unimed','tasy','sabin','manual'].includes(originState());
const isUnimed = () => ['unimed','unimed_inativa'].includes(originState());
const isTasy = () => ['tasy','tasy_inativa'].includes(originState());
const isSabin = () => ['sabin','sabin_inativa'].includes(originState());
const isManual = () => ['manual','manual_inativa'].includes(originState());
const groupedOrigin = () => isUnimed() || isTasy() || isSabin() || isManual();
const unimedOperator = () => originState()==='unimed' && Boolean(state.context?.permissoes.operar);
let unimedCursors = [null];
const statusNames = {sabin_inativa:'inativa',tasy_inativa:'inativa',unimed_inativa:'inativa',inativa:'inativa', outro:'outro sistema', historica:'histórico', indefinida:'sistema a identificar'};
const readOnlyNotes = {
  sabin_inativa:'Origem inativa. Os pedidos do Albert Sabin estão disponíveis para consulta.',
  tasy_inativa:'Origem inativa. As prescrições importadas estão disponíveis para consulta.',
  unimed_inativa:'Origem inativa. Os pedidos importados estão disponíveis para consulta.',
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

let csrfToken;
function loginScreen() {
  csrfToken = undefined;
  if ($('dialogo').open) $('dialogo').close();
  state.generation++;
  state.context = null;
  state.rows = [];
  state.selected.clear();
  $('linhas').replaceChildren();
  $('lista-unimed').replaceChildren();
  $('fila-sabin').replaceChildren();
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

  }
  const r = await fetch(url, {method, headers, credentials: 'same-origin', cache: 'no-store',
    body: payload == null ? undefined : JSON.stringify(payload)});
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) loginScreen();
  if (!r.ok) {
    if (official && (r.status === 400 || r.status === 403)) csrfToken = undefined;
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
  csrfToken = undefined;
  const me = await api('api/acesso/me');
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
  $('configuracoes').hidden = !state.context.permissoes.agendar;
  $('auditoria').hidden=!state.context.permissoes.agendar;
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
function dialogFooter(...controls) {
  const footer=dom('div',null,'actions dialog-footer');
  footer.append(...controls);
  return footer;
}
async function action(fn) {
  if (state.saving) return;
  state.saving = true;
  const current = document.activeElement;
  const blocking = ['unidade','origem','importar-tasy','local','externo','controle-etiquetas','buscar','status','data-por','inicio','fim','lote','anterior','proxima','fechar'];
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
function inLabelQueue() {
  return !state.remote && ['etiquetas_pendentes','etiquetas_impressas'].includes($('status').value);
}
function controls() {
  $('origem').disabled = state.saving || !$('unidade').value || !state.context?.origens.length;
  $('externo').disabled = !source() || !$('unidade').value || (originState() !== 'salutem' && !unimedOperator());
  const count = state.selected.size;
  const mv=groupedOrigin();
  $('selecao').textContent = count ? count + (mv?(count===1?' item selecionado':' itens selecionados'):(count===1?' pedido selecionado':' pedidos selecionados')) : (mv?'Nenhum item selecionado':'Nenhum pedido selecionado');
  $('conferir-lote').textContent=mv?'Conferir solicitações':'Conferir selecionados';
  const chosen=state.rows.filter(r=>state.selected.has(r.item));
  $('conferir-lote').hidden = state.remote || inLabelQueue() || !permission('operar');
  $('conferir-lote').disabled = !chosen.some(r => canConfirm(r) && !r.conferido);
  $('cancelar-lote').hidden = state.remote || inLabelQueue() || !permission('cancelar');
  $('cancelar-lote').disabled = !count || chosen.some(r=>!canCancel(r));
  $('etiquetas').hidden=state.remote;
  $('etiquetas').disabled=!permission('operar') || !count || chosen.some(r=>!r.exame || r.statusEnvio==='CANCELADO');
  $('lote').disabled = !permission('operar') || !count || (!state.remote && (!$('tipo').value || chosen.some(r=>(r.exame && !isTasy()) || !r.conferido || !canConfirm(r))));
  $('anterior').disabled = state.page <= 1;
  $('proxima').disabled = !state.next;
  const eligible = [...$('linhas').querySelectorAll('input:enabled')];
  $('todos').disabled = !eligible.length;
  $('todos').checked = eligible.length > 0 && eligible.every(x => x.checked);
  $('todos').indeterminate = count > 0 && !$('todos').checked;
}
function localFilters(p) {
  p.set('origem',source()); p.set('status',$('status').value); p.set('dataPor',$('data-por').value);
  for (const id of ['inicio','fim']) if ($(id).value) p.set(id,$(id).value);
  return p;
}
async function load(page = 1) {
  if (originState() !== 'salutem' && !unimedOperator()) state.remote = false;
  const catalog = state.context?.origens || [];
  const note = !catalog.length ? 'EXAMES2026 não retornou cadastros em t_config_integracoes nem origens com pedidos AME importados.'
    : catalog.every(o => o.situacao === 'outro') ? 'As origens cadastradas pertencem a outros sistemas. Confira o cadastro do Salutem em EXAMES2026.'
    : readOnlyNotes[originState()] || '';
  $('aviso-origem').textContent = note;
  $('aviso-origem').hidden = !note;
  const generation = ++state.generation;
  state.page = page; state.rows = []; state.next = false; state.selected.clear();
  $('linhas').replaceChildren(); $('pagina').textContent = '';
  const mv = isUnimed(), sepaco=isTasy();
  $('importar-tasy').hidden=!sepaco || !$('unidade').value || originState()!=='tasy' || !(state.context.permissoes.operar || state.context.permissoes.agendar);
  const kinds=(sepaco || isSabin() || isManual())?(state.context.tiposTasy||state.context.tipos):state.context.tipos;
  options($('tipo'),kinds,'Selecione o tipo',Number($('tipo').value)||3);
  $('fila-salutem').classList.toggle('unimed-queue',groupedOrigin());
  $('sistema-atual').textContent=sepaco?'Tasy · Sepaco':mv?'MV · Unimed Piracicaba':'Salutem';
  $('externo').textContent=mv?'Buscar no MySQL':'Buscar no Salutem';
  $('externo').hidden=sepaco || (mv && !unimedOperator());
  $('fila-salutem').hidden=mv && state.remote;
  $('fila-unimed').hidden=!mv || !state.remote;
  $('data-por').querySelector('[value="pedido"]').textContent=mv?'Recebimento na FastAPI':sepaco?'Data da prescrição':'Data do pedido no Salutem';
  $('lista-unimed').replaceChildren();
  $('fila-sabin').hidden=!isSabin();
  $('controle-etiquetas').hidden=false;
  $('busca').placeholder='Paciente, pedido ou nº do exame';
  $('manual-tools').hidden=!isManual();
  if (isManual()) {
    $('sistema-atual').textContent='Requisição online'; $('externo').hidden=true;
    $('receber-manual').hidden=!permission('operar');
    $('data-por').querySelector('[value="pedido"]').textContent='Data da requisição';
  }
  if (isSabin()) {
    $('externo').hidden=true;
    $('sistema-atual').textContent='MV · Albert Sabin';
    $('data-por').querySelector('[value="pedido"]').textContent='Data do pedido no Sabin';
    sabinToolbar();
  }
  if (mv && state.remote) {
    controls();
    return loadUnimed(page,generation);
  }
  const labels = inLabelQueue();
  const printed = labels && $('status').value==='etiquetas_impressas';
  const option = $('por-impressao');
  const enteringPrinted = printed && option.hidden;
  option.hidden=option.disabled=!printed;
  if (enteringPrinted) $('data-por').value='impressao';
  else if (!printed && $('data-por').value==='impressao') $('data-por').value='importacao';
  $('titulo-fila').textContent = labels ? 'Controle de etiquetas' : sepaco?'Prescrições do Tasy':'Entrada de material';
  $('controle-etiquetas').setAttribute('aria-pressed',String(labels));
  const headers = labels ? ['Exame / Pedido','Paciente','Último PDF gerado','Impressão','Ações']
    : ['Paciente / Pedido','Procedimento / Médico','Dados clínicos','Conferência / Exame IAP','Ações'];
  if ((mv || isSabin() || isManual()) && labels) headers.splice(0,2,'Exame IAP','Código pai / Item');
  else if (mv || isSabin() || isManual()) headers.splice(0,4,'Código pai / Item','Procedimento / material','Situação','Exame IAP');
  if (isSabin() || isManual()) headers[labels?1:0]=isManual()?'Requisição':'Item do pedido';
  if (sepaco) {
    if (labels) headers[1]='Sequência';
    else headers.splice(0,4,'Sequência','Procedimento / Médico','Situação','Exame IAP');
  }
  headers.forEach((title,i)=>{
    const th=$('cabecalho-fila').cells[i+1];
    th.textContent=title; th.classList.toggle('clinical-column',!labels && !groupedOrigin() && i===2);
  });
  $('tipo-label').hidden = state.remote || labels;
  $('lote').hidden = labels;
  $('etiquetas').textContent = labels ? ($('status').value==='etiquetas_impressas'?'Reimprimir selecionadas':'Imprimir selecionadas') : 'Etiquetas';
  $('filtros').hidden = state.remote;
  $('lote').textContent = state.remote ? 'Importar selecionados' : 'Reservar selecionados';
  $('local').setAttribute('aria-pressed', String(!state.remote && !labels));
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
    localFilters(p);
    if (groupedOrigin()) p.set('agrupar','true');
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
    return {dadosOrigem:a,item:String(a.id_item_pedido || ''),paciente:a.nm_paciente, nascimento:a.dt_nascimento,
      medico:a.nm_medico, procedimento:a.exame, data:a.dt_pedido, clinica:a.observacao_pedido};
  }) : data.items;
  state.next = Boolean(data.hasNext || data.proxima);
  $('pagina').textContent = 'Página '+page;
  $('vazio').textContent = state.rows.length ? '' : labels ? ($('status').value==='etiquetas_impressas'
    ? 'Nenhuma etiqueta com impressão confirmada para estes filtros.' : 'Nenhuma etiqueta a imprimir para estes filtros.')
    : 'Nenhum pedido encontrado para os filtros selecionados.';
  $('vazio').hidden = Boolean(state.rows.length);
  renderRows(); controls();
}
const prescriptionPath = r => 'api/'+(isManual()?'manual':isSabin()?'sabin':isTasy()?'tasy':'unimed')+'/'+source()+'/pedidos/'+r.pedido;
const orderName = r => (r.sequenciaId || r.tasy)?r.pedido+' · Seq. '+r.codigo:r.pedido ? r.pedido+' · Item '+r.codigoPai+'/'+r.codigo : r.item;

async function loadUnimed(page,generation) {
  const out=$('lista-unimed');
  if (page===1) unimedCursors=[null];
  $('titulo-fila').textContent='Recebimentos da Unimed';
  $('local').setAttribute('aria-pressed','false');
  $('controle-etiquetas').setAttribute('aria-pressed','false');
  $('externo').setAttribute('aria-pressed','true');
  if (!$('unidade').value) {out.append(dom('p','Selecione a unidade de trabalho.','empty'));return;}
  const params=new URLSearchParams({busca:$('busca').value.trim()});
  if (unimedCursors[page-1]) params.set('antes',unimedCursors[page-1]);
  out.replaceChildren(dom('p','Carregando pedidos…','empty'));
  let data;
  try { data=await api('api/unimed/'+source()+'/recebimentos?'+params); }
  catch(e) { if (generation===state.generation) {out.replaceChildren();throw e;} return; }
  if (generation!==state.generation) return;
  const selected=new Set(), all=dom('input'), batch=button('Importar selecionados',()=>importReceipts([...selected]),'primary');
  all.type='checkbox'; all.setAttribute('aria-label','Selecionar recebimentos novos desta página');
  const checks=[];
  const update=()=>{batch.disabled=!selected.size;all.disabled=!checks.length;all.checked=checks.length>0 && selected.size===checks.length;all.indeterminate=selected.size>0&&!all.checked;};
  async function importReceipts(ids) {
    let added=0,existing=0;
    for(const id of ids) {
      try {
        const result=await api('api/unimed/'+source()+'/recebimentos/'+id+'/importar','POST',{});
        if(result.novo) added++;else existing++;
      } catch(e) {await load(page);throw new Error('Pedido '+id+': '+e.message+' · Importados neste lote: '+added);}
    }
    await load(page);say(added+' importado(s) · '+existing+' já importado(s).');
  }
  const rows=data.items.map(r=>{
    const who=dom('div'), check=dom('input');check.type='checkbox';check.disabled=r.importado;
    check.setAttribute('aria-label','Selecionar pedido '+orderName(r));
    if(!r.importado) checks.push(check);
    check.onchange=()=>{if(check.checked)selected.add(r.item);else selected.delete(r.item);update();};
    who.append(dom('strong',r.paciente),dom('small','Pedido '+orderName(r)+' · Atendimento '+r.atendimento));
    return [check,who,importTime(r.recebidoEm),String(r.total),r.importado?'Importado':'Disponível',
      button(r.importado?'Verificar importação':'Importar pedido',()=>importReceipts([r.item]))];
  });
  all.onchange=()=>{const value=all.checked;for(const c of checks){c.checked=value;c.onchange();}};
  const bar=dom('div',null,'actions'),label=dom('label','Selecionar novos desta página');label.prepend(all);bar.append(label,batch);
  update();out.replaceChildren(bar,rows.length?agendaTable('Recebimentos da Unimed','import-table',
    ['Seleção','Paciente / Pedido','Recebimento','Itens','Situação','Ações'],rows):dom('p','Nenhum recebimento encontrado.','empty'));
  out.append(agendaPager('Página '+page,page>1?()=>load(page-1):null,data.proxima?()=>{
    unimedCursors[page]=data.items.at(-1).item;return load(page+1);
  }:null));
}

function sourceText(value) {
  if (value==null || (typeof value==='string' && !value.trim())) return '—';
  if (Array.isArray(value)) return value.map(sourceText).join(' · ') || '—';
  if (typeof value==='object') return Object.entries(value).map(([k,v])=>k+': '+sourceText(v)).join(' · ') || '—';
  return String(value);
}

function orderSection(out,title,pairs) {
  const grid=fields(pairs.map(([k,v])=>[k,sourceText(v)]));
  grid.classList.add('order-fields');
  out.append(dom('h3',title),grid);
}


function sabinToolbar() {
  const out=$('fila-sabin'), base='api/sabin/'+source();
  const toolbar=dom('div',null,'toolbar sabin-toolbar');
  out.replaceChildren(toolbar);
  toolbar.append(dom('strong','Albert Sabin · Simulação local'));
  if(!unit() || !permission('operar')) return;
  toolbar.append(button('Importar pendentes',async()=>{
    const result=await api(base+'/importar','POST',{});
    await load(); say(result.importados+' itens importados · '+result.sincronizados+' sincronizados.'+
      (result.restantes?' Restam '+result.restantes+' pedidos.':''));
  },'primary'));
  for(const [label,local] of [['Criar lote fictício',false],['Criar lote com pacientes IAP',true]])
    toolbar.append(button(label,async()=>{
      const result=await api(base+'/lote-teste?pacientesIap='+local,'POST',{});
      say(result.pedidos+' pedidos de teste criados.'+(local?' Cadastros locais usados: '+result.pacientesLocais+'.':'')+' Clique em Importar pendentes.');
    }));
}

async function sabinDetail(r) {
  const base='api/sabin/'+source(), data=await api(prescriptionPath(r)+'/completo'), p=data.pedido;
  const out=agendaList('Pedido '+r.pedido,'Albert Sabin · Simulação local');
  $('dialogo').classList.add('order-detail');
  orderSection(out,'Paciente e solicitação',[['Paciente',r.paciente],['Nascimento',day(r.nascimento)],['Sexo',r.sexo],
    ['Atendimento',r.atendimento],['Data do pedido',day(r.data)],['Importação',received(r)],
    ['Solicitante',p.solicitante?.nomePrestador],['CRM',p.solicitante?.numeroConselho],
    ['Convênio',p.convenio?.descricaoConvenio],['Dados clínicos',p.observacao]]);
  if(data.amostraLocal) out.append(dom('p','A identificação usa um cadastro da homologação. O simulador conserva os dados fictícios originais.','muted'));
  out.append(dom('h3','Materiais e testes do simulador'));
  for(const [index,mat] of p.exames.entries()){
    const item=data.itens[index], section=dom('div',null,'section');
    section.append(dom('strong',mat.descricaoExame+' · Item '+item.item),
      dom('small',[mat.siglaModalidade,item.exame?'Exame IAP '+item.exame:'Sem reserva',item.sincronizado?'Sincronizado':'Sincronização pendente',
        item.testeAceito?'PDF de teste recebido':''].filter(Boolean).join(' · ')));
    if(permission('operar') && item.sincronizado){
      const bar=dom('div',null,'row-actions');
      for(const [label,scenario] of [['Testar recusa','recusa'],['Enviar PDF de teste','aceite']])
        bar.append(button(label,async()=>{
          const result=await api(base+'/itens/'+item.item+'/laudo-teste/'+scenario,'POST',{});
          await sabinDetail(r);
          const msg=dom('p',result.mensagem || 'PDF de teste recebido pelo simulador.','sabin-feedback');
          msg.setAttribute('role','status'); $('conteudo').prepend(msg); $('conteudo').scrollTop=0;
        }));
      section.append(bar);
    }
    out.append(section);
  }
  const raw=dom('details',null,'raw-order');raw.append(dom('summary','Dados completos recebidos'),dom('pre',JSON.stringify(p,null,2)));out.append(raw);
}
function completeOrder(r) { return isManual()?manualDetail(r.pedido):isSabin()?sabinDetail(r):isTasy()?tasyDetail(r):unimedReceipt(r); }

function unimedSourceFields(out,d) {
  const shown=new Set();
  function section(title,spec) {
    orderSection(out,title,spec.map(([key,label,format])=>{
      shown.add(key);
      return [label,format ? format(d[key]) : d[key]];
    }));
  }
  section('Paciente',[['paciente','Nome'],['dtNascimento','Nascimento',day],['sexo','Sexo',sexLabel],
    ['nrCpf','CPF'],['telefone','Telefone'],['naturalidade','Naturalidade'],['raca','Raça/cor']]);
  section('Atendimento',[['atendimento','Atendimento'],['prontuario','Prontuário'],['unidade','Unidade da origem'],
    ['leito','Leito'],['convenio','Convênio'],['plano','Plano'],['nrCarteira','Carteirinha'],['codigoFaturamento','Código de faturamento']]);
  const doctors=Object.keys(d).filter(k=>d[k]!=null && d[k]!=='' && /m[eé]dic|crm|prestador|solicitante|conselho/i.test(k));
  if (doctors.length) {
    const labels={medico:'Médico',nmmedico:'Nome do médico',nomemedico:'Nome do médico',medicosolicitante:'Médico solicitante',
      crmsolicitante:'CRM do solicitante',crm:'CRM',crmmedico:'CRM do médico',ufcrm:'UF do CRM'};
    section('Solicitante',doctors.map(k=>[k,labels[k.toLowerCase().replaceAll('_','')] || k]));
  } else {
    orderSection(out,'Solicitante',[['Médico solicitante','Não informado pela origem']]);
  }
  section('Dados clínicos',[['procedimento','Procedimento'],['naturezaMaterial','Natureza do material'],
    ['diagnostico','Diagnóstico'],['diagnosticoCli','Diagnóstico clínico'],['relatorioCli','Relatório clínico']]);
  const extra=Object.entries(d).filter(([k])=>!shown.has(k));
  if(extra.length) orderSection(out,'Outros dados da origem',extra);
}

async function unimedReceipt(r) {
  const detail=await api(prescriptionPath(r)+'/completo'),items=detail.itens;
  const out=agendaList('Pedido '+r.pedido,[detail.dados.paciente,'Atendimento '+detail.dados.atendimento,
    $('origem').selectedOptions[0].text].join(' · '));
  $('dialogo').classList.add('order-detail');
  const active=items.filter(i=>!i.status),pending=active.filter(i=>!i.exame);
  unimedSourceFields(out,detail.dados);
  orderSection(out,'Registro no IAP',[['Recebimento na FastAPI',importTime(detail.recebidoEm)],
    ['Importação no IAP',importTime(detail.importadoEm)],['Importado por',detail.importadoPor],
    ['Cadastro do paciente',items[0].paciente],['Conferência',items[0].conferido?'Conferido':'Pendente'],
    ['Conferido por',detail.conferidoPor],['Data da conferência',importTime(detail.conferidoEm)]]);
  out.append(dom('h3','Materiais do pedido'),agendaTable('Materiais do pedido','import-table',
    ['Código pai / Item','Material','Situação','Exame IAP','Médico da ficha IAP'],items.map(i=>{
      const original=i.dadosOrigem || {};
      const material=dom('div',original.descricao ?? i.procedimento);
      for(const [k,v] of Object.entries(original)) {
        if (!['descricao','codigoPai','codigo'].includes(k)) material.append(dom('small',k+': '+sourceText(v)));
      }
      return [i.codigoPai+' / '+i.codigo,material,i.status||(i.exame?'Reservado':'Em aberto'),i.exame,i.medicoIap];
    })));
  if(!unimedOperator() || !active.length) return;
  const actions=dom('div',null,'actions dialog-footer');
  const current={...r,vinculo:items[0].paciente,conferido:items[0].conferido};
  if (!current.conferido) {
    actions.append(button('Identificar paciente da solicitação',()=>patient(current)));
  } else if (items.every(i=>!i.exame && (!i.status || i.status==='CANCELADO'))) {
    actions.append(button('Revisar paciente',()=>patient(current)),button('Retirar conferência',async()=>{
      const panel=show('Retirar conferência','Solicitação '+r.pedido);
      panel.append(dom('p','Retirar a conferência do paciente '+r.paciente+' para todos os materiais desta solicitação?'),
        dialogFooter(button('Voltar',()=>unimedReceipt(r)),button('Confirmar retirada',async()=>{
          await api(prescriptionPath(r)+'/retirar-conferencia','POST',{anterior:current.vinculo,paciente:current.vinculo});
          await finish('Conferência retirada da solicitação '+r.pedido+'.');
        },'primary')));
    }));
  }
  if (current.conferido && pending.length) {
    const label=dom('label','Tipo de exame'),kind=dom('select');label.append(kind);
    options(kind,state.context.tipos,'Selecione o tipo',$('tipo').value||3);
    actions.append(label,button('Reservar '+pending.length+' exame(s) em '+unitName(unit()),async()=>{
      if(!kind.value) throw new Error('Selecione o tipo de exame.');
      const result=await api('api/unimed/'+source()+'/reservas','POST',{itens:pending.map(i=>({item:i.item,paciente:i.paciente})),
        unidade:unit(),tipo:Number(kind.value)});
      await finish('Exames reservados: '+result.map(i=>i.exame).join(', '));
    },'primary'));
  }
  out.append(actions);
}

function canCancel(r) {
  return !state.remote && permission('cancelar') && !r.enviado && !r.laudoDisponivel && r.statusEnvio == null &&
    !['ENVIADO','A_CONFIRMAR'].includes(r.envioEstado);
}
function canIdentify(r) {
  const pendingLegacy=isTasy() || (isUnimed() && r.vinculo>0 && !r.conferido);
  return !state.remote && permission('operar') && (!r.exame || pendingLegacy) && !r.enviado && r.statusEnvio == null;
}
function identified(r) {
  return Number(r.correspondencias) === 1 && Number(r.noPaciente) > 0;
}
function canConfirm(r) {
  return canIdentify(r) && identified(r);
}
function canAssociate(r) {
  return r.conferido && canConfirm(r) && !r.exame && (!isTasy() || r.totalExames === 0);
}
async function tasyDetail(r) {
  const rows=await api(prescriptionPath(r)+'/completo');
  const out=agendaList('Prescrição '+r.pedido,r.paciente);
  for(const row of rows) {
    orderSection(out,'Sequência '+row.NR_SEQUENCIA,[
      ['Médico',row.NM_MEDICO],['CRM',[row.NR_CRM,row.UF_CRM].filter(Boolean).join(' / ')],
      ['Material',row.DS_MATERIAL_EXAME],['Procedimento',row.DS_PROCEDIMENTO],['Dados clínicos',row.DS_DADO_CLINICO],
      ['Observação',row.DS_OBSERVACAO],['Exames vinculados',row.exames.join(', ')]]);
    const more=dom('details'),title=dom('summary','Todos os campos da sequência '+row.NR_SEQUENCIA);
    more.append(title);orderSection(more,'Dados da origem',Object.entries(row).filter(([key])=>key!=='exames'));
    out.append(more);
  }
}
function tasyReserveDialog(selected) {
  const out=show('Reservar exames do Tasy','Unidade '+unitName(unit())),grid=dom('div',null,'dialog-fields');
  const sequences=[...new Map(selected.map(r=>[r.sequenciaId,r])).values()];
  const label=dom('label','Tipo de exame'),kind=dom('select');
  options(kind,state.context.tiposTasy||state.context.tipos,'Selecione o tipo',$('tipo').value||3);
  label.append(kind);grid.append(label);
  const items=sequences.map(r=>{
    const total=field(grid,'Total para prescrição '+r.pedido+' · sequência '+r.codigo,Math.max(1,r.totalExames||0),'number');
    total.min=Math.max(1,r.totalExames||0);total.max=100;total.step=1;
    return {r,total};
  });
  out.append(grid,dom('p','O total inclui os exames já vinculados. Somente os números que faltam serão gerados.'));
  out.append(dialogFooter(button('Confirmar reserva',async()=>{
    if (!kind.value) throw new Error('Selecione o tipo de exame.');
    if (items.some(({total})=>!total.value || !total.checkValidity())) throw new Error('Confira a quantidade de cada sequência.');
    const result=await api('api/tasy/'+source()+'/reservas','POST',{unidade:unit(),tipo:Number(kind.value),
      itens:items.map(({r,total})=>({sequencia:r.sequenciaId,paciente:r.noPaciente,quantidade:Number(total.value)}))});
    $('status').value='reservados';state.page=1;await finish('Exames vinculados: '+result.map(x=>x.exame).join(', '));
  },'primary')));
}
function receiptHeader(r,canEdit) {
  const tr=dom('tr',null,'receipt-head'), cell=dom('th');
  cell.colSpan=6;
  const line=dom('div',null,'receipt-title');
  line.append(dom('strong',r.paciente||'Sem identificação',identified(r)?'identified-name':''));
  if (r.pacienteNovo) line.append(dom('span','Novo','tag ok'));
  line.append(dom('span',(isTasy()?'Prescrição ':'Solicitação ')+r.pedido));
  line.append(dom('span',r.conferido?'Paciente conferido':identified(r)?'Paciente a conferir':'Paciente a identificar','tag '+(r.conferido?'ok':'warn')));
  const actions=dom('div',null,'receipt-actions');
  if (canEdit && !r.conferido && !inLabelQueue()) actions.append(button('Identificar paciente',()=>patient(r),'primary'));
  if ((isTasy() || isSabin() || isManual()) && canEdit && identified(r) && !inLabelQueue() && (!r.conferido || !r.exame))
    actions.append(button(r.conferido?'Retirar conferência':'Confirmar conferência',()=>confer(r)));
  actions.append(button('Ver pedido completo',()=>completeOrder(r)));
  line.append(actions);
  const parts=['Nascimento '+day(r.nascimento)];
  if (isUnimed() && r.medico) parts.push('Solicitante '+r.medico);
  if (isUnimed() && r.crmSolicitante) parts.push('CRM '+r.crmSolicitante);
  if (r.atendimento) parts.push('Atendimento '+r.atendimento);
  if (identified(r)) parts.push('Paciente IAP #'+r.noPaciente);
  parts.push('Recebimento '+day(r.data),'Importação '+received(r));
  cell.append(line,dom('small',parts.join(' · ')));
  if (r.revisaoPaciente) cell.append(dom('small',r.revisaoPaciente));
  if (!isTasy() && !inLabelQueue() && r.clinica?.trim()) cell.append(dom('div',r.clinica.trim().split(/\r?\n/).map(x=>x.trim()).filter(Boolean).join(' · '),'receipt-clinical'));
  tr.append(cell); tr.dataset.pedido=r.pedido;
  return tr;
}
function renderRows() {
  const elements=[];
  for (let i=0;i<state.rows.length;) {
    const r=state.rows[i];
    if (r.pedido) {
      let end=i+1;
      while(end<state.rows.length && state.rows[end].pedido===r.pedido) end++;
      elements.push(receiptHeader(r,state.rows.slice(i,end).some(canIdentify)));
      while(i<end) elements.push(orderRow(state.rows[i++]));
    } else {
      elements.push(orderRow(r)); i++;
    }
  }
  $('linhas').replaceChildren(...elements);
}
function orderRow(r) {
  const tr = dom('tr'), check = dom('input'); check.type='checkbox';
  check.setAttribute('aria-label','Selecionar pedido '+orderName(r));
  tr.dataset.item = r.item;
  check.disabled = !r.item || !(canCancel(r) || (permission('operar') && (state.remote || r.exame || canConfirm(r))));
  if (check.disabled) state.selected.delete(r.item);
  check.checked = state.selected.has(r.item);
  check.onchange = () => {if (check.checked) state.selected.add(r.item); else state.selected.delete(r.item); controls();};
  const td = dom('td'); td.append(check);
  if (inLabelQueue()) {
    check.disabled=!permission('operar');
    const exam=dom('td'); exam.append(dom('strong',r.exame));
    const patient=dom('td');
    if (r.pedido) patient.textContent=(isTasy() || isSabin() || isManual())?r.codigo:r.codigoPai+' / '+r.codigo;
    else {
      exam.append(dom('small','Pedido '+orderName(r)));
      patient.append(dom('strong',r.paciente||'Sem identificação',identified(r)?'identified-name':''));
      if (r.pacienteNovo) patient.append(dom('span','Novo','tag ok'));
    }
    const generated=dom('td',r.etiquetaSolicitadaEm ? importTime(r.etiquetaSolicitadaEm) : 'Ainda não gerado');
    if (r.etiquetaSolicitadaPor) generated.append(dom('small',r.etiquetaSolicitadaPor));
    const print=dom('td');
    print.append(dom('span',r.etiquetaImpressaEm?'Impressa':r.etiquetaLotePendente?'A confirmar':'A imprimir',
      'tag '+(r.etiquetaImpressaEm?'ok':'warn')));
    if (r.etiquetaImpressaEm) print.append(dom('small',importTime(r.etiquetaImpressaEm)+' · '+r.etiquetaImpressaPor));
    if (r.etiquetaImpressaEm && r.etiquetaLotePendente) print.append(dom('small','Nova via a confirmar'));
    const last=dom('td'), actions=dom('div',null,'row-actions');
    if (permission('operar')) {
      if (r.etiquetaLotePendente && r.etiquetaSolicitadaPor===state.context.usuario)
        actions.append(button('Confirmar etiqueta',()=>confirmLabelDialog(r)));
      actions.append(button(r.etiquetaImpressaEm?'Reimprimir':r.etiquetaLotePendente?'Gerar nova via':'Imprimir',
        ()=>labelDialog([r])));
    }
    actions.append(button('Abrir',()=>details(r))); last.append(actions);
    tr.append(td,exam,patient,generated,print,last);
    return tr;
  }
  const procedure = dom('td',r.procedimento || '—');
  if(r.requisicaoIap)procedure.append(dom('small','R'+r.requisicaoIap+' · Frasco '+r.sequenciaFrasco+' · F'+r.frascoIap));
  if (isTasy() && r.clinica?.trim()) procedure.append(dom('small',r.clinica.trim()));
  if (r.medico && !isUnimed()) procedure.append(dom('small',r.medico));
  const status = dom('td');
  const simulatedDelivery = r.envioSimulado && r.envioEstado==='ENVIADO';
  const delivery = {FALHA:r.envioSimulado?'Falha na simulação':'Falha no envio',A_CONFIRMAR:'Entrega a confirmar'}[r.envioEstado];
  const badge = state.remote ? 'Na origem' : r.enviado ? (simulatedDelivery ? 'Entrega simulada' : 'Enviado') : delivery || (r.statusEnvio==='CANCELADO'?'Cancelado':r.statusEnvio) || (r.laudoDisponivel ? 'Laudo liberado' : '') || (r.exame ? (r.origemVinculo && r.origemVinculo!=='reserva_web'?'Associado':'Reservado') : r.pedido ? 'Em aberto' : r.conferido ? 'Conferido' : 'A conferir');
  status.append(dom('span',badge,'tag '+(r.statusEnvio==='CANCELADO'?'fail':r.conferido || r.exame?'ok':'warn')));
  if (!state.remote && !r.pedido) status.append(dom('small',identified(r) ? 'Paciente IAP #'+r.noPaciente : Number(r.correspondencias)>1 ? 'Possíveis cadastros' : 'Paciente a identificar'));
  if (!r.pedido && r.revisaoPaciente) status.append(dom('small',r.revisaoPaciente));
  const exam=r.pedido?dom('td',null,'material-exam'):status;
  if (r.exame) exam.append(dom('strong',r.exame),dom('small',r.etiquetaImpressaEm?'Etiqueta impressa':
    r.etiquetaLotePendente?'Etiqueta a confirmar':'Etiqueta a imprimir'));
  const last = dom('td'), actions = dom('div',null,'row-actions');
  if (!r.pedido && canIdentify(r)) {
    actions.append(button('Identificar paciente',()=>patient(r)));
    const confirm = button(r.conferido?'Retirar conferência':'Confirmar conferência',()=>confer(r),r.conferido?'':'primary');
    confirm.disabled = !canConfirm(r);
    actions.append(confirm);
  }
  if (canAssociate(r)) actions.append(button('Associar exame existente',()=>existingExamDialog(r)));
  if (!state.remote && r.exame && document.body.dataset.perfil !== 'ame-producao') {
    if (r.enviado && (!isUnimed() || r.envioEstado==='ENVIADO')) {
      const pdf = dom('a',simulatedDelivery?'Ver laudo da simulação':'Ver laudo enviado');
      pdf.href = 'api/laudos/enviado?'+new URLSearchParams(binding(r));
      pdf.target = '_blank'; pdf.rel = 'noopener'; actions.append(pdf);
    } else if (r.envioEstado==='A_CONFIRMAR' && permission('cancelar')) {
      actions.append(button('Conferir entrega',()=>deliveryReview(r)));
    } else if (!isManual() && r.laudoDisponivel && r.statusEnvio==null && permission('operar')) {
      actions.append(button(isUnimed()?'Enviar laudo à Unimed':r.envioEstado==='FALHA'?'Repetir simulação':'Simular envio',()=>deliveryDialog(r),'primary'));
    }
  }
  if (isTasy() && r.conferido && canConfirm(r)) actions.append(button(r.exame?'Ajustar quantidade':'Reservar exames',()=>batch([r])));
  if ((isUnimed() || isSabin() || isManual()) && r.conferido && !r.exame && canConfirm(r))
    actions.append(button('Reservar exame',()=>batch([r])));
  if (canCancel(r)) actions.append(button(isUnimed()?'Cancelar item':'Cancelar pedido',()=>orderCancelDialog([r])));
  actions.append(button('Abrir',()=>details(r))); last.append(actions);
  if (r.pedido) {
    if (!r.exame) exam.textContent='—';
    tr.append(td,dom('td',(isTasy() || isSabin() || isManual())?r.codigo:r.codigoPai+' / '+r.codigo,'material-code'),procedure,status,exam,last);
  } else {
    const who=dom('td');
    who.append(dom('strong',r.paciente || 'Sem identificação',identified(r)?'identified-name':''),
      dom('small','Nascimento '+day(r.nascimento)),dom('small','Pedido '+orderName(r)+' · Data do pedido: '+day(r.data)),dom('small','Importação: '+received(r,state.remote)));
    if (r.pacienteNovo) who.append(dom('span','Novo','tag ok'));
    tr.append(td,who,procedure,dom('td',r.clinica || '—','row-clinical'),status,last);
  }
  return tr;
}
function replaceRow(r) {
  const index = state.rows.findIndex(old => old.item === r.item);
  if (index < 0) return;
  state.rows[index] = r;
  if (r.pedido) renderRows();
  else $('linhas').children[index].replaceWith(orderRow(r));
}
async function refreshItem(r, msg) {
  if ($('dialogo').open) $('dialogo').close();
  try {
    const params = localFilters(new URLSearchParams({item:r.item,busca:$('busca').value.trim()}));
    const data = await api('api/pedidos?'+params);
    if (data.items.length === 1 && data.items[0].item === r.item) replaceRow(data.items[0]);
    else await load(state.page);
  } catch (e) {
    if (state.context) {
      state.selected.delete(r.item);
      const tr = [...$('linhas').children].find(el => el.dataset.item === r.item);
      if (tr) for (const control of tr.querySelectorAll('input, button')) control.disabled = true;
    }
    throw new Error(msg+' Atualize a lista para ver a situação atual. '+e.message);
  }
  say(msg);
}
async function setConference(r, checked) {
  if(groupedOrigin()) {
    await api(prescriptionPath(r)+(checked?'/conferir':'/retirar-conferencia'),'POST',{paciente:r.noPaciente,anterior:r.vinculo||0});
    state.rows=state.rows.map(sibling=>sibling.pedido===r.pedido?{...sibling,vinculo:r.noPaciente,noPaciente:r.noPaciente,
      correspondencias:1,conferido:checked}:sibling);
    renderRows();
    return;
  }
  await api(service+'conferir','PUT',{integracaoId:source(),idItemPedido:r.item,conferido:checked,paciente:r.noPaciente||null},true);
  if (!checked) state.selected.delete(r.item);
  replaceRow({...r,conferido:checked});
}
async function confer(r) {
  await setConference(r,!r.conferido);
  if ($('dialogo').open) $('dialogo').close();
  say('Conferência do pedido '+r.item+' atualizada.');
}
function confirmSelected() {
  const selected=state.rows.filter(r=>state.selected.has(r.item) && canConfirm(r) && !r.conferido);
  const rows=groupedOrigin()?[...new Map(selected.map(r=>[r.pedido,r])).values()]:selected;
  if (!rows.length) return;
  const out = show('Conferir selecionados',rows.length+' pedido(s) · '+$('origem').selectedOptions[0].text);
  out.append(dom('p',isUnimed()?'Conferir o paciente de cada solicitação selecionada? A conferência vale para todos os seus materiais.':'Confirma a conferência de '+rows.length+' pedido(s) pendente(s) com paciente identificado nesta página?'));
  out.append(button('Confirmar pedidos selecionados',async()=>{
    let done = 0;
    for (const r of rows) {
      try { await setConference(r,true); }
      catch (e) {
        if ($('dialogo').open) $('dialogo').close();
        throw new Error(done+' de '+rows.length+' confirmados. Verifique o pedido '+(r.pedido||r.item)+' antes de continuar. '+e.message);
      }
      done++;
    }
    $('dialogo').close(); say(done+' pedido(s) conferido(s).');
  },'primary'));
}
function show(title, subtitle, identification=false) {
  $('dialogo').classList.remove('agenda-list','order-detail');
  $('dialogo').classList.toggle('identification',identification);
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

async function existingExamDialog(r) {
  const origin=source(), workUnit=unit();
  const out=show('Associar exame existente','Pedido '+orderName(r));
  out.append(fields([['Paciente',r.paciente],['Cadastro IAP',r.noPaciente],['Material',r.procedimento]]));
  const form=dom('form',null,'toolbar'), search=field(form,'Número do exame','','search');
  search.maxLength=9;
  const submit=dom('button','Pesquisar'); submit.type='submit'; form.append(submit);
  const results=dom('div'); results.setAttribute('aria-live','polite');
  out.append(form,dom('p','Pesquise com ou sem a letra inicial. Para uma ficha do paciente 0 (Reservado), informe o código completo com a letra.','muted'),results);
  async function list(before) {
    const value=search.value.trim().toUpperCase();
    if (!/^[A-Z0-9]{0,9}$/.test(value)) throw new Error('Confira o número do exame.');
    const params=new URLSearchParams({origem:origin,item:isTasy()?r.sequenciaId:r.item,paciente:r.noPaciente,busca:value});
    if (before) params.set('antes',before);
    const data=await api('api/exames/disponiveis?'+params);
    results.replaceChildren();
    for (const exam of data.items) {
      const line=dom('div',null,'section');
      line.append(dom('strong',exam.exame+(exam.arquivado?' · Arquivado':'')+(exam.reservado?' · Reservado':'')),
        dom('small',[day(exam.data),exam.tipo,exam.medico,exam.dataSaida?'Saída em '+day(exam.dataSaida):null].filter(Boolean).join(' · '),'muted'));
      line.append(button('Selecionar '+exam.exame,()=>{
        const panel=show('Confirmar associação','Pedido '+orderName(r));
        panel.append(fields([['Exame',exam.exame+(exam.arquivado?' · Arquivado':'')],['Paciente',r.paciente],['Cadastro IAP',r.noPaciente],
          ['Material',r.procedimento],['Unidade de trabalho',unitName(workUnit)],
          ...(exam.dataSaida?[['Data de saída',day(exam.dataSaida)]]:[])]));
        panel.append(dom('p',exam.reservado?'A ficha do paciente 0 (Reservado) será preenchida com o paciente conferido e os dados deste pedido.':
          'O exame já pertence a este paciente. Será criado o vínculo com este item.'));
        panel.append(dialogFooter(button('Voltar',()=>existingExamDialog(r)),button('Confirmar associação',async()=>{
          await api('api/exames/associar','POST',{origem:origin,item:isTasy()?r.sequenciaId:r.item,paciente:r.noPaciente,unidade:workUnit,exame:exam.exame,reservado:Boolean(exam.reservado)});
          await finish('Exame '+exam.exame+' associado ao pedido '+orderName(r)+'.');
        },'primary')));
      }));
      results.append(line);
    }
    for (const exam of data.indisponiveis || []) {
      results.append(dom('p',exam.exame+' · '+exam.motivo));
    }
    if (!data.items.length && !data.indisponiveis?.length) {
      results.append(dom('p',value?'Nenhum exame disponível com esse número para o cadastro IAP #'+r.noPaciente+'.':
        'Nenhum exame disponível para o cadastro IAP #'+r.noPaciente+'.'));
    }
    if (data.proxima) results.append(button('Próximos exames',()=>list(data.items.at(-1).exame)));
  }
  form.onsubmit=e=>{e.preventDefault();action(()=>list());};
  await list(); search.focus();
}

async function details(r) {
  const sal=!groupedOrigin();
  const d=sal ? (r.dadosOrigem || await api('api/salutem/'+source()+'/pedidos/'+r.item)) : null;
  const out=show(r.paciente || 'Pedido', 'Pedido '+orderName(r)+' · '+$('origem').selectedOptions[0].text);
  if (sal) {
    $('dialogo').classList.add('agenda-list','order-detail');
    orderSection(out,'Paciente',[['Nome',d.nm_paciente??r.paciente],['Nome social',d.nm_social],
      ['Nascimento',day(d.dt_nascimento??r.nascimento)],['Sexo',sexLabel(d.sexo??r.sexo)],['CPF',d.cpf??r.cpf],
      ['Celular',d.celular??r.celular],['Prontuário',d.prontuario],['Cadastro IAP',r.noPaciente]]);
    orderSection(out,'Solicitante',[['Médico',d.nm_medico??r.medico],['CRM',d.crm_medico],
      ['Especialidade',d.especialidade],['Procedência',d.procedencia]]);
    orderSection(out,'Pedido',[['Data do pedido no Salutem',day(d.dt_pedido??r.data)],['Importação no IAP',received(r,state.remote)],
      ['Código do exame na origem',d.id_exame],['Procedimento',d.exame??r.procedimento],
      ['Material biológico',d.material_biologico],['Dados clínicos',d.observacao_pedido??r.clinica],['Nº do exame IAP',r.exame],
      ['ID IAP na origem',d.id_iap],['Importado na origem',d.importado]]);
  } else {
    out.append(fields([[(isManual() || isSabin())?'Data do pedido':isTasy()?'Data da prescrição':'Recebimento na FastAPI',day(r.data)],['Importação no IAP',received(r,state.remote)],
      ['Procedimento',r.procedimento],['Nascimento',day(r.nascimento)],['Nº do exame',r.exame]]),
      button('Ver pedido completo',()=>completeOrder(r)));
  }
  if (r.pacienteNovo) out.append(dom('span','Novo · cadastrado na importação','tag ok'));
  if (r.revisaoPaciente) out.append(dom('p',r.revisaoPaciente));
  if (!sal && r.clinica) out.append(dom('h3','Dados clínicos'),dom('p',r.clinica,'notes'));
  if (state.remote) return;
  if (r.motivoCancelamento) out.append(dom('h3','Cancelamento do pedido'),
    fields([['Motivo',r.motivoCancelamento],['Responsável',r.canceladoPor],['Cancelado em',importTime(r.canceladoEmUtc)]]));
  if (canIdentify(r)) {
    const a=dom('div',null,'actions');
    if (!r.pedido) a.append(button('Identificar paciente',()=>patient(r)));
    if (canAssociate(r)) a.append(button('Associar exame existente',()=>existingExamDialog(r)));
    if (!r.pedido && canConfirm(r)) a.append(button(r.conferido?'Retirar conferência':'Confirmar conferência',()=>confer(r),'primary'));
    if (a.childElementCount) out.append(a);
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
          await refreshItem(r,'Unidade de '+name+' registrada.');
        }));
      }
    }
    if (permission('operar')) a.append(button('Emitir etiqueta',()=>labelDialog([r])));
    if (!r.enviado && permission('cancelar')) a.append(button('Desassociar exame',()=>cancelDialog(r)));
    out.append(a);
  }
  out.append(button('Ver histórico',async()=>{
    const rows=await api('api/historico?'+new URLSearchParams({origem:source(),item:r.item}));
    const list=show('Histórico do pedido','Pedido '+orderName(r));
    for(const ev of rows) {
      const block=dom('div',null,'section');
      const when=importTime(ev.data);
      block.append(dom('strong',ev.operacao+(ev.exame?' · '+ev.exame:'')),dom('small',when+' · '+ev.usuario,'muted'));
      if(ev.unidade!=null) block.append(dom('div',unitName(ev.unidade)));
      if(ev.motivo) block.append(dom('p',ev.motivo));list.append(block);
    }
    if (!rows.length) list.append(dom('p','Nenhuma operação registrada pelo integrador.'));
  }));
}
async function deliveryDialog(r) {
  if (isUnimed()) {
    const out=show('Enviar laudo à Unimed Piracicaba','Pedido '+orderName(r));
    out.append(fields([['Paciente',r.paciente],['Exame',r.exame],['Código pai',r.codigoPai],['Código do item',r.codigo]]));
    out.append(dom('p','O PDF deste exame será transmitido à Unimed Piracicaba.'));
    out.append(button('Confirmar envio real',async()=>{
      const result=await api('api/unimed/laudos/enviar','POST',binding(r));
      await refreshItem(r,result.mensagem);
      if(result.estado!=='ENVIADO') say(result.mensagem,true);
    },'primary'));
    return;
  }
  const target = await api('api/laudos/preparar-simulacao?'+new URLSearchParams(binding(r)));
  const out = show(isSabin()?'Simular envio ao Albert Sabin':isTasy()?'Simular envio ao Sepaco':isUnimed()?'Simular envio à Unimed':'Simular envio ao AME','Pedido '+orderName(r));
  out.append(fields([['Exame',r.exame],['Paciente',r.paciente],['Origem',$('origem').selectedOptions[0].text],
    ['Prontuário na origem',target.prontuario]]));
  out.append(dom('p','O Delphi gera o PDF. O aceite dá baixa no caderno da homologação. A recusa mantém o pedido disponível para nova tentativa. A simulação é local.'));
  const format=isTasy()?tasyReportFormat(out):null;
  const actions = dom('div',null,'actions');
  for (const [cenario,label] of [['negativo','Simular recusa (HTTP 422)'],['positivo','Simular aceite (HTTP 200)']]) {
    actions.append(button(label,async()=>{
      let result;
      try {
        result = await api('api/laudos/simular','POST',{...binding(r),cenario,...(format?{modo:format.value}:{})});
      } catch (error) {
        await refreshItem(r,error.message); say(error.message,true); return;
      }
      if (format?.value==='concatenado') await finish(result.mensagem);
      else await refreshItem(r,result.mensagem);
      if (result.estado==='FALHA' && !(isSabin() && cenario==='negativo' && result.http_status===422)) say(result.mensagem,true);
    },cenario==='positivo'?'primary':''));
  }
  out.append(actions);
}
function deliveryReview(r) {
  const out = show(isUnimed()?'Conferir entrega na Unimed':'Conferir entrega no Salutem','Pedido '+orderName(r)+' · '+r.exame);
  out.append(dom('p','Confira o prontuário no sistema de origem e registre o resultado da verificação.'));
  const reason = field(out,'Como o recebimento foi verificado?','');
  reason.maxLength=300;
  const actions=dom('div',null,'actions');
  for (const [label,received] of [['Origem confirmou o recebimento',true],['Origem confirmou que não recebeu',false]]) {
    actions.append(button(label,async()=>{
      if (!reason.value.trim()) throw new Error('Informe o resultado da verificação.');
      const result=await api('api/laudos/conferir-entrega','POST',{...binding(r),tentativa:r.tentativaEnvio,
        recebido:received,motivo:reason.value.trim()});
      await refreshItem(r,result.mensagem);
    }));
  }
  out.append(actions);
}
async function orderCancelDialog(rows,whole=false) {
  if (!rows.length || (!whole && !rows.every(canCancel))) return;
  if(isTasy() && !whole) {
    const items=await api('api/tasy/'+source()+'/cancelamento/itens','POST',{sequencias:[...new Set(rows.map(r=>r.sequenciaId))]});
    return orderCancelDialog(items,true);
  }
  const out=show(isTasy()?'Cancelar '+new Set(rows.map(r=>r.sequenciaId)).size+' sequência(s) do Sepaco':isUnimed()?'Cancelar '+rows.length+' item(ns) da Unimed':rows.length===1?'Cancelar pedido '+rows[0].item:'Cancelar '+rows.length+' pedidos',$('origem').selectedOptions[0].text);
  out.append(dom('p',isUnimed()?'Os itens selecionados sairão da fila. O motivo ficará no histórico de cada item.':'Os pedidos sairão da fila do IAP. O motivo ficará no histórico de cada pedido.'),
    dom('p','Pedidos: '+[...new Set(rows.map(orderName))].join(', ')));
  if(isUnimed() && !whole) out.append(button('Incluir todos os itens desses pedidos',async()=>{
    const all=await api('api/unimed/'+source()+'/cancelamento/itens','POST',{pedidos:[...new Set(rows.map(r=>r.pedido))]});
    orderCancelDialog(all,true);
  }));
  const existing=rows.filter(r=>r.exame && (r.origemVinculo==='paciente' || (isTasy() && !r.origemVinculo))).map(r=>r.exame);
  if(existing.length) out.append(dom('p','O vínculo com o pedido será retirado dos exames '+existing.join(', ')+'. As fichas desses pacientes serão preservadas.'));
  if (isTasy()) out.append(dom('p','O cancelamento abrange as sequências selecionadas e todos os exames listados.'));
  const exams=rows.filter(r=>r.exame && r.origemVinculo!=='paciente' && (!isTasy() || r.origemVinculo)).map(r=>r.exame);
  if (exams.length) out.append(dom('p','As reservas '+exams.join(', ')+' serão desassociadas. As fichas voltarão ao paciente 0 (Reservado) e os dados clínicos copiados do pedido serão retirados.'));
  const label=dom('label','Motivo do cancelamento'), reason=dom('textarea');
  reason.rows=3; reason.maxLength=300; reason.required=true; label.append(reason);
  const confirm=button('Confirmar cancelamento',async()=>{
    if (!reason.value.trim()) throw new Error('Informe o motivo do cancelamento.');
    const result=await api('api/pedidos/cancelar','POST',{origem:source(),
      pedidos:rows.map(r=>({item:r.item,exame:r.exame||null})),motivo:reason.value.trim()});
    if (isTasy()) {
      await finish(new Set(rows.map(r=>r.sequenciaId)).size+' sequência(s) cancelada(s).');
      return;
    }
    await finish(result.cancelados+(isUnimed()?' item(ns) cancelado(s).':' pedido(s) cancelado(s).')+(result.jaCancelados?' Já cancelados: '+result.jaCancelados+'.':''));
  },'danger');
  out.append(label,dialogFooter(confirm));
  reason.focus();
}
function cancelDialog(r) {
  const out=show('Desassociar exame '+r.exame,'Pedido '+orderName(r));
  out.append(dom('p',(r.origemVinculo==='paciente' || (isTasy() && !r.origemVinculo))?'O vínculo com o pedido será retirado. A ficha existente do paciente será preservada.':r.origemVinculo==='reservado'?'A ficha preenchida na associação voltará ao paciente 0 (Reservado).':'O exame mantém o número e passa ao paciente e ao médico 0 (Reservado). Os dados clínicos do pedido serão limpos da ficha do exame.'));
  const label=dom('label','Motivo da desassociação'), reason=dom('textarea'); reason.maxLength=300; reason.rows=3;label.append(reason);
  const actions=dom('div',null,'actions');
  actions.append(button('Voltar',()=>details(r)),button('Confirmar desassociação',async()=>{
    if (!reason.value.trim()) throw new Error('Informe o motivo.');
    await api('api/desassociar','POST',{...binding(r),motivo:reason.value.trim()});
    await finish('Exame '+r.exame+' desassociado. '+(r.pedido?'Confira os demais vínculos na fila.':'Pedido disponível para nova conferência.'));
  },'danger'));out.append(label,actions);
}
function field(parent,label,value,type='text') {
  const l=dom('label',label), i=dom('input');i.type=type;i.value=value||'';l.append(i);parent.append(l);return i;
}
function sexLabel(value) {
  const raw = String(value ?? '').trim();
  switch (raw.toUpperCase()) {
    case 'F': case 'FEMININO': case '1': return 'Feminino';
    case 'M': case 'MASCULINO': case '2': return 'Masculino';
    case '': case '0': return '—';
    default: return raw;
  }
}
function patientData(title, name, person, isIdentified=false) {
  const card = dom('section',null,'patient-card');
  const heading = dom('h3',name || 'Nome não informado',isIdentified ? 'identified-name' : '');
  card.append(dom('p',title,'eyebrow'),heading);
  const facts = dom('dl',null,'patient-data');
  const cpf = String(person.cpf ?? '').trim().replace(/^(\d{3})(\d{3})(\d{3})(\d{2})$/,'$1.$2.$3-$4');
  const cell = String(person.celular ?? '').trim().replace(/^(\d{2})(\d{4,5})(\d{4})$/,'($1) $2-$3');
  for (const [label,value] of [['Nascimento',day(person.nascimento)],['CPF',cpf],['Celular',cell],['Sexo',sexLabel(person.sexo)]]) {
    const field = dom('div');
    field.append(dom('dt',label),dom('dd',value || '—'));
    facts.append(field);
  }
  card.append(facts);
  return card;
}
async function patient(r) {
  const mv=Boolean(r.pedido);
  const reference = patientData('Paciente da prescrição',r.paciente,r);
  const form = dom('form',null,'patient-search');
  const search = field(form,'Nome para pesquisa',(r.paciente || '').slice(0,80),'search');
  search.maxLength = 80;
  const results = dom('div',null,'patient-results');
  results.setAttribute('role','region');
  results.setAttribute('aria-label','Cadastros encontrados');
  results.tabIndex = 0;

  function showSearch() {
    const out = show('Identificação do paciente',mv?'Solicitação '+r.pedido:'Pedido '+orderName(r),true);
    out.append(reference,form,results);
  }
  function selectCandidate(x) {
    const scroll = results.scrollTop;
    const panel = show(mv?'Conferir paciente da solicitação':'Confirmar vínculo',mv?'Solicitação '+r.pedido:'Pedido '+orderName(r));
    const compare = dom('div',null,'patient-comparison');
    compare.append(patientData('Paciente da prescrição',r.paciente,r),patientData('Cadastro IAP #'+x.noPaciente,x.nome,x));
    panel.append(compare);
    const reason = field(panel,'Justificativa em caso de divergência','');
    reason.maxLength=300;
    const actions = dom('div',null,'actions');
    actions.append(button('Voltar aos candidatos',()=>{
      showSearch();
      results.scrollTop = scroll;
    }),button('Confirmar paciente',async()=>{
      if (x.classificacao!=='OK' && !reason.value.trim()) throw new Error('Informe a justificativa da divergência.');
      if (mv) {
        await api(prescriptionPath(r)+'/conferir','POST',
          {anterior:r.vinculo||0,paciente:x.noPaciente,justificativa:reason.value.trim()});
        await finish('Pedido conferido com o paciente IAP #'+x.noPaciente+'.');
        return;
      }
      await api(service+'pacientes/associar','POST',{integracaoId:source(),idItemPedido:r.item,noPaciente:x.noPaciente,justificativa:reason.value.trim()||null},true);
      await refreshItem(r,'Paciente vinculado. Confira o pedido antes de reservar.');
    },'primary'));
    panel.append(actions);
  }
  async function lookup() {
    results.replaceChildren(dom('p','Pesquisando cadastros…','muted'));
    results.setAttribute('aria-busy','true');
    try {
      const data = mv ? await api(prescriptionPath(r)+'/pacientes?'+new URLSearchParams({busca:search.value.trim()}))
        : await api('api/pacientes?'+new URLSearchParams({origem:source(),item:r.item,busca:search.value.trim()}));
      const cards = [], dateOnly = [];
      const reasons = {
        nomeData:'Nome pesquisado e nascimento coincidem', semelhanteData:'Nome semelhante e mesmo nascimento',
        cpf:'Mesmo CPF da prescrição', prescricao:'Nome e nascimento da prescrição coincidem',
        nome:'Correspondência pelo nome pesquisado', data:'Mesmo nascimento'
      };
      for (const x of data.candidatos) {
        if (!(Number(x.noPaciente)>0)) continue;
        const linked = x.vinculado || (identified(r) && r.noPaciente === x.noPaciente);
        const card = patientData('Cadastro IAP #'+x.noPaciente,x.nome,x,linked);
        const controls = dom('div',null,'candidate-actions');
        controls.append(dom('span',linked?'Paciente identificado':reasons[x.criterio] || 'Verificar cadastro',
          'tag '+(linked || x.classificacao==='OK'?'ok':'warn')),button('Selecionar cadastro',()=>selectCandidate(x)));
        card.append(controls);
        if (x.criterio === 'data' && !linked) dateOnly.push(card);
        else cards.push(card);
      }
      if (dateOnly.length) {
        if (!cards.length) cards.push(dom('p','Nenhum cadastro semelhante ao nome pesquisado.','muted'));
        const other = dom('details',null,'birth-matches');
        other.append(dom('summary','Outros cadastros com o mesmo nascimento ('+dateOnly.length+')'),...dateOnly);
        cards.push(other);
      }
      results.replaceChildren(...(cards.length ? cards : [dom('p','Nenhum cadastro encontrado.','muted')]));
      results.scrollTop = 0;
    } catch (error) {
      results.replaceChildren();
      throw error;
    } finally {
      results.removeAttribute('aria-busy');
    }
  }
  const submit = dom('button','Pesquisar','primary');
  submit.type = 'submit';
  form.append(submit);
  if (!mv || !r.vinculo) form.append(button('Novo cadastro',()=>newPatient(r)));
  form.onsubmit = e=>{e.preventDefault();action(lookup);};
  showSearch();
  await lookup();
}
function newPatient(r) {
  const out=show('Cadastrar paciente',r.pedido?'Solicitação '+r.pedido:'Pedido '+orderName(r)), grid=dom('div',null,'dialog-fields');
  const name=field(grid,'Nome completo',r.paciente), birth=field(grid,'Nascimento',(r.nascimento||'').slice(0,10),'date');
  const sexLabel=dom('label','Sexo'), sex=dom('select');
  sex.append(new Option('Selecione',''),new Option('Feminino','1'),new Option('Masculino','2'));
  sexLabel.append(sex);grid.append(sexLabel);
  const cpf=field(grid,'CPF',r.cpf), celular=field(grid,'Celular',r.celular), reason=field(grid,'Justificativa em caso de divergência','');
  out.append(grid,button('Confirmar novo cadastro',async()=>{
    if (!name.value.trim()||!birth.value||!sex.value) throw new Error('Informe nome, nascimento e sexo.');
    const nome=name.value.trim().toLocaleLowerCase('pt-BR').replace(/(^|[\s’-]|')\p{L}/gu,x=>x.toLocaleUpperCase('pt-BR'));
    if(groupedOrigin()) {
      await api(prescriptionPath(r)+'/paciente','POST',{nome,nascimento:birth.value,sexo:Number(sex.value),
        cpf:cpf.value||null,celular:celular.value||null,justificativa:reason.value.trim()});
      await finish('Paciente cadastrado e solicitação conferida.');return;
    }
    await api(service+'pacientes/cadastrar','POST',{integracaoId:source(),idItemPedido:r.item,nome,nascimento:birth.value,
      sexo:Number(sex.value),cpf:cpf.value||null,celular:celular.value||null,justificativa:reason.value||null},true);
    await refreshItem(r,'Paciente cadastrado e vinculado ao pedido.');
  },'primary'));
}
function batch(rows=state.rows.filter(r=>state.selected.has(r.item))) {
  const ids=rows.map(r=>r.item);
  if (!ids.length) return;
  if (isTasy()) return tasyReserveDialog(rows);
  const remote=state.remote;
  const out=show(remote?'Importar pedidos':'Reservar exames',$('origem').selectedOptions[0].text);
  out.append(dom('p',remote?'Importar '+ids.length+' pedido(s) do Salutem?':'Gerar um número IAP para cada '+(groupedOrigin()?'item':'pedido')+' da seleção ('+ids.length+')?'));
  if(!remote) out.append(fields([['Unidade de reserva',unitName(unit())],['Tipo de exame',$('tipo').selectedOptions[0].text]]));
  out.append(button(remote?'Confirmar importação':'Confirmar reserva',async()=>{
    if(remote){
      await api('api/salutem/'+source()+'/importar','POST',{itens:ids});
      state.remote=false; $('status').value='pendentes'; state.page=1; await finish('Pedidos importados para conferência.');
    }else{
      const items=(isUnimed() || isSabin() || isManual())?await api('api/'+(isManual()?'manual':isSabin()?'sabin':'unimed')+'/'+source()+'/reservas','POST',{
        itens:rows.map(r=>({item:r.item,paciente:r.noPaciente})),unidade:unit(),tipo:Number($('tipo').value)})
        :await api('api/reservas','POST',{origem:source(),itens:ids,unidade:unit(),tipo:Number($('tipo').value)});
      $('status').value='reservados';state.page=1;await finish('Exames reservados: '+items.map(x=>x.exame).join(', '));
    }
  },'primary'));
}

$('login').onsubmit=e=>{ e.preventDefault();action(async()=>{
  try { await api('api/acesso/login','POST',{user:$('login-id').value.trim(),password:$('senha').value},true); }
  finally { $('senha').value=''; } await start();
}); };
$('sair').onclick=()=>action(async()=>{await api('api/acesso/logout','POST',{},true);loginScreen();});
$('unidade').onchange=()=>action(async()=>{sessionStorage.setItem('integracao-unidade',$('unidade').value);if (groupedOrigin() || !$('unidade').value || !$('pagina').textContent) await load();});
$('origem').onchange=()=>action(async()=>{sessionStorage.setItem('integracao-origem',$('origem').value);state.remote=false;$('status').value='abertos';await load();});
$('importar-tasy').onclick=()=>action(async()=>{
  const result=await api('api/importacoes/'+source()+'/executar','POST',{});
  await showImports('execucoes',0,result.nova?'Consulta de pendências do Sepaco solicitada.':'Já há uma consulta do Sepaco na fila.');
});
$('buscar').onclick=()=>action(()=>load());
$('busca').onkeydown=e=>{if(e.key==='Enter')$('buscar').click();};
for (const id of ['status','data-por','inicio','fim']) $(id).onchange=()=>action(()=>load());
for (const [id,remote] of [['local',false],['externo',true]]) $(id).onclick=()=>action(async()=>{
  if (inLabelQueue()) $('status').value='abertos';
  state.remote=remote; await load();
});
$('controle-etiquetas').onclick=()=>action(async()=>{
  state.remote=false; $('status').value='etiquetas_pendentes'; await load();
});
$('tipo').onchange=controls;
$('todos').onchange=()=>{const checked=$('todos').checked;for(const c of $('linhas').querySelectorAll('input:enabled')) {c.checked=checked;c.onchange();}};
$('conferir-lote').onclick=()=>action(confirmSelected);
$('cancelar-lote').onclick=()=>action(()=>orderCancelDialog(state.rows.filter(r=>state.selected.has(r.item))));
$('lote').onclick=()=>action(batch);
$('anterior').onclick=()=>action(()=>load(state.page-1));
$('proxima').onclick=()=>action(()=>load(state.page+1));
$('fechar').onclick=()=>$('dialogo').close();
$('dialogo').oncancel=e=>{if(state.saving)e.preventDefault();};
start().catch(e=>say(e.message,true));

async function settingsDialog() {
  const config=await api('api/configuracoes');
  const out=show('Configurações','Integrações');
  const labelForm=dom('form');
  labelForm.append(dom('h3','Etiquetas'),dom('p','Aplicado a todas as origens e impressoras.'));
  const grid=dom('div',null,'dialog-fields');
  const format=dom('label','Tipo de código'), symbol=dom('select');
  symbol.append(new Option('Data Matrix','datamatrix'),new Option('QR Code','qr'));
  symbol.value=config.etiqueta.simbolo;
  format.append(symbol); grid.append(format);
  const font=field(grid,'Fonte do número do exame (pt)',config.etiqueta.fonte,'number');
  const size=field(grid,'Lado do código (mm)',config.etiqueta.lado,'number');
  for (const [control,min,max] of [[font,4,24],[size,6,17]]) {
    control.min=min; control.max=max; control.step='any'; control.placeholder='Padrão do modelo';
  }
  const submit=dom('button','Salvar etiqueta','primary');
  const labelMessage=dom('p',null,'muted'); labelMessage.setAttribute('role','status');
  labelForm.append(grid,dom('p','Campos em branco usam o padrão do modelo. Em etiquetas pequenas, os tamanhos são reduzidos para caber.' ,'muted'),
    dialogFooter(submit,labelMessage));
  labelForm.onsubmit=e=>{e.preventDefault();action(async()=>{
    await api('api/configuracoes/etiqueta','POST',{simbolo:symbol.value,fonte:font.value===''?null:font.valueAsNumber,
      lado:size.value===''?null:size.valueAsNumber});
    labelMessage.textContent='Etiqueta salva para todas as origens.';
  });};
  out.append(labelForm,dom('h3','Pacientes por integração'),dom('p',
    'As opções valem para os próximos pedidos importados. Cadastros semelhantes ou divergentes ficam para conferência manual.'));
  if (!config.origens.length) out.append(dom('p','Nenhuma integração ativa para configurar.'));
  for (const origin of config.origens) {
    const group=dom('fieldset',null,'patient-policy');
    group.append(dom('legend',origin.nome));
    function toggle(label,value) {
      const wrap=dom('label'), check=dom('input'); check.type='checkbox'; check.checked=Boolean(value);
      wrap.append(check,document.createTextNode(label)); group.append(wrap); return check;
    }
    const check=toggle('Conferir automaticamente o paciente identificado',origin.conferir);
    const create=toggle('Cadastrar paciente não encontrado e marcar como Novo',origin.cadastrar);
    const feedback=dom('span',null,'muted'); feedback.setAttribute('role','status');
    const save=button('Salvar '+origin.nome,async()=>{
      await api('api/configuracoes/pacientes/'+origin.id,'POST',{conferir:check.checked,cadastrar:create.checked});
      feedback.textContent='Configuração salva.';
    });
    group.onchange=()=>feedback.textContent='';
    group.append(dialogFooter(save,feedback)); out.append(group);
  }
}
$('configuracoes').onclick=()=>action(settingsDialog);

function reprintReason(parent) {
  const label=dom('label','Motivo da reimpressão');
  const input=dom('textarea');
  input.required=true; input.maxLength=200; input.rows=2;
  label.append(input); parent.append(label);
  return input;
}
function readReprintReason(input) {
  if (!input) return null;
  const value=input.value.trim();
  if (!value) {
    input.focus();
    throw new Error('Informe o motivo da reimpressão.');
  }
  return value;
}
async function recordPrint(lote,item,motivo) {
  const payload={origem:source(),lote};
  if (motivo) payload.motivo=motivo;
  if (item!=null) payload.item=item;
  await api('api/etiquetas/confirmar','POST',payload);
  $('dialogo').close();
  await load(state.page);
  if (inLabelQueue() && !state.rows.length && state.page>1) await load(1);
  say('Impressão confirmada.');
}
function confirmLabelDialog(r) {
  const out=show('Confirmar etiqueta',r.exame+' · Pedido '+r.item);
  out.append(dom('p','Confira a etiqueta física do exame '+r.exame+' gerada em '+importTime(r.etiquetaSolicitadaEm)+'.'));
  if (r.etiquetaMotivo) out.append(fields([['Motivo da reimpressão',r.etiquetaMotivo]]));
  const reason=r.etiquetaReimpressao && !r.etiquetaMotivo ? reprintReason(out) : null;
  out.append(dialogFooter(button('Confirmar impressão desta etiqueta',()=>recordPrint(r.etiquetaLotePendente,r.item,readReprintReason(reason)),'primary')));
}
function labelDialog(rows) {
  const out=show('Imprimir etiquetas',rows.length+' exame(s)');
  const repeats=rows.filter(r=>r.etiquetaSolicitadaEm);
  if (repeats.length) out.append(dom('p','Nova via para '+repeats.map(r=>r.exame).join(', ')+'.'+
    (repeats.length>1?' O mesmo motivo será registrado nesses exames.':'')));
  const reason=repeats.length ? reprintReason(out) : null;
  const grid=dom('div',null,'dialog-fields'), ml=dom('label','Impressora / modelo'), model=dom('select');
  for (const [v,k] of [['0718','Folha A4 · 0718 · 7 × 18'],['0925','Folha A4 · 0925 · 9 × 25'],['zebra','Zebra TLP2844 · rolo de 3 colunas']]) model.append(new Option(k,v));
  ml.append(model);grid.append(ml);out.append(grid);
  const inputs={};
  for (const [key,text] of Object.entries({esquerda:'Margem esquerda (mm)',topo:'Margem superior (mm)',intervalo_x:'Espaço entre colunas (mm)',intervalo_y:'Espaço entre linhas (mm)',posicao:'Posição inicial (1 = primeira etiqueta)'})) {
    inputs[key]=field(grid,text,'0','number'); inputs[key].step=key==='posicao'?'1':'0.1';inputs[key].min=key==='posicao'?'1':'0';
  }
  const orientationLabel = dom('label','Orientação do conteúdo na Zebra'), orientation = dom('select');
  for (const [value,label] of [[90,'Em pé · 90° à esquerda'],[270,'Em pé · 90° à direita'],[0,'Deitado · sem giro']]) orientation.append(new Option(label,value));
  const storedAngle = localStorage.getItem('iap-zebra-rotacao');
  orientation.value = ['0','90','270'].includes(storedAngle) ? storedAngle : '90';
  orientationLabel.append(orientation); grid.append(orientationLabel);
  const paper = dom('p',null,'muted');
  function printHint() {
    if (model.value !== 'zebra') { paper.textContent = 'Imprima em papel A4, em tamanho real (100%).'; return; }
    const width = 99 + Number(inputs.esquerda.value) + 2*Number(inputs.intervalo_x.value);
    const height = 19 + Number(inputs.topo.value) + Number(inputs.intervalo_y.value);
    const mm = n => n.toLocaleString('pt-BR',{maximumFractionDigits:1});
    paper.textContent = 'Papel no driver Zebra: '+mm(width)+' × '+mm(height)+' mm (largura × avanço). Use tamanho real (100%) e desative a rotação automática do leitor de PDF.';
  }
  for (const input of Object.values(inputs)) input.addEventListener('input',printHint);
  const defaults={'0718':[7,5,2,1],'0925':[7,5,1.5,1],zebra:[0,0,2,0]};
  function restore(){
    const saved=JSON.parse(localStorage.getItem('iap-etiquetas-'+model.value)||'null') || defaults[model.value];
    ['esquerda','topo','intervalo_x','intervalo_y'].forEach((k,i)=>inputs[k].value=saved[i]);
    inputs.posicao.value=1;
    orientationLabel.hidden = model.value !== 'zebra'; printHint();
  }
  model.onchange=restore; model.value=localStorage.getItem('iap-modelo-etiqueta')||'0718'; restore();
  out.append(paper);
  out.append(button(repeats.length?'Gerar PDF com nova via':'Gerar PDF',async()=>{
    const motivo=readReprintReason(reason);
    const layout={modelo:model.value};
    if (model.value === 'zebra') layout.rotacao_zebra = Number(orientation.value);
    for (const [k,input] of Object.entries(inputs)) {
      if(input.value===''||!input.checkValidity()) throw new Error('Confira as medidas e a posição inicial.');
      layout[k]=Number(input.value);
    }
    const response=await fetch('api/etiquetas',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({origem:source(),pedidos:rows.map(binding),layout,novasVias:repeats.map(r=>r.item),motivo})});
    if(!response.ok) {
      if(response.status===401)loginScreen();
      const data=await response.json();
      if (response.status===409) { $('dialogo').close(); await load(state.page); }
      throw new Error(typeof data.detail==='string'?data.detail:'Confira o modelo e as medidas.');
    }
    const id=response.headers.get('X-Lote'), blob=await response.blob(), url=URL.createObjectURL(blob);
    const a=dom('a','Baixar PDF novamente'); a.href=url;a.download='etiquetas.pdf';
    const confirmation=show('Conferir impressão','Etiquetas · '+rows.length+' exame(s)');
    const confirm=button('Confirmar impressão',()=>recordPrint(id),'primary');
    confirmation.append(dom('p','Após verificar as etiquetas na impressora, confirme o lote.'),dialogFooter(a,confirm));
    a.click(); $('dialogo').addEventListener('close',()=>URL.revokeObjectURL(url),{once:true});
    localStorage.setItem('iap-modelo-etiqueta',model.value);
    if (model.value === 'zebra') localStorage.setItem('iap-zebra-rotacao',orientation.value);
    localStorage.setItem('iap-etiquetas-'+model.value,JSON.stringify([layout.esquerda,layout.topo,layout.intervalo_x,layout.intervalo_y]));
    await load(state.page);
  },'primary'));
}
$('etiquetas').onclick=()=>action(()=>labelDialog(state.rows.filter(r=>state.selected.has(r.item))));

const scheduleOrigin = id => state.context.origens.find(o=>o.id===id)?.nome || 'Origem #'+id;
const plannedTime = value => value ? day(value)+' às '+value.slice(11,16) : '—';

function agendaList(title, subtitle) {
  const out=show(title,subtitle);
  $('dialogo').classList.add('agenda-list');
  return out;
}

function agendaTable(name, layout, headers, rows) {
  const viewport=dom('div',null,'agenda-scroll');
  viewport.tabIndex=0; viewport.setAttribute('role','region'); viewport.setAttribute('aria-label',name);
  const table=dom('table',null,'agenda-table '+layout);
  table.setAttribute('aria-label',name);
  const head=table.createTHead().insertRow();
  for(const header of headers) {
    const th=dom('th',header); th.scope='col'; head.append(th);
  }
  const body=table.createTBody();
  for(const cells of rows) {
    const row=body.insertRow();
    cells.forEach((content,index)=>{
      const cell=row.insertCell();
      cell.dataset.label=headers[index];
      cell.append(content??'—');
    });
  }
  viewport.append(table);
  return viewport;
}

function agendaPager(label, previous, next) {
  const bar=dom('div',null,'agenda-pager');
  const range=dom('span',label);
  range.setAttribute('aria-live','polite');
  bar.append(range);
  for(const [caption,fn] of [['Anterior',previous],['Próxima',next]]) {
    const control=button(caption,fn);
    control.disabled=!fn; bar.append(control);
  }
  return bar;
}

function scheduleBadge(text,tone='') {
  return dom('span',text,'tag '+tone);
}

async function showSchedule(view={list:'horarios',page:0,top:0}) {
  const data=await api('api/agenda');
  const canEdit=state.context.permissoes.agendar;
  function render(list,requestedPage=0,top=0) {
    const slots=list==='horarios';
    const label=slots?'Horários':'Últimas execuções';
    const records=data[list];
    const size=20, page=Math.max(0,Math.min(requestedPage,Math.ceil(records.length/size)-1));
    const start=page*size, visible=records.slice(start,start+size);
    const out=agendaList('Agendador de laudos','Horários diários · São Paulo');
    const tools=dom('div',null,'agenda-toolbar');
    const sections=dom('div',null,'agenda-sections');
    sections.setAttribute('role','group'); sections.setAttribute('aria-label','Visualização do agendador');
    for(const [key,title] of [['horarios','Horários'],['execucoes','Últimas execuções']]) {
      const choice=button(title,()=>render(key));
      choice.setAttribute('aria-pressed',String(key===list));sections.append(choice);
    }
    const actions=dom('div',null,'agenda-actions');
    let viewport;
    const currentView=()=>({list,page,top:viewport?.scrollTop||0});
    if(slots && canEdit) actions.append(button('Novo horário',()=>editSchedule(null,currentView()),'primary'));
    actions.append(button('Atualizar',()=>showSchedule(currentView())));tools.append(sections,actions);out.append(tools);
    if(!records.length) {
      out.append(dom('p',slots?'Nenhum horário cadastrado.':'Nenhuma execução registrada.','empty'));return;
    }
    let headers,rows;
    if(slots) {
      headers=['Horário','Situação','Integrações','Envio por origem','Responsável','Próxima execução'];
      if(canEdit) headers.push('Ações');
      rows=visible.map(slot=>{
        const cells=[dom('strong',slot.horario),scheduleBadge(slot.ativo?'Ativo':'Pausado',slot.ativo?'ok':''),
          slot.origens.map(scheduleOrigin).join(', '),[...new Set(slot.origens.map(id=>state.context.origens.some(o=>o.id===id && o.situacao==='unimed')?(slot.unimedReal?'Unimed real':'Unimed pausada'):(slot.cenario==='positivo'?'Aceite simulado':'Recusa simulada')))].join(' · '),
          slot.responsavel,slot.ativo?plannedTime(slot.proxima):'—'];
        if(canEdit) {
          const edit=button('Editar',()=>editSchedule(slot,currentView()));
          edit.setAttribute('aria-label','Editar '+slot.horario);cells.push(edit);
        }
        return cells;
      });
    } else {
      headers=['Data e hora','Integração','Situação','Pedidos','Aceites','Falhas','Ignorados','Ações'];
      rows=visible.map(run=>{
        const status=run.erro?'Falha':run.encerrada?'Concluída':run.preparada?'Em execução':'Na fila';
        const situation=dom('div');
        situation.append(scheduleBadge(status,run.erro?'fail':run.encerrada?'':'warn'));
        if(run.erro) situation.append(dom('small',run.erro));
        return [plannedTime(run.prevista),scheduleOrigin(run.origem),situation,run.total,run.aceites,
          dom('span',run.falhas,run.falhas?'agenda-failure':''),run.ignorados,
          run.total?button('Ver pedidos',()=>showRunItems(run,currentView())):'—'];
      });
    }
    viewport=agendaTable(label,slots?'agenda-slots':'agenda-runs',headers,rows);
    out.append(viewport,agendaPager((start+1)+'–'+(start+visible.length)+' de '+records.length,
      page>0?()=>render(list,page-1):null,start+size<records.length?()=>render(list,page+1):null));
    viewport.scrollTop=top;
  }
  render(view.list,view.page,view.top);
}

function tasyReportFormat(parent,current='unitario') {
  const label=dom('label','Laudos do Sepaco'),select=dom('select');
  select.append(new Option('Um PDF por exame','unitario'),new Option('PDF concatenado por sequência','concatenado'));
  select.value=current;label.append(select);parent.append(label);return select;
}
function editSchedule(slot,view) {
  const out=show(slot?'Editar horário':'Novo horário','Agendador de laudos · São Paulo');
  const grid=dom('div',null,'dialog-fields');
  const clock=field(grid,'Horário diário',slot?.horario,'time');
  const group=dom('fieldset',null,'schedule-origins');
  group.append(dom('legend','Integrações deste horário'));
  const choices=[];
  const origins=state.context.origens.filter(o=>['unimed','salutem','tasy','sabin'].includes(o.situacao) || slot?.origens.includes(o.id));
  for(const o of origins) {
    const label=dom('label',o.nome+(['unimed','salutem','tasy','sabin'].includes(o.situacao)?'':' (indisponível)'));
    const check=dom('input');check.type='checkbox';check.value=String(o.id);
    check.checked=Boolean(slot?.origens.includes(o.id));label.prepend(check);group.append(label);choices.push(check);
  }
  if(!origins.length) group.append(dom('p','Nenhuma integração habilitada.'));
  grid.append(group);
  const mode=tasyReportFormat(grid,slot?.tasyModo||'unitario');
  const tasySelected=()=>choices.some(c=>c.checked && state.context.origens.some(o=>o.id===Number(c.value) && o.situacao.startsWith('tasy')));
  const updateMode=()=>{mode.parentElement.hidden=!tasySelected();};group.onchange=updateMode;updateMode();
  const resultLabel=dom('label','Retorno simulado'),scenario=dom('select');
  scenario.append(new Option('Aceite (HTTP 200)','positivo'),new Option('Recusa (HTTP 422)','negativo'));
  scenario.value=slot?.cenario||'positivo';resultLabel.append(scenario);grid.append(resultLabel);
  const activeLabel=dom('label','Horário ativo','schedule-check'),active=dom('input');active.type='checkbox';
  active.checked=slot?.ativo??true;activeLabel.prepend(active);grid.append(activeLabel);
  const realLabel=dom('label','Enviar laudos reais à Unimed neste horário','schedule-check'),real=dom('input');
  real.type='checkbox';real.checked=Boolean(slot?.unimedReal);realLabel.prepend(real);grid.append(realLabel);
  const sync=()=>{
    updateMode();
    const systems=origins.filter((o,i)=>choices[i].checked).map(o=>o.situacao);
    realLabel.hidden=!systems.includes('unimed');
    resultLabel.hidden=!systems.some(s=>s!=='unimed');
  };
  group.onchange=sync;sync();out.append(grid);
  const actions=dom('div',null,'actions');
  actions.append(button('Voltar',()=>showSchedule(view)),button('Salvar horário',async()=>{
    const selected=choices.filter(c=>c.checked).map(c=>Number(c.value));
    if(!clock.value || !selected.length) throw new Error('Informe o horário e selecione ao menos uma integração.');
    const payload={horario:clock.value,origens:selected,ativo:active.checked,cenario:scenario.value,unimedReal:!realLabel.hidden && real.checked};
    if(tasySelected()) payload.tasyModo=mode.value;
    if(slot) Object.assign(payload,{id:slot.id,versao:slot.versao});
    await api('api/agenda','POST',payload);await showSchedule(view);
  },'primary'));out.append(actions);
}

async function showRunItems(run,view,cursors=['0']) {
  const page=await api('api/agenda/execucoes/'+run.id+'/itens?depois='+cursors.at(-1));
  const out=agendaList('Pedidos da execução',scheduleOrigin(run.origem)+' · '+plannedTime(run.prevista));
  const tools=dom('div',null,'agenda-toolbar');
  tools.append(button('Voltar à agenda',()=>showSchedule(view)));out.append(tools);
  if(!page.items.length) {
    out.append(dom('p','Nenhum pedido nesta página.','empty'));
  } else {
    const rows=page.items.map(row=>{
      const status={ENVIADO:'Aceito',FALHA:'Falha',IGNORADO:'Ignorado'}[row.estado]||'Na fila';
      const tone={ENVIADO:'ok',FALHA:'fail'}[row.estado]||'';
      return [dom('strong',row.exame),orderName(row),scheduleBadge(status,tone),row.detalhe||'—'];
    });
    out.append(agendaTable('Pedidos da execução','agenda-items',['Exame','Pedido','Situação','Detalhe'],rows));
  }
  const offset=(cursors.length-1)*50;
  const range=page.items.length?(offset+1)+'–'+(offset+page.items.length)+' de '+run.total:'0 pedidos';
  out.append(agendaPager(range,cursors.length>1?()=>showRunItems(run,view,cursors.slice(0,-1)):null,
    page.proxima && page.items.length?()=>showRunItems(run,view,[...cursors,page.items.at(-1).item]):null));
}
$('agenda').onclick=()=>action(showSchedule);

const importTime = utc => utc ? new Date(utc+'Z').toLocaleString('pt-BR',{
  timeZone:'America/Sao_Paulo',dateStyle:'short',timeStyle:'short'}) : '—';

async function showImports(tab='programacao',page=0,notice='') {
  const data=await api('api/importacoes/agenda');
  const plans=new Map(data.origens.map(plan=>[plan.origem,plan]));
  const origins=state.context.origens.filter(o=>['unimed','salutem','tasy','sabin'].includes(o.situacao) || plans.has(o.id));
  const permissions=state.context.permissoes;
  function render(active,index,message='') {
    const config=active==='programacao';
    const list=config?origins:data.execucoes;
    const start=index*20,visible=list.slice(start,start+20);
    const out=agendaList('Agendador de importação','Integrações · São Paulo');
    const tools=dom('div',null,'agenda-toolbar'),tabs=dom('div',null,'agenda-sections');
    for(const [key,title] of [['programacao','Programação'],['execucoes','Últimas execuções']]) {
      const choice=button(title,()=>render(key,0));
      choice.setAttribute('aria-pressed',String(active===key));tabs.append(choice);
    }
    const refresh=()=>showImports(active,index);
    tools.append(tabs,button('Atualizar',refresh));out.append(tools);
    if(message) { const feedback=dom('p',message);feedback.setAttribute('role','status');out.append(feedback); }
    if(!list.length) {
      out.append(dom('p',config?'Nenhuma origem disponível para importação.':'Nenhuma importação registrada.','empty'));return;
    }
    let headers,rows;
    if(config) {
      headers=['Origem','Situação','Intervalo','Horários fixos','Última busca','Próxima busca','Ações'];
      rows=visible.map(o=>{
        const plan=plans.get(o.id),actions=dom('div',null,'row-actions');
        if(permissions.agendar) actions.append(button('Configurar',()=>editImport(o,plan,refresh)));
        if(['unimed','salutem','tasy','sabin'].includes(o.situacao) && (permissions.operar||permissions.agendar)) {
          actions.append(button('Executar agora',async()=>{
            const result=await api('api/importacoes/'+o.id+'/executar','POST',{});
            await showImports('execucoes',0,(result.nova?'Busca solicitada para ':'Busca já na fila ou em execução para ')+o.nome+'.');
          }));
        }
        const next=[plan?.proximo_ciclo,plan?.proximo_fixo].filter(Boolean).sort()[0];
        return [dom('strong',o.nome),scheduleBadge(plan?.ativo?'Ativo':plan?'Pausado':'Sem agenda',plan?.ativo?'ok':''),
          plan?.intervalo?plan.intervalo+' min':'—',plan?.horarios?.split(',').join(', ')||'—',
          importTime(plan?.ultima),plannedTime(next),actions];
      });
    } else {
      headers=['Origem','Situação','Acionamento','Solicitado por','Prevista','Novos','Já existentes','Erros','Ações'];
      rows=visible.map(run=>{
        const status=run.erro?'Falha':run.fim?(run.rejeitados?'Concluída com erros':'Concluída'):run.inicio?'Em execução':'Na fila';
        const situation=dom('div');situation.append(scheduleBadge(status,(run.erro||run.rejeitados)?'fail':run.fim?'ok':'warn'));
        if(run.erro) situation.append(dom('small',run.erro));
        const reason={AGORA:'Executar agora',CICLO:'Intervalo',FIXO:'Horário fixo','FIXO+CICLO':'Fixo e intervalo'}[run.motivo];
        return [scheduleOrigin(run.origem),situation,reason,run.solicitante||'Sistema',plannedTime(run.prevista),run.novos,
          run.existentes,run.rejeitados,(run.novos+run.rejeitados)>0?button('Ver itens',()=>showImportItems(run,refresh)):'—'];
      });
    }
    out.append(agendaTable(config?'Programação por origem':'Execuções de importação','import-table',headers,rows),
      agendaPager((start+1)+'–'+(start+visible.length)+' de '+list.length,index?()=>render(active,index-1):null,
        start+20<list.length?()=>render(active,index+1):null));
  }
  render(tab,page,notice);
}

function editImport(origin,plan,back) {
  const out=show('Programar importação',origin.nome+' · São Paulo'),grid=dom('div',null,'dialog-fields');
  const cycle=field(grid,'Intervalo em minutos (opcional)',plan?plan.intervalo:5,'number');
  cycle.min='1';cycle.max='1440';cycle.step='1';
  const fixed=field(grid,'Horários fixos diários (opcional)',(plan?.horarios||'').split(',').join(', '));
  fixed.placeholder='08:00, 14:30, 18:00';
  const line=dom('label','Programação ativa','schedule-check'),active=dom('input');
  active.type='checkbox';active.checked=plan?.ativo??true;line.prepend(active);grid.append(line);
  out.append(grid,dom('p','Use o intervalo, os horários fixos ou ambos. Horários seguem o fuso de São Paulo.'));
  const actions=dom('div',null,'actions');
  actions.append(button('Voltar',back),button('Salvar programação',async()=>{
    const times=fixed.value.trim().split(/[\s,;]+/).filter(Boolean);
    if(!cycle.checkValidity() || times.some(t=>!/^([01][0-9]|2[0-3]):[0-5][0-9]$/.test(t)) || new Set(times).size!==times.length)
      throw new Error('Confira o intervalo e os horários no formato HH:MM, sem repetições.');
    if(active.checked && !cycle.value && !times.length) throw new Error('Informe um intervalo ou horário fixo.');
    await api('api/importacoes/agenda','POST',{origem:origin.id,versao:plan?.versao||0,ativo:active.checked,
      intervalo:cycle.value?Number(cycle.value):null,horarios:times});
    await back();
  },'primary'));out.append(actions);
}

async function showImportItems(run,back,cursors=['0']) {
  const page=await api('api/importacoes/execucoes/'+run.id+'/itens?depois='+cursors.at(-1));
  const out=agendaList('Itens da importação',scheduleOrigin(run.origem)+' · '+plannedTime(run.prevista));
  const bar=dom('div',null,'agenda-toolbar');bar.append(button('Voltar à agenda',back));out.append(bar);
  out.append(agendaTable('Itens da importação','import-table',['Pedido','Data do pedido','Importação no IAP','Resultado','Detalhe'],
    page.items.map(r=>[r.prescricao?r.prescricao+' / '+r.sequencia:r.item,day(r.data),r.erro?'—':received(r),r.erro?'Erro':'Importado',r.erro||'—'])),
    agendaPager('Página '+cursors.length,cursors.length>1?()=>showImportItems(run,back,cursors.slice(0,-1)):null,
      page.proxima?()=>showImportItems(run,back,[...cursors,page.items.at(-1).item]):null));
}
$('agenda-importacao').onclick=()=>action(()=>showImports());

async function manualInbox(antes) {
  const base='api/manual/'+source(),rows=await api(base+'/receber'+(antes?'?antes='+antes:''));
  const out=agendaList('Receber requisições online','Enviadas pelas clínicas');$('dialogo').classList.add('order-detail');
  if(!rows.length)out.append(dom('p','Nenhuma requisição aguardando recebimento.'));
  else out.append(agendaTable('Requisições disponíveis','import-table',['Requisição','Paciente','Tipo','Procedência','Ações'],rows.map(r=>{
    const actions=dom('div',null,'row-actions');
    actions.append(button('Visualizar',()=>manualDetail(r.id)),button('Receber',async()=>{
      await api(base+'/receber/'+r.id,'POST',{});$('status').value='pendentes';await finish('Requisição '+r.id+' recebida. Confira o paciente na fila.');
    },'primary'));
    return ['R'+(r.numero||r.id),r.nome,r.tipo,r.procedencia,actions]
  })));
  if(rows.length===40)out.append(button('Mais antigas',()=>manualInbox(rows.at(-1).id)));
}
$('receber-manual').onclick=()=>action(()=>manualInbox());
async function manualDetail(id) {
  const base='api/manual/'+source()+'/pedidos/'+id,detail=await api(base+'/completo'),d=detail.form;
  const out=agendaList('Requisição nº '+(detail.numero||id),d.tipo==='CITO'?'Citologia oncótica':'Anatomopatológico');$('dialogo').classList.add('order-detail');
  orderSection(out,'Identificação',[['Nome',d.nome],['Nascimento',day(d.nascimento)],['Sexo',d.sexo],['CPF',d.cpf],['Celular',d.celular],['E-mail',d.email],['Cidade',d.cidade],
    ['Origem de pagamento',detail.origemNome||d.origem],['Procedência',d.procedencia],['Convênio',d.convenio],['Carteirinha',d.carteira]]);
  orderSection(out,'Solicitação',[['Médico',d.medico],['CRM',d.crm],['Data',day(d.data)],['Material',d.material],['Relatório clínico',d.clinica],...Object.entries(d.dados)]);
  if(detail.frascos?.length)out.append(agendaTable('Materiais','import-table',['Item','Descrição','Frasco IAP','Exame'],detail.frascos.map(m=>[String(m.seq),m.descricao,'F'+m.frasco,m.exame||'A reservar'])));
  out.append(dom('h3','Documentos complementares'));
  if(!detail.documentos.length)out.append(dom('p','Nenhum documento anexado.'));
  for(const doc of detail.documentos){
    const line=dom('div',null,'section'),link=dom('a','Visualizar documento');
    link.href=base+'/anexos/'+doc.id;link.target='_blank';link.rel='noopener';visualizar(link,doc);
    line.append(dom('strong',doc.titulo),dom('small',[doc.categoria,doc.nome,doc.autor].filter(Boolean).join(' · ')+' · '+importTime(doc.criado)+' · '+doc.situacao),link);out.append(line);
  }
  if(detail.exame && permission('operar') && detail.documentos.some(d=>d.situacao!=='Importado'))
    out.append(button('Importar novos documentos',async()=>{await api(base+'/anexos/importar','POST',{});await finish('Documentos na fila de cópia para a pasta oficial.');}));
  out.append(button('Atualizar',()=>manualDetail(id)));
}

$('rastrear').onclick=()=>action(async()=>{
 const out=agendaList('Rastrear material','Todas as origens'),l=dom('label','Número IAP'),inp=dom('input'),result=dom('div');inp.placeholder='R123 ou F456';l.append(inp);
 const buscar=async()=>{const term=inp.value.trim().toUpperCase();if(!/^[RF][1-9][0-9]{0,17}$/.test(term)){result.textContent='Informe R para requisição ou F para frasco, seguido do número.';return}
 const rows=await api('api/rastreio/'+term);result.replaceChildren();if(!rows.length){result.textContent='Nenhum registro encontrado.';return}
 result.append(agendaTable('Rastreabilidade','import-table',['Requisição','Origem','Pedido de origem','Procedência','Item','Frasco'],rows.map(r=>['R'+r.requisicao,r.origem,String(r.pedido),r.procedencia||'—',String(r.seq),'F'+r.frasco+(r.ativo===false?' · Removido':'')])))};
 out.append(l,button('Localizar',buscar),result);inp.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();action(buscar)}};inp.focus()});

$('auditoria').onclick=()=>action(async()=>{
 const out=agendaList('Log de operações','Requisições online e operações do laboratório');
 const form=dom('form',null,'dialog-fields'),results=dom('div');out.append(form,results);
 function input(title,key,opts){const l=dom('label',title),i=dom(opts?'select':'input');i.name=key;
 if(opts){i.append(new Option('Todos',''),...opts.map(v=>new Option(v,v)))}else i.type=key==='busca'?'search':'date';l.append(i);form.append(l)}
 input('Usuário, operação ou referência','busca');input('Interface','canal',['Clínica','Laboratório']);input('Resultado','resultado',['Sucesso','Falha','Iniciada']);input('De','inicio');input('Até','fim');
 const submit=dom('button','Pesquisar');form.append(submit);let filtros;
 async function page(antes){if(!antes){filtros=new URLSearchParams([...new FormData(form)].filter(([,v])=>v));results.replaceChildren()}
 const q=new URLSearchParams(filtros);if(antes)q.set('antes',antes);const data=await api('api/auditoria?'+q);
 results.querySelector('.mais-log')?.remove();if(!data.items.length){results.append(dom('p','Nenhuma operação encontrada.'));return}
 results.append(agendaTable('Operações','import-table',['Data e hora','Usuário','Interface','Operação','Referência','Resultado'],data.items.map(r=>[importTime(r.em),r.usuario||'Não identificado',r.canal,r.metodo+' '+r.operacao,r.referencia||'—',r.http==null?'Iniciada':r.http<400?'Sucesso ('+r.http+')':'Falha ('+r.http+')'])));
 if(data.mais){const b=button('Mais antigas',()=>page(data.items.at(-1).id));b.classList.add('mais-log');results.append(b)}}
 form.onsubmit=e=>{e.preventDefault();action(()=>page())};await page()});
