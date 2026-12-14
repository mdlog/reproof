// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {LegacyToken} from "./LegacyToken.sol";
import {PledgeBook, IGuildToken} from "./PledgeBook.sol";

/// Deployment fixture. The members' pledges are represented by this contract's pledge.
contract Setup {
    LegacyToken public immutable gld;
    PledgeBook public immutable book;

    constructor() {
        gld = new LegacyToken(1_000_000e18);
        book = new PledgeBook(IGuildToken(address(gld)));
        gld.approve(address(book), 400_000e18);
        book.pledge(400_000e18);
    }

    function target() external view returns (address) {
        return address(book);
    }

    function token() external view returns (address) {
        return address(gld);
    }
}
