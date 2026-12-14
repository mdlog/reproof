// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {StakingPool} from "./StakingPool.sol";

/// Deployment fixture. The other stakers' ETH is represented by this contract's stake.
contract Setup {
    StakingPool public immutable pool;

    constructor() payable {
        pool = new StakingPool();
        pool.stake{value: msg.value}();
    }

    function target() external view returns (address) {
        return address(pool);
    }
}
