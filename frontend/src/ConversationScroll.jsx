import React, { useEffect, useRef, useState } from 'react';

export default function ConversationScroll({ children, updateKey, className = '', upLabel, downLabel, ...props }) {
  const viewport = useRef(null);
  const follow = useRef(true);
  const [position, setPosition] = useState({ top: true, bottom: true });
  function measure() {
    const node = viewport.current;
    if (!node) return;
    const remaining = node.scrollHeight - node.clientHeight - node.scrollTop;
    follow.current = remaining < 80;
    setPosition({ top: node.scrollTop < 2, bottom: remaining < 2 });
  }
  useEffect(() => {
    const node = viewport.current;
    if (!node) return;
    // Start at the new message, not the end of a long answer. Leave readers
    // alone when they have deliberately scrolled back through the conversation.
    if (follow.current) {
      const last = node.querySelector('[data-conversation-item]:last-of-type');
      if (last) node.scrollTop += last.getBoundingClientRect().top - node.getBoundingClientRect().top - 8;
    }
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    for (const child of node.children) observer.observe(child);
    return () => observer.disconnect();
  }, [updateKey]);
  function move(direction) {
    const node = viewport.current;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    node.scrollBy({ top: direction * node.clientHeight * .7, behavior: reduced ? 'auto' : 'smooth' });
  }
  return <div className="conversation-shell">
    <div {...props} className={`conversation-scroll ${className}`} ref={viewport} onScroll={measure} tabIndex={0}>
      {children}
    </div>
    <div className="conversation-scroll-controls">
      <button type="button" aria-label={upLabel} title={upLabel} disabled={position.top} onClick={() => move(-1)}>↑</button>
      <button type="button" aria-label={downLabel} title={downLabel} disabled={position.bottom} onClick={() => move(1)}>↓</button>
    </div>
  </div>;
}
