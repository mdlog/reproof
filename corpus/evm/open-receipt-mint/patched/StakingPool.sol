// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {StakedEther} from "./StakedEther.sol";

/// Pools ETH for validators. Stakers hold StakedEther receipts, redeemable one for one.
contract StakingPool {
    StakedEther public immutable receipt;

    event Staked(address indexed who, uint256 amount);
    event Unstaked(address indexed who, uint256 amount);

    constructor() {
        receipt = new StakedEther(address(this));
    }

    function stake() external payable {
        require(msg.value > 0, "zero stake");
        receipt.mint(msg.sender, msg.value);
        emit Staked(msg.sender, msg.value);
    }

    function unstake(uint256 amount) external {
        receipt.burn(msg.sender, amount);
        (bool ok,) = msg.sender.call{value: amount}("");
        require(ok, "payout failed");
        emit Unstaked(msg.sender, amount);
    }
}
