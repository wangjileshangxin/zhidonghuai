// Wake the local task reader only on supported product/chat pages.
// Never read the DOM or transmit page content from the heartbeat.
if (/\/(?:dp|gp\/product)\/[A-Z0-9]{10}(?:\/|$)/i.test(location.pathname) ||
    (['doubao.com','www.doubao.com'].includes(location.hostname) && location.pathname.startsWith('/chat'))) {
  let timer;
  function failed(err) {
    if (/context invalidated/i.test(String(err))) clearInterval(timer);
  }
  function ping() {
    try {
      if (!globalThis.chrome?.runtime?.id) return clearInterval(timer);
      chrome.runtime.sendMessage({type:'amazon-poll'}).catch(failed);
    } catch (e) { failed(e); }
  }
  timer=setInterval(ping,2000);
  ping();
}
