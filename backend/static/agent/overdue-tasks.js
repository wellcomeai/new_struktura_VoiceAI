const overduePageSize = 50;
const overdueDate = new Intl.DateTimeFormat('ru-RU', {
  timeZone: 'Europe/Moscow', dateStyle: 'short', timeStyle: 'short',
});
const overdueControls = Object.fromEntries([
  'open', 'dialog', 'form', 'close', 'rows', 'pages', 'prev', 'next', 'range',
  'selection', 'action', 'time-label', 'time', 'interval-label', 'interval', 'submit',
].map(name => [name, document.getElementById(`overdue-tasks-${name}`)]));
let overdueReview = null;

async function fetchOverdueTasks(limit, offset = 0){
  const response = await apiFetch(`${API}/tasks/overdue?limit=${limit}&offset=${offset}`);
  if(!response?.ok) throw new Error('overdue_tasks_unavailable');
  return response.json();
}

function renderOverdueCount(total){
  overdueControls.open.hidden = total === 0;
  overdueControls.open.textContent = `Ждут решения (${total})`;
}

async function loadOverdueTaskCount(openAfterActivation = false){
  const agentId = currentAgentId;
  overdueControls.open.hidden = true;
  try{
    const data = await fetchOverdueTasks(openAfterActivation ? overduePageSize : 1);
    if(agentId !== currentAgentId) return;
    renderOverdueCount(data.total);
    if(openAfterActivation && agentData.is_active && data.total > 0) openOverdueTasks(data);
  }catch{
    if(agentId !== currentAgentId) return;
    overdueControls.open.hidden = false;
    overdueControls.open.textContent = 'Просроченные задачи';
  }
}

function openOverdueTasks(initialPage = null){
  if(overdueControls.dialog.open) return;
  const review = {
    agentId: currentAgentId, selected: new Map(), offset: 0, busy: false,
  };
  overdueReview = review;
  overdueControls.form.reset();
  overdueControls.pages.hidden = true;
  overdueControls.dialog.showModal();
  updateOverdueControls(review);
  if(initialPage) renderOverduePage(review, initialPage, 0);
  else loadOverduePage(review, 0);
}

async function loadOverduePage(review, offset){
  overdueControls.rows.innerHTML = '<div class="empty">Загрузка…</div>';
  overdueControls.pages.hidden = true;
  review.busy = true;
  updateOverdueControls(review);
  try{
    const data = await fetchOverdueTasks(overduePageSize, offset);
    if(isCurrentOverdueReview(review)) renderOverduePage(review, data, offset);
  }catch{
    if(isCurrentOverdueReview(review)){
      overdueControls.rows.innerHTML = '<div class="empty">Не удалось загрузить список. Откройте его ещё раз.</div>';
      overdueControls.pages.hidden = true;
    }
  }finally{
    review.busy = false;
    if(isCurrentOverdueReview(review)) updateOverdueControls(review);
  }
}

function isCurrentOverdueReview(review){
  return overdueReview === review && overdueControls.dialog.open && review.agentId === currentAgentId;
}

function renderOverduePage(review, data, offset){
  review.offset = offset;
  renderOverdueCount(data.total);
  overdueControls.rows.innerHTML = data.tasks.map(task => {
    const contact = [task.contact_name, task.contact_phone].filter(Boolean).join(' · ');
    const date = overdueDate.format(parseApiDate(task.scheduled_time));
    const channel = taskChannelBadge(task.channel) || '<span class="status-badge">Звонок</span>';
    return `<label class="overdue-task-row">
      <input type="checkbox" value="${task.id}"${review.selected.has(task.id) ? ' checked' : ''}>
      <span><strong>${esc(task.title)}</strong> ${channel}
        <span class="overdue-task-meta">${esc(contact)} · ${date} МСК</span>
      </span>
    </label>`;
  }).join('') || '<div class="empty">Просроченных задач нет.</div>';
  overdueControls.rows.querySelectorAll('input').forEach((input, index) => {
    const task = data.tasks[index];
    input.addEventListener('change', () => {
      if(input.checked && review.selected.size >= 1000){
        input.checked = false;
        showToast('За один раз можно выбрать до 1000 задач.', 'error');
        return;
      }
      if(input.checked) review.selected.set(task.id, task.channel);
      else review.selected.delete(task.id);
      updateOverdueControls(review);
    });
  });
  overdueControls.pages.hidden = offset === 0 && data.total <= overduePageSize;
  overdueControls.prev.disabled = offset === 0;
  overdueControls.next.disabled = offset + overduePageSize >= data.total;
  overdueControls.range.textContent = data.tasks.length
    ? `${offset + 1}–${offset + data.tasks.length} из ${data.total}`
    : `Всего ${data.total}`;
}

function updateOverdueControls(review){
  const action = overdueControls.action.value;
  const callCount = Array.from(review.selected.values()).filter(channel => channel === 'call').length;
  const needsTime = action === 'reschedule';
  const needsInterval = action !== 'cancel' && callCount > 1;

  overdueControls.selection.textContent = `Выбрано задач: ${review.selected.size}`;
  overdueControls['time-label'].hidden = !needsTime;
  overdueControls.time.required = needsTime;
  overdueControls.time.disabled = !needsTime || review.busy;
  overdueControls['interval-label'].hidden = !needsInterval;
  overdueControls.interval.required = needsInterval;
  overdueControls.interval.disabled = !needsInterval || review.busy;
  overdueControls.action.disabled = review.busy;
  overdueControls.rows.querySelectorAll('input').forEach(input => { input.disabled = review.busy; });
  overdueControls.submit.disabled = review.busy || !review.selected.size;
  overdueControls.submit.textContent = {
    run: 'Запустить выбранные', reschedule: 'Перенести выбранные', cancel: 'Отменить выбранные',
  }[action];
  overdueControls.submit.classList.toggle('btn-danger', action === 'cancel');
  overdueControls.submit.classList.toggle('btn-primary', action !== 'cancel');
}

async function submitOverdueReview(event){
  event.preventDefault();
  const review = overdueReview;
  if(!review || review.busy || !review.selected.size) return;

  const payload = { action: overdueControls.action.value, task_ids: Array.from(review.selected.keys()) };
  if(overdueControls.time.required) payload.scheduled_time = mskInputToUtc(overdueControls.time.value);
  if(overdueControls.interval.required) payload.interval_minutes = Number(overdueControls.interval.value);

  review.busy = true;
  updateOverdueControls(review);
  try{
    const response = await apiFetch(`${API}/tasks/overdue`, { method: 'POST', body: JSON.stringify(payload) });
    const result = await response?.json();
    if(!isCurrentOverdueReview(review)){
      if(response?.ok && review.agentId === currentAgentId){
        loadTasks();
        loadOverdueTaskCount();
      }
      return;
    }
    if(!response?.ok){
      if(result?.detail === 'overdue_tasks_changed'){
        review.selected.clear();
        showToast('Список изменился. Выберите задачи ещё раз.', 'error');
        await loadOverduePage(review, 0);
        return;
      }
      const messages = {
        agent_inactive: 'Чтобы запустить задачи, сначала включите агента.',
        call_interval_required: 'Укажите интервал между звонками.',
        scheduled_time_in_past: 'Выберите время в будущем.',
      };
      showToast(messages[result?.detail] || 'Не удалось обработать выбранные задачи.', 'error');
      return;
    }

    review.selected.clear();
    const message = payload.action === 'cancel' ? 'Задач отменено' : 'Задач запланировано';
    showToast(`${message}: ${result.updated}`, 'success');
    loadTasks();
    await loadOverduePage(review, 0);
  }catch{
    if(isCurrentOverdueReview(review)) showToast('Не удалось обработать выбранные задачи.', 'error');
  }finally{
    review.busy = false;
    if(isCurrentOverdueReview(review)) updateOverdueControls(review);
  }
}

overdueControls.open.addEventListener('click', () => openOverdueTasks());
overdueControls.close.addEventListener('click', () => overdueControls.dialog.close());
overdueControls.prev.addEventListener('click', () => loadOverduePage(overdueReview, overdueReview.offset - overduePageSize));
overdueControls.next.addEventListener('click', () => loadOverduePage(overdueReview, overdueReview.offset + overduePageSize));
overdueControls.action.addEventListener('change', () => updateOverdueControls(overdueReview));
overdueControls.form.addEventListener('submit', submitOverdueReview);
