import React, { useState, useEffect, useRef } from 'react';
import LegalRights from './LegalRights.jsx';
import { apiRequest } from './apiRequest.mjs';
import ConversationScroll from './ConversationScroll.jsx';
import { translationDirection } from './translationDirection.mjs';
import { requestTranslationSpeech } from './translationSpeech.mjs';
import { UI_LOCALES, LEGAL_LANGUAGE_CODES, translate, translateError } from './i18n.mjs';

export default function App() {
  const [uiLanguage, setUiLanguage] = useState('English');
  const t = (key, values) => translate(uiLanguage, key, values);
  const legalLanguageCode = LEGAL_LANGUAGE_CODES[uiLanguage];
  useEffect(() => {
    document.documentElement.lang = UI_LOCALES.find(item => item.name === uiLanguage).code;
  }, [uiLanguage]);
  const [language, setLanguage] = useState('English');
  const [targetLanguage, setTargetLanguage] = useState('Spanish');
  const [currentScreen, setCurrentScreen] = useState('START');
  const [isRecording, setIsRecording] = useState(false);
  const [processingElapsed, setProcessingElapsed] = useState(0);
  const [pendingTranslation, setPendingTranslation] = useState(null);
  useEffect(() => {
    if (!['PROCESSING', 'TRANSCRIBING'].includes(currentScreen)) return;
    const began = performance.now();
    setProcessingElapsed(0);
    const timer = setInterval(() => setProcessingElapsed(Math.floor((performance.now() - began) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [currentScreen]);
  const [activeSpeaker, setActiveSpeaker] = useState(1);
  const { source: inputLanguage, target: outputLanguage } = translationDirection(language, targetLanguage, activeSpeaker);
  const [partialTranscript, setPartialTranscript] = useState('');
  const [previewWarning, setPreviewWarning] = useState('');
  const [languages, setLanguages] = useState([]);
  const [error, setError] = useState('');
  const [ready, setReady] = useState(false);
  const [connectionAttempt, setConnectionAttempt] = useState(0);
  const [deviceIssues, setDeviceIssues] = useState([]);
  const [microphoneReady, setMicrophoneReady] = useState(true);
  const translationJob = useRef(null);
  const [cancellingTranslation, setCancellingTranslation] = useState(false);
  const [audioBusy, setAudioBusy] = useState(false);
  const [speechId, setSpeechId] = useState(null);
  const [hasAudio, setHasAudio] = useState(false);
  const [speechWarning, setSpeechWarning] = useState(false);
  const recording = useRef(false);
  const starting = useRef(null);
  const ending = useRef(false);
  const volumeQueue = useRef(Promise.resolve());

  async function api(path, body, signal) {
    const timeout = ['languages', 'audio', 'readiness', 'record/start', 'record/cancel', 'legal/cancel', 'translation/cancel'].includes(path) ? 10000 : 170000;
    return apiRequest(path, body, signal, timeout);
  }

  useEffect(() => {
    let active = true;
    setReady(false);
    Promise.all([api('languages'), api('audio'), api('readiness')]).then(([items, audio, readiness]) => {
      if (!active) return;
      if (!Array.isArray(items) || typeof audio.volume !== 'number' || !Array.isArray(readiness.issues)) throw new Error('Invalid startup response');
      setLanguages(items); setVolume(audio.volume); setIsMuted(audio.muted);
      setDeviceIssues(readiness.issues); setMicrophoneReady(Boolean(readiness.devices?.capture));
      setError('');
      setHasAudio(audio.has_audio); setReady(true);
    }).catch(() => active && setError('Cannot connect to Derecho. Check that the backend is running, then reload.'));
    return () => { active = false; };
  }, [connectionAttempt]);

  useEffect(() => {
    if (!isRecording) return;
    let active = true;
    let timer;
    const poll = async () => {
      try {
        const status = await api('record/status');
        if (active) {
          setPartialTranscript(status.partial_transcript || '');
          setPreviewWarning(status.preview_warning || '');
        }
      } catch { /* The recording endpoints surface connection errors. */ }
      if (active) timer = setTimeout(poll, 1000);
    };
    timer = setTimeout(poll, 1000);
    return () => { active = false; clearTimeout(timer); };
  }, [isRecording]);

  const languageOptions = (other) => languages.map(item => (
    <option key={item.name} value={item.name} disabled={item.enabled === false || item.name === other}>{t(`language${item.name}`)}</option>
  ));

  const feedback = <>
    {speechWarning && <div className="device-recovery" role="status">{t('speechUnavailable')}</div>}
    {error && <div className="error-banner" role="alert">{translateError(uiLanguage, error)}</div>}
    {(!ready || deviceIssues.length > 0) && <div className="device-recovery">
      <span>{t(!ready ? 'connectionNotReady' : 'deviceAttention')}</span>
      <button type="button" disabled={isRecording} onClick={() => setConnectionAttempt(n => n + 1)}>{t('retryConnection')}</button>
      {deviceIssues.length > 0 && <details><summary>{t('deviceDetails')}</summary>{deviceIssues.map(issue => <p key={issue}>{issue}</p>)}</details>}
    </div>}
  </>;


  // Audio & Volume Modal States
  const [volume, setVolume] = useState(80); // 0 to 100
  const [isMuted, setIsMuted] = useState(false);
  const [showVolumeModal, setShowVolumeModal] = useState(false);

  // Chat History
  const [messages, setMessages] = useState([]);

  // Common Layout Styles
  const containerStyle = {
    backgroundColor: '#fffbeb', // Eggshell yellow
    minHeight: '100vh',
    width: '100%',
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    justifyContent: 'center',
    padding: '16px',
    boxSizing: 'border-box',
    position: 'relative'
  };

  const contentStyle = {
    width: '100%',
    maxWidth: '680px',
    display: 'flex',
    flexDirection: 'column',
    gap: '16px',
    marginTop: '-10px'
  };

  const buttonStyle = {
    flex: '1',
    minHeight: '140px',
    backgroundColor: '#ffffff',
    color: '#1c1917',
    border: '3px solid #292524',
    borderRadius: '16px',
    padding: '16px',
    textAlign: 'left',
    cursor: 'pointer',
    boxShadow: '0 5px 0px #292524',
    display: 'flex',
    flexDirection: 'column',
    justifyContent: 'space-between',
    boxSizing: 'border-box'
  };

  // Reusable Thick Back Button Component
  const renderBackButton = (targetScreen) => (
    <button
      disabled={isRecording}
      onClick={() => resetTranslationSession(targetScreen)}
      style={{
        position: 'absolute',
        top: '16px',
        left: '16px',
        backgroundColor: '#ffffff',
        color: '#1c1917',
        border: '3px solid #292524',
        borderRadius: '12px',
        padding: '8px 16px',
        fontSize: '1.1rem',
        fontWeight: '800',
        cursor: 'pointer',
        boxShadow: '0 4px 0px #292524',
        display: 'flex',
        alignItems: 'center',
        gap: '6px',
        zIndex: 10
      }}
    >
      <span style={{ fontSize: '1.3rem', fontWeight: '900', lineHeight: '1' }}>
        {'\u2B05'}
      </span>
      {t('back')}
    </button>
  );

  const handleSwapLanguages = () => {
    const temp = language;
    setLanguage(targetLanguage);
    setTargetLanguage(temp);
  };

  const handleMicPress = () => {
    if (!ready || !microphoneReady || recording.current || ending.current) return;
    recording.current = true;
    setIsRecording(true);
    setError('');
    setSpeechWarning(false);
    setPartialTranscript(''); setPreviewWarning('');
    const source = inputLanguage;
    starting.current = api('record/start', {
      source_language_code: languages.find(item => item.name === source).code
    }).then(() => {
      if (recording.current) setIsRecording(true);
      return true;
    }).catch(err => {
      recording.current = false; setIsRecording(false); setError(err.message);
      return false;
    });
  };

  async function translationRequest(path, body) {
    const job = { id: crypto.randomUUID().replaceAll('-', ''), controller: new AbortController() };
    translationJob.current = job;
    try { return await api(path, { ...body, job_id: job.id }, job.controller.signal); }
    finally { if (translationJob.current === job) translationJob.current = null; }
  }
  async function cancelTranslation() {
    if (cancellingTranslation) return;
    setCancellingTranslation(true);
    try {
      if (!translationJob.current) await starting.current;
      const job = translationJob.current;
      if (job) {
        await api('translation/cancel', { job_id: job.id });
        job.controller.abort();
      } else {
        await api('record/cancel', {});
      }
      setPendingTranslation(null); setError(''); setCurrentScreen('TRANSLATION');
    } catch (error) { setError(error.message); }
    finally { setCancellingTranslation(false); }
  }

  const handleMicRelease = async () => {
    if (!recording.current || ending.current) return;
    ending.current = true;
    recording.current = false;
    setIsRecording(false);
    setCurrentScreen('TRANSCRIBING');
    const speaker = activeSpeaker;
    const source = inputLanguage;
    const target = outputLanguage;
    const code = languages.find(item => item.name === source).code;
    try {
      if (!await starting.current) { setCurrentScreen('TRANSLATION'); return; }
      const result = await translationRequest('translation/transcribe', { source_language_code: code });
      if (typeof result.transcript !== 'string' || !result.transcript.trim()) {
        throw new Error('Whisper returned an empty transcript');
      }
      setPendingTranslation({ speaker, source, target, code, transcript: result.transcript.trim() });
      setCurrentScreen('TRANSLATION_REVIEW');
    } catch (err) { if (err.name !== 'AbortError') { setError(err.message); setCurrentScreen('TRANSLATION'); } }
    finally { ending.current = false; }
  };

  const confirmTranslation = async () => {
    if (ending.current || !pendingTranslation?.transcript.trim()) return;
    ending.current = true;
    const pending = pendingTranslation;
    setError('');
    setCurrentScreen('PROCESSING');
    try {
      const result = await translationRequest('translation/confirm', {
        source_language_code: pending.code, source_language_name: pending.source,
        target_language_name: pending.target, transcript: pending.transcript.trim(), defer_audio: true
      });
      setMessages(prev => [...prev, {id: Date.now(), speaker: pending.speaker,
        sourceLanguage: pending.source, originalText: result.transcript,
        translatedText: result.translation}]);
      setPendingTranslation(null);
      setSpeechWarning(Boolean(result.audio_warning));
      setHasAudio(false); setSpeechId(result.speech_id); setCurrentScreen('RESULTS');
      ending.current = false;
      await playTranslation(result.speech_id);
    } catch (err) { if (err.name !== 'AbortError') { setError(err.message); setCurrentScreen('TRANSLATION_REVIEW'); } }
    finally { ending.current = false; }
  };

  async function playTranslation(id, replay = false) {
    setAudioBusy(true); setError(''); setSpeechWarning(false);
    try {
      await volumeQueue.current;
      const result = await requestTranslationSpeech(translationRequest, id, replay);
      setHasAudio(Boolean(result.has_audio));
    } catch (err) {
      if (err.name !== 'AbortError') setSpeechWarning(true);
      // A failed new speech request must never replay an earlier turn's audio.
      setHasAudio(false);
    } finally { setAudioBusy(false); }
  }

  const handleReplay = () => speechId && playTranslation(speechId, hasAudio);

  async function stopTranslationSpeech() {
    const job = translationJob.current;
    if (!job || cancellingTranslation) return;
    setCancellingTranslation(true);
    try {
      await api('translation/cancel', { job_id: job.id });
      job.controller.abort();
    } catch (err) { setError(err.message); }
    finally { setCancellingTranslation(false); }
  }

  const handleTakeTurn = () => {
    setActiveSpeaker(previous => previous === 1 ? 2 : 1);
    setCurrentScreen('TRANSLATION');
  };

  const handleSpeakAgain = () => {
    setCurrentScreen('TRANSLATION');
  };

  const resetTranslationSession = (nextScreen) => {
    setError('');
    setMessages([]);
    setActiveSpeaker(1);
    setPendingTranslation(null);
    setPartialTranscript('');
    setPreviewWarning('');
    setProcessingElapsed(0);
    setHasAudio(false);
    setSpeechId(null);
    setSpeechWarning(false);
    setShowVolumeModal(false);
    setCurrentScreen(nextScreen);
  };

  const handleDone = () => resetTranslationSession('START');

  const updateVolume = (nextVolume, nextMuted) => {
    setVolume(nextVolume); setIsMuted(nextMuted);
    volumeQueue.current = volumeQueue.current.then(async () => {
      try { await api('audio/volume', {volume: nextVolume, muted: nextMuted}); }
      catch (err) {
        setError(`Volume was not applied: ${err.message}`);
        try {
          const audio = await api('audio'); setVolume(audio.volume); setIsMuted(audio.muted);
        } catch { /* Keep the connection error visible. */ }
      }
    });
  };
  const adjustVolume = delta => updateVolume(Math.min(100, Math.max(0, volume + delta)), false);

  // -------------------------------------------------------------
  // SCREEN 1: START SCREEN
  // -------------------------------------------------------------
  if (currentScreen === 'START') {
    return (
      <div style={containerStyle}>
        <div style={contentStyle}>
          {feedback}

          <header style={{ textAlign: 'center' }}>
            <h1 style={{ fontSize: '2.2rem', fontWeight: '800', color: '#1c1917', margin: '0 0 4px 0', letterSpacing: '-0.025em' }}>
              [ Derecho ]
            </h1>
            <p style={{ color: '#57534e', fontSize: '0.95rem', margin: 0, fontWeight: '500' }}>
              {t('chooseMode')}
            </p>
          </header>

          <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', maxWidth: '380px', margin: '0 auto', width: '100%' }}>
            <div id="interface-language-label" style={{ fontSize: '0.9rem', fontWeight: '700', color: '#292524', textAlign: 'center' }}>
              {t('interfaceLanguage')}
            </div>
            <div role="group" aria-labelledby="interface-language-label"
              style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '8px' }}>
              {UI_LOCALES.map(item => (
                <button key={item.name} type="button" lang={item.code}
                  aria-pressed={uiLanguage === item.name}
                  disabled={isRecording}
                  onClick={() => setUiLanguage(item.name)}
                  style={{
                    minHeight: '52px', padding: '8px 4px',
                    border: '2px solid #292524', borderRadius: '12px',
                    backgroundColor: uiLanguage === item.name ? '#292524' : '#ffffff',
                    color: uiLanguage === item.name ? '#ffffff' : '#1c1917',
                    fontSize: '1rem', fontWeight: '700', cursor: 'pointer',
                    touchAction: 'manipulation', boxSizing: 'border-box'
                  }}>
                  {item.label}
                </button>
              ))}
            </div>
          </div>

          <div style={{ display: 'flex', flexDirection: 'row', gap: '16px', marginTop: '12px', width: '100%' }}>
            <button onClick={() => resetTranslationSession('TRANSLATION')} style={buttonStyle}>
              <div>
                <div style={{ fontSize: '1.2rem', fontWeight: '800', color: '#1c1917', marginBottom: '6px' }}>
                  {t('translationMode')}
                </div>
                <div style={{ fontSize: '0.8rem', color: '#57534e', fontWeight: '500', lineHeight: '1.3' }}>
                  {t('translationDescription')}
                </div>
              </div>
              <div style={{ fontSize: '0.75rem', fontWeight: '700', color: '#78716c' }}>{t('select')} ➔</div>
            </button>

            <button onClick={() => setCurrentScreen('LEGAL_RIGHTS')} style={buttonStyle}
              disabled={!legalLanguageCode}
              aria-describedby={!legalLanguageCode ? 'legal-language-availability' : undefined}>
              <div>
                <div style={{ fontSize: '1.2rem', fontWeight: '800', color: '#1c1917', marginBottom: '6px' }}>
                  {t('rightsMode')}
                </div>
                <div style={{ fontSize: '0.8rem', color: '#57534e', fontWeight: '500', lineHeight: '1.3' }}>
                  {t('rightsDescription')}
                </div>
              </div>
              {legalLanguageCode && <div style={{ fontSize: '0.75rem', fontWeight: '700', color: '#78716c' }}>{t('select')} ➔</div>}
            </button>
          </div>
          {!legalLanguageCode && (
            <p id="legal-language-availability" className="legal-availability">
              {t('legalLanguageAvailability')}
            </p>
          )}

        </div>
      </div>
    );
  }

  // -------------------------------------------------------------
  // SCREEN 2: TRANSLATION MODE SCREEN
  // -------------------------------------------------------------
  if (currentScreen === 'TRANSLATION') {
    return (
      <div style={containerStyle}>
        {renderBackButton('START')}

        <div style={contentStyle}>

          <header style={{ textAlign: 'center', marginTop: '20px' }}>
            <h1 style={{ fontSize: '1.8rem', fontWeight: '800', color: '#1c1917', margin: '0 0 2px 0' }}>
              {t('translationMode')}
            </h1>
            <p style={{ color: '#57534e', fontSize: '0.9rem', margin: 0, fontWeight: '500' }}>
              {t('activeSpeaker')} <strong>{t('speaker', { n: activeSpeaker })}</strong>
            </p>
          </header>
          {feedback}

          <div style={{ display: 'flex', alignItems: 'center', gap: '12px', backgroundColor: '#ffffff',
            padding: '12px', borderRadius: '16px', border: '3px solid #292524', boxShadow: '0 4px 0px #292524' }}>
            <div style={{ flex: 1, minWidth: 0 }}>
              <label htmlFor="translation-input-language" style={{ display: 'block', fontSize: '0.8rem', fontWeight: '800', color: '#57534e', marginBottom: '6px' }}>
                {t('speaker', { n: activeSpeaker })}
              </label>
              {messages.length > 0 ? (
                <div id="translation-input-language" style={{ padding: '10px 4px', fontSize: '1.2rem', fontWeight: '800' }}>
                  {t(`language${inputLanguage}`)}
                </div>
              ) : (
                <select id="translation-input-language" value={inputLanguage} disabled={!ready || isRecording}
                  onChange={e => activeSpeaker === 1 ? setLanguage(e.target.value) : setTargetLanguage(e.target.value)}
                  style={{ width: '100%', backgroundColor: '#fffbeb', border: '2px solid #292524', borderRadius: '8px', padding: '8px', fontWeight: '700' }}>
                  {languageOptions(outputLanguage)}
                </select>
              )}
            </div>
            {messages.length > 0 ? (
              <span aria-hidden="true" style={{ fontSize: '1.6rem', fontWeight: '800' }}>→</span>
            ) : (
              <button type="button" disabled={!ready || isRecording} onClick={handleSwapLanguages}
                title={t('swap')} aria-label={t('swap')}
                style={{ width: '48px', height: '48px', flexShrink: 0, border: '2px solid #292524', borderRadius: '50%', backgroundColor: '#fff', fontSize: '1.2rem' }}>⇆</button>
            )}
            <div style={{ flex: 1, minWidth: 0 }}>
              <label htmlFor="translation-output-language" style={{ display: 'block', fontSize: '0.8rem', fontWeight: '800', color: '#57534e', marginBottom: '6px' }}>
                {t('translation')}
              </label>
              {messages.length > 0 ? (
                <div id="translation-output-language" style={{ padding: '10px 4px', fontSize: '1.2rem', fontWeight: '800' }}>
                  {t(`language${outputLanguage}`)}
                </div>
              ) : (
                <select id="translation-output-language" value={outputLanguage} disabled={!ready || isRecording}
                  onChange={e => activeSpeaker === 1 ? setTargetLanguage(e.target.value) : setLanguage(e.target.value)}
                  style={{ width: '100%', backgroundColor: '#fffbeb', border: '2px solid #292524', borderRadius: '8px', padding: '8px', fontWeight: '700' }}>
                  {languageOptions(inputLanguage)}
                </select>
              )}
            </div>
          </div>

          <div style={{ marginTop: '12px', textAlign: 'center' }}>

            <button
              disabled={!ready || !microphoneReady}
              onPointerDown={e => {
                if (!e.isPrimary || e.button !== 0) return;
                e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); handleMicPress();
              }}
              onPointerUp={handleMicRelease}
              onPointerCancel={handleMicRelease}
              onLostPointerCapture={handleMicRelease}
              onKeyDown={e => {
                if ([' ', 'Enter'].includes(e.key)) { e.preventDefault(); if (!e.repeat) handleMicPress(); }
              }}
              onKeyUp={e => {
                if ([' ', 'Enter'].includes(e.key)) { e.preventDefault(); handleMicRelease(); }
              }}
              onBlur={handleMicRelease}
              onContextMenu={(e) => e.preventDefault()}
              style={{
                width: '100%',
                touchAction: 'none',
                userSelect: 'none',
                minHeight: '150px',
                backgroundColor: isRecording ? '#ef4444' : '#ffffff',
                color: isRecording ? '#ffffff' : '#1c1917',
                border: '4px solid #292524',
                borderRadius: '24px',
                padding: '20px',
                cursor: 'pointer',
                boxShadow: isRecording ? '0 0px 0px #292524' : '0 6px 0px #292524',
                transform: isRecording ? 'translateY(6px)' : 'none',
                transition: 'all 0.1s ease',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                gap: '8px'
              }}
            >
              <div style={{ fontSize: '2.6rem' }}>🎙️</div>
              <div style={{ fontSize: '1.3rem', fontWeight: '800', textTransform: 'uppercase' }}>
                {isRecording ? t('listening') : t('holdToSpeak')}
              </div>
              <div dir="auto" style={{ fontSize: '0.8rem', fontWeight: '600', opacity: 0.8, maxHeight: '40px', overflow: 'hidden' }}>
                {isRecording ? (previewWarning ? t('previewUnavailable') : partialTranscript ? t('preview', { text: partialTranscript }) : t('release')) : t('holdInstruction')}
              </div>
            </button>
          </div>

        </div>
      </div>
    );
  }

  // -------------------------------------------------------------
  // SCREEN 3: PROCESSING SCREEN
  // -------------------------------------------------------------
  if (currentScreen === 'TRANSLATION_REVIEW' && pendingTranslation) {
    return <main style={containerStyle}>
      <section className="translation-review">
        <h1>{t('translationReview')}</h1>
        <p>{t(`language${pendingTranslation.source}`)} → {t(`language${pendingTranslation.target}`)}</p>
        {feedback}
        <label htmlFor="translation-transcript">{t('translationReviewNote')}</label>
        <textarea id="translation-transcript" value={pendingTranslation.transcript} maxLength={6000}
          onChange={event => setPendingTranslation({...pendingTranslation, transcript: event.target.value})} />
        <div className="translation-review-actions">
          <button type="button" className="review-confirm" disabled={!pendingTranslation.transcript.trim()}
            onClick={confirmTranslation}>{t('translationConfirm')}</button>
          <button type="button" onClick={() => resetTranslationSession('START')}>{t('back')}</button>
          <button type="button" onClick={() => {setPendingTranslation(null); setError(''); setCurrentScreen('TRANSLATION');}}>
            {t('translationRecordAgain')}</button>
        </div>
      </section>
    </main>;
  }
  if (['PROCESSING', 'TRANSCRIBING'].includes(currentScreen)) {
    return (
      <div style={containerStyle}>

        <div role="status" style={{ textAlign: 'center', maxWidth: '400px', padding: '0 16px' }}>
          <h1 style={{
            fontSize: '2.5rem',
            fontWeight: '900',
            color: '#1c1917',
            margin: '0 0 12px 0',
            letterSpacing: '0.05em'
          }}>
            {t(currentScreen === 'TRANSCRIBING' ? 'translationTranscribing' : 'processing')}
          </h1>

          <p style={{
            fontSize: '1rem',
            fontWeight: '600',
            color: '#57534e',
            margin: 0
          }}>
            {t(currentScreen === 'TRANSCRIBING' ? 'translationReviewNote' : 'processingDescription')}
          </p>
          {feedback}
          <button type="button" className="process-cancel" disabled={cancellingTranslation} onClick={cancelTranslation}>{t(cancellingTranslation ? 'legalCancelling' : 'cancelProcess')}</button>
          <p className="legal-note">{t('offlineLabel')}</p>
          <div className="processing-indicator" aria-hidden="true"><span /><span /><span /></div>
          <p className="processing-direction">{t(`language${activeSpeaker === 1 ? language : targetLanguage}`)}
            <span aria-hidden="true"> → </span>{t(`language${activeSpeaker === 1 ? targetLanguage : language}`)}</p>
          <p className="legal-elapsed" aria-live="off">{t('legalElapsed', { seconds: processingElapsed })}</p>
        </div>
      </div>
    );
  }

  // -------------------------------------------------------------
  // SCREEN 4: RESULTS / TEXT CONVERSATION SCREEN
  // -------------------------------------------------------------
  if (currentScreen === 'RESULTS') {
    return (
      <div style={{
        backgroundColor: '#fffbeb',
        height: '100dvh',
        overflow: 'hidden',
        width: '100%',
        display: 'flex',
        flexDirection: 'column',
        boxSizing: 'border-box',
        position: 'relative'
      }}>

        {/* --- TOP CONTROL BAR --- */}
        <div style={{
          display: 'flex',
          justifyContent: 'flex-end',
          alignItems: 'center',
          gap: '10px',
          padding: '12px 16px',
          backgroundColor: '#fffbeb',
          borderBottom: '2px solid #e7e5e4'
        }}>
          {/* Touch-optimized Volume Badge */}
          <button
            aria-label={t('volumeControls')}
            aria-expanded={showVolumeModal}
            onClick={() => setShowVolumeModal(!showVolumeModal)}
            style={{
              backgroundColor: '#ffffff',
              color: '#1c1917',
              border: '2px solid #292524',
              borderRadius: '12px',
              padding: '8px 14px',
              fontSize: '0.95rem',
              fontWeight: '800',
              cursor: 'pointer',
              boxShadow: '0 2px 0px #292524',
              display: 'flex',
              alignItems: 'center',
              gap: '6px'
            }}
          >
            <span>{isMuted || volume === 0 ? '🔇' : volume < 50 ? '🔉' : '🔊'}</span>
            <span>{isMuted ? t('muted') : `${volume}%`}</span>
          </button>

          {/* Top Right "Done" Button */}
          <button
            disabled={audioBusy}
            onClick={handleDone}
            style={{
              backgroundColor: '#ffffff',
              color: '#1c1917',
              border: '2px solid #292524',
              borderRadius: '12px',
              padding: '8px 16px',
              fontSize: '0.95rem',
              fontWeight: '800',
              cursor: 'pointer',
              boxShadow: '0 2px 0px #292524'
            }}
          >
            {t('done')}
          </button>
        </div>

        {/* --- POPUP TOUCH VOLUME PANEL FOR 4.3" SCREEN --- */}
        {showVolumeModal && (
          <div style={{
            position: 'absolute',
            top: '60px',
            right: '16px',
            backgroundColor: '#ffffff',
            border: '3px solid #292524',
            borderRadius: '16px',
            padding: '12px',
            boxShadow: '0 6px 0px #292524',
            zIndex: 100,
            display: 'flex',
            alignItems: 'center',
            gap: '10px'
          }}>
            {/* Big Minus Button */}
            <button
              aria-label={t('volumeDown')}
              onClick={() => adjustVolume(-10)}
              style={{
                width: '44px',
                height: '44px',
                fontSize: '1.4rem',
                fontWeight: '900',
                backgroundColor: '#fffbeb',
                border: '2px solid #292524',
                borderRadius: '10px',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center'
              }}
            >
              -
            </button>

            <label className="volume-slider">
              <span>{t('speechVolume')}</span>
              <input aria-label={t('speechVolume')} type="range" min="0" max="100" step="10"
                value={volume} onChange={e => updateVolume(Number(e.target.value), false)} />
            </label>
            {/* Current Level Display */}
            <div style={{ fontSize: '1rem', fontWeight: '800', minWidth: '48px', textAlign: 'center' }}>
              {isMuted ? '0%' : `${volume}%`}
            </div>

            {/* Big Plus Button */}
            <button
              aria-label={t('volumeUp')}
              onClick={() => adjustVolume(10)}
              style={{
                width: '44px',
                height: '44px',
                fontSize: '1.4rem',
                fontWeight: '900',
                backgroundColor: '#fffbeb',
                border: '2px solid #292524',
                borderRadius: '10px',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center'
              }}
            >
              +
            </button>

            {/* Big Mute Toggle */}
            <button
              aria-pressed={isMuted}
              onClick={() => updateVolume(volume, !isMuted)}
              style={{
                padding: '8px 12px',
                fontSize: '0.85rem',
                fontWeight: '800',
                backgroundColor: isMuted ? '#ef4444' : '#fffbeb',
                color: isMuted ? '#ffffff' : '#1c1917',
                border: '2px solid #292524',
                borderRadius: '10px',
                cursor: 'pointer'
              }}
            >
              {isMuted ? t('unmute') : t('mute')}
            </button>
          </div>
        )}

        {feedback}
        {audioBusy && <div className="device-recovery" role="status">
          <span>{t('speechPreparing')}</span>
          <button type="button" disabled={cancellingTranslation} onClick={stopTranslationSpeech}>{t('stopSpeech')}</button>
        </div>}
        {/* --- SCROLLABLE CHAT CONVERSATION AREA --- */}
        <ConversationScroll className="translation-chat" updateKey={messages.length}
          upLabel={t('scrollUp')} downLabel={t('scrollDown')} role="log" aria-label={t('translationMode')}>
          {messages.map((item) => {
            const isSpeakerOne = item.speaker === 1;

            return (
              <div
                key={item.id}
                data-conversation-item
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: isSpeakerOne ? 'flex-start' : 'flex-end',
                  width: '100%',
                  flexShrink: 0
                }}
              >
                {/* Speaker Label */}
                <div style={{
                  fontSize: '0.7rem',
                  fontWeight: '800',
                  color: '#78716c',
                  marginBottom: '2px',
                  padding: '0 4px'
                }}>
                  {t('speaker', { n: item.speaker })} ({t(`language${item.sourceLanguage}`)})
                </div>

                {/* Original Speech Bubble */}
                <div style={{
                  maxWidth: '85%',
                  backgroundColor: isSpeakerOne ? '#ffffff' : '#292524',
                  color: isSpeakerOne ? '#1c1917' : '#ffffff',
                  border: '3px solid #292524',
                  borderRadius: isSpeakerOne ? '14px 14px 14px 4px' : '14px 14px 4px 14px',
                  padding: '10px 14px',
                  fontSize: '0.95rem',
                  fontWeight: '600',
                  boxShadow: '0 3px 0px #292524',
                  marginBottom: '6px'
                }}>
                  {item.originalText}
                </div>

                {/* Translated Speech Bubble */}
                <div style={{
                  maxWidth: '85%',
                  backgroundColor: isSpeakerOne ? '#fef08a' : '#3b82f6',
                  color: isSpeakerOne ? '#1c1917' : '#ffffff',
                  border: '3px solid #292524',
                  borderRadius: isSpeakerOne ? '14px 14px 14px 4px' : '14px 14px 4px 14px',
                  padding: '10px 14px',
                  fontSize: '0.95rem',
                  fontWeight: '700',
                  boxShadow: '0 3px 0px #292524'
                }}>
                  <div style={{ fontSize: '0.65rem', textTransform: 'uppercase', opacity: 0.8, marginBottom: '2px' }}>
                    {t('translation')}
                  </div>
                  {item.translatedText}
                </div>
              </div>
            );
          })}
        </ConversationScroll>

        {/* --- BOTTOM ACTION CONTROLS (3 BUTTONS) --- */}
        <div style={{
          flexShrink: 0,
          padding: '12px 16px 16px 16px',
          backgroundColor: '#fffbeb',
          borderTop: '2px solid #e7e5e4',
          display: 'flex',
          justifyContent: 'space-between',
          gap: '8px',
          maxWidth: '680px',
          width: '100%',
          margin: '0 auto',
          boxSizing: 'border-box'
        }}>
          {/* Bottom Left: Replay AI Voice */}
          <button
            onClick={handleReplay}
            disabled={!speechId || audioBusy}
            style={{
              backgroundColor: '#ffffff',
              color: '#1c1917',
              border: '2px solid #292524',
              borderRadius: '12px',
              padding: '10px 12px',
              fontSize: '0.85rem',
              fontWeight: '800',
              cursor: 'pointer',
              boxShadow: '0 3px 0px #292524',
              display: 'flex',
              alignItems: 'center',
              gap: '4px'
            }}
          >
            {audioBusy ? t('playing') : t('replay')}
          </button>

          {/* Bottom Center: Take Turn */}
          <button
            disabled={audioBusy}
            onClick={handleTakeTurn}
            style={{
              flex: 1,
              backgroundColor: '#ffffff',
              color: '#1c1917',
              border: '3px solid #292524',
              borderRadius: '12px',
              padding: '10px 12px',
              fontSize: '0.95rem',
              fontWeight: '900',
              cursor: 'pointer',
              boxShadow: '0 3px 0px #292524',
              textAlign: 'center'
            }}
          >
            {t('takeTurn')} ⇆
          </button>

          {/* Bottom Right: Speak Again */}
          <button
            disabled={audioBusy}
            onClick={handleSpeakAgain}
            style={{
              backgroundColor: '#ffffff',
              color: '#1c1917',
              border: '2px solid #292524',
              borderRadius: '12px',
              padding: '10px 12px',
              fontSize: '0.85rem',
              fontWeight: '800',
              cursor: 'pointer',
              boxShadow: '0 3px 0px #292524'
            }}
          >
            {t('speakAgain')} 🎙️
          </button>
        </div>

      </div>
    );
  }

  return <LegalRights uiLanguage={uiLanguage} microphoneReady={microphoneReady} api={api} onBack={() => setCurrentScreen('START')} />;
}
