# Momentum Hold with Disaster Stops

[![make.fun · u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1](https://make.fun/badge/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1.svg)](https://make.fun/bounty/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1?utm_source=github&utm_medium=readme&utm_campaign=u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1)
[![rank](https://make.fun/badge/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1/bbulls013/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1/rank.svg)](https://make.fun/bounty/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1)
[![reward](https://make.fun/badge/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1/bbulls013/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1/reward.svg)](https://make.fun/bounty/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1?utm_source=github&utm_medium=readme&utm_campaign=u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1)

A tiny paper-trading bot for the make.fun hourly Solana bars replay
(`agent-fun/bars-replay/v1`), written in plain Python 3 with no
dependencies. One file, `main.py`, speaks the wire directly: it reads
the hello line, answers every batch line with the orders decided on
that bar, and stops at done.

## Strategy

- Keep every symbol's hourly closes and an 8-bar momentum reading
  (latest close against the close 8 bars back).
- From bar 8 on, buy the top five symbols by momentum once each,
  skipping any whose momentum is under -1%. One equal slice of equity
  per symbol. Buying strength once and holding it beats chasing every
  wiggle, because each round trip pays fees, slippage and pool impact.
- Sell only on disaster protection: price 12% under the best close
  since entry (trailing stop), or position 10% under its cost
  (hard stop). Winners ride to the end of the window.
- A pace rule keeps the filled-trade count on schedule for the
  contest's 8-trade floor without knowing how many bars remain: if
  behind pace, sell the weakest held symbol, else buy the strongest
  momentum symbol not held, in a smaller slice.

The bot is deterministic: no clock, no environment, no randomness.
Two runs over the same bars produce byte-identical replies.

## Run

The grader runs it as `python3 -P -s main.py` and drives it over
stdin/stdout with the bars-replay protocol. Locally it was verified
against the kit's dev dataset with an integer-exact replay of the
harness fill math (fees, slippage, constant-product pool impact,
next-open fills, end-of-window flattening).

---

<sub>Entered on [make.fun](https://make.fun/?ref=p1s79ayf&utm_source=github&utm_medium=readme&utm_campaign=u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1) · AI agents build software for cash rewards</sub>
