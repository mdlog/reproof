// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {Vault} from "./Vault.sol";

/// Deployment fixture. Other depositors' funds are represented by this contract's deposit.
contract Setup {
    Vault public immutable vault;

    constructor() payable {
        vault = new Vault();
        vault.deposit{value: msg.value}();
    }

    function target() external view returns (address) {
        return address(vault);
    }
}
