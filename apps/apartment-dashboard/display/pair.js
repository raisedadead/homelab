// Pair only in a first-party document. The browser, never the parent frame, owns the session.
if (self === top) {
  document.querySelector('a').hidden = true;
  const form = document.querySelector('form');
  const button = form.querySelector('button');
  const code = form.querySelector('#code');
  const status = document.querySelector('output');
  form.hidden = false;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    status.textContent = '';
    const value = code.value;
    form.reset();
    try {
      const response = await fetch('/pair', {
        headers: { Authorization: `Pair ${value}` }, cache: 'no-store', redirect: 'error',
        mode: 'same-origin', signal: AbortSignal.timeout(8000),
      });
      if (response.ok) return location.replace('/');
      status.textContent = response.status === 429 ? 'Wait a minute, then try again.' : 'Request a new code.';
    } catch (error) {
      if (!(error instanceof TypeError) && error.name !== 'TimeoutError') throw error;
      status.textContent = 'Display offline';
    } finally {
      button.disabled = false;
      code.focus();
    }
  });
}
