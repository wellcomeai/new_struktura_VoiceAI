const agentFeedList = document.getElementById('agent-feed-list');
const agentFeedStatus = document.getElementById('agent-feed-status');
const agentFeedMore = document.getElementById('agent-feed-more');
const agentFeedSentinel = document.getElementById('agent-feed-sentinel');
const agentFeedDate = new Intl.DateTimeFormat('ru-RU', {
  timeZone: 'Europe/Moscow', dateStyle: 'short', timeStyle: 'short',
});
let agentFeed = null;

const agentFeedObserver = typeof IntersectionObserver === 'function'
  ? new IntersectionObserver(entries => {
    if(entries.some(entry => entry.isIntersecting)) loadAgentFeedPage(agentFeed);
  })
  : null;

function showAgentFeedStatus(message){
  agentFeedStatus.textContent = message;
  agentFeedStatus.hidden = !message;
}

function loadAgentFeed(){
  agentFeed?.controller.abort();
  agentFeed = {
    agentId: currentAgentId, cursor: null, complete: false, loading: false,
    controller: new AbortController(),
  };
  agentFeedList.replaceChildren();
  return loadAgentFeedPage(agentFeed);
}

function refreshAgentFeedAfterChat(){
  // При чтении старых событий или открытых деталей сохраняем позицию и карточки.
  const scroller = agentFeedList.closest('.drawer-body') || agentFeedList.closest('.panel-scroll');
  if(agentFeed?.loading || scroller.scrollTop > 0 || agentFeedList.children.length > 100 || agentFeedList.querySelector('[open]')) return;
  loadAgentFeed();
}

function isCurrentAgentFeed(feed){
  return feed === agentFeed && feed.agentId === currentAgentId;
}

async function loadAgentFeedPage(feed){
  if(!feed || !isCurrentAgentFeed(feed) || feed.loading || feed.complete) return;
  feed.loading = true;
  agentFeedObserver?.disconnect();
  agentFeedMore.hidden = true;
  agentFeedList.setAttribute('aria-busy', 'true');
  showAgentFeedStatus('Загружаем события…');

  try{
    const query = feed.cursor ? `?cursor=${encodeURIComponent(feed.cursor)}` : '';
    const response = await apiFetch(`${API}/calls/feed${query}`, { signal: feed.controller.signal });
    if(!response?.ok) throw new Error('feed_unavailable');
    const data = await response.json();
    if(!isCurrentAgentFeed(feed)) return;

    agentFeedList.insertAdjacentHTML('beforeend', data.events.map(renderAgentFeedEvent).join(''));
    feed.cursor = data.next_cursor;
    feed.complete = !feed.cursor;

    const endMessage = agentFeedList.childElementCount ? 'Начало истории' : 'Событий пока нет';
    showAgentFeedStatus(feed.complete ? endMessage : '');
    if(!feed.complete){
      agentFeedMore.textContent = 'Загрузить ещё';
      agentFeedMore.hidden = false;
      agentFeedObserver?.observe(agentFeedSentinel);
    }
  }catch{
    if(!isCurrentAgentFeed(feed)) return;
    showAgentFeedStatus('Не удалось загрузить события');
    agentFeedMore.textContent = 'Повторить';
    agentFeedMore.hidden = false;
  }finally{
    feed.loading = false;
    if(isCurrentAgentFeed(feed)) agentFeedList.setAttribute('aria-busy', 'false');
  }
}

function renderAgentFeedEvent(event){
  const serviceEvent = event.channel === 'reply_check' || event.channel === 'handoff_return';
  const channelTag = event.channel === 'handoff_return' ? 'handoff_check' : event.channel;
  const channelBadge = taskChannelBadge(channelTag) || (event.channel === 'sms'
    ? '<span class="status-badge"><i class="fas fa-comment-sms" aria-hidden="true"></i> SMS</span>'
    : '<span class="status-badge"><i class="fas fa-phone" aria-hidden="true"></i> Звонок</span>');
  const direction = serviceEvent ? '' : directionBadge(event.direction);
  const result = agentFeedEventResult(event);
  const decision = event.decision ? decisionRu(event.decision) : '';
  const contactLabel = event.contact_name || event.contact_phone || 'Без контакта';
  const occurredAt = agentFeedDate.format(parseApiDate(event.occurred_at));

  return `<details class="feed-event" data-call-id="${event.id}">
    <summary class="feed-event-summary">
      <span class="avatar" aria-hidden="true">${esc(contactLabel.trim().charAt(0).toUpperCase())}</span>
      <span class="feed-event-info">
        <span class="feed-event-contact">${esc(contactLabel)}</span>
        <span class="feed-event-meta">
          <time datetime="${event.occurred_at}">${occurredAt} МСК</time>
          ${channelBadge} ${direction}
          <span>${esc(result)}${decision && decision !== result ? ` · ${esc(decision)}` : ''}</span>
        </span>
      </span>
      <i class="fas fa-chevron-down feed-event-chevron" aria-hidden="true"></i>
    </summary>
    <div class="feed-event-details"></div>
  </details>`;
}

function agentFeedEventResult(event){
  if(event.status === 'failed') return 'Ошибка';
  if(event.channel === 'call') return event.status === 'answered' ? 'Ответил' : 'Не ответил';
  if(event.channel === 'reply_check') return 'Клиент молчит';
  if(event.channel === 'handoff_return') return 'Диалог возвращён агенту';
  if(event.direction === 'outbound' && typeof event.message_sent === 'boolean'){
    return event.message_sent ? 'Отправлено' : 'Без отправки';
  }
  return event.status === 'answered' ? 'Обработано' : 'Не обработано';
}

async function loadAgentFeedEventDetails(eventRow, details){
  const feed = agentFeed;
  if(!feed || !isCurrentAgentFeed(feed)) return;
  details.innerHTML = '<div class="empty" role="status">Загружаем детали…</div>';
  try{
    const response = await apiFetch(`${API}/calls/${encodeURIComponent(eventRow.dataset.callId)}`, {
      signal: feed.controller.signal,
    });
    if(!response?.ok) throw new Error('event_unavailable');
    const call = await response.json();
    if(!isCurrentAgentFeed(feed)) return;
    details.innerHTML = renderCallExpanded(call, null, { detailsOnly: true });
  }catch{
    if(!isCurrentAgentFeed(feed)) return;
    details.innerHTML = '<div class="empty">Не удалось загрузить детали. <button type="button" class="card-link">Повторить</button></div>';
    details.querySelector('button').onclick = () => loadAgentFeedEventDetails(eventRow, details);
  }
}

document.getElementById('agent-feed-refresh').addEventListener('click', loadAgentFeed);
agentFeedMore.addEventListener('click', () => loadAgentFeedPage(agentFeed));
agentFeedList.addEventListener('toggle', event => {
  if(!event.target.matches('.feed-event[open]')) return;
  const details = event.target.querySelector('.feed-event-details');
  if(!details.childElementCount) loadAgentFeedEventDetails(event.target, details);
}, true);
