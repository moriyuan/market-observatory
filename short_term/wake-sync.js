(() => {
  'use strict';
  if (window.observatoryWake) return;
  const listeners = new Set();
  let timer, reason;
  function wake(event) {
    if (document.hidden || navigator.onLine === false) return;
    if (event.type === 'pageshow' && !event.persisted) return;
    if (!timer || event.type !== 'focus') reason = event.type;
    clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      if (document.hidden || navigator.onLine === false) return;
      for (const listener of listeners) {
        try { Promise.resolve(listener(reason)).catch(console.error); }
        catch (error) { console.error(error); }
      }
    }, 40);
  }
  document.addEventListener('visibilitychange', wake);
  document.addEventListener('resume', wake);
  for (const event of ['focus', 'pageshow', 'online']) window.addEventListener(event, wake);
  // Some systems wake an already visible window without a focus/visibility change.
  let lastTick = Date.now();
  setInterval(() => {
    const now = Date.now();
    if (now - lastTick > 30000) wake({type:'clockjump'});
    lastTick = now;
  }, 5000);
  let writeToken = null, handshake = null;
  async function renew() {
    const response = await fetch('./write-session', {
      cache:'no-store', credentials:'same-origin', mode:'same-origin', redirect:'error',
      signal:AbortSignal.timeout(5000), headers:{'X-Observatory-Handshake':'1'}
    });
    if (!response.ok) throw Error('会话更新失败，请重试');
    const {token} = await response.json();
    if (typeof token !== 'string' || !token) throw Error('会话更新失败，请重试');
    writeToken = token;
  }
  async function write(url, options) {
    const headers = new Headers(options.headers);
    const usedToken = writeToken || headers.get('X-Preview-Token');
    if (usedToken) headers.set('X-Preview-Token', usedToken);
    const send = () => fetch(url, {...options, headers, mode:'same-origin', credentials:'same-origin', redirect:'error'});
    const first = await send();
    if (first.status !== 403 || first.headers.get('X-Observatory-Token-Expired') !== '1') return first;
    if (!writeToken || writeToken === usedToken) {
      if (!handshake) handshake = renew().finally(() => { handshake = null; });
      await handshake;
    }
    headers.set('X-Preview-Token', writeToken);
    return send();
  }
  window.observatoryWake = {
    write,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    }
  };
})();
