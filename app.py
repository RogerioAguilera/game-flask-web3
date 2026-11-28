from flask import Flask, render_template, jsonify, request, session
from web3 import Web3
from dotenv import load_dotenv
import os
import json
from urllib.parse import urlsplit
import secrets
from scoreboard import scoreboard
from decision_graph import BranchChanged, Neo4jTree
from neo4j.exceptions import DriverError, Neo4jError

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env.scoreboard'))
load_dotenv()

app = Flask(__name__)
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.secret_key = os.getenv('SECRET_KEY', 'supersecretkey')
app.register_blueprint(scoreboard)

# Sepolia testnet by default (public RPC, no API key required).
# Override with WEB3_PROVIDER_URL to point at Infura/Alchemy or another network.
WEB3_PROVIDER_URL = os.getenv('WEB3_PROVIDER_URL', 'https://ethereum-sepolia-rpc.publicnode.com')
w3 = Web3(Web3.HTTPProvider(WEB3_PROVIDER_URL))


@app.route('/network', methods=['GET'])
def network():
    # Expose only the provider origin; RPC paths may contain API keys.
    provider_url = urlsplit(WEB3_PROVIDER_URL)
    provider = f'{provider_url.scheme}://{provider_url.hostname}'
    if provider_url.port:
        provider += f':{provider_url.port}'
    connected = w3.is_connected()
    if not connected:
        return jsonify({'connected': False, 'provider': provider}), 503
    return jsonify({
        'connected': True,
        'provider': provider,
        'chain_id': w3.eth.chain_id,
        'latest_block': w3.eth.block_number,
    })

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
QUESTIONS_FILE = os.getenv('QUESTIONS_FILE', os.path.join(BASE_DIR, 'questions.json'))
STATS_FILE = os.getenv('STATS_FILE', os.path.join(BASE_DIR, 'stats.json'))


TREE_BACKEND = os.getenv('GAME_TREE_BACKEND', 'json')
if TREE_BACKEND not in ('json', 'neo4j'):
    raise ValueError('GAME_TREE_BACKEND deve ser json ou neo4j.')
GRAPH = Neo4jTree() if TREE_BACKEND == 'neo4j' else None


def load_data():
    if GRAPH is not None:
        return GRAPH.read()
    with open(QUESTIONS_FILE, encoding='utf-8') as f:
        _data = json.load(f)
    return (
        {q['id']: q for q in _data['questions']},
        {g['id']: g for g in _data['guesses']},
    )


def save_data(questions, guesses):
    data = {
        'questions': list(questions.values()),
        'guesses': list(guesses.values()),
    }
    with open(QUESTIONS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_stats():
    if not os.path.exists(STATS_FILE):
        return {'questions': {}, 'guesses': {}}
    with open(STATS_FILE, encoding='utf-8') as f:
        return json.load(f)


def save_stats():
    with open(STATS_FILE, 'w', encoding='utf-8') as f:
        json.dump(STATS, f, ensure_ascii=False, indent=2)


def record_question_answer(question_id, answer):
    entry = STATS['questions'].setdefault(str(question_id), {'yes': 0, 'no': 0})
    entry[answer] = entry.get(answer, 0) + 1
    save_stats()


def record_guess_reached(guess_id):
    entry = STATS['guesses'].setdefault(str(guess_id), {'reached': 0, 'correct': 0, 'wrong': 0})
    entry['reached'] += 1
    save_stats()


def record_guess_feedback(guess_id, correct):
    entry = STATS['guesses'].setdefault(str(guess_id), {'reached': 0, 'correct': 0, 'wrong': 0})
    entry['correct' if correct else 'wrong'] += 1
    save_stats()


def get_json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _normalize(text):
    return ' '.join(text.strip().casefold().split())


def find_guess_id_by_name(guesses, character):
    target = _normalize(character)
    for g in guesses.values():
        if _normalize(g['guess']) == target:
            return g['id']
    return None


def find_existing_disambiguator(questions, wrong_guess_id, new_char_id, question_text):
    """Se essa mesma pergunta já separa exatamente esses dois personagens em algum
    ponto da árvore, devolve o id do nó existente (para reaproveitar em vez de duplicar)."""
    target = _normalize(question_text)
    for q in questions.values():
        if _normalize(q['question']) == target and {q.get('yes'), q.get('no')} == {wrong_guess_id, new_char_id}:
            return q['id']
    return None


QUESTIONS, GUESSES = load_data() if GRAPH is None else ({}, {})
STATS = load_stats()


def current_tree():
    return GRAPH.read() if GRAPH is not None else (QUESTIONS, GUESSES)


@app.errorhandler(DriverError)
@app.errorhandler(Neo4jError)
def graph_unavailable(error):
    app.logger.error('Erro ao acessar a árvore no Neo4j', exc_info=error)
    return jsonify({'error': 'Árvore de decisões indisponível.'}), 503


@app.route('/')
def index():
    return render_template('index.html'), 200, {'Cache-Control': 'no-store'}


@app.route('/start_game', methods=['POST'])
def start_game():
    global QUESTIONS, GUESSES
    if GRAPH is None:
        QUESTIONS, GUESSES = load_data()
    questions, _ = current_tree()
    for key in ('last_guess_id', 'last_parent_q', 'last_parent_dir', 'result_correct', 'uncertain_root', 'uncertain_answers', 'answer_history', 'unmatched_id'):
        session.pop(key, None)
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({'error': 'Categoria inválida.'}), 400
    category = data.get('category', 'auto')
    if category not in ('auto', 'character', 'saga'):
        return jsonify({'error': 'Categoria inválida.'}), 400
    root = 1
    if category != 'auto':
        if not questions[1].get('category_split'):
            return jsonify({'error': 'Esta base ainda não possui categorias configuradas.'}), 400
        root = questions[1]['yes' if category == 'saga' else 'no']
        if root not in questions:
            return jsonify({'error': 'Categoria sem pergunta inicial.'}), 400
    session['category'] = category
    session['game_id'] = secrets.token_hex(32)
    session['current_q'] = root
    session['steps'] = 0
    return jsonify({'question': questions[root]['question'], 'steps': 0})


def unmatched_result(node_id, steps, can_learn):
    session['unmatched_id'] = node_id
    session.pop('last_guess_id', None)
    return jsonify({'not_found': True, 'kind': 'saga', 'steps': steps,
                    'can_learn': can_learn})


def uncertain_answer(questions, guesses, current_q, user_answer, steps):
    """Rank reachable paths, retaining both branches for uncertain answers."""
    root = session.setdefault('uncertain_root', current_q)
    answers = dict(session.get('uncertain_answers', {}))
    answers[str(current_q)] = user_answer
    session['uncertain_answers'] = answers
    candidates = []

    def walk(node_id, path, weight):
        if node_id in guesses:
            candidates.append((node_id, path, weight))
            return
        if node_id not in questions or node_id in path:
            return
        for direction in ('yes', 'no'):
            response = answers.get(str(node_id))
            if response in ('yes', 'no') and response != direction:
                continue
            factor = (0.75 if direction == 'yes' else 0.25) if response == 'maybe' else 1
            walk(questions[node_id][direction], {**path, node_id: direction}, weight * factor)

    walk(root, {}, 1)
    if not candidates:
        return jsonify({'error': 'Não encontrei possibilidades. Reinicie a partida.'}), 400
    remaining = {}
    for _, path, weight in candidates:
        for qid, direction in path.items():
            if str(qid) not in answers:
                counts = remaining.setdefault(qid, {'yes': 0, 'no': 0})
                counts[direction] += weight
    if len({candidate[0] for candidate in candidates}) > 1 and remaining:
        qid = max(remaining, key=lambda key: (
            min(remaining[key].values()), sum(remaining[key].values())))
        session['current_q'] = qid
        return jsonify({'question': questions[qid]['question'], 'steps': steps})
    guess_id, _, _ = max(candidates, key=lambda candidate: candidate[2])
    session['current_q'] = guess_id
    session['last_guess_id'] = guess_id
    session.pop('last_parent_q', None)
    session.pop('last_parent_dir', None)
    guess = guesses[guess_id]
    if guess.get('unmatched'):
        return unmatched_result(guess_id, steps, False)
    record_guess_reached(guess_id)
    return jsonify({'guess': guess['guess'], 'emoji': guess.get('emoji', '🔮'),
                    'steps': steps, 'can_learn': False, 'icon': guess.get('icon')})


@app.route('/answer', methods=['POST'])
def answer():
    data = get_json_body()
    if data is None:
        return jsonify({'error': 'Corpo da requisição deve ser JSON válido.'}), 400
    user_answer = data.get('answer')
    current_q = session.get('current_q', 1)

    questions, guesses = current_tree()
    q = questions.get(current_q)
    if not q:
        return jsonify({'error': 'Jogo já finalizado ou pergunta inválida.'}), 400

    next_id = q.get(user_answer) if isinstance(user_answer, str) else None
    if user_answer not in ('yes', 'no', 'unknown', 'maybe'):
        return jsonify({'error': 'Resposta inválida.'}), 400

    if q.get('category_split') and user_answer in ('yes', 'no'):
        session['category'] = 'saga' if user_answer == 'yes' else 'character'
    trail = list(session.get('answer_history', []))
    trail.append([current_q, user_answer, 'uncertain_root' in session])
    session['answer_history'] = trail
    steps = session.get('steps', 0) + 1
    session['steps'] = steps
    record_question_answer(current_q, user_answer)
    if user_answer in ('unknown', 'maybe') or 'uncertain_root' in session:
        return uncertain_answer(questions, guesses, current_q, user_answer, steps)

    next_q = questions.get(next_id)
    if next_q:
        session['current_q'] = next_id
        return jsonify({'question': next_q['question'], 'steps': steps})

    guess = guesses.get(next_id)
    session['current_q'] = next_id
    session['last_guess_id'] = next_id
    session['last_parent_q'] = current_q
    session['last_parent_dir'] = user_answer
    if guess:
        if guess.get('unmatched'):
            return unmatched_result(next_id, steps, True)
        record_guess_reached(next_id)
        return jsonify({'guess': guess['guess'], 'emoji': guess.get('emoji', '🔮'), 'steps': steps, 'icon': guess.get('icon')})

    return jsonify({'error': 'Personagem não encontrado.'}), 400


@app.route('/undo_answer', methods=['POST'])
def undo_answer():
    if 'result_correct' in session:
        return jsonify({'error': 'O resultado já foi confirmado. Inicie outra partida.'}), 409
    trail = list(session.get('answer_history', []))
    if not trail:
        return jsonify({'error': 'Não há resposta para corrigir.'}), 400
    qid, response, was_uncertain = trail[-1]
    questions, _ = current_tree()
    if qid not in questions:
        return jsonify({'error': 'As perguntas mudaram. Reinicie a partida.'}), 409
    trail.pop()
    session['answer_history'] = trail
    session['current_q'] = qid
    session['steps'] = max(0, session.get('steps', 0) - 1)
    if was_uncertain:
        answers = dict(session.get('uncertain_answers', {}))
        answers.pop(str(qid), None)
        session['uncertain_answers'] = answers
    else:
        session.pop('uncertain_root', None)
        session.pop('uncertain_answers', None)
    session.pop('unmatched_id', None)
    guess_id = session.pop('last_guess_id', None)
    session.pop('last_parent_q', None)
    session.pop('last_parent_dir', None)
    counts = STATS['questions'].get(str(qid), {})
    counts[response] = max(0, counts.get(response, 0) - 1)
    if guess_id is not None:
        counts = STATS['guesses'].get(str(guess_id), {})
        counts['reached'] = max(0, counts.get('reached', 0) - 1)
    save_stats()
    return jsonify({'question': questions[qid]['question'], 'steps': session['steps']})


@app.route('/feedback', methods=['POST'])
def feedback():
    guess_id = session.get('last_guess_id')
    _, guesses = current_tree()
    if not guess_id or guess_id not in guesses:
        return jsonify({'error': 'Sessão inválida para feedback.'}), 400

    data = get_json_body()
    if data is None:
        return jsonify({'error': 'Corpo da requisição deve ser JSON válido.'}), 400
    correct = data.get('correct')
    if not isinstance(correct, bool):
        return jsonify({'error': 'Campo "correct" deve ser booleano.'}), 400

    if 'result_correct' in session:
        if session['result_correct'] == correct:
            return jsonify({'success': True})
        return jsonify({'error': 'Resultado já confirmado com outra resposta.'}), 409

    record_guess_feedback(guess_id, correct)
    session['result_correct'] = correct
    return jsonify({'success': True})


@app.route('/stats', methods=['GET'])
def stats():
    questions, guesses = current_tree()
    question_report = []
    for qid_str, counts in STATS['questions'].items():
        q = questions.get(int(qid_str))
        if not q:
            continue
        asked = sum(counts.get(value, 0) for value in ('yes', 'no', 'unknown', 'maybe'))
        yes_pct = (counts['yes'] / asked * 100) if asked else 0
        question_report.append({
            'id': q['id'],
            'question': q['question'],
            'asked': asked,
            'unknown': counts.get('unknown', 0),
            'maybe': counts.get('maybe', 0),
            'yes_pct': round(yes_pct, 1),
            'balance': round(abs(50 - yes_pct), 1),  # 0 = discrimina bem, 50 = quase nunca discrimina
        })
    question_report.sort(key=lambda r: (-r['balance'], -r['asked']))

    guess_report = []
    for gid_str, counts in STATS['guesses'].items():
        g = guesses.get(int(gid_str))
        if not g:
            continue
        feedback_total = counts['correct'] + counts['wrong']
        accuracy = (counts['correct'] / feedback_total * 100) if feedback_total else None
        guess_report.append({
            'id': g['id'],
            'guess': g['guess'],
            'reached': counts['reached'],
            'correct': counts['correct'],
            'wrong': counts['wrong'],
            'accuracy_pct': round(accuracy, 1) if accuracy is not None else None,
        })
    guess_report.sort(key=lambda r: (r['accuracy_pct'] if r['accuracy_pct'] is not None else 101, -r['wrong']))

    return jsonify({'questions': question_report, 'guesses': guess_report})


@app.route('/learn', methods=['POST'])
def learn():
    global QUESTIONS, GUESSES
    wrong_guess_id = session.get('last_guess_id') or session.get('unmatched_id')
    if not wrong_guess_id or (GRAPH is None and wrong_guess_id not in GUESSES):
        return jsonify({'error': 'Sessão inválida para aprendizado.'}), 400

    data = get_json_body()
    if data is None:
        return jsonify({'error': 'Corpo da requisição deve ser JSON válido.'}), 400
    for field, limit in (('character', 60), ('question', 150), ('emoji', 16)):
        value = data.get(field, '')
        if not isinstance(value, str) or len(value) > limit:
            return jsonify({'error': f'Campo {field} deve ser texto com até {limit} caracteres.'}), 400
    character = data.get('character', '').strip()
    emoji = (data.get('emoji') or '🎭').strip() or '🎭'
    question_text = (data.get('question') or '').strip()
    new_char_answer = data.get('new_char_answer')

    if not character or not question_text or new_char_answer not in ('yes', 'no'):
        return jsonify({'error': 'Dados incompletos para aprendizado.'}), 400

    # Nó pai é o que foi realmente percorrido nesta partida (evita pegar o primeiro
    # nó "parecido" quando o mesmo personagem é reaproveitado em vários ramos).
    parent_id = session.get('last_parent_q')
    parent_dir = session.get('last_parent_dir')
    if parent_id is None or parent_dir not in ('yes', 'no'):
        return jsonify({'error': 'Não foi possível localizar o nó pai.'}), 400

    def edit_tree(questions, guesses):
        return learn_branch(questions, guesses, parent_id, parent_dir, wrong_guess_id,
                            character, emoji, question_text, new_char_answer)

    try:
        if GRAPH is not None:
            learned = GRAPH.learn(parent_id, parent_dir, wrong_guess_id, edit_tree)
        else:
            questions = {node_id: node.copy() for node_id, node in QUESTIONS.items()}
            guesses = GUESSES.copy()
            target, learned = edit_tree(questions, guesses)
            if target != wrong_guess_id:
                try:
                    save_data(questions, guesses)
                except OSError:
                    return jsonify({'error': 'Erro ao salvar aprendizado.'}), 500
                QUESTIONS, GUESSES = questions, guesses
    except BranchChanged:
        if GRAPH is not None:
            return jsonify({'error': 'O ramo mudou. Reinicie a partida.'}), 409
        return jsonify({'error': 'Não foi possível localizar o nó pai.'}), 400
    return jsonify({'success': True, 'character': learned})


def learn_branch(questions, guesses, parent_id, parent_dir, wrong_guess_id,
                 character, emoji, question_text, new_char_answer):
    parent = questions.get(parent_id)
    if parent is None or parent.get(parent_dir) != wrong_guess_id or wrong_guess_id not in guesses:
        raise BranchChanged()

    character_id = find_guess_id_by_name(guesses, character)
    if character_id is not None:
        target_id = find_existing_disambiguator(questions, wrong_guess_id, character_id, question_text)
        if target_id == parent_id:
            return wrong_guess_id, guesses[character_id]['guess']
        if target_id is not None:
            parent[parent_dir] = target_id
            return target_id, guesses[character_id]['guess']

    target_id = max(max(questions), max(guesses)) + 1
    if character_id is None:
        character_id = target_id + 1
        guesses[character_id] = {'id': character_id, 'guess': character, 'emoji': emoji}

    other_answer = 'no' if new_char_answer == 'yes' else 'yes'
    questions[target_id] = {'id': target_id, 'question': question_text,
                            new_char_answer: character_id, other_answer: wrong_guess_id}
    parent[parent_dir] = target_id
    return target_id, guesses[character_id]['guess']


@app.route('/eth_balance', methods=['POST'])
def eth_balance():
    data = get_json_body()
    if data is None:
        return jsonify({'error': 'Corpo da requisição deve ser JSON válido.'}), 400
    raw_address = data.get('address', '')
    if not isinstance(raw_address, str) or len(raw_address) > 100:
        return jsonify({'error': 'Endereço Ethereum inválido'}), 400
    address = raw_address.strip()
    if not w3.is_address(address):
        return jsonify({'error': 'Endereço Ethereum inválido'}), 400
    try:
        balance = w3.eth.get_balance(address)
    except Exception:
        return jsonify({'error': 'Erro ao consultar o provedor Ethereum. Tente novamente mais tarde.'}), 502
    eth = w3.from_wei(balance, 'ether')
    return jsonify({'balance': str(eth)})


if __name__ == '__main__':
    debug = os.getenv('FLASK_DEBUG', 'false').lower() in ('1', 'true', 'yes')
    app.run(debug=debug)
