"""Chain-related arithmetic that needs no chain connection (and no Bittensor import)."""
from __future__ import annotations


def weights_by_uid(scores: dict[str, float], uid_of: dict[str, int], owner_hotkey: str) -> dict[int, float]:
    """Maps per-hotkey weights to UIDs. Weight nobody earned goes to the owner's UID.

    Miner emission sent to the owner's hotkey is burned by the chain, so an
    epoch with no deserving miner pays nobody instead of paying everybody.
    """
    out = {uid_of[hk]: w for hk, w in scores.items() if hk in uid_of and w > 0.0}
    spare = 1.0 - sum(out.values())
    if spare > 1e-9 and owner_hotkey in uid_of:
        out[uid_of[owner_hotkey]] = out.get(uid_of[owner_hotkey], 0.0) + spare
    return out
