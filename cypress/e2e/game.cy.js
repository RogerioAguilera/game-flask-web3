const start = () => {
  cy.get('[name=gameCategory][value=auto]').check();
  cy.contains('button', 'Iniciar Jogo').click();
  cy.get('#questionText').should('have.text', 'É uma saga?');
};
const answer = (id, next) => {
  cy.get(id).should('be.enabled').click();
  if (next) cy.get('#questionText').should('have.text', next);
};

beforeEach(() => {
  cy.request('/__e2e/health').its('body.e2e').should('eq', true);
  cy.request('POST', '/__e2e/reset');
  cy.visit('/');
});

it('corrects an answer and confirms a guess', () => {
  start();
  answer('#btnNo', 'Voa?');
  answer('#btnYes');
  cy.get('#guessText').should('have.text', 'Superman');
  cy.get('#undoAnswer').click();
  cy.get('#questionText').should('have.text', 'Voa?');
  answer('#btnNo');
  cy.get('#guessText').should('have.text', 'Batman');
  cy.contains('button', 'Acertou!').click();
  cy.get('#scoreWins').should('have.text', '1');
  cy.get('#scoreTotal').should('have.text', '1');
  cy.get('#historyList').should('contain.text', 'Batman').and('not.contain.text', 'Superman');
});

it('accepts unknown and maybe, and can undo both', () => {
  start();
  answer('#btnUnknown');
  cy.get('#questionText').should('not.have.text', 'É uma saga?');
  cy.get('#btnMaybe').should('be.enabled');
  answer('#btnMaybe');
  cy.get('#undoAnswer').should('be.enabled').click();
  cy.get('#btnYes').should('be.enabled');
  cy.get('#undoAnswer').click();
  cy.get('#questionText').should('have.text', 'É uma saga?');
});

it('learns a saga without recording a successful guess', () => {
  start();
  answer('#btnYes', 'É sobre Lanternas Verdes?');
  answer('#btnNo');
  cy.get('#guessText').should('contain.text', 'Não encontrei');
  cy.get('#registerResult').should('not.be.visible');
  cy.get('#scoreTotal').should('have.text', '0');
  cy.get('#learnCharacter').type('Saga espacial');
  cy.get('#learnQuestion').type('A saga ocorre no espaço?');
  cy.get('[name=learnAnswer][value=yes]').check();
  cy.contains('button', 'Ensinar saga').click();
  cy.get('#feedbackMsg').should('contain.text', 'Aprendi');
  cy.contains('button', 'Jogar Novamente').click();
  cy.get('#questionText').should('have.text', 'É uma saga?');
  answer('#btnYes', 'É sobre Lanternas Verdes?');
  answer('#btnNo', 'A saga ocorre no espaço?');
  answer('#btnYes');
  cy.get('#guessText').should('have.text', 'Saga espacial');
});

it('learns a character after a wrong guess', () => {
  start();
  answer('#btnNo', 'Voa?');
  answer('#btnNo');
  cy.get('#guessText').should('have.text', 'Batman');
  cy.contains('button', 'Errou!').click();
  cy.get('#learnCharacter').type('Robin');
  cy.get('#learnQuestion').type('É o Robin?');
  cy.get('[name=learnAnswer][value=yes]').check();
  cy.contains('button', 'Ensinar o Gênio').click();
  cy.get('#feedbackMsg').should('contain.text', 'Aprendi');
  cy.contains('button', 'Jogar Novamente').click();
  cy.get('#questionText').should('have.text', 'É uma saga?');
  answer('#btnNo', 'Voa?');
  answer('#btnNo', 'É o Robin?');
  answer('#btnYes');
  cy.get('#guessText').should('have.text', 'Robin');
});

it('shows balance and RPC error responses', () => {
  cy.intercept('POST', '/eth_balance', {balance: '12.5'}).as('balance');
  cy.get('#ethCard summary').click();
  cy.get('#ethAddress').type('0x' + '12'.repeat(20));
  cy.get('#ethCard button').click();
  cy.wait('@balance');
  cy.get('#ethResult').should('contain.text', '12.500000');
  cy.intercept('POST', '/eth_balance', {statusCode: 502, body: {error: 'RPC indisponível'}}).as('offline');
  cy.get('#ethCard button').click();
  cy.wait('@offline');
  cy.get('#ethResult').should('contain.text', 'RPC indisponível');
});

for (const rejected of [false, true]) {
  it(rejected ? 'handles wallet rejection' : 'registers using a simulated wallet', () => {
    const player = '0x' + '12'.repeat(20);
    const contract = '0x' + '34'.repeat(20);
    const hash = '0x' + 'ab'.repeat(32);
    let sent = false;
    cy.intercept('GET', '/scoreboard/config', {
      enabled: true, ready: true, chainId: '0x7a69', chainName: 'Anvil simulado',
      rpcUrl: 'http://127.0.0.1:1', address: contract,
    });
    cy.intercept('GET', '/scoreboard/scores/*', req => req.reply({
      games: sent ? 1 : 0, correctGuesses: sent ? 1 : 0, totalQuestions: sent ? 2 : 0,
    }));
    cy.intercept('POST', '/scoreboard/transaction', {to: contract, data: '0x1234'});
    cy.visit('/', {onBeforeLoad(win) {
      win.ethereum = {
        on() {},
        async request({method, params}) {
          if (method === 'eth_accounts' || method === 'eth_requestAccounts') return [player];
          if (method === 'eth_chainId') return '0x7a69';
          if (method === 'eth_getCode') return '0x6000';
          if (method === 'eth_sendTransaction') {
            expect(params[0].from).to.equal(player);
            expect(params[0].to).to.equal(contract);
            if (rejected) throw {code: 4001};
            sent = true;
            return hash;
          }
          if (method === 'eth_getTransactionReceipt') return {status: '0x1'};
          throw new Error('Unexpected wallet method: ' + method);
        },
      };
    }});
    start();
    answer('#btnNo', 'Voa?');
    answer('#btnYes');
    cy.get('#guessText').should('have.text', 'Superman');
    cy.contains('button', 'Acertou!').click();
    cy.get('#registerResult').should('be.enabled').click();
    cy.get('#chainStatus').should('contain.text', rejected ? 'Solicitação cancelada' : 'Resultado registrado');
    if (!rejected) {
      cy.get('#registerResult').should('be.disabled');
      cy.get('#onchainPanel').invoke('prop', 'open', true);
      cy.get('#chainGames').should('have.text', '1');
    }
  });
}

for (const networkFailure of [false, true]) {
  it(`retries feedback after ${networkFailure ? 'network failure' : 'HTTP 500'} without false success`, () => {
    start();
    answer('#btnNo', 'Voa?');
    answer('#btnYes');
    cy.get('#guessText').should('have.text', 'Superman');
    let unavailable = true;
    cy.intercept('POST', '/feedback', req => {
      if (!unavailable) return req.continue();
      if (networkFailure) return req.destroy();
      req.reply({statusCode: 500, body: {error: 'Erro de teste'}});
    }).as('failedFeedback');
    cy.contains('button', 'Acertou!').click();
    cy.wait('@failedFeedback');
    cy.get('#feedbackMsg').should('contain.text', 'Tente novamente');
    cy.get('#scoreWins').should('have.text', '0');
    cy.get('#registerResult').should('not.be.visible');
    cy.then(() => { unavailable = false; });
    cy.contains('button', 'Acertou!').should('be.visible').and('be.enabled').click();
    cy.get('#feedbackMsg').should('contain.text', 'O Gênio nunca erra');
    cy.get('#scoreWins').should('have.text', '1');
  });
}

it('starts sagas directly and uses saga labels after a wrong guess', () => {
  cy.get('[name=gameCategory][value=saga]').check();
  cy.contains('button', 'Iniciar Jogo').click();
  cy.get('#questionText').should('have.text', 'É sobre Lanternas Verdes?');
  answer('#btnYes');
  cy.get('#guessText').should('have.text', 'Crepúsculo Esmeralda');
  cy.contains('button', 'Errou!').click();
  cy.get('#learnCharacter').should('have.attr', 'placeholder', 'Nome da saga *');
  cy.contains('button', 'Ensinar saga').should('be.visible');
});

it('starts characters directly without the saga branch', () => {
  cy.contains('button', 'Iniciar Jogo').click();
  cy.get('#questionText').should('have.text', 'Voa?');
  cy.get('#undoAnswer').should('not.be.visible');
});

for (const outcome of ['success', 'rejected', 'reverted', 'ineligible', 'claimed']) {
  it(`handles NFT trophy ${outcome} with a simulated wallet`, () => {
    const player = '0x' + '12'.repeat(20);
    const contract = '0x' + '56'.repeat(20);
    let minted = outcome === 'claimed';
    let sends = 0;
    cy.intercept('GET', '/scoreboard/config', {
      enabled: true, ready: true, chainId: '0x7a69', chainName: 'Anvil simulado', rpcUrl: 'http://127.0.0.1:1',
    });
    cy.intercept('GET', '/scoreboard/scores/*', {games: '1', correctGuesses: '0', totalQuestions: '2'});
    cy.intercept('GET', '/scoreboard/trophy/*', req => req.reply({
      contract, chainId: '0x7a69', eligible: !minted && outcome !== 'ineligible', claimed: minted,
      tokenId: minted ? BigInt(player).toString() : null,
    }));
    cy.intercept('POST', '/scoreboard/trophy/transaction', {
      to: contract, chainId: '0x7a69', data: '0x4e71d92d', value: '0x0',
    });
    cy.visit('/', {onBeforeLoad(win) {
      win.ethereum = {on() {}, async request({method, params}) {
        if (method === 'eth_accounts' || method === 'eth_requestAccounts') return [player];
        if (method === 'eth_chainId') return '0x7a69';
        if (method === 'eth_sendTransaction') {
          sends++;
          expect(params[0].to).to.equal(contract);
          expect(params[0].from).to.equal(player);
          expect(params[0].value).to.equal('0x0');
          if (outcome === 'rejected') throw {code: 4001};
          return '0x' + 'ab'.repeat(32);
        }
        if (method === 'eth_getTransactionReceipt') {
          minted = outcome === 'success';
          return {status: minted ? '0x1' : '0x0'};
        }
        throw new Error(method);
      }};
    }});
    cy.get('#onchainPanel').invoke('prop', 'open', true);
    cy.get('#trophyPanel').should('be.visible');
    if (outcome === 'ineligible' || outcome === 'claimed') {
      cy.get('#claimTrophy').should('be.disabled');
      cy.get('#trophyEligibility').should('contain.text', outcome === 'claimed' ? 'já resgatado' : 'Registre uma partida');
      cy.then(() => expect(sends).to.equal(0));
    } else {
      cy.get('#claimTrophy').should('be.enabled').click();
      cy.get('#trophyTransactionStatus').should('contain.text',
        outcome === 'success' ? 'NFT resgatado' : outcome === 'rejected' ? 'cancelado' : 'revertido');
      cy.get('#claimTrophy').should(outcome === 'success' ? 'be.disabled' : 'be.enabled');
      cy.then(() => expect(sends).to.equal(1));
    }
  });
}
