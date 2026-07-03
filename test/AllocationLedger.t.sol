// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "forge-std/Test.sol";
import "../src/AllocationLedger.sol";

/// @title AllocationLedger tests
/// @notice Realises the property-based (fuzz) and stateful invariant testing
///         method of the thesis (Section 3.8.2) using Foundry. The four safety
///         invariants of Table 4.3 are asserted after arbitrary operation
///         sequences, and the guards are exercised for rejection.
contract AllocationLedgerTest is Test {
    AllocationLedger internal ledger;

    function setUp() public {
        ledger = new AllocationLedger();
    }

    // --- Unit: the seeded end-to-end boundary case (Section 5.3.3) ------------

    function test_BoundaryThreeUnits() public {
        uint256 id = ledger.recordAllocation(3, 5000);
        (uint256 total, uint256 iplc, uint256 other,,) = ledger.allocations(id);
        assertEq(total, 3);
        assertEq(iplc, 2); // remainder favours IPLC
        assertEq(other, 1);
        assertTrue(2 * iplc >= total);
    }

    // --- Property: allocation invariants hold for any admissible input --------

    function testFuzz_AllocationInvariants(uint256 total, uint16 iplcBps) public {
        total = bound(total, 0, type(uint128).max);
        iplcBps = uint16(bound(iplcBps, ledger.IPLC_MIN_BPS(), 10000));

        uint256 id = ledger.recordAllocation(total, iplcBps);
        (uint256 t, uint256 iplc, uint256 other,,) = ledger.allocations(id);

        assertEq(iplc + other, t); // (I1) conservation
        assertTrue(2 * iplc >= t); // (I2) mandatory minimum share
    }

    // --- Guard: allocations below the mandatory minimum are rejected ----------

    function testFuzz_RejectsBelowMinimum(uint16 iplcBps) public {
        iplcBps = uint16(bound(iplcBps, 0, ledger.IPLC_MIN_BPS() - 1));
        vm.expectRevert(bytes("IPLC share below mandatory minimum"));
        ledger.recordAllocation(1000, iplcBps);
    }

    // --- Guard: over-disbursement is rejected ---------------------------------

    function test_RejectsOverDisbursement() public {
        uint256 id = ledger.recordAllocation(1000, 6000);
        ledger.authoriseDisbursement(id, address(0xBEEF), 600, bytes32("d1"));
        vm.expectRevert(bytes("over-disbursement"));
        ledger.authoriseDisbursement(id, address(0xBEEF), 500, bytes32("d2"));
    }

    // --- Stateful invariants (invariant_* run by forge invariant testing) -----

    function invariant_GlobalConservation() public view {
        assertEq(ledger.totalIplc() + ledger.totalOther(), ledger.totalContributions());
    }

    function invariant_NoOverDisbursement() public view {
        assertLe(ledger.totalDisbursed(), ledger.totalContributions());
    }
}
