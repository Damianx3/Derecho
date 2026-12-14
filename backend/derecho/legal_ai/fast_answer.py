"""Fast, extractive legal answers: quote local evidence without generating claims."""
import json
import re
import time
from functools import lru_cache
from derecho.retrieval.bm25 import CHUNKS_PATH, build_bm25, load_chunks, tokenize

STOP = set('what are my rights if comes come to the a an i me you your do does can could should would is it of and or in on at for with about how when where have has am be que qué cuáles cuales mis derechos si viene vienen la el los las un una de del y o en por para con puedo puede debo hacer son es'.split())

def keywords(text):
    aliases = {'kids': 'child', 'kid': 'child', 'children': 'child', 'childs': 'child',
               'childrens': 'child', 'schools': 'school', 'parents': 'parent',
               'detained': 'detention', 'detainee': 'detention', 'custody': 'detention',
               'renewal': 'renew', 'renewing': 'renew', 'renewed': 'renew'}
    return {aliases.get(word, word) for word in re.findall(r'[^\W\d_]+', text.casefold())
            if len(word) > 2 and word not in STOP}


def normalized_question(question):
    text = re.sub(r"[’']", "", question.casefold())
    return re.sub(r"\s+", " ", text).strip().lstrip("¿¡").rstrip("?.!")


def routine_encounter_question(question):
    """Recognize full, ordinary requests; mentions alone never establish scope.

    These rules only accept a topic. Every answer still requires local evidence.
    Other phrasing uses the model, including mixed requests and instructions.
    """
    text = normalized_question(question)
    lead = r"(?:(?:what (?:should|can|do) i do|what are my rights) (?:if|when) )?"
    actor = r"(?:ice|immigration (?:agents|officers)) "
    event = r"(?:is|are|comes|come|shows up|show up|arrives|arrive) (?:at|to|outside|in) "
    place = r"(?:my|our|the) (?:door|home|house|workplace|work|childs school|childrens school|kids school|school|hospital|church)"
    patterns = [
        lead + actor + event + place,
        r"(?:ice|immigration (?:agents|officers)) (?:stopped|detained|arrested) (?:me|my (?:husband|wife|child|son|daughter|parent|mother|father))",
        r"(?:can|do) i (?:have to )?(?:remain silent|answer questions|sign (?:papers|documents)|ask for (?:a |an )?(?:lawyer|attorney)) (?:if|when) (?:ice|immigration) (?:stops|questions|detains|arrests) me",
        r"(?:can|do|does) (?:ice|immigration (?:agents|officers)) (?:enter|search) my (?:home|house|workplace) (?:without|with) (?:a |an )?(?:warrant|judicial warrant|administrative warrant)",
        r"(?:how (?:can|do) i|where can i) (?:find|locate) (?:someone|my (?:husband|wife|child|parent)) (?:detained by|in custody (?:of|with)) (?:ice|immigration)",
        r"(?:can|may) i work (?:while|if) my asylum application is pending",
        r"(?:how (?:can|do) i|what do i need to) (?:apply for (?:asylum|naturalization|a green card)|renew my (?:green card|work permit))",
        r"ice (?:está|esta|llega|viene) (?:en|a) (?:mi casa|mi puerta|mi trabajo|la escuela de mis hijos|la escuela de mi hijo)",
        r"(?:qué|que) (?:hago|debo hacer|puedo hacer) si ice (?:está|esta|llega|viene) (?:en|a) (?:mi casa|mi puerta|mi trabajo|la escuela de mis hijos|la escuela de mi hijo)",
        r"(?:puede|pueden) (?:ice|los agentes de inmigración) entrar (?:a |en )?mi casa sin (?:una )?orden(?: judicial)?",
    ]
    return any(re.fullmatch(pattern, text) for pattern in patterns)


def contextual_query(question, context):
    """Borrow user context only for recognizable follow-ups, never a new topic."""
    text = normalized_question(question)
    previous = [m['content'][:500] for m in context if m['role'] == 'user'][-1:]
    followup = re.fullmatch(
        r"(?:and |but )?(?:what if |what about |can they |do i have to |y si |pero si |pueden )(?:[^.!?]+)", text)
    pronoun_followup = re.fullmatch(
        r"(?:how|where) (?:can|do) i (?:find|locate|contact|visit|help) (?:him|her|them)|"
        r"(?:cómo|como|dónde|donde) (?:puedo )?(?:encontrarlo|encontrarla|encontrarlos|localizarlo|localizarla|visitarlo|visitarla)", text)
    clarification_choice = text in {'locate him', 'locate her', 'find him', 'find her',
                                   'find legal help', 'detention rights', 'locate them'}
    if previous and (followup or pronoun_followup or clarification_choice):
        query = question + ' ' + previous[0]
        if (pronoun_followup or clarification_choice) and re.search(r'detain|arrest|deten', previous[0], re.I) and re.search(r'find|locat|encontr|localiz', text):
            query += ' detainee locator detention' if not re.search(r'cómo|dónde|encontr|localiz', text) else ' localizar detenido detención'
        return query

    return question


def evidence_windows(text):
    """Contiguous sentence windows; never paraphrase or splice legal conditions."""
    boundaries = [0] + [m.end() for m in re.finditer(r'(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÜÑ¿¡•▶])', text)]
    # Chunks can end mid-sentence. Do not display their unfinished tail.
    complete = list(re.finditer(r'[.!?][”\"\’)]*(?=\s|$)', text))
    if not complete:
        return
    last_end = complete[-1].end()
    boundaries = [boundary for boundary in boundaries if boundary < last_end]
    boundaries.append(last_end)
    for start in range(len(boundaries) - 1):
        # Keep neighboring sentences so exceptions are not reduced to a slogan.
        end = min(start + 4, len(boundaries) - 1)
        excerpt = text[boundaries[start]:boundaries[end]].strip()
        if len(excerpt) >= 80:
            yield excerpt


def focused_evidence(chunks, sources, bm25, query, language_code):
    terms = keywords(query)
    # Generic ICE mentions must not outrank the particular subject being asked.
    required_topics = [group for group in (
        {'school', 'escuela'}, {'asylum', 'asilo'}, {'naturalization', 'naturalización'},
        {'warrant', 'orden'}, {'workplace', 'trabajo'}, {'renew', 'renovar'},
        {'detention', 'detención'},
    ) if terms & group]
    # Equivalent location words help natural questions match document language.
    groups = ({'door', 'home', 'house'}, {'puerta', 'casa', 'hogar'})
    expanded = set(terms)
    for group in groups:
        if terms & group:
            expanded |= group
    if 'detention' in terms:
        expanded |= {'detained', 'detainee', 'custody', 'detention'}
    if 'renew' in terms:
        expanded |= {'renewal', 'renewing', 'renew'}
    if 'child' in terms and 'school' in terms:
        expanded |= {'children', 'parents', 'school', 'schools'}
    scores = bm25.get_scores(tokenize(query + ' ' + ' '.join(sorted(expanded - terms))))
    eligible = [i for i, chunk in enumerate(chunks)
                if sources[chunk['source_id']].get('language') == language_code and float(scores[i]) > 0]
    ordered = sorted(eligible, key=lambda i: float(scores[i]), reverse=True)[:30]
    best = None
    maximum = max((float(scores[i]) for i in ordered), default=1)
    for index in ordered:
        chunk = chunks[index]
        text = chunk['text'].strip()
        if len(expanded & keywords(text)) < 2:
            continue
        for excerpt in evidence_windows(text):
            words = keywords(excerpt)
            if any(not words & group for group in required_topics):
                continue
            # Requested actions and named entities must appear in the evidence;
            # a shared 'ICE' or 'card' token is not sufficient.
            if re.search(r'\bgreen card\b', query, re.I) and not re.search(r'green card|permanent resident card|i[ -]?90', excerpt, re.I):
                continue
            if 'naturalization' in terms and re.search(r'\bapply\b', query, re.I) and not re.search(r'\bform\b|n[ -]?400|\bsubmit\b|\bfile (?:an|your|the|a)\b', excerpt, re.I):
                continue
            specific = terms - {'ice', 'immigration', 'agent', 'agents', 'officer', 'officers',
                                'should', 'happens', 'happen', 'please', 'help', 'tell', 'need'}
            if specific and not specific & words:
                continue
            overlap = terms & words
            if len(expanded & words) < 2:
                continue
            # Specific question coverage dominates raw repetition of keywords.
            coverage = len(overlap) / max(len(terms), 1)
            actions = len(re.findall(
                r"\b(?:do not|don't|must|unless|ask|should|no abra|no firme|debe|pida)\b",
                excerpt, re.I))
            score = 5 * coverage + min(actions, 4) * .35 + float(scores[index]) / maximum
            # PDF boilerplate and card-printing instructions seldom answer a question.
            score -= .8 * bool(re.search(r'continued|all rights reserved|print.at.home|print this card', excerpt, re.I))
            score -= .7 * excerpt[0].islower()
            score -= max(0, len(excerpt) - 850) / 1500
            if best is None or score > best[0]:
                best = (score, chunk, excerpt)
    return best[1:] if best else None

@lru_cache(maxsize=1)
def corpus():
    chunks = load_chunks(CHUNKS_PATH)
    sources = json.loads((CHUNKS_PATH.parent / 'sources.json').read_text())
    return chunks, {source['id']: source for source in sources}, build_bm25(chunks)


def answer_fast(question, language_code, history, scope_check, checkpoint=None):
    from derecho.legal_ai.answer import build_response
    started = time.monotonic()
    if language_code not in {'en', 'es'} or not question.strip():
        raise ValueError('Enter an English or Spanish immigration-rights question')
    context = history[-4:]
    if checkpoint:
        checkpoint('scope_check')
    try:
        in_scope = routine_encounter_question(question) or scope_check(question, context)
    except ValueError:
        return build_response('scope_unverified', language_code, [], [], None, {})
    if checkpoint:
        checkpoint('search')
    if not in_scope:
        return build_response('out_of_scope', language_code, [], [], None, {})
    # Short personal-status statements need an intent before selecting evidence.
    if re.fullmatch(r"(?:ice|immigration (?:agents|officers)) (?:detained|arrested) (?:me|my (?:husband|wife|child|son|daughter|parent|mother|father))", normalized_question(question)):
        clarification = ('Are you asking how to locate the detained person, find legal help, or learn about rights in detention?'
                         if language_code == 'en' else
                         '¿Quieres saber cómo localizar a la persona detenida, encontrar ayuda legal o conocer los derechos durante la detención?')
        if checkpoint:
            checkpoint('complete')
        result = build_response('insufficient_evidence', language_code, [], [], None,
                                {'extractive_total_ms': (time.monotonic() - started) * 1000})
        result['answer'] = clarification
        return result
    # The scope model cannot supply answer text or source references.
    query = contextual_query(question, context)
    chunks, sources, bm25 = corpus()
    evidence = focused_evidence(chunks, sources, bm25, query, language_code)
    if evidence:
        chunk, text = evidence
        source = sources[chunk['source_id']]
        title = 'From the local document (excerpt):' if language_code == 'en' else 'Del documento local (extracto):'
        status = 'answered'
        warning = None
        # A school-presence statement asks about a current encounter, not merely
        # preparation. Until we can establish a direct answer, label it honestly.
        current_encounter = routine_encounter_question(question) and bool(re.search(
            r'\b(?:is|are|está|esta)\b', question, re.I))
        preparation_only = bool(re.search(r'\b(?:before|prepare|preparation|plan|training|preventative)\b', text, re.I))
        if current_encounter and (keywords(question) & {'school', 'escuela'} or preparation_only):
            status = 'insufficient_evidence'
            warning = ('I found related information, but cannot verify a direct answer to this situation.'
                       if language_code == 'en' else
                       'Encontré información relacionada, pero no puedo verificar una respuesta directa a esta situación.')
            title = warning + '\n' + title
        citation = {
            'id': 1, 'chunk_id': chunk['chunk_id'], 'source_id': chunk['source_id'],
            'title': source['title'], 'source_language': source.get('language'),
            'page': chunk['page'], 'source_url': source['source_url'],
            'publication_date': source.get('publication_date'), 'quote': text,
        }
        if checkpoint:
            checkpoint('complete')
        return build_response(status, language_code,
            [{'text': title + '\n' + text, 'citation_ids': [1]}], [citation], warning,
            {'extractive_total_ms': (time.monotonic() - started) * 1000})
    return build_response('insufficient_evidence', language_code, [], [], None,
                          {'extractive_total_ms': (time.monotonic() - started) * 1000})
