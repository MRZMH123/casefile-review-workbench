export function drawSeals(host, docs, openPage) {
  host.replaceChildren();
  for (const [name,record] of Object.entries(docs)) {
    const section=document.createElement('section');
    const title=document.createElement('h4');
    title.textContent=name+' · 原页印章检测';
    const total=document.createElement('p');
    total.textContent='已检查 '+record.pages+' 页，'+(record.seals.length?'检出 '+record.seals.length+' 处疑似印章':'未检出印章');
    section.append(title,total);
    for(const seal of record.seals){
      const row=document.createElement('p'), button=document.createElement('button');
      button.type='button';button.dataset.seal=seal.id;button.className='secondary';
      button.textContent='第'+seal.page+'页 · 印章'+seal.number;
      button.onclick=()=>openPage({...seal,key:record.key});
      row.append(button,document.createTextNode('　待核章文 · '+(seal.texts.join(' / ')||'未读出文字')));
      section.append(row);
    }
    host.append(section);
  }
}

export async function showSeal(target,request){
  const dialog=document.createElement('dialog'),title=document.createElement('h3'),close=document.createElement('button');
  dialog.setAttribute('aria-label','原页印章定位');
  title.textContent='第'+target.page+'页 · 印章'+target.number;
  close.textContent='关闭';close.onclick=()=>dialog.close();
  const text=document.createElement('p');
  text.textContent='待核章文 · '+(target.texts.join(' / ')||'未读出文字');
  const stage=document.createElement('div');stage.className='seal-stage';
  dialog.append(title,text,close,stage);document.body.append(dialog);dialog.showModal();
  let url;
  dialog.addEventListener('close',()=>{if(url)URL.revokeObjectURL(url);dialog.remove()},{once:true});
  try{
    const blob=await request('/seals/'+target.key+'/page/'+target.page,undefined,'blob');
    if(!dialog.open)return;
    url=URL.createObjectURL(blob);
    const image=document.createElement('img');image.alt='原页，绿色框标出当前印章';image.src=url;
    const box=document.createElement('span');box.className='seal-frame';box.dataset.seal=target.id;
    const [x,y,r,b]=target.box;
    Object.assign(box.style,{left:x*100+'%',top:y*100+'%',width:(r-x)*100+'%',height:(b-y)*100+'%'});
    stage.append(image,box);
  }catch(err){stage.textContent=err.message}
}
