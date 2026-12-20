'use strict';
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const icon=n=>'<svg class="i" aria-hidden="true"><use href="#av-icon-'+n+'"/></svg>';
const coin='<svg class="coin" aria-label="AVI"><use href="#av-icon-avi"/></svg>';
const money=c=>(Number(c||0)/100).toLocaleString('ru-RU',{maximumFractionDigits:2});
const amount=c=>money(c)+' '+coin;
const cardFmt=s=>String(s||'').replace(/(.{4})(?=.)/g,'$1 ');
const dateStr=s=>new Date(s).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});
const row=(a,b,c='')=>'<div class="row '+c+'"><span>'+a+'</span><b>'+b+'</b></div>';
const ab=(label,a,style='secondary')=>'<button class="'+style+' full" data-action="'+esc(a)+'">'+esc(label)+'</button>';
const input=(id,label,v='',mode='text')=>'<label class="field-label" for="'+id+'">'+esc(label)+'</label><input class="field" id="'+id+'" inputmode="'+mode+'" value="'+esc(v)+'" autocomplete="off">';
const box=(title,body)=>'<div class="admin-box"><h3>'+esc(title)+'</h3>'+body+'</div>';
const empty=message=>'<div class="empty">'+esc(message)+'</div>';
const val=id=>$(id)?.value.trim()||'';
function initial(name){return Array.from(name||'A')[0]}
function units(id){const s=val(id).replace(',','.');if(!/^\d+(?:\.\d{1,2})?$/.test(s))return 0;let c=Math.round(Number(s)*100);return Number.isSafeInteger(c)?c:0}
function rankFor(c){const ranks=[[0,'New'],[50000,'Medium'],[150000,'Hard'],[500000,'Legend'],[1000000,'Legend of Avilo']];let i=ranks.reduce((k,r,j)=>c>=r[0]?j:k,0);return {name:ranks[i][1],pct:i===4?100:(c-ranks[i][0])/(ranks[i+1][0]-ranks[i][0])*100,next:i===4?0:ranks[i+1][0]-c,nextName:i===4?'':ranks[i+1][1]}}
let revision=0,state=null,page='home',adminTab='stats',search='',adminSearch='',hideBalance=false,toastTimer,focus=null;
let activeProduct=null,recipient=null,recipientSeq=0,recipientTimer,submitting=false,requestDraft=null;
const tg=()=>window.Telegram?.WebApp;
const locked=()=>state?.maintenance||state?.user?.blocked||!!state?.required_channels?.length;
function toast(message){$('toast').textContent=message;$('toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').classList.remove('show'),3500)}
function sheet(title,html){focus=document.activeElement;$('sheet-title').textContent=title;$('sheet-content').innerHTML=html;$('overlay').classList.add('open');$('overlay').setAttribute('aria-hidden','false');document.body.style.overflow='hidden'}
function closeSheet(force=false){if(submitting&&!force)return;$('overlay').classList.remove('open');$('overlay').setAttribute('aria-hidden','true');document.body.style.overflow='';if(focus?.isConnected)focus.focus({preventScroll:true});focus=null;recipientSeq++}
function info(title,html){sheet(title,html+ab('Закрыть','close'))}
function success(title,detail,button='Готово',act='close'){sheet(title,'<div class="success"><div class="success-icon">'+icon('check')+'</div><h2>'+esc(title)+'</h2><p>'+esc(detail)+'</p></div><div style="margin-top:22px">'+ab(button,act,'primary')+'</div>')}
async function api(path,body={}){
 const initData=tg()?.initData;if(!initData)throw Error('Откройте Avilo через Telegram.');
 let response;try{response=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({initData,...body})})}catch(e){throw Error('Не удалось связаться с сервером. Повторите запрос.')}
 let data;try{data=await response.json()}catch(e){throw Error('Сервер временно недоступен.')}
 if(!response.ok){let e=new Error(data.error||'Ошибка сервера');e.status=response.status;throw e}
 return data
}
async function refresh(){const r=++revision,next=await api('state');if(r!==revision)return;state=next;if(locked()&&page!=='admin'){page='locked';closeSheet(true)}else if(page==='locked'&&!locked())page='home';showPage();render()}
async function initialize(){
 $('retry').hidden=true;$('auth-title').textContent='Подключение к Telegram';$('auth-msg').textContent='Загружаем ваш профиль…';
 try{
 const web=tg();if(!web?.initData){throw Error('Откройте бота Avilo в Telegram и нажмите «Открыть Avilo Shop».')}
 web.ready?.();web.expand?.();
 state=await api('session');$('auth-gate').hidden=true;$('app').hidden=false;$('nav').hidden=false;
 page=state.admin&&new URLSearchParams(location.search).get('admin')==='1'?'admin':locked()?'locked':'home';
 document.documentElement.classList.add('js-ready');showPage();render();
 }catch(e){$('auth-title').textContent='Откройте магазин в Telegram';$('auth-msg').textContent=e.message;$('retry').hidden=false}
 finally{document.querySelector('.launch-screen')?.remove()}
}
function showPage(){document.querySelectorAll('.page').forEach(e=>e.classList.toggle('active',e.id===page));document.querySelectorAll('.nav [data-go]').forEach(e=>e.classList.toggle('active',e.dataset.go===page));document.body.classList.toggle('store-locked',page==='locked');document.querySelectorAll('[data-action="admin"]').forEach(b=>b.hidden=!state?.admin)}
function go(p){if(submitting||!state||!$(p)?.classList.contains('page')||p==='admin'&&!state.admin)return;if(locked()&&p!=='admin')p='locked';closeSheet();page=p;showPage();render();window.scrollTo(0,0);if(p!=='admin')refresh().catch(e=>toast(e.message))}
function render(){
 if(!state)return;
 const u=state.user;
 $('lock-title').textContent=u.blocked?'Доступ заблокирован':'Технические работы';$('lock-msg').textContent=u.blocked?'Ваш баланс сохранён. Обратитесь в поддержку.':'Магазин временно закрыт. Попробуйте позже.';
 if(page==='locked'){
 if(state.required_channels?.length&&!state.user.blocked&&!state.maintenance){$('lock-title').textContent='Подпишитесь на каналы';$('lock-msg').textContent='Для продолжения подпишитесь и нажмите «Обновить».';$('required-channels').innerHTML=state.required_channels.map((c,i)=>ab('Подписаться: '+c.chat,'join:'+i)).join('')}else $('required-channels').innerHTML='';
 return;}
 if(u.balance===undefined)return;
 $('head-avatar').textContent=initial(u.name);$('profile-avatar').textContent=initial(u.name);
 $('profile-name').textContent=u.name;$('profile-user').textContent=u.username?'@'+u.username:'Telegram ID '+u.id;
 $('head-balance').textContent=hideBalance?'••••':money(u.balance);$('wallet-value').innerHTML=hideBalance?'••••••':amount(u.balance);
 $('eye-btn').innerHTML=icon(hideBalance?'eye-off':'eye');$('card-holder').textContent=u.name.toUpperCase()+' · AVI';$('card-no').textContent=cardFmt(u.card);
 const available=state.products.filter(p=>!p.hidden&&p.stock>0).length;$('home-count').textContent=available+' позиций в наличии';$('overview-count').textContent=state.products.filter(p=>!p.hidden).length;$('availability').textContent=available?'В наличии':'Нет товаров';
 $('home-orders').textContent=state.order_count?state.order_count+' заказов':'История покупок';$('total-orders').textContent=state.order_count;$('promo-state').textContent=state.promo?'+'+money(state.promo.pct)+'% к пополнению':'Ввести код';$('news-state').textContent=state.news_optin?'Включены · нажмите для отключения':'Выключены · нажмите для включения';$('total-spent').innerHTML=amount(u.spent);
 const r=rankFor(u.spent);$('rank-name').textContent=r.name;$('rank-progress').style.width=r.pct+'%';$('rank-next').textContent=r.next?'До '+r.nextName+' осталось '+money(r.next)+' AVI':'Максимальный ранг';
 renderCatalog();renderLeaders();renderHistory();renderOrders();renderNotices();if(page==='admin'&&state.admin)renderAdmin()
}
function renderCatalog(){
 const found=state.products.filter(p=>!p.hidden&&(p.title+' '+p.description+' '+p.category).toLowerCase().includes(search.toLowerCase()));
 $('product-list').innerHTML=found.length?found.map(p=>'<button class="surface product" data-product="'+p.id+'" '+(!p.stock?'disabled':'')+'><span class="product-icon">'+esc(p.emoji)+'</span><span class="product-info"><h3>'+esc(p.title)+'</h3><small><span class="stock">'+(p.stock?'В наличии':'Нет в наличии')+'</span></small></span><span class="price">'+amount(p.price)+'<small>за 1 шт.</small></span></button>').join(''):empty('Каталог пока пуст.')
}
function leaderRow(u,p){return '<div class="leader-row '+(u.me?'you':'')+'"><span class="number">'+p+'</span><span class="avatar">'+esc(initial(u.name))+'</span><span class="who"><b>'+esc(u.name)+(u.me?' (ты)':'')+'</b><small>'+rankFor(u.spent).name+'</small></span><span class="amount">'+amount(u.spent)+'</span></div>'}
function renderLeaders(){
 const list=state.leaders;
 $('leader-podium').hidden=list.length<3;
 $('leader-podium').innerHTML=list.length>=3?[1,0,2].map(i=>{let u=list[i];return '<div class="podium '+(i===0?'first':'')+'"><div class="place">'+(i+1)+' место</div><span class="avatar">'+esc(initial(u.name))+'</span><b>'+esc(u.name)+'</b><span class="amount">'+amount(u.spent)+'</span></div>'}).join(''):'';
 $('leader-list').innerHTML=list.length?list.map((u,i)=>leaderRow(u,i+1)).join(''):empty('Пока нет покупателей.');
 $('my-place').innerHTML=state.rank?leaderRow({...state.user,me:true},state.rank):empty('Нет позиции.')
}
const statusLabel=s=>({pending:'Ожидает проверки',rejected:'Отклонено',approved:'Выполнено'}[s]||'Выполнено');
function txButton(t,i){return '<button class="transaction" data-tx="'+i+'"><span class="icon-tile">'+icon(t.type==='transfer'?'send':t.type==='purchase'?'bag':'plus')+'</span><span class="body"><h3>'+esc(t.title)+'</h3><small>'+esc(t.id)+' · '+dateStr(t.date)+'</small><small>'+esc(t.detail)+(t.status?' · '+statusLabel(t.status):'')+'</small></span><span class="amount '+(t.delta>=0?'positive':'negative')+'">'+(t.delta>=0?'+':'−')+amount(Math.abs(t.delta))+'</span></button>'}
function renderHistory(){$('history-list').innerHTML=state.history.length?state.history.map(txButton).join(''):empty('Нет операций.')}
function orderTitle(o){return o.calling_code||o.title}
function orderNumberRows(o){
 if(!o.calling_code)return '';
 if(!o.numbers.length)return '<small>Номер ещё не присвоен</small>';
 return o.numbers.slice(0,3).map(n=>'<small>'+esc(n)+'</small>').join('')+(o.numbers.length>3?'<small>Ещё '+(o.numbers.length-3)+' · открыть заказ</small>':'')
}
function renderOrders(){$('order-list').innerHTML=state.orders.length?state.orders.map((o,i)=>'<button class="transaction" data-order="'+i+'"><span class="icon-tile">'+icon('bag')+'</span><span class="body"><h3>'+esc(orderTitle(o))+'</h3><small>'+o.qty+' шт. · '+dateStr(o.date)+' · '+esc(o.status)+'</small>'+orderNumberRows(o)+'</span><span class="amount">'+amount(o.cost)+'</span></button>').join(''):empty('Пока нет заказов.')}
function renderNotices(){$('notices-list').innerHTML=state.notices.length?state.notices.map(n=>box(n.title,'<p>'+esc(n.message)+'</p><small>'+esc(n.id)+' · '+dateStr(n.date)+'</small>')).join(''):empty('Пока нет уведомлений.')}
function txDetail(i){const t=state.history[i];if(t)info('Операция','<div class="summary">'+row('Номер',esc(t.id))+row('Дата',dateStr(t.date))+row('Описание',esc(t.detail))+row('Статус',statusLabel(t.status))+row('Изменение',(t.delta<0?'−':'+')+amount(Math.abs(t.delta)))+row('Остаток',amount(t.balance))+'</div>'+ab('Скопировать номер','copy:'+t.id))}
function orderDetail(i){const o=state.orders[i];if(o)info('Заказ '+o.id,'<div class="summary">'+row('Товар',esc(o.title))+(o.calling_code?row('Код страны',esc(o.calling_code)):'')+row('Количество',o.qty+' шт.')+row('Статус',esc(o.status))+row('Время покупки',dateStr(o.date))+row('Цена за единицу',amount(o.cost/o.qty))+row('Цена заказа',amount(o.cost))+'</div>'+(o.calling_code?box('Присвоенные номера',o.numbers.length?o.numbers.map(n=>'<p class="amount">'+esc(n)+'</p>'+ab('Скопировать','copy:'+n)).join(''):'<p class="hint">Номер ещё не присвоен.</p>'):'')+ab('Скопировать номер заказа','copy:'+o.id))}
async function copy(s){try{await navigator.clipboard.writeText(s);toast('Скопировано')}catch(e){const input=document.createElement('textarea');input.value=s;input.style.position='fixed';input.style.opacity='0';document.body.append(input);input.select();let ok=false;try{ok=document.execCommand('copy')}catch{}input.remove();toast(ok?'Скопировано':s)}}
function productSheet(id){
 const p=state.products.find(p=>p.id===id&&!p.hidden);if(!p||!p.stock||locked())return;
 activeProduct=p;sheet('Оформление заказа','<div class="surface product"><span class="product-icon">'+esc(p.emoji)+'</span><span class="product-info"><h3>'+esc(p.title)+'</h3><small>'+esc(p.description)+'</small></span><span class="price">'+amount(p.price)+'</span></div><label class="field-label">Количество · в наличии '+p.stock+'</label><div class="quantity"><button data-action="minus" aria-label="Уменьшить">'+icon('minus')+'</button><input id="qty" value="1" inputmode="numeric" aria-label="Количество"><button data-action="plus" aria-label="Увеличить">'+icon('plus')+'</button></div><div class="quick-amounts">'+[1,2,4,5,10,50].filter(q=>q<=p.stock).map(q=>'<button data-qty="'+q+'">'+q+' шт.</button>').join('')+'<button data-qty="'+Math.min(p.stock,1000)+'">Все</button></div><div class="summary" id="purchase-summary"></div><p class="hint">Списание с внутреннего баланса AVI.</p><div class="error" id="form-error"></div><button class="primary full" id="purchase-submit" data-action="purchase-confirm">Купить за AVI</button>');updatePurchase()
}
function updatePurchase(){const q=Number(val('qty')),p=activeProduct,valid=Number.isInteger(q)&&q>0&&q<=Math.min(p.stock,1000),cost=valid?q*p.price:0;$('purchase-summary').innerHTML=row('Количество',valid?q+' шт.':'—')+row('Твой баланс',amount(state.user.balance))+row('К оплате',amount(cost),'total');$('form-error').textContent=!valid?'Выберите количество в пределах наличия.':cost>state.user.balance?'Недостаточно AVI.':'';$('purchase-submit').disabled=!valid||cost>state.user.balance}
const paymentMethods={RUB:{name:'Рубли',unit:'₽',rate:1,min:50,caption:'1 ₽ = 1 AVI'},KZT:{name:'Тенге',unit:'₸',rate:1/8,min:400,caption:'8 ₸ = 1 AVI'},STARS:{name:'Telegram Stars',unit:'★',rate:.9,min:56,caption:'1 Star = 0,9 AVI'}};
let depositMethod='RUB';
function depositSheet(){sheet('Пополнить баланс','<div class="methods">'+Object.entries(paymentMethods).map(([k,m])=>'<button class="method '+(k===depositMethod?'selected':'')+'" data-action="deposit-method:'+k+'"><span class="icon-tile">'+m.unit+'</span><span><b>'+m.name+'</b><small>'+m.caption+'</small></span><span class="radio"></span></button>').join('')+'</div>'+input('deposit-amount','Сумма',String(paymentMethods[depositMethod].min),'decimal')+'<div class="summary" id="deposit-summary"></div><p class="hint">'+(state.test_payments?'Изолированный тест: деньги не принимаются.':'Платёжные интеграции ещё не подключены. Оплата и зачисление недоступны.')+'</p><div class="error" id="form-error"></div><button id="deposit-submit" class="primary full" data-action="deposit-submit">'+(state.test_payments?'Создать тестовую заявку':'Пополнение недоступно')+'</button>');updateDeposit()}
function updateDeposit(){const m=paymentMethods[depositMethod],v=units('deposit-amount'),base=depositMethod==='KZT'?Math.floor((v+4)/8):depositMethod==='STARS'?Math.floor(v*.9):v,p=state.promo,bonus=p?Math.floor((base*p.pct+5000)/10000):0;$('deposit-summary').innerHTML=row('Курс',m.caption)+row('Пополнение',amount(base))+(p?row('Бонус '+esc(p.code),amount(bonus)):'')+row('К зачислению',amount(base+bonus),'total');$('deposit-submit').disabled=!state.test_payments||v<m.min*100||depositMethod==='STARS'&&v%100!==0;$('form-error').textContent=v<m.min*100?'Минимум '+m.min+' '+m.unit+'.':''}
function promoSheet(){sheet('Промокод','<p class="hint">Процентный бонус к следующему подтверждённому пополнению.</p>'+input('promo-code','Промокод',state.promo?.code||'')+'<div class="error" id="form-error"></div>'+ab('Активировать','promo-select','primary')+(state.promo?ab('Убрать код','promo-clear'):'') )}
let broadcastDraft=null;
function previewBroadcast(){broadcastDraft={text:val('bc-text'),media:val('bc-media'),emoji:val('bc-emoji'),button:val('bc-button'),url:val('bc-url')};const d=broadcastDraft;if(!d.text){toast('Введите сообщение');return}sheet('Предпросмотр рассылки',box('Сообщение','<p style="white-space:pre-wrap">'+esc(d.text)+'</p>'+(d.media?'<p>Фото: '+esc(d.media)+'</p>':'')+(d.emoji?'<p>Custom emoji: '+esc(d.emoji)+'</p>':'')+(d.button?'<p>'+esc(d.button)+' · '+esc(d.url)+'</p>':''))+'<p class="hint">Только пользователям, которые включили рассылки.</p><div class="error" id="form-error"></div>'+ab('Отправить','broadcast-send','primary'))}
async function downloadBackup(){try{const r=await fetch('/api/backup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({initData:tg()?.initData})});if(!r.ok){const e=await r.json();throw Error(e.error||'Бэкап не создан')}const blob=await r.blob(),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='avilo-encrypted.sqlite3.fernet';a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);toast('Зашифрованная копия создана.')}catch(e){toast(e.message)}}
function transferSheet(){recipient=null;sheet('Перевести AVI','<label class="field-label" for="recipient">Номер карты получателя</label><input id="recipient" class="field" placeholder="8877 0000 0000 0000" inputmode="numeric" maxlength="19" autocomplete="off">'+input('transfer-amount','Сумма перевода (AVI)','','decimal')+'<div class="summary" id="transfer-summary"></div><p class="hint">Минимум 10 AVI. До 1 000 AVI без комиссии. При большей сумме — 2% дополнительно с отправителя.</p><div class="error" id="form-error"></div><button class="primary full" id="transfer-submit" data-action="transfer-confirm">Подтвердить перевод</button>');updateTransfer()}
function updateTransfer(){if(!$('transfer-summary'))return;const c=units('transfer-amount'),fee=c>100000?Math.floor((c*2+50)/100):0;$('transfer-summary').innerHTML=row('Получатель',recipient?esc(recipient.name):'—')+row('Комиссия',amount(fee))+row('К списанию',amount(c+fee),'total');$('transfer-submit').disabled=!recipient||c<1000||c+fee>state.user.balance;$('form-error').textContent=c&&c<1000?'Минимум 10 AVI.':c+fee>state.user.balance?'Недостаточно AVI.':''}
function lookUpRecipient(){recipient=null;updateTransfer();const el=$('recipient');if(!el)return;let number=el.value.replace(/\D/g,'').slice(0,16);el.value=cardFmt(number);const seq=++recipientSeq;clearTimeout(recipientTimer);if(number.length!==16)return;recipientTimer=setTimeout(async()=>{try{let r=await api('recipient',{card:number});if(seq!==recipientSeq||!$('recipient'))return;recipient=r;updateTransfer()}catch(e){if(seq===recipientSeq&&$('form-error'))$('form-error').textContent=e.message}},300)}
async function mutate(verb,data,done){
 if(submitting)return;
 submitting=true;const sig=JSON.stringify([verb,data]);if(requestDraft?.sig!==sig)requestDraft={sig,key:crypto.randomUUID?crypto.randomUUID():Array.from(crypto.getRandomValues(new Uint8Array(24)),v=>v.toString(16).padStart(2,'0')).join('')};
 const buttons=[...document.querySelectorAll('#sheet-content button,#admin-content button')].map(b=>[b,b.disabled]);buttons.forEach(([b])=>b.disabled=true);
 let result;try{result=await api('action',{action:verb,data,key:requestDraft.key});requestDraft=null}catch(e){
 if(e.status&&e.status<500)requestDraft=null;submitting=false;buttons.forEach(([b,disabled])=>{if(b.isConnected)b.disabled=disabled});if($('form-error'))$('form-error').textContent=e.message;else toast(e.message);if(e.status===403||e.status===409)try{await refresh()}catch{}return
 }
 try{await refresh()}catch(e){toast('Операция сохранена. Обновите приложение.')}
 submitting=false;buttons.forEach(([b,disabled])=>{if(b.isConnected)b.disabled=disabled});done?.(result);if(result.notification_failed)toast('Операция сохранена. Сообщение бота не доставлено.')
}
const tabs=[['stats','Статистика'],['stock','Склад'],['requests','Пополнения'],['users','Пользователи'],['logs','Логи'],['promos','Промокоды'],['broadcast','Рассылка'],['settings','Настройки'],['orders','Заказы']];
function renderAdmin(){
 $('admin-tabs').innerHTML=tabs.map(([id,n])=>'<button class="'+(id===adminTab?'active':'')+'" data-action="tab:'+id+'">'+n+'</button>').join('');
 let h='';const cfg=state.settings||{};
 if(adminTab==='stats'){const s=state.stats,stat=(a,b)=>'<div class="surface stat"><p class="muted">'+a+'</p><p class="value">'+b+'</p></div>';h='<div class="stats">'+stat('Балансы',amount(s.balances))+stat('Оборот AVI',amount(s.turnover))+stat('Продажи',s.orders)+stat('Комиссии',amount(s.fees))+stat('Пользователи',s.users)+stat('Пополнения',state.test_payments?'Тестовый режим':'Не подключены')+'</div>'+box('Пополнения по методам',Object.entries(state.stats.deposits||{}).map(([k,v])=>row(k,amount(v))).join(''))}
 if(adminTab==='stock'){h=ab('Добавить категорию / товар','product:new','primary')+state.products.map(p=>box(p.title,'<p class="muted">'+esc(p.category)+' · '+money(p.price)+' AVI · '+p.stock+' шт. · '+(p.hidden?'Скрыт':'В каталоге')+'</p>'+ab('Редактировать','product:'+p.id))).join('')}
 if(adminTab==='users'){h=input('admin-search','Telegram ID, ник, карта',adminSearch)+ab('Найти','search-users')+state.users.filter(u=>[u.name,u.username,u.id,u.card,cardFmt(u.card)].some(v=>v.toLowerCase().includes(adminSearch.toLowerCase()))).map(u=>box(u.name,'<p>ID '+esc(u.id)+' · '+(u.username?'@'+esc(u.username):'Без username')+'</p><p>'+cardFmt(u.card)+'</p><p class="amount">'+amount(u.balance)+(u.blocked?' · Заблокирован':'')+'</p>'+ab('Управление','user:'+u.id))).join('')}
 if(adminTab==='logs'){h=input('admin-search','Номер операции',adminSearch)+ab('Найти','search-logs')+state.logs.filter(l=>l.id.toLowerCase().includes(adminSearch.toLowerCase())).map(l=>box(l.title,'<small>'+esc(l.id)+' · '+dateStr(l.date)+'</small><pre>'+esc(l.detail)+'</pre>')).join('')}
 if(adminTab==='orders'){h=state.all_orders.length?state.all_orders.map(o=>box(o.id,'<p>'+esc(o.title)+' · '+o.qty+' шт. · '+money(o.cost)+' AVI</p><p>ID '+esc(o.user_id)+' · '+esc(o.status)+'</p>'+(o.status==='Оформлен'?ab('Отметить выполненным','order-done:'+o.id,'primary'):''))).join(''):empty('Заказов пока нет.')}
 if(adminTab==='requests')h=(state.test_payments?'<p class="hint">Тестовые заявки, без реальных платежей.</p>':'<p class="hint">Платёжные интеграции не подключены.</p>')+(state.deposits||[]).map(r=>box(r.id,'<p>ID '+esc(r.user_id)+' · '+esc(r.method)+' · '+money(r.source)+' · '+amount(r.base)+'</p><p>'+statusLabel(r.status)+'</p><div class="receipt">ТЕСТОВЫЙ ЧЕК · реальные деньги не принимались</div>'+(r.status==='pending'&&state.test_payments?ab('Принять','req-approve:'+r.id,'primary')+ab('Отклонить','req-reject:'+r.id)+ab('Заблокировать','req-block:'+r.id):''))).join('');
 if(adminTab==='promos')h=ab('Создать промокод','promo-create','primary')+(state.promos||[]).map(c=>box(c.code,'<p>+'+money(c.pct)+'% · '+c.used+' / '+c.lim+' пользователей</p>'+ab(c.active?'Отключить':'Включить','promo-toggle:'+c.code))).join('');
 if(adminTab==='broadcast')h=box('Новая рассылка','<label class="field-label">Сообщение</label><textarea class="field" id="bc-text" rows="4" style="height:auto;min-height:110px"></textarea>'+input('bc-emoji','Custom emoji ID через запятую')+input('bc-button','Текст кнопки')+input('bc-url','HTTPS-ссылка')+input('bc-media','Фото (Telegram file_id)')+ab('Предпросмотр','broadcast-preview','primary'))+(state.broadcasts||[]).map(b=>box(b.id,'<p>'+esc(b.text)+'</p><small>Доставлено '+b.sent+' / '+b.total+' · ошибок '+b.failed+'</small>')).join('');
 if(adminTab==='settings')h=box('Технические работы','<p>'+(cfg.maintenance?'Магазин закрыт':'Магазин открыт')+'</p>'+ab(cfg.maintenance?'Открыть магазин':'Закрыть магазин','maintenance'))+box('Контакты',input('cfg-support','Username поддержки',cfg.support)+input('cfg-reviews','Username отзывов',cfg.reviews)+ab('Сохранить','settings-save','primary'))+box('Канал логов',input('cfg-logs','ID закрытого канала',state.log_channel_id||'')+ab('Сохранить канал','log-channel')+'<p>В очереди '+(state.log_pending||0)+'</p><p class="hint">Бот должен быть администратором закрытого канала.</p>')+box('Резервная копия','<p>Ежедневно в 00:00 МСК · зашифрованная копия.</p>'+(state.backup_enabled?ab('Скачать копию','backup'):'<p>BACKUP_KEY не настроен.</p>'))+box('Обязательные подписки',input('cfg-sub','ID или username канала')+input('cfg-link','Ссылка для вступления (для закрытых каналов)')+ab('Добавить канал','channel-add')+(cfg.channels||[]).map((c,i)=>'<div class="row"><span>'+esc(c.chat)+'</span>'+ab('Удалить','channel-remove:'+i)+'</div>').join(''));
 $('admin-content').innerHTML=h
}
let editorUser=null,editorProduct=null;
function adminUser(id){const u=state.users.find(u=>u.id===id);if(!u)return;editorUser=u;sheet('Управление пользователем','<div class="summary">'+row('Ник',esc(u.name))+row('Telegram ID',esc(u.id))+row('Баланс',amount(u.balance))+'</div>'+input('adj-amount','Сумма AVI','','decimal')+input('adj-reason','Причина')+'<div class="error" id="form-error"></div>'+ab('Начислить AVI','adjust:add','primary')+ab('Списать AVI','adjust:subtract')+(u.id!==state.user.id?ab(u.blocked?'Разблокировать':'Заблокировать','block'):''))}
function productEditor(id){const p=state.products.find(p=>p.id===Number(id));editorProduct=p||null;sheet(p?'Редактировать товар':'Новая категория / товар',input('p-title','Название',p?.title||'')+input('p-category','Категория',p?.category||'Цифровые товары')+input('p-code','Код страны (для законно предоставляемого номера)',p?.calling_code||'','tel')+input('p-desc','Описание',p?.description||'')+input('p-price','Цена AVI',p?String(p.price/100):'','decimal')+input('p-stock','Количество',p?.stock??0,'numeric')+input('p-emoji','Значок',p?.emoji||'🌐')+'<p class="hint">Только разрешённые товары, без учётных записей, чужих данных и секретов аутентификации.</p><div class="error" id="form-error"></div>'+ab('Сохранить','product-save','primary')+(p?ab(p.hidden?'Показать в каталоге':'Скрыть из каталога','product-hide'):''))}
const finish=r=>{closeSheet();toast(r.message||'Сохранено')};
async function action(a){
 const [k,v]=a.split(':');if(k==='retry'){initialize();return}if(!state||submitting)return;
 if(k==='close'){closeSheet();return}
 if(k==='join'){const c=state.required_channels?.[Number(v)];if(c)tg()?.openTelegramLink?.(c.link);return}
 if(k==='refresh'){try{await refresh()}catch(e){toast(e.message)}return}
 if(k==='support'||k==='reviews'){const user=state[k];if(user){const url='https://t.me/'+user;tg()?.openTelegramLink?.(url)}else info(k==='support'?'Поддержка':'Отзывы','<p class="hint">Контакт пока не настроен владельцем.</p>');return}
 if(k==='admin'){go('admin');return}if(locked()&&page!=='admin')return;
 if(k==='toggle-balance'){hideBalance=!hideBalance;render();return}
 if(k==='copy-card'){copy(cardFmt(state.user.card));return}if(k==='copy'){copy(v);return}
 if(k==='deposit'){depositSheet();return}
 if(k==='deposit-method'){if(paymentMethods[v]){depositMethod=v;depositSheet()}return}
 if(k==='deposit-submit'){await mutate('deposit.create',{method:depositMethod,source:units('deposit-amount')},r=>success('Тестовая заявка оформлена',r.message));return}
 if(k==='promo'){promoSheet();return}
 if(k==='promo-select'){await mutate('promo.select',{code:val('promo-code')},finish);return}
 if(k==='promo-clear'){await mutate('promo.clear',{},finish);return}
 if(k==='news'){await mutate('news.optin',{enabled:!state.news_optin},finish);return}
 if(k==='policy'){info('Правила AVI','<div class="summary">'+row('1 ₽','1 AVI')+row('8 ₸','1 AVI')+row('1 Star','0,9 AVI')+row('Минимум пополнения','50 AVI')+row('До 1 000 AVI','0%')+row('Свыше 1 000 AVI','2%')+row('Минимальный перевод','10 AVI')+'</div><p class="hint">AVI — внутренние единицы магазина. Реальные платежи пока не подключены; вывод не предусмотрен. Комиссия списывается дополнительно с отправителя.</p>');return}
 if(k==='transfer'){transferSheet();return}
 if(k==='transfer-confirm'){if(!recipient)return;await mutate('transfer',{card:recipient.card,amount:units('transfer-amount')},r=>success('Перевод выполнен',r.message));return}
 if(k==='plus'||k==='minus'){$('qty').value=Math.min(Math.min(activeProduct.stock,1000),Math.max(1,(Number(val('qty'))||1)+(k==='plus'?1:-1)));updatePurchase();return}
 if(k==='purchase-confirm'){await mutate('purchase',{product:activeProduct.id,expected_price:activeProduct.price,quantity:Number(val('qty'))},r=>success('Заказ успешен','Закройте приложение и следуйте инструкциям','Закрыть приложение','close-app'));return}
 if(k==='close-app'){tg()?.close?.();return}
 if(page!=='admin'||!state.admin)return;
 if(k==='tab'){adminTab=v;adminSearch='';renderAdmin();return}
 if(k==='search-users'||k==='search-logs'){adminSearch=val('admin-search');renderAdmin();return}
 if(k==='user'){adminUser(v);return}
 if(k==='adjust'){await mutate('admin.adjust',{user:Number(editorUser.id),delta:units('adj-amount')*(v==='add'?1:-1),reason:val('adj-reason')},finish);return}
 if(k==='block'){await mutate('admin.block',{user:Number(editorUser.id),blocked:!editorUser.blocked},finish);return}
 if(k==='product'){productEditor(v);return}
 if(k==='product-save'){await mutate('admin.product',{id:editorProduct?.id??null,title:val('p-title'),category:val('p-category'),calling_code:val('p-code'),description:val('p-desc'),price:units('p-price'),stock:Number(val('p-stock')),emoji:val('p-emoji')},finish);return}
 if(k==='product-hide'){await mutate('admin.hide',{id:editorProduct.id,hidden:!editorProduct.hidden},finish);return}
 if(k==='maintenance'){await mutate('admin.settings',{maintenance:!state.maintenance},finish);return}
 if(k==='req-approve'||k==='req-reject'||k==='req-block'){await mutate('admin.deposit',{id:v,decision:k.slice(4)},finish);return}
 if(k==='promo-create'){sheet('Новый промокод',input('new-code','Код')+input('new-pct','Процент бонуса','','decimal')+input('new-limit','Лимит пользователей','','numeric')+'<div class="error" id="form-error"></div>'+ab('Создать','promo-save','primary'));return}
 if(k==='promo-save'){await mutate('admin.promo_create',{code:val('new-code'),pct:units('new-pct'),limit:Number(val('new-limit'))},finish);return}
 if(k==='promo-toggle'){const p=state.promos.find(x=>x.code===v);if(p)await mutate('admin.promo_toggle',{code:v,active:!p.active},finish);return}
 if(k==='broadcast-preview'){previewBroadcast();return}
 if(k==='broadcast-send'&&broadcastDraft){await mutate('admin.broadcast',broadcastDraft,finish);broadcastDraft=null;return}
 if(k==='channel-add'){await mutate('admin.channel_add',{chat:val('cfg-sub'),link:val('cfg-link')},finish);return}
 if(k==='channel-remove'){const c=state.settings.channels[Number(v)];if(c)await mutate('admin.channel_remove',{chat:c.chat},finish);return}
 if(k==='log-channel'){await mutate('admin.log_channel',{channel:Number(val('cfg-logs'))},finish);return}
 if(k==='backup'){await downloadBackup();return}
 if(k==='settings-save'){await mutate('admin.settings',{support:val('cfg-support'),reviews:val('cfg-reviews')},finish);return}
 if(k==='order-done'){const o=state.all_orders.find(x=>x.id===v);if(!o)return;sheet('Подтвердить выполнение','<p class="hint">Отмечайте заказ выполненным только после фактического предоставления разрешённого товара.</p>'+(o.calling_code?'<label class="field-label" for="assigned-numbers">Фактически присвоенные номера ('+esc(o.calling_code)+') · '+o.qty+' шт.</label><textarea class="field" id="assigned-numbers" rows="4" style="height:auto;min-height:110px;padding:12px" placeholder="По одному номеру в строке"></textarea><label class="hint" style="display:block"><input type="checkbox" id="assignment-confirm"> Подтверждаю, что номера законно предоставлены этому покупателю уполномоченным оператором.</label>':'')+'<div class="error" id="form-error"></div>'+ab('Подтвердить','done:'+v,'primary'));return}
 if(k==='done'){const o=state.all_orders.find(x=>x.id===v);if(!o)return;const data={id:v};if(o.calling_code){data.numbers=val('assigned-numbers').split(/\n/).map(x=>x.trim()).filter(Boolean);data.authorized_assignment=$('assignment-confirm').checked}await mutate('admin.order_done',data,finish);return}
}
document.addEventListener('click',e=>{const b=e.target.closest('button,a[data-go]');if(!b||b.disabled)return;const d=b.dataset;if(d.go){e.preventDefault();go(d.go)}else if(d.action)action(d.action).catch(e=>toast(e.message));else if(d.product)productSheet(Number(d.product));else if(d.qty){$('qty').value=d.qty;updatePurchase()}else if(d.tx!==undefined)txDetail(Number(d.tx));else if(d.order!==undefined)orderDetail(Number(d.order))});
document.addEventListener('input',e=>{switch(e.target.id){case 'deposit-amount':updateDeposit();break;case 'catalog-search':search=e.target.value;renderCatalog();break;case 'recipient':lookUpRecipient();break;case 'transfer-amount':updateTransfer();break;case 'qty':updatePurchase();break}});
$('overlay').addEventListener('click',e=>{if(e.target===$('overlay'))closeSheet()});document.addEventListener('keydown',e=>{if(e.key==='Escape')closeSheet()});
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&state&&!submitting&&!$('overlay').classList.contains('open'))refresh().catch(e=>toast(e.message))});
initialize();
