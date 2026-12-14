import React, { useEffect, useRef, useState } from 'react';
import ConversationScroll from './ConversationScroll.jsx';
import { LEGAL_LANGUAGE_CODES, translate, translateError } from './i18n.mjs';

export default function LegalRights({ uiLanguage, api, onBack, microphoneReady = true }) {
  const t = (key, values) => translate(uiLanguage, key, values);
  const language = LEGAL_LANGUAGE_CODES[uiLanguage];
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [readAloud, setReadAloud] = useState(false);
  const [speaking, setSpeaking] = useState(null);
  const [recording, setRecording] = useState(false);
  const capture = useRef(null);
  const job = useRef(null);
  const [cancelling, setCancelling] = useState(false);
  const working = busy || speaking !== null || recording;
  const [messages, setMessages] = useState([]);
  const [error, setError] = useState('');
  const request = useRef(null);
  const nextId = useRef(0);

  useEffect(() => {
    if (!busy) return;
    const began = performance.now();
    setElapsed(0);
    const timer = setInterval(() => setElapsed(Math.floor((performance.now() - began) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [busy]);

  useEffect(() => () => {
    if (job.current) api('legal/cancel', { job_id: job.current.id })
      .catch(failure => console.error('Legal cancellation failed', failure));
    request.current?.abort();
    const started = capture.current;
    capture.current = null;
    if (started) started.then(ok => {
      if (ok) return api('record/cancel', {});
    }).catch(failure => console.error('Legal recording cleanup failed', failure));
  }, []);

  async function submitQuestion(text) {
    if (!language || !text.trim() || request.current) return;
    const submittedQuestion = text.trim();
    const userMessage = { id: nextId.current++, role: 'user', content: submittedQuestion, language };
    const history = messages.filter(message => !message.cancelled).slice(-6).map(({ role, content }) => ({ role, content }));
    const controller = new AbortController();
    const activeJob = { id: crypto.randomUUID().replaceAll('-', ''), cancelled: false };
    job.current = activeJob;
    request.current = controller;
    setBusy(true);
    setError('');
    setQuestion('');
    setMessages(previous => [...previous, userMessage]);
    try {
      const response = await api('legal/answer', {
        question: submittedQuestion, language_code: language, history, job_id: activeJob.id
      }, controller.signal);
      if (controller.signal.aborted || activeJob.cancelled) return;
      if (!['answered', 'insufficient_evidence', 'unverified_answer', 'out_of_scope', 'scope_unverified'].includes(response.status)
        || typeof response.answer !== 'string' || !Array.isArray(response.claims)
        || !Array.isArray(response.citations)) {
        throw new Error('Invalid legal answer response');
      }
      setMessages(previous => [...previous, {
        id: nextId.current++, role: 'assistant', content: response.answer, language, response
      }]);
      setBusy(false);
      if (readAloud && response.answer_id) await playAnswer(response.answer_id, controller);
    } catch (failure) {
      if (controller.signal.aborted || activeJob.cancelled) return;
      setMessages(previous => previous.filter(message => message.id !== userMessage.id));
      setQuestion(submittedQuestion);
      setError(/Legal (search is not configured|answer service is unavailable)/.test(failure.message)
        ? t('legalSetupError') : translateError(uiLanguage, failure.message));
    } finally {
      if (activeJob.cancelled) {
        setMessages(previous => previous.map(message => message.id === userMessage.id
          ? { ...message, cancelled: true } : message));
      }
      if (job.current === activeJob) job.current = null;
      setCancelling(false);
      if (!controller.signal.aborted) {
        if (request.current === controller) request.current = null;
        setBusy(false);
      }
    }
  }

  async function cancelSearch() {
    const activeJob = job.current;
    if (!activeJob || cancelling) return;
    activeJob.cancelled = true;
    setCancelling(true);
    try {
      await api('legal/cancel', { job_id: activeJob.id });
    } catch (failure) {
      activeJob.cancelled = false;
      setCancelling(false);
      setError(translateError(uiLanguage, failure.message));
    }
  }

  function startCapture() {
    if (working || capture.current || request.current || !language || !microphoneReady) return;
    setError('');
    setQuestion('');
    setRecording(true);
    capture.current = api('record/start', { source_language_code: language })
      .then(() => true).catch(failure => {
        setError(translateError(uiLanguage, failure.message));
        setRecording(false);
        return false;
      });
  }

  async function finishCapture(cancelled = false) {
    const started = capture.current;
    if (!started) return;
    capture.current = null;
    setRecording(false);
    setBusy(true);
    try {
      if (!await started) return;
      if (cancelled) {
        await api('record/cancel', {});
        return;
      }
      const response = await api('legal/transcribe', { language_code: language });
      if (typeof response.transcript !== 'string' || !response.transcript.trim()) {
        throw new Error('Whisper returned an empty transcript');
      }
      setQuestion(response.transcript.trim());
    } catch (failure) {
      setError(translateError(uiLanguage, failure.message));
    } finally {
      setBusy(false);
    }
  }

  async function playAnswer(answerId, controller) {
    setSpeaking(answerId);
    setError('');
    try {
      controller.speechJobId = crypto.randomUUID().replaceAll('-', '');
      await api('legal/speak', { answer_id: answerId, job_id: controller.speechJobId }, controller.signal);
    } catch (failure) {
      if (!controller.signal.aborted) {
        setError(/no longer available for speech/.test(failure.message)
          ? t('legalSpeechExpired') : translateError(uiLanguage, failure.message));
      }
    } finally {
      if (!controller.signal.aborted) setSpeaking(null);
    }
  }

  async function readAnswer(answerId) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    try {
      await playAnswer(answerId, controller);
    } finally {
      if (!controller.signal.aborted) request.current = null;
    }
  }

  async function stopSpeech() {
    const controller = request.current;
    if (!controller?.speechJobId || cancelling) return;
    setCancelling(true);
    try {
      await api('audio/stop', { job_id: controller.speechJobId });
      controller.abort();
      if (request.current === controller) request.current = null;
      setSpeaking(null); setError('');
    } catch (failure) { setError(translateError(uiLanguage, failure.message)); }
    finally { setCancelling(false); }
  }

  function clear() {
    setQuestion('');
    setMessages([]);
    setError('');
  }

  return (
    <main className="legal-screen">
      <header className="legal-header">
        <button type="button" disabled={working} onClick={onBack}>{t('back')}</button>
        <h1>{t('rightsMode')}</h1>
        <button type="button" onClick={clear}
          disabled={working || (!messages.length && !question && !error)}>{t('legalNewChat')}</button>
      </header>
      <p className="legal-note">{t(language ? 'legalDisclaimer' : 'legalLanguageAvailability')} · {t('offlineLabel')}</p>
      <ConversationScroll className="legal-chat" updateKey={messages.length} upLabel={t('scrollUp')} downLabel={t('scrollDown')} role="log" aria-label={t('legalConversation')}
        aria-live="polite" aria-relevant="additions">
        {messages.length === 0 && <div className="legal-empty">
          <p>{t('legalStartChat')}</p>
          {language && <div className="legal-starters">
            {[
              ['starterDoor', language === 'es' ? '¿Qué derechos tengo si ICE viene a mi puerta?' : 'What are my rights if ICE comes to my door?'],
              ['starterStop', language === 'es' ? '¿Qué derechos tengo si ICE me detiene?' : 'What are my rights if ICE stops me?'],
              ['starterHelp', language === 'es' ? '¿Cómo puedo encontrar ayuda legal de inmigración?' : 'How can I find immigration legal help?']
            ].map(([label, text]) => <button key={label} type="button" disabled={working}
              onClick={() => setQuestion(text)}>{t(label)}</button>)}
          </div>}
        </div>}
        {messages.map(message => (
          <article key={message.id} data-conversation-item className={`legal-message legal-message-${message.role}`}>
            <span className="legal-speaker">{message.role === 'user' ? t('legalYou') : 'Derecho'}</span>
            {message.response?.status === 'answered' ? message.response.claims.map((claim, index) => (
              <p key={index} className="legal-message-text" lang={message.language} dir="auto">
                {claim.text}{' '}
                <sup className="legal-reference">{claim.citation_ids.map(id => `[${id}]`).join(' ')}</sup>
              </p>
            )) : <p className="legal-message-text" lang={message.language} dir="auto">{message.content}</p>}
            {message.cancelled && <p className="legal-warning">{t('legalCancelled')}</p>}
            {message.response?.warning === 'query_translation_failed' && (
              <p className="legal-warning">{t('legalTranslationWarning')}</p>
            )}
            {message.response?.citations.length > 0 && <div className="source-names">
              {message.response.citations.map(citation => <p key={citation.id}>
                <span className="source-number">[{citation.id}]</span> {citation.title}
                <span className="source-page"> · {t('legalPage', { page: citation.page })}
                  {citation.publication_date && ` · ${citation.publication_date}`}</span>
              </p>)}
            </div>}
            {message.response?.citations.length > 0 && (
              <details className="legal-sources">
                <summary>{t('legalSupportingSources', { count: message.response.citations.length })}</summary>
                {message.response.citations.map(citation => (
                  <section key={citation.id} className="legal-citation">
                    <h2 lang={citation.source_language || undefined}>[{citation.id}] {citation.title}</h2>
                    <p className="legal-source-meta">
                      {t('legalPage', { page: citation.page })} · {citation.publication_date
                        ? t('legalPublished', { date: citation.publication_date }) : t('legalUnknownDate')}
                    </p>
                    <blockquote lang={citation.source_language || undefined} dir="auto">{citation.quote}</blockquote>
                    {/^https?:\/\//i.test(citation.source_url) && (
                      <a href={citation.source_url} target="_blank" rel="noopener noreferrer">{t('legalOpenSource')}</a>
                    )}
                  </section>
                ))}
              </details>
            )}
            {message.response?.answer_id && (
              <div className="legal-speech-action">
                <button type="button" disabled={working}
                  onClick={() => readAnswer(message.response.answer_id)}>
                  {speaking === message.response.answer_id ? t('playing') : t('legalReadAnswer')}
                </button>
              </div>
            )}
          </article>
        ))}
        {busy && <div className="legal-progress" role="status">
          <p className="legal-thinking">{t(cancelling ? 'legalCancelling' : 'legalThinking')}</p>
          <p className="legal-elapsed" aria-live="off">{t('legalElapsed', { seconds: elapsed })}</p>
          {elapsed >= 30 && <p className="legal-note">{t('legalSlow')}</p>}
        </div>}
        {speaking !== null && <p className="legal-thinking" role="status">{t('playing')}</p>}
      </ConversationScroll>
      {error && <p className="error-banner" role="alert">{error}</p>}
      <div className="legal-form" aria-busy={working}>
        {busy && job.current && <button type="button" className="process-cancel"
          disabled={cancelling} onClick={cancelSearch}>
          {t(cancelling ? 'legalCancelling' : 'legalCancel')}
        </button>}
        {speaking !== null && <button type="button" className="process-cancel" disabled={cancelling} onClick={stopSpeech}>{t('stopSpeech')}</button>}
        {!microphoneReady && <p className="legal-warning">{t('microphoneUnavailable')}</p>}
        <div className="legal-form-header">
          <span>{t('legalQuestion')}</span>
          <label className="legal-read-aloud">
            <input type="checkbox" checked={readAloud} disabled={working}
              onChange={event => setReadAloud(event.target.checked)} />
            {t('legalReadAloud')}
          </label>
        </div>
        <button type="button" className="legal-microphone" hidden={Boolean(question)}
          disabled={busy || speaking !== null || !language || !microphoneReady}
          aria-pressed={recording}
          onContextMenu={event => event.preventDefault()}
          onPointerDown={event => {
            if (event.button !== 0) return;
            event.preventDefault();
            event.currentTarget.setPointerCapture(event.pointerId);
            startCapture();
          }}
          onPointerUp={() => finishCapture()}
          onPointerCancel={() => finishCapture(true)}
          onLostPointerCapture={() => finishCapture(true)}
          onBlur={() => finishCapture(true)}
          onKeyDown={event => {
            if ([' ', 'Enter'].includes(event.key) && !event.repeat) {
              event.preventDefault(); startCapture();
            }
          }}
          onKeyUp={event => {
            if ([' ', 'Enter'].includes(event.key)) {
              event.preventDefault(); finishCapture();
            }
          }}>
          {t(recording ? 'legalRelease' : 'legalHold')}
        </button>
        {question && <div className="legal-review">
          <label htmlFor="review-question">{t('legalReview')}</label>
          <textarea id="review-question" value={question} maxLength={1000} disabled={working}
            onChange={event => setQuestion(event.target.value)} />
          <div className="legal-review-actions">
            <button type="button" disabled={working || !question.trim()}
              onClick={() => submitQuestion(question)}>{t('legalAsk')}</button>
            <button type="button" disabled={working} onClick={() => setQuestion('')}>{t('legalDiscard')}</button>
          </div>
        </div>}
        <details className="legal-clear-note"><summary>{t('legalNewChat')}</summary><p>{t('legalClearNote')}</p></details>
      </div>
    </main>
  );
}
