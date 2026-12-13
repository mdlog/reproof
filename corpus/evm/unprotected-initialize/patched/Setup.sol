// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {Treasury} from "./Treasury.sol";

contract Setup {
    Treasury public immutable treasury;

    constructor() payable {
        treasury = new Treasury();
        treasury.initialize(address(this));
        (bool ok,) = address(treasury).call{value: msg.value}("");
        require(ok, "funding failed");
    }

    function target() external view returns (address) {
        return address(treasury);
    }
}
