// Bound UI requests and propagate timeout cancellation for tracked operations.
export async function apiRequest(path, body, signal, timeoutMs = 170000) {
  const controller = new AbortController();
  let timedOut = false;
  const abort = () => controller.abort();
  if (signal?.aborted) controller.abort();
  signal?.addEventListener('abort', abort, { once: true });
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs);
  const options = body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  };
  try {
    const response = await fetch(`http://127.0.0.1:8000/api/${path}`, { ...options, signal: controller.signal });
    let result;
    try { result = await response.json(); }
    catch (error) {
      if (error.name === 'AbortError') throw error;
      console.error('Derecho API returned invalid JSON', { path, status: response.status, requestId: response.headers.get('X-Request-ID') });
      throw new Error(`Request failed (${response.status})`);
    }
    if (!response.ok) {
      console.error('Derecho API request failed', { path, status: response.status, requestId: response.headers.get('X-Request-ID') });
      throw new Error(typeof result.detail === 'string' ? result.detail : `Request failed (${response.status})`);
    }
    return result;
  } catch (error) {
    if (timedOut) {
      if (body?.job_id && ['translation/confirm','translation/speak','audio/replay','translation/transcribe','legal/answer','legal/speak'].includes(path)) {
        const cancelPath = path === 'legal/answer' ? 'legal/cancel' : 'translation/cancel';
        const cleanup = new AbortController();
        const cleanupTimer = setTimeout(() => cleanup.abort(), 5000);
        fetch(`http://127.0.0.1:8000/api/${cancelPath}`, {
          method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({job_id:body.job_id}),signal:cleanup.signal
        }).catch(() => {}).finally(() => clearTimeout(cleanupTimer));
      }
      throw new Error('Request took too long. Please try again.');
    }
    if (error.name === 'AbortError') throw error;
    if (error instanceof TypeError) {
      console.error('Derecho API connection failed', { path });
      throw new Error('Cannot reach Derecho. Check the backend connection and try again.');
    }
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', abort);
  }
}
