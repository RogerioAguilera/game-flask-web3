/* ERC-721 participation trophy. Eligibility is enforced by the contract. */
let trophyBusy = false;
let trophyPlayer = null;
let trophyState = null;
const trophyPending = new Map();

function hideTrophy() {
    trophyPlayer = null;
    trophyState = null;
    document.getElementById('trophyPanel').hidden = true;
    document.getElementById('claimTrophy').disabled = true;
}

async function refreshTrophy(player, version) {
    const button = document.getElementById('claimTrophy');
    try {
        const response = await fetch('/scoreboard/trophy/' + encodeURIComponent(player), {cache: 'no-store'});
        const state = await response.json();
        if (version !== scoreboardRefresh) return;
        document.getElementById('trophyPanel').hidden = false;
        if (!response.ok) throw new Error(state.error || 'Troféu indisponível.');
        trophyPlayer = player;
        trophyState = state;
        const key = [state.chainId, state.contract, player].join(':').toLowerCase();
        const hash = trophyPending.get(key);
        if (hash && await window.ethereum.request({method: 'eth_chainId'}) === state.chainId) {
            const receipt = await window.ethereum.request({method: 'eth_getTransactionReceipt', params: [hash]});
            if (receipt) trophyPending.delete(key);
        }
        if (version !== scoreboardRefresh) return;
        button.disabled = trophyBusy || !state.eligible || trophyPending.has(key);
        document.getElementById('trophyEligibility').textContent = state.claimed
            ? 'Troféu já resgatado por esta carteira. Contrato: ' + state.contract + ' · Token ID: ' + state.tokenId
            : trophyPending.has(key) ? 'Resgate pendente: ' + hash
            : state.eligible ? 'Você já registrou uma partida. Pode resgatar seu NFT; há taxa de rede em ETH de teste.'
            : 'Registre uma partida na blockchain para liberar seu troféu.';
    } catch (error) {
        if (version !== scoreboardRefresh) return;
        button.disabled = true;
        document.getElementById('trophyEligibility').textContent = error.message;
    }
}

async function claimTrophy() {
    if (trophyBusy || !trophyState || !trophyState.eligible) return;
    const player = trophyPlayer;
    const state = {...trophyState};
    const key = [state.chainId, state.contract, player].join(':').toLowerCase();
    if (trophyPending.has(key)) return;
    trophyBusy = true;
    document.getElementById('claimTrophy').disabled = true;
    const status = document.getElementById('trophyTransactionStatus');
    const update = text => { status.textContent = text; };
    try {
        const wallet = window.ethereum;
        await ensureScoreboardNetwork(wallet);
        const accounts = await wallet.request({method: 'eth_requestAccounts'});
        if (!accounts[0] || accounts[0].toLowerCase() !== player.toLowerCase())
            throw new Error('Carteira alterada. Atualize o placar antes de resgatar.');
        const response = await fetch('/scoreboard/trophy/transaction', {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({player})
        });
        const tx = await response.json();
        if (!response.ok) throw new Error(tx.error);
        if (tx.chainId !== state.chainId || tx.to.toLowerCase() !== state.contract.toLowerCase())
            throw new Error('Configuração alterada. Atualize o placar.');
        if (await wallet.request({method: 'eth_chainId'}) !== state.chainId)
            throw new Error('Rede alterada. Atualize o placar.');
        update('Confirme o resgate do troféu na carteira.');
        const hash = await wallet.request({method: 'eth_sendTransaction', params: [{from: player, ...tx}]});
        trophyPending.set(key, hash);
        update('Resgate enviado: ' + hash + '. Aguardando confirmação…');
        for (let attempt = 0; attempt < 60; attempt++) {
            if (await wallet.request({method: 'eth_chainId'}) !== state.chainId)
                throw new Error('Rede alterada. Acompanhe o resgate na carteira: ' + hash);
            const receipt = await wallet.request({method: 'eth_getTransactionReceipt', params: [hash]});
            if (receipt) {
                trophyPending.delete(key);
                if (receipt.status !== '0x1') throw new Error('Resgate revertido. Atualize o placar para conferir a elegibilidade.');
                update('Troféu NFT resgatado! Carteira: ' + player + ' · Transação: ' + hash);
                return;
            }
            await new Promise(resolve => setTimeout(resolve, 2000));
        }
        update('Resgate ainda pendente. Acompanhe pela carteira: ' + hash);
    } catch (error) {
        update(error.code === 4001 ? 'Resgate cancelado na carteira.' : (error.message || 'Erro ao resgatar troféu.'));
    } finally {
        trophyBusy = false;
        await refreshScoreboard();
    }
}
