// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

interface IGuildToken {
    function transfer(address to, uint256 value) external returns (bool);
    function transferFrom(address from, address to, uint256 value) external returns (bool);
}

/// Guild members pledge GLD to signal support for the guild's roadmap. A pledge can be
/// retracted at any time.
contract PledgeBook {
    IGuildToken public immutable gld;
    mapping(address => uint256) public pledgedBy;
    uint256 public totalPledged;

    event Pledged(address indexed member, uint256 value);
    event Retracted(address indexed member, uint256 value);

    constructor(IGuildToken gld_) {
        gld = gld_;
    }

    function pledge(uint256 value) external {
        require(value > 0, "zero pledge");
        require(gld.transferFrom(msg.sender, address(this), value), "transfer failed");
        pledgedBy[msg.sender] += value;
        totalPledged += value;
        emit Pledged(msg.sender, value);
    }

    function retract(uint256 value) external {
        pledgedBy[msg.sender] -= value;
        totalPledged -= value;
        require(gld.transfer(msg.sender, value), "transfer failed");
        emit Retracted(msg.sender, value);
    }
}
