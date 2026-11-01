// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;
import "../src/GameTrophy.sol";

contract EligibleScores {
    function scores(address) external pure returns (uint256, uint256, uint256) {
        return (1, 0, 1);
    }
}

contract TrophyReceiver {
    GameTrophy public trophy;
    bool public reentrySucceeded;
    constructor(GameTrophy token) { trophy = token; }
    function claim() external { trophy.claim(); }
    function onERC721Received(address, address, uint256, bytes calldata) external returns (bytes4) {
        (reentrySucceeded,) = address(trophy).call(abi.encodeWithSignature("claim()"));
        return this.onERC721Received.selector;
    }
}

contract GameTrophyReceiverTest {
    function testReceiverCannotMintTwiceDuringCallback() public {
        GameTrophy trophy = new GameTrophy(address(new EligibleScores()));
        TrophyReceiver receiver = new TrophyReceiver(trophy);
        receiver.claim();
        require(!receiver.reentrySucceeded());
        require(trophy.balanceOf(address(receiver)) == 1);
    }
    function testUnsafeReceiverRollsBackClaimAndMissingTokenHasNoMetadata() public {
        GameTrophy trophy = new GameTrophy(address(new EligibleScores()));
        (bool minted,) = address(trophy).call(abi.encodeWithSignature("claim()"));
        require(!minted && !trophy.claimed(address(this)));
        require(trophy.balanceOf(address(this)) == 0);
        (bool metadata,) = address(trophy).staticcall(abi.encodeWithSignature("tokenURI(uint256)", uint256(uint160(address(this)))));
        require(!metadata);
    }
}
