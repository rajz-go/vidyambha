/* Vidyambha frontend ↔ Flask API bridge. */
(() => {
  'use strict';
  let csrfToken = '';
  let signedInUser = null;
  const api = async (path, options = {}) => {
    const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
    if (csrfToken && !['GET', 'HEAD', 'OPTIONS'].includes((options.method || 'GET').toUpperCase())) headers['X-CSRF-Token'] = csrfToken;
    const response = await fetch(path, { ...options, headers, credentials: 'same-origin' });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || `Request failed (${response.status})`);
    return payload;
  };
  const value = id => document.getElementById(id)?.value?.trim() || '';
  const notify = message => typeof showToast === 'function' ? showToast(message) : window.alert(message);
  const modal = document.getElementById('auth-modal');
  const openAuth = () => { modal?.classList.remove('hidden'); document.getElementById('auth-username')?.focus(); };
  const closeAuth = () => modal?.classList.add('hidden');
  const applyRole = user => {
    signedInUser = user || null;
    const btn = document.getElementById('auth-open-btn');
    if (btn) btn.textContent = user ? `${user.username} · Sign out` : 'Sign in';
    document.getElementById('admin-parent-open-btn')?.classList.toggle('hidden', user?.role !== 'admin');
    const parentBtn = document.getElementById('parent-tab-btn');
    if (parentBtn) parentBtn.classList.toggle('hidden', !!user && user.role !== 'parent' && user.role !== 'admin');
    const teacherBtn = document.getElementById('teacher-tab-btn');
    if (teacherBtn) teacherBtn.classList.toggle('hidden', !user || !['teacher','admin'].includes(user.role));
  };
  const refresh = async () => {
    const data = await api('/api/bootstrap');
    state.slots = (data.slots || []).map(p => ({ ...p, booked: Boolean(p.booked) }));
    state.doubts = data.doubts || [];
    state.mentors = data.mentors || [];
    state.applicants = data.applicants || [];
    state.trainingModules = data.trainingModules || [];
    let scopedParentData = data.parentData || {};
    if (signedInUser?.role === 'parent') scopedParentData = await api('/api/parents/children');
    if (typeof parentData === 'object') {
      Object.keys(parentData).forEach(k => delete parentData[k]);
      Object.assign(parentData, scopedParentData);
    }
    const childSelect = document.getElementById('parent-child-select');
    if (childSelect) {
      const previous = childSelect.value;
      childSelect.innerHTML = Object.entries(parentData).map(([slug, c]) => `<option value="${slug}">${c.name} · ${c.grade}</option>`).join('');
      if (parentData[previous]) childSelect.value = previous;
    }
    renderSlots(); renderDoubts(); renderApply(); renderTeacherStats();
    if (typeof renderBookings === 'function') renderBookings();
    if (typeof renderParentPortal === 'function') renderParentPortal();
  };
  const submit = (form, task) => form.addEventListener('submit', async event => {
    event.preventDefault(); event.stopImmediatePropagation();
    const button = form.querySelector('button[type="submit"]');
    if (button) button.disabled = true;
    try { await task(); } catch (error) { notify(error.message || 'Something went wrong.'); }
    finally { if (button) button.disabled = false; }
  }, true);

  document.addEventListener('DOMContentLoaded', async () => {
    document.getElementById('auth-open-btn')?.addEventListener('click', async () => {
      if (signedInUser) {
        try { await api('/api/auth/logout', { method: 'POST' }); csrfToken = ''; applyRole(null); await refresh(); notify('Signed out.'); }
        catch (e) { notify(e.message); }
      } else openAuth();
    });
    document.getElementById('auth-close-btn')?.addEventListener('click', closeAuth);
    modal?.addEventListener('click', e => { if (e.target === modal) closeAuth(); });
    const adminModal = document.getElementById('admin-parent-modal');
    document.getElementById('admin-parent-open-btn')?.addEventListener('click', async () => {
      try {
        const students = await api('/api/admin/students');
        const select = document.getElementById('new-parent-student');
        select.innerHTML = students.map(s => `<option value="${s.slug}">${s.name} · ${s.grade}</option>`).join('');
        adminModal?.classList.remove('hidden');
      } catch (error) { notify(error.message); }
    });
    document.getElementById('admin-parent-close')?.addEventListener('click', () => adminModal?.classList.add('hidden'));
    const parentForm = document.getElementById('admin-parent-form');
    if (parentForm) submit(parentForm, async () => {
      const result = await api('/api/admin/parents', { method: 'POST', body: JSON.stringify({ username: value('new-parent-username'), password: document.getElementById('new-parent-password').value, student_slug: value('new-parent-student') }) });
      parentForm.reset(); adminModal?.classList.add('hidden'); notify(`Parent account ${result.username} created.`);
    });
    const authForm = document.getElementById('auth-form');
    if (authForm) submit(authForm, async () => {
      const result = await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ username: value('auth-username'), password: document.getElementById('auth-password').value }) });
      csrfToken = result.csrfToken; applyRole(result.user); authForm.reset(); closeAuth(); await refresh(); notify(`Signed in as ${result.user.role}.`);
    });
    try {
      const auth = await api('/api/auth/me'); csrfToken = auth.csrfToken || ''; applyRole(auth.user);
      await refresh();
    } catch (error) { notify(`Backend connection failed: ${error.message}`); }

    // Protected tabs prompt for a real account rather than showing demo parent data.
    document.addEventListener('click', event => {
      const tab = event.target.closest('[data-tab="parent"], [data-tab="teacher"], #role-parent, #role-teacher');
      if (!tab) return;
      const needs = tab.matches('[data-tab="parent"], #role-parent') ? ['parent','admin'] : ['teacher','admin'];
      if (!signedInUser || !needs.includes(signedInUser.role)) { event.preventDefault(); event.stopImmediatePropagation(); openAuth(); }
    }, true);

    const doubt = document.getElementById('doubt-form');
    if (doubt) submit(doubt, async () => {
      await api('/api/doubts', { method: 'POST', body: JSON.stringify({ city: state.showAllIndia ? 'India' : state.city, subject: value('doubt-subject'), tod: value('doubt-tod'), topic: value('doubt-topic'), text: value('doubt-text') }) });
      doubt.reset(); await refresh(); notify('Doubt saved.');
    });
    const application = document.getElementById('apply-form');
    if (application) submit(application, async () => {
      await api('/api/applicants', { method: 'POST', body: JSON.stringify({ name: value('app-name'), college: value('app-college'), state: value('app-state'), city: value('app-city'), area: value('app-area'), interest: value('app-interest'), exp: value('app-exp'), bio: value('app-bio') }) });
      application.reset(); await refresh(); notify('Application saved.');
    });
    const podForm = document.getElementById('teacher-slot-form');
    if (podForm) submit(podForm, async () => {
      await api('/api/pods', { method: 'POST', body: JSON.stringify({ title: value('ts-title'), state: value('ts-state'), city: value('ts-city'), area: value('ts-area'), hub: value('ts-hub'), subject: value('ts-subject'), mode: value('ts-mode'), tod: value('ts-tod'), time: value('ts-time') }) });
      podForm.reset(); await refresh(); notify('Pod published.');
    });
    const demo = document.getElementById('demo-form');
    if (demo) submit(demo, async () => {
      const fields = demo.querySelectorAll('input');
      await api('/api/demos', { method: 'POST', body: JSON.stringify({ name: fields[0]?.value.trim(), phone: fields[1]?.value.trim(), location: value('demo-loc-field') }) });
      demo.reset(); closeDemo(); notify('Demo request saved.');
    });

    document.addEventListener('click', async event => {
      const book = event.target.closest('[data-book], [data-lv]');
      if (!book) return;
      event.preventDefault(); event.stopImmediatePropagation();
      try { await api(`/api/pods/${encodeURIComponent(book.dataset.book || book.dataset.lv)}/toggle-booking`, { method: 'POST', body: JSON.stringify({ student_name: signedInUser?.username || 'Guest enquiry' }) }); await refresh(); notify('Pod booking updated.'); }
      catch (error) { notify(error.message); }
    }, true);
    document.addEventListener('click', async event => {
      const button = event.target.closest('[data-adv]'); if (!button) return;
      event.preventDefault(); event.stopImmediatePropagation();
      try { await api(`/api/applicants/${encodeURIComponent(button.dataset.adv)}/advance`, { method: 'PATCH' }); await refresh(); notify('Applicant status updated.'); } catch (error) { notify(error.message); }
    }, true);
    document.addEventListener('change', async event => {
      const checkbox = event.target.closest('[data-tm]'); if (!checkbox) return;
      event.stopImmediatePropagation();
      try { await api(`/api/training-modules/${encodeURIComponent(checkbox.dataset.tm)}`, { method: 'PATCH', body: JSON.stringify({ done: checkbox.checked }) }); await refresh(); } catch (error) { notify(error.message); }
    }, true);
    document.addEventListener('change', async event => {
      const checkbox = event.target.closest('[data-hw]'); if (!checkbox) return;
      event.stopImmediatePropagation();
      try { await api(`/api/parents/homework/${encodeURIComponent(checkbox.dataset.hw)}`, { method: 'PATCH', body: JSON.stringify({ done: checkbox.checked }) }); await refresh(); }
      catch (error) { checkbox.checked = !checkbox.checked; notify(error.message); }
    }, true);

    const saveParentPreferences = async () => {
      const slug = document.getElementById('parent-child-select')?.value;
      if (!slug) return;
      const result = await api(`/api/parents/children/${encodeURIComponent(slug)}/preferences`, { method: 'PATCH', body: JSON.stringify({ screenCap: Number(document.getElementById('parent-screen-cap').value), whatsappSummary: document.getElementById('parent-wa-summary').checked, checkinAlerts: document.getElementById('parent-checkin-alerts').checked }) });
      parentData[slug] = result;
      if (typeof renderParentPortal === 'function') renderParentPortal();
    };
    ['parent-screen-cap', 'parent-wa-summary', 'parent-checkin-alerts'].forEach(id => {
      const el = document.getElementById(id);
      el?.addEventListener('change', async () => {
        try { await saveParentPreferences(); } catch (error) { notify(error.message); }
      }, true);
    });

    document.getElementById('parent-msg-btn')?.addEventListener('click', async event => {
      event.preventDefault(); event.stopImmediatePropagation();
      const slug = document.getElementById('parent-child-select')?.value;
      if (!slug) return notify('No linked child account found.');
      const message = window.prompt('Write a message for the mentor (max 2000 characters):');
      if (!message?.trim()) return;
      try { await api(`/api/parents/children/${encodeURIComponent(slug)}/message`, { method: 'POST', body: JSON.stringify({ message: message.trim() }) }); notify('Message submitted to the mentor.'); }
      catch (error) { notify(error.message); }
    }, true);
  });
})();
