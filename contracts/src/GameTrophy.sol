// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import "@openzeppelin/contracts/token/ERC721/ERC721.sol";
import "@openzeppelin/contracts/utils/Base64.sol";

interface IGameScores {
    function scores(address player) external view returns (uint256, uint256, uint256);
}

/// @notice A participation trophy, not proof of skill. One claim per wallet forever.
contract GameTrophy is ERC721 {
    IGameScores public immutable scoreboard;
    mapping(address => bool) public claimed;

    constructor(address board) ERC721("Genio - Primeira Partida", "GENIO") {
        scoreboard = IGameScores(board);
    }

    function claim() external {
        require(!claimed[msg.sender], "Already claimed");
        (uint256 games,,) = scoreboard.scores(msg.sender);
        require(games > 0, "Record a game first");
        // Set before the receiver callback; transfers never reset eligibility.
        claimed[msg.sender] = true;
        _safeMint(msg.sender, uint256(uint160(msg.sender)));
    }

    function tokenURI(uint256 tokenId) public view override returns (string memory) {
        _requireOwned(tokenId);
        string memory svg = '<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512"><rect width="512" height="512" rx="48" fill="#101a30"/><path d="M176 110h160v100c0 70-160 70-160 0z M176 140h-48v40c0 45 48 45 48 45 M336 140h48v40c0 45-48 45-48 45 M256 265v65 M206 330h100" fill="none" stroke="#19e6bd" stroke-width="18" stroke-linejoin="round"/><text x="256" y="400" text-anchor="middle" fill="white" font-family="sans-serif" font-size="28">PRIMEIRA PARTIDA</text><text x="256" y="446" text-anchor="middle" fill="#19e6bd" font-family="sans-serif" font-size="20">GENIO</text></svg>';
        return string.concat('data:application/json;base64,', Base64.encode(bytes(string.concat(
            '{"name":"Primeira partida registrada","description":"Trofeu de participacao no jogo do Genio. Nao comprova habilidade. Um resgate por carteira.","image":"data:image/svg+xml;base64,',
            Base64.encode(bytes(svg)), '"}'))));
    }
}
