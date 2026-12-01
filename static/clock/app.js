(() => {
  const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
  document.querySelectorAll('[data-typewriter]').forEach(heading => {
    if (motionPreference.matches || document.hidden) return;
    const text = heading.textContent;
    const letters = typeof Intl.Segmenter === 'function'
      ? Array.from(new Intl.Segmenter('pt-BR', { granularity: 'grapheme' }).segment(text), part => part.segment)
      : Array.from(text);
    if (!letters.length) return;
    // Os caracteres ocultos reservam a largura e as quebras de linha do título.
    // Leitores de tela recebem a saudação completa, sem anúncios a cada letra.
    const characters = letters.map(letter => {
      const span = document.createElement('span');
      span.className = 'typewriter-character';
      span.textContent = letter;
      span.setAttribute('aria-hidden', 'true');
      return span;
    });
    heading.setAttribute('aria-label', text);
    heading.setAttribute('data-typing', 'true');
    heading.replaceChildren(...characters);
    const duration = Math.min(6000, Math.max(1400, letters.length * 105));
    const start = performance.now() + 100;
    let shown = 0;
    let frame;
    const finish = () => {
      cancelAnimationFrame(frame);
      heading.textContent = text;
      heading.removeAttribute('data-typing');
      motionPreference.removeEventListener('change', onMotionChange);
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
    const onMotionChange = () => { if (motionPreference.matches) finish(); };
    const onVisibilityChange = () => { if (document.hidden) finish(); };
    const type = now => {
      const count = Math.min(letters.length, Math.max(0, Math.floor((now - start) / duration * letters.length)));
      if (count > shown) {
        if (shown) characters[shown - 1].classList.remove('is-cursor');
        while (shown < count) characters[shown++].classList.add('is-visible');
        characters[shown - 1].classList.add('is-cursor');
      }
      if (shown === letters.length) finish();
      else frame = requestAnimationFrame(type);
    };
    motionPreference.addEventListener('change', onMotionChange);
    document.addEventListener('visibilitychange', onVisibilityChange);
    frame = requestAnimationFrame(type);
  });
  const clock = document.querySelector('[data-clock]');
  if (clock) {
    const formatter = new Intl.DateTimeFormat('pt-BR', { timeZone: 'America/Sao_Paulo', hour: '2-digit', minute: '2-digit', second: '2-digit' });
    const tick = () => { clock.textContent = formatter.format(new Date()); };
    tick(); setInterval(tick, 1000);
  }
  const geoStatus = document.querySelector('[data-geo-status]');
  const showStatus = (message, state = '') => {
    if (geoStatus) {
      geoStatus.textContent = message;
      geoStatus.dataset.state = state;
    }
  };
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  let audioContext;
  async function playPunchSound(kind) {
    if (!AudioContextClass) return;
    try {
      // Criado durante o clique para liberar o áudio também em navegadores móveis.
      audioContext ||= new AudioContextClass();
      if (audioContext.state === 'suspended') await audioContext.resume();
      const start = audioContext.currentTime;
      const notes = kind === 'success' ? [659.25, 880, 1046.5] : [620];
      notes.forEach((frequency, index) => {
        const oscillator = audioContext.createOscillator();
        const envelope = audioContext.createGain();
        const at = start + index * .09;
        const duration = kind === 'success' ? .16 : .065;
        oscillator.type = 'sine';
        oscillator.frequency.setValueAtTime(frequency, at);
        envelope.gain.setValueAtTime(0, at);
        envelope.gain.linearRampToValueAtTime(.045, at + .008);
        envelope.gain.exponentialRampToValueAtTime(.001, at + duration);
        oscillator.connect(envelope);
        envelope.connect(audioContext.destination);
        oscillator.start(at);
        oscillator.stop(at + duration + .02);
        oscillator.onended = () => { oscillator.disconnect(); envelope.disconnect(); };
      });
    } catch (_) { /* Falhas no dispositivo de áudio não interrompem o registro. */ }
  }
  function locate(success, fail) {
    if (!window.isSecureContext || !navigator.geolocation) {
      showStatus('A localização exige HTTPS. No computador local, acesse por localhost.');
      fail(); return;
    }
    showStatus('Obtendo a localização do aparelho…');
    navigator.geolocation.getCurrentPosition(success, error => {
      const messages = { 1: 'Permissão de localização negada. Libere o acesso nas configurações do navegador.', 2: 'Localização indisponível. Verifique o GPS e tente novamente.', 3: 'A localização demorou a responder. Tente novamente.' };
      showStatus(messages[error.code] || 'Não foi possível obter a localização.');
      fail();
    }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 });
  }
  const punchForm = document.querySelector('[data-punch-form]');
  if (punchForm) punchForm.addEventListener('submit', event => {
    event.preventDefault();
    const button = punchForm.querySelector('button');
    if (button.disabled) return;
    const label = button.querySelector('[data-punch-label]');
    const originalLabel = label.textContent;
    const card = punchForm.closest('.clock-card');
    const reset = () => {
      button.disabled = false;
      label.textContent = originalLabel;
      punchForm.removeAttribute('aria-busy');
      card.classList.remove('is-registering', 'is-confirmed', 'is-pending-review');
    };
    playPunchSound('tap');
    button.disabled = true;
    label.textContent = 'Obtendo localização…';
    punchForm.setAttribute('aria-busy', 'true');
    card.classList.add('is-registering');
    locate(async position => {
      punchForm.elements.latitude.value = position.coords.latitude;
      punchForm.elements.longitude.value = position.coords.longitude;
      punchForm.elements.accuracy.value = position.coords.accuracy;
      label.textContent = 'Registrando ponto…';
      showStatus(`Localização obtida, com precisão aproximada de ±${Math.round(position.coords.accuracy)} m. Enviando…`);
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 20000);
      try {
        const response = await fetch(punchForm.action, {
          method: 'POST', body: new FormData(punchForm),
          headers: { Accept: 'application/json' },
          credentials: 'same-origin', signal: controller.signal,
        });
        if (!response.headers.get('content-type')?.includes('application/json')) {
          throw new Error('Não foi possível confirmar o registro. Atualize a página e confira seus registros antes de tentar novamente.');
        }
        const result = await response.json();
        if (!response.ok || !result.ok) throw new Error(result.message || 'Não foi possível registrar o ponto.');
        card.classList.remove('is-registering');
        card.classList.add('is-confirmed');
        card.classList.toggle('is-pending-review', Boolean(result.pending_review));
        punchForm.removeAttribute('aria-busy');
        label.textContent = result.pending_review ? 'Enviado para aprovação' : 'Ponto registrado';
        showStatus(result.message, result.pending_review ? 'pending' : 'success');
        playPunchSound('success');
        setTimeout(() => window.location.assign(result.redirect_url), 700);
      } catch (error) {
        reset();
        showStatus(error instanceof TypeError || error.name === 'AbortError'
          ? 'A conexão foi interrompida. Atualize a página e confira seus registros antes de tentar novamente.'
          : error.message, 'error');
      } finally {
        clearTimeout(timeout);
      }
    }, () => {
      reset();
      if (geoStatus) geoStatus.dataset.state = 'error';
    });
  });
  const setup = document.querySelector('[data-location-setup]');
  if (setup) setup.addEventListener('click', () => {
    setup.disabled = true;
    locate(position => {
      document.getElementById('id_latitude').value = position.coords.latitude.toFixed(7);
      document.getElementById('id_longitude').value = position.coords.longitude.toFixed(7);
      showStatus(`Coordenadas preenchidas. Precisão aproximada: ±${Math.round(position.coords.accuracy)} m. Confira o endereço antes de salvar.`);
      setup.disabled = false;
    }, () => { setup.disabled = false; });
  });
  document.querySelectorAll('[data-confirm]').forEach(form => {
    form.addEventListener('submit', event => { if (!window.confirm(form.dataset.confirm)) event.preventDefault(); });
  });
  const toggleBtn = document.querySelector('[data-sidebar-toggle]');
  const backdrop = document.querySelector('[data-sidebar-backdrop]');
  if (toggleBtn) {
    const syncAria = () => {
      const mobile = window.innerWidth <= 850;
      const expanded = mobile
        ? document.body.classList.contains('sidebar-open')
        : !document.body.classList.contains('sidebar-collapsed');
      toggleBtn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
    };
    syncAria();
    toggleBtn.addEventListener('click', () => {
      if (window.innerWidth <= 850) {
        document.body.classList.toggle('sidebar-open');
      } else {
        const collapsed = document.body.classList.toggle('sidebar-collapsed');
        try { localStorage.setItem('senac_sidebar_collapsed', collapsed ? '1' : '0'); } catch (_) {}
      }
      syncAria();
    });
    if (backdrop) {
      backdrop.addEventListener('click', () => {
        document.body.classList.remove('sidebar-open');
        syncAria();
      });
    }
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && document.body.classList.contains('sidebar-open')) {
        document.body.classList.remove('sidebar-open');
        syncAria();
      }
    });
    window.addEventListener('resize', syncAria);
  }
})();
