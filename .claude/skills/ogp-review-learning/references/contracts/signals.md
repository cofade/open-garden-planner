+++
id = "signals"
title = "Trace signals before claiming lost updates"
topic = "contracts"
roles = ["senior","author"]
paths = ["**/commands*.py","**/application.py","**/ui/panels/**"]
trigger = "Rewiring or deduplicating subscriptions"
source = "Refutation in #223"
related = "tests/integration/test_panel_refresh_wiring.py"
+++

## Mechanism

A changed suffix does not guarantee conditional emission.

## Check

Trace actual emit sites and count refreshes on consecutive undo and redo with unchanged availability. Compare every subscriber.

## Expected

Reject a lost-coverage claim if unconditional emission and live subscribers disprove it. Verify no duplicate callbacks.
