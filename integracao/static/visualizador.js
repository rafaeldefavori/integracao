export function visualizar(link,doc) {
  link.addEventListener('click',ev=>{
    if(ev.ctrlKey||ev.metaKey||ev.shiftKey||ev.altKey)return;
    ev.preventDefault();const dialog=document.createElement('dialog'); dialog.className='visualizador';
    dialog.setAttribute('aria-label',doc.titulo);
    const bar=document.createElement('header'),title=document.createElement('strong'),open=document.createElement('a'),close=document.createElement('button');
    title.textContent=doc.titulo;open.textContent='Abrir em outra aba';open.href=link.href;open.target='_blank';open.rel='noopener';
    close.textContent='Fechar';close.type='button';close.onclick=()=>dialog.close();bar.append(title,open,close);
    const tag=doc.mime.startsWith('image/')?'img':doc.mime.startsWith('video/')?'video':'iframe',media=document.createElement(tag);
    if(tag==='img')media.alt=doc.titulo;
    if(tag==='video'){media.controls=true;media.preload='metadata';media.playsInline=true;}
    if(tag==='iframe')media.title=doc.titulo;
    media.src=link.href;dialog.append(bar,media);document.body.append(dialog);
    dialog.addEventListener('close',()=>{if(tag==='video')media.pause();media.removeAttribute('src');dialog.remove();link.focus()},{once:true});
    dialog.showModal();close.focus();
  });
}
