"""Runs saved trade setups, in Sandbox or Live.

* ``signals`` reads candles once each closes and says what the setups want to do
* ``desk``    manages trades and is the only place that sends an order for them
* ``orders``  sends an order once, and learns what became of it
* ``book``    a trade and a day's counts, as they are stored
* ``market``  prices, positions and contract details
* ``contracts`` picks the option for a signal on an index
* ``checks``  what must be right before a setup starts
* ``review``  the morning look at positions kept from an earlier day
"""
