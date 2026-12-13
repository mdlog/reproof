// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// Treasury deployed behind a factory; the owner is set through initialize().
contract Treasury {
    address public owner;
    bool public initialized;

    function initialize(address owner_) external {
        require(!initialized, "already initialized");
        owner = owner_;
        initialized = true;
    }

    function sweep(address payable to) external {
        require(msg.sender == owner, "not owner");
        (bool ok,) = to.call{value: address(this).balance}("");
        require(ok, "transfer failed");
    }

    receive() external payable {}
}
